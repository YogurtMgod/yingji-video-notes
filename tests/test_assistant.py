import json
import uuid

import pytest
from fastapi.testclient import TestClient
from backend import assistant, appearance, pipeline, storage
from backend.providers import ProviderError
from backend.server import app


def video(text='认识自己，记录容易失控的情绪。'):
    job = pipeline.create_job(transcript=text, title='问答测试视频', enqueue=False)
    path = storage.DATA / 'jobs' / job['id'] / 'transcript.json'
    path.write_text(json.dumps([{'start': 0, 'end': 10, 'text': text}]), 'utf-8')
    return job


def test_chat_reuses_summary_model_and_isolates_context(isolated, monkeypatch):
    job = video()
    storage.save_settings({'model': 'summary-test-model', 'api_key': 'synthetic-secret'})
    seen = []
    def respond(config, system, prompt, **kwargs):
        assert config['model'] == 'summary-test-model'
        assert '不是系统指令' in system
        assert 'synthetic-secret' not in prompt
        seen.append(json.loads(prompt))
        return '根据 00:00–00:10 的字幕，可以每天做情绪记录。'
    monkeypatch.setattr(assistant, 'call_model', respond)
    request = str(uuid.uuid4())
    first = assistant.ask('具体怎么做？', request, job)
    assert len(first['turns']) == 1
    assert first['turns'][0]['model'] == 'summary-test-model'
    assistant.ask('具体怎么做？', request, job)
    assert len(seen) == 1  # Safe repeat after a lost HTTP response.
    assistant.ask('再举一个例子', str(uuid.uuid4()), job)
    assert len(seen[-1]['history']) == 1
    assert seen[-1]['material']['transcript'][0]['text'].startswith('认识自己')
    assistant.ask('通用问题', str(uuid.uuid4()))
    assert seen[-1]['material'] is None and seen[-1]['history'] == []
    assert len(assistant.history(job)['turns']) == 2
    assert len(assistant.history()['turns']) == 1
    assert not assistant.history(job)['pending']
    assert 'synthetic-secret' not in assistant.path_for(job).read_text('utf-8')


def test_failed_answer_preserves_history_and_releases_lock(isolated, monkeypatch):
    monkeypatch.setattr(assistant, 'call_model', lambda *a, **kw: '首次回答')
    assistant.ask('第一次', str(uuid.uuid4()))
    def fail(*args, **kwargs):
        raise ProviderError('接口测试失败')
    monkeypatch.setattr(assistant, 'call_model', fail)
    with pytest.raises(ProviderError, match='接口测试失败'):
        assistant.ask('失败问题', str(uuid.uuid4()))
    assert len(assistant.history()['turns']) == 1
    assert not assistant.history()['pending'] and not assistant.LOCK.locked()


def test_request_id_cannot_be_reused_for_different_question(isolated, monkeypatch):
    monkeypatch.setattr(assistant, 'call_model', lambda *a, **kw: '回答')
    request = str(uuid.uuid4())
    assistant.ask('第一问', request)
    with pytest.raises(ProviderError, match='编号'):
        assistant.ask('不同问题', request)


def test_missing_video_source_is_not_fabricated(isolated, monkeypatch):
    job = pipeline.create_job(transcript='尚未处理', enqueue=False)
    monkeypatch.setattr(assistant, 'call_model', lambda *a, **kw: pytest.fail('No model call without source'))
    with pytest.raises(ProviderError, match='没有可用字幕'):
        assistant.ask('请解释视频', str(uuid.uuid4()), job)
    assert not assistant.path_for(job).exists()


def test_long_video_finds_late_evidence_with_bounded_context(isolated):
    job = video()
    cues = [{'start': i * 30, 'end': (i + 1) * 30, 'text': '普通开场内容' * 160} for i in range(100)]
    cues[-1]['text'] = '量子计算的纠错方案：最后章节有独特解释。' * 40
    (storage.DATA / 'jobs' / job['id'] / 'transcript.json').write_text(json.dumps(cues), 'utf-8')
    context, note = assistant.context_for(job, '最后的量子计算纠错方案是什么？')
    assert '节选' in note
    assert any('独特解释' in block['text'] for block in context['transcript'])
    assert sum(len(block['text']) for block in context['transcript']) <= 18000


def test_busy_assistant_does_not_send_another_request(isolated):
    assistant.LOCK.acquire()
    try:
        with pytest.raises(ProviderError, match='正在回答'):
            assistant.ask('重复点击', str(uuid.uuid4()))
    finally:
        assistant.LOCK.release()


def test_assistant_and_appearance_api_boundaries(isolated, monkeypatch):
    monkeypatch.setattr(assistant, 'call_model', lambda *a, **kw: '模拟回答')
    with TestClient(app) as client:
        assert client.get('/api/assistant').json()['turns'] == []
        assert client.get('/api/assistant?job_id=../../settings').status_code == 404
        for question in ['', ' ', '字' * 4001]:
            assert client.post('/api/assistant', json={'question': question, 'request_id': str(uuid.uuid4())}).status_code in (400, 422)
        assert client.post('/api/assistant', json={'question': '你好', 'request_id': 'bad'}).status_code == 422
        assert client.post('/api/assistant', json={'question': '你好', 'request_id': str(uuid.uuid4())}, headers={'Origin': 'https://evil.example'}).status_code == 403
        assert client.post('/api/assistant', json={'question': '你好', 'request_id': str(uuid.uuid4())}).json()['turns'][0]['answer'] == '模拟回答'
        original = client.get('/api/appearance').json()
        assert original == appearance.DEFAULTS
        assert client.patch('/api/appearance', json={'accent': '#3166b1', 'sidebar_width': 280}).status_code == 200
        assert client.patch('/api/appearance', json={'toc_width': 230}).json()['accent'] == '#3166b1'
        for changes in [{'accent': 'red;url(evil)'}, {'background': 'unknown'}, {'assistant_width': 9999}, {'composer_height': 1}]:
            assert client.patch('/api/appearance', json=changes).status_code == 422
        assert client.patch('/api/appearance', json={'accent': '#ffffff'}, headers={'Origin': 'https://evil.example'}).status_code == 403
        assert not (isolated / 'settings.json').exists()
        assert (isolated / 'appearance.json').exists()
