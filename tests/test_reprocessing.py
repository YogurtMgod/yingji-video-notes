import json
import threading
import wave

import pytest
from backend import pipeline, storage, reprocessing, library, assistant
from backend.providers import ProviderError


def fixture_job(isolated, monkeypatch):
    job = pipeline.create_job(text='https://www.douyin.com/video/123', enqueue=False)
    job.update(title='旧标题', duration=1, source_label='本地音频转写 · Whisper small', status='completed', progress=100,
               stage='总结完成', sections=[{'index': 1, 'title': '旧分段', 'explanation': '旧解释', 'points': [], 'examples': [], 'start': 0, 'end': 1}],
               summary={'overview': '旧总结', 'takeaways': [], 'limitations': []}, config_signature='old')
    storage.save_job(job)
    folder = isolated / 'jobs' / job['id']
    (folder / 'transcript.json').write_text('[{"start":0,"end":1,"text":"旧识别内容"}]', 'utf-8')
    (isolated / 'exports' / (job['id'] + '.md')).write_text('旧导出', 'utf-8')
    audio = folder / 'attempt-old' / 'audio'
    audio.mkdir(parents=True)
    (audio / 'complete.json').write_text('{"duration":1}', 'utf-8')
    clip = audio / 'clip-0000.wav'
    with wave.open(str(clip), 'wb') as wav:
        wav.setnchannels(1); wav.setsampwidth(2); wav.setframerate(16000); wav.writeframes(b'\0\0' * 16000)
    (audio / 'clip-0000.local-transcript.json').write_text('old local cache', 'utf-8')
    config = {**storage.DEFAULTS, 'model': 'summary-test', 'api_key': 'synthetic-only', 'asr_engine': 'api',
              'asr_base_url': 'https://dashscope.aliyuncs.com/api/v1', 'asr_model': 'qwen-audio-3.0-asr-flash', 'asr_api_key': 'synthetic-asr'}
    monkeypatch.setattr(storage, 'settings', lambda **kw: config.copy())
    monkeypatch.setattr(pipeline.POOL, 'submit', lambda fn, *args: fn(*args))
    monkeypatch.setattr(pipeline, 'metadata', lambda *a, **kw: pytest.fail('Must reuse complete audio'))
    return job, folder, config


def summary(config, system, prompt, *args, **kwargs):
    if '下面是第' in prompt:
        assert '新识别内容' in prompt and '旧识别内容' not in prompt
        return json.dumps({'title': '新分段', 'explanation': '新解释', 'points': [], 'examples': []})
    return json.dumps({'short_title': '新标题', 'overview': '新总结', 'takeaways': [], 'limitations': []})


def test_rerecognize_uses_current_model_bypasses_all_old_results(isolated, monkeypatch):
    job, folder, config = fixture_job(isolated, monkeypatch)
    old_text = (folder / 'transcript.json').read_bytes()
    group = library.save_folder('知识')
    library.move(job['id'], group['id'])
    calls = []
    def transcribe(path, settings, offset, event, progress=None, use_cache=True):
        assert not use_cache and settings['asr_model'] == config['asr_model']
        assert storage.get_job(job['id'])['summary']['overview'] == '旧总结'
        assert (folder / 'transcript.json').read_bytes() == old_text
        assert storage.get_job(job['id'])['reprocessing']
        calls.append(path)
        return [{'start': 0, 'end': 1, 'text': '新识别内容'}], True
    monkeypatch.setattr(pipeline, 'transcribe_audio', transcribe)
    monkeypatch.setattr(pipeline, 'call_model', summary)
    reprocessing.start(job['id'])
    saved = storage.get_job(job['id'])
    assert len(calls) == 1 and saved['status'] == 'completed' and not saved['reprocessing']
    assert saved['summary']['overview'] == '新总结' and saved['sections'][0]['title'] == '新分段'
    assert saved['folder_id'] == group['id'] and saved['revision_count'] == 1
    assert '千问' in saved['source_label'] and saved['asr_model'] == config['asr_model']
    previous = folder / 'revisions' / saved['last_revision'] / 'previous'
    assert (previous / 'transcript.json').read_bytes() == old_text
    assert (previous / 'note.md').read_text('utf-8') == '旧导出'
    assert '新识别内容' in (folder / 'transcript.json').read_text('utf-8')
    for path in (folder / 'revisions').rglob('*.json'):
        assert 'synthetic-asr' not in path.read_text('utf-8') and 'synthetic-only' not in path.read_text('utf-8')
    assert job['id'] not in pipeline.EVENTS


def test_manual_title_survives_new_model_generated_title(isolated, monkeypatch):
    job, folder, config = fixture_job(isolated, monkeypatch)
    library.rename(job['id'], '用户自定义标题')
    monkeypatch.setattr(pipeline, 'transcribe_audio', lambda *a, **kw: ([{'start': 0, 'end': 1, 'text': '新识别内容'}], False))
    monkeypatch.setattr(pipeline, 'call_model', summary)
    reprocessing.start(job['id'])
    saved = storage.get_job(job['id'])
    assert saved['status'] == 'completed' and saved['title'] == '用户自定义标题'
    assert saved['auto_title'] is False


@pytest.mark.parametrize('failure', ['asr', 'summary', 'cancel'])
def test_failure_or_cancel_preserves_old_transcript_notes_export(isolated, monkeypatch, failure):
    job, folder, config = fixture_job(isolated, monkeypatch)
    old_text = (folder / 'transcript.json').read_bytes()
    def transcribe(path, settings, offset, event, **kwargs):
        if failure == 'asr':
            raise ProviderError('模拟转写失败')
        if failure == 'cancel':
            event.set()
        return [{'start': 0, 'end': 1, 'text': '新识别内容'}], False
    def fail_summary(*args, **kwargs):
        raise ProviderError('模拟总结失败')
    monkeypatch.setattr(pipeline, 'transcribe_audio', transcribe)
    monkeypatch.setattr(pipeline, 'call_model', fail_summary)
    reprocessing.start(job['id'])
    saved = storage.get_job(job['id'])
    assert saved['status'] == 'completed' and saved['summary'] == job['summary']
    assert saved['source_label'] == job['source_label'] and saved['reprocess_error']
    assert not saved['reprocessing'] and job['id'] not in pipeline.EVENTS
    assert (folder / 'transcript.json').read_bytes() == old_text
    assert (isolated / 'exports' / (job['id'] + '.md')).read_text('utf-8') == '旧导出'


def test_crash_mid_publication_recovers_old_files(isolated, monkeypatch):
    job, folder, config = fixture_job(isolated, monkeypatch)
    revision = reprocessing.Revision(job, config)
    (revision.base / 'publishing').write_text('1', 'utf-8')
    (folder / 'transcript.json').write_text('partially replaced', 'utf-8')
    job.update(status='summarizing', reprocessing=True, reprocess_run=revision.id)
    storage.save_job(job)
    pipeline.recover_interrupted()
    saved = storage.get_job(job['id'])
    assert saved['status'] == 'completed' and not saved['reprocessing']
    assert '旧识别内容' in (folder / 'transcript.json').read_text('utf-8')
    assert saved['reprocess_error']


def test_audio_from_a_previous_revision_is_reusable(isolated, monkeypatch):
    job, folder, config = fixture_job(isolated, monkeypatch)
    current = folder / 'revisions' / ('a' * 32) / 'current'
    current.mkdir(parents=True)
    (folder / 'attempt-old').rename(current / 'attempt-new')
    clips = pipeline.cached_audio(folder, job['duration'])
    assert len(clips) == 1 and clips[0].is_relative_to(current)


def test_rerecognition_guards_busy_trash_and_text_only(isolated, monkeypatch):
    job, folder, config = fixture_job(isolated, monkeypatch)
    pipeline.EVENTS[job['id']] = threading.Event()
    try:
        with pytest.raises(ValueError):
            reprocessing.start(job['id'])
    finally:
        pipeline.EVENTS.pop(job['id'])
    assistant.PENDING.add(job['id'])
    try:
        with pytest.raises(ValueError):
            reprocessing.start(job['id'])
    finally:
        assistant.PENDING.discard(job['id'])
    library.trash(job['id'])
    with pytest.raises(ValueError):
        reprocessing.start(job['id'])
    library.restore(job['id'])
    job['source_kind'] = 'text'
    storage.save_job(job)
    with pytest.raises(ValueError, match='没有可重新识别'):
        reprocessing.start(job['id'])
