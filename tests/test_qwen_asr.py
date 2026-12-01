import base64
import io
import json
import threading
import wave

import httpx
import pytest

from backend import qwen_asr, providers, storage, server
from backend.providers import ProviderError, Cancelled
from fastapi.testclient import TestClient

BASE = 'https://dashscope.aliyuncs.com/api/v1'
PLACEHOLDER = 'https://{WorkspaceId}.cn-beijing.maas.aliyuncs.com/api/v1'
CONFIG = {**storage.DEFAULTS, 'asr_base_url': BASE, 'asr_model': qwen_asr.MODEL,
          'asr_api_key': 'synthetic-asr-test-only'}


def audio_file(path, seconds):
    with wave.open(str(path), 'wb') as output:
        output.setnchannels(1)
        output.setsampwidth(2)
        output.setframerate(16000)
        output.writeframes(b'\0\0' * round(16000 * seconds))
    return path


def record(text, start=0, end=1000, identifier=1, complete=True):
    return {'output': {'sentence': {'text': text, 'begin_time': start, 'end_time': end,
                                   'sentence_id': identifier, 'sentence_end': complete}, 'text': text}}


@pytest.mark.parametrize('base', [PLACEHOLDER, PLACEHOLDER.replace('{', '%7B').replace('}', '%7D')])
def test_placeholder_rejected_before_network(base):
    with pytest.raises(ProviderError, match='占位符'):
        providers.validate_asr({**CONFIG, 'asr_base_url': base})


@pytest.mark.parametrize('model', ['qwen-audio-3.0-asr-flash-filetrans', 'qwen-plus', 'qwen3-asr-flash-realtime'])
def test_wrong_native_model_rejected(model):
    with pytest.raises(ProviderError, match='模型'):
        providers.validate_asr({**CONFIG, 'asr_model': model})


def test_sse_parser_final_sentences_and_offsets():
    one = record('第一句。', 500, 1500)
    two = record('第二句。', 1800, 2800, 2)
    two['output']['text'] = '第一句。第二句。'
    cues, coarse = qwen_asr.parse_records([record('未完成', complete=False), one, one, two], 300, 3)
    assert [c['text'] for c in cues] == ['第一句。', '第二句。']
    assert cues[0]['start'] == 300.5 and cues[-1]['end'] == 302.8
    assert not coarse


def test_nonstream_last_sentence_does_not_lose_full_text():
    last = record('最后一句。', 2000, 3000)
    nested = {'output': {'output': last['output'], 'text': '开头内容。最后一句。'}}
    cues, coarse = qwen_asr.parse_records([nested], 120, 4)
    assert cues == [{'start': 120, 'end': 124, 'text': '开头内容。最后一句。'}]
    assert coarse


@pytest.mark.parametrize('streaming', [False, True])
def test_native_request_and_response(monkeypatch, tmp_path, streaming):
    real_client = httpx.Client
    path = audio_file(tmp_path / 'input.wav', 2)
    def handler(request):
        assert request.url.path == '/api/v1/services/aigc/multimodal-generation/generation'
        assert request.headers['X-DashScope-SSE'] == 'enable'
        assert request.headers['authorization'] == 'Bearer synthetic-asr-test-only'
        payload = json.loads(request.content)
        assert payload['model'] == qwen_asr.MODEL
        assert payload['parameters'] == {'format': 'wav', 'sample_rate': '16000'}
        data = payload['input']['messages'][0]['content'][0]['input_audio']['data']
        assert base64.b64decode(data.split(',')[1]) == path.read_bytes()
        result = record('连接测试。')
        if streaming:
            content = 'event: result\ndata: ' + json.dumps(result) + '\n\ndata: [DONE]\n\n'
            return httpx.Response(200, text=content, headers={'content-type': 'text/event-stream'})
        return httpx.Response(200, json=result)
    monkeypatch.setattr(httpx, 'Client', lambda **kw: real_client(transport=httpx.MockTransport(handler)))
    result, coarse = providers.transcribe_audio(path, {**CONFIG, 'asr_base_url': BASE.replace('/api/', '/compatible-mode/')}, 10)
    assert result[0]['text'] == '连接测试。' and result[0]['start'] == 10
    assert not coarse


def test_chunk_size_remainder_and_resume_after_failure(monkeypatch, tmp_path):
    path = audio_file(tmp_path / 'long.wav', 250.25)
    sizes, elapsed = [], []
    fail = [True]
    def request(base, model, key, data, event):
        with wave.open(io.BytesIO(data), 'rb') as sample:
            duration = sample.getnframes() / sample.getframerate()
        assert len(base64.b64encode(data)) < 10_000_000
        sizes.append(duration)
        if len(sizes) == 2 and fail[0]:
            raise ProviderError('synthetic interruption')
        return [{'output': {'text': '完整文字。'}}]
    monkeypatch.setattr(qwen_asr, 'request_audio', request)
    with pytest.raises(ProviderError, match='interruption'):
        providers.transcribe_audio(path, CONFIG, 300)
    fail[0] = False
    cues, coarse = providers.transcribe_audio(path, CONFIG, 300, progress=elapsed.append)
    assert sizes == [120, 120, 120, 10.25]
    assert [(c['start'], c['end']) for c in cues] == [(300, 420), (420, 540), (540, 550.25)]
    assert elapsed == [120, 240, 250.25] and coarse
    providers.transcribe_audio(path, CONFIG, 300)
    assert len(sizes) == 4
    assert CONFIG['asr_api_key'] not in path.with_suffix('.qwen-transcript.json').read_text('utf-8')


def test_cancel_does_not_cache_new_response(monkeypatch, tmp_path):
    event = threading.Event()
    path = audio_file(tmp_path / 'cancel.wav', 1)
    def request(*args):
        event.set()
        return [record('取消')]
    monkeypatch.setattr(qwen_asr, 'request_audio', request)
    with pytest.raises(Cancelled):
        providers.transcribe_audio(path, CONFIG, 0, event)
    assert not path.with_suffix('.qwen-transcript.json').exists()


@pytest.mark.parametrize('status', [400, 401, 403, 429])
def test_remote_errors_never_echo_payload(monkeypatch, tmp_path, status):
    real_client = httpx.Client
    monkeypatch.setattr(httpx, 'Client', lambda **kw: real_client(transport=httpx.MockTransport(
        lambda request: httpx.Response(status, json={'message': 'private-value-' + CONFIG['asr_api_key']}))))
    with pytest.raises(ProviderError) as error:
        providers.transcribe_audio(audio_file(tmp_path / 'error.wav', 1), CONFIG, 0)
    assert str(status) in str(error.value)
    assert 'private-value' not in str(error.value) and CONFIG['asr_api_key'] not in str(error.value)


@pytest.mark.parametrize('new_base,model,retained', [
    (BASE, qwen_asr.MODEL, True),
    ('https://evil.example/api/v1', qwen_asr.MODEL, False),
    ('https://dashscope-intl.aliyuncs.com/api/v1', qwen_asr.MODEL, False),
    (BASE, 'qwen-plus', False),
])
def test_only_same_vendor_beijing_placeholder_repair_retains_key(isolated, new_base, model, retained):
    storage.save_settings({**CONFIG, 'asr_base_url': PLACEHOLDER})
    result = storage.save_settings({'asr_base_url': new_base, 'asr_model': model})
    assert result['has_asr_api_key'] is retained
    assert 'asr_api_key' not in result


def test_settings_validation_and_independent_asr_test(isolated, monkeypatch):
    seen = []
    def transcribe(path, config, offset, *, use_cache):
        assert path == storage.ROOT / 'public' / 'asr-test.wav'
        assert offset == 0
        assert use_cache is False
        seen.append(config['asr_model'])
        return [{'text': '你好，这是一条语音识别连接测试。'}], False
    monkeypatch.setattr(server, 'transcribe_audio', transcribe)
    monkeypatch.setattr(server, 'call_model', lambda *args, **kw: pytest.fail('ASR test must not call summary model'))
    with TestClient(server.app) as client:
        assert client.put('/api/settings', json={**CONFIG, 'asr_base_url': PLACEHOLDER}).status_code == 400
        assert client.put('/api/settings', json=CONFIG).status_code == 200
        response = client.post('/api/settings/test-asr')
        assert response.status_code == 200 and response.json()['ok']
        assert seen == [qwen_asr.MODEL]
        assert client.post('/api/settings/test-asr', headers={'Origin': 'https://evil.example'}).status_code == 403


def test_connection_test_ignores_cache_and_always_calls_service(monkeypatch, tmp_path):
    path = audio_file(tmp_path / 'test.wav', 1)
    calls = []
    def request(*args):
        calls.append(1)
        return [record('测试')]
    monkeypatch.setattr(qwen_asr, 'request_audio', request)
    providers.transcribe_audio(path, CONFIG, 0)
    providers.transcribe_audio(path, CONFIG, 0, use_cache=False)
    providers.transcribe_audio(path, CONFIG, 0, use_cache=False)
    assert len(calls) == 3


def test_existing_openai_audio_protocol_still_uses_multipart(monkeypatch, tmp_path):
    path = audio_file(tmp_path / 'openai.wav', 2)
    def request(url, headers, **kwargs):
        assert url == 'https://api.openai.com/v1/audio/transcriptions'
        assert kwargs['data'] == {'model': 'whisper-1', 'response_format': 'verbose_json'}
        assert kwargs['files']['file'][1].read() == path.read_bytes()
        return {'segments': [{'start': 0.2, 'end': 1.5, 'text': '原接口'}]}
    monkeypatch.setattr(providers, 'request_json', request)
    cues, coarse = providers.transcribe_audio(path, {**storage.DEFAULTS, 'asr_api_key': 'synthetic-openai-test-only'}, 300)
    assert cues == [{'start': 300.2, 'end': 301.5, 'text': '原接口'}] and not coarse
