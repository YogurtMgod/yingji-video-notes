import json
import sys
import threading
import wave
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from backend import local_asr, pipeline, providers, storage
from backend.server import app, prepare_login_retry


def wav(path, seconds):
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), 'wb') as output:
        output.setnchannels(1)
        output.setsampwidth(2)
        output.setframerate(16000)
        output.writeframes(b'\0\0' * int(seconds * 16000))
    return path


def test_model_ready_requires_complete_receipt(isolated):
    folder = local_asr.model_dir()
    folder.mkdir(parents=True)
    for name in local_asr.FILES:
        (folder / name).write_bytes(b'test')
    assert not local_asr.model_ready()
    (folder / 'ready.json').write_text(json.dumps({'revision': local_asr.REVISION,
        'sizes': {name: 4 for name in local_asr.FILES}}))
    assert local_asr.model_ready()
    (folder / 'model.bin').write_bytes(b'incomplete')
    assert not local_asr.model_ready()


def test_cache_paths_stay_in_app_data(isolated):
    import os
    for name in ('TEMP', 'TMP', 'HF_HOME', 'HF_HUB_CACHE', 'HF_XET_CACHE'):
        assert os.environ[name].startswith(str(isolated))
    assert local_asr.status()['path'].startswith(str(isolated))


def test_model_download_uses_only_public_pinned_files_on_f(isolated, monkeypatch):
    def snapshot(repository, **options):
        from pathlib import Path
        assert repository == local_asr.REPOSITORY
        assert options['revision'] == local_asr.REVISION
        assert options['token'] is False
        assert options['local_dir'].startswith(str(isolated))
        assert options['cache_dir'].startswith(str(isolated))
        assert options['allow_patterns'] == list(local_asr.FILES)
        for name in local_asr.FILES:
            (Path(options['local_dir']) / name).write_bytes(b'test')
    monkeypatch.setitem(sys.modules, 'huggingface_hub', SimpleNamespace(snapshot_download=snapshot))
    local_asr.download_model()
    assert local_asr.model_ready()


def test_download_failure_does_not_mark_partial_model_ready(isolated, monkeypatch):
    def snapshot(*args, **kwargs):
        (local_asr.model_dir() / 'model.bin').write_bytes(b'partial')
        raise OSError('synthetic interrupted download')
    monkeypatch.setitem(sys.modules, 'huggingface_hub', SimpleNamespace(snapshot_download=snapshot))
    with pytest.raises(OSError):
        local_asr.download_model()
    assert not local_asr.model_ready()


def test_local_mode_never_calls_cloud_and_keeps_timestamps(isolated, monkeypatch):
    monkeypatch.setattr(local_asr, 'model_ready', lambda: True)
    monkeypatch.setattr(local_asr, '_model', None)
    def model(path, **kwargs):
        assert path == str(local_asr.model_dir())
        assert kwargs['local_files_only'] is True
        assert kwargs['compute_type'] == 'int8' and kwargs['device'] == 'cpu'
        def transcribe(path, **options):
            assert options['task'] == 'transcribe'
            return iter([SimpleNamespace(start=1, end=4, text=' 测试语音 ')]), None
        return SimpleNamespace(transcribe=transcribe)
    monkeypatch.setitem(sys.modules, 'faster_whisper', SimpleNamespace(WhisperModel=model))
    monkeypatch.setattr(providers, 'request_json', lambda *a, **kw: pytest.fail('Local ASR sent a cloud request'))
    progress = []
    cues, coarse = providers.transcribe_audio(isolated / 'test.wav',
        {**storage.DEFAULTS, 'asr_engine': 'local'}, 300, threading.Event(), progress.append)
    assert cues == [{'start': 301, 'end': 304, 'text': '测试语音'}]
    assert coarse is False and progress == [4]


def test_missing_model_requires_explicit_download(isolated):
    with pytest.raises(providers.ProviderError, match='下载模型'):
        local_asr.transcribe(isolated / 'test.wav', 0)


def test_cancel_before_model_load(isolated):
    event = threading.Event()
    event.set()
    with pytest.raises(providers.Cancelled):
        local_asr.transcribe(isolated / 'test.wav', 0, event)


def test_cached_audio_rejects_partial_and_truncated_clips(isolated):
    folder = isolated / 'jobs' / 'test'
    first = wav(folder / 'attempt-one' / 'audio' / 'clip-0000.wav', 300)
    assert not pipeline.cached_audio(folder, 320)
    second = wav(first.parent / 'clip-0001.wav', 20)
    assert pipeline.cached_audio(folder, 320) == [first, second]
    with second.open('r+b') as output:
        output.truncate(100)
    assert not pipeline.cached_audio(folder, 320)


def test_cached_audio_rejects_numbering_gap(isolated):
    folder = isolated / 'jobs' / 'test'
    wav(folder / 'attempt-one' / 'audio' / 'clip-0001.wav', 20)
    assert not pipeline.cached_audio(folder, 20)


def test_local_retry_uses_audio_without_browser_or_transcription_key(isolated, monkeypatch):
    job = pipeline.create_job(text='https://www.douyin.com/video/123456789', enqueue=False)
    job.update(duration=10, use_browser_session=True)
    clip = wav(isolated / 'jobs' / job['id'] / 'attempt-old' / 'audio' / 'clip-0000.wav', 10)
    monkeypatch.setattr(pipeline, 'metadata', lambda *a, **kw: pytest.fail('Video was fetched again'))
    import backend.server as server
    monkeypatch.setattr(server.sessions, 'status', lambda: pytest.fail('Browser was needed for cached audio'))
    prepare_login_retry(job)
    monkeypatch.setattr(storage, 'settings', lambda: {**storage.DEFAULTS, 'asr_engine': 'local'})
    monkeypatch.setattr(pipeline, 'transcribe_audio', lambda *a, **kw: ([{'start': 0, 'end': 10, 'text': '测试内容'}], False))
    pipeline.process(job, threading.Event())
    saved = storage.get_job(job['id'])
    assert saved['status'] == 'needs_setup'  # Summary key is intentionally absent.
    assert '总结模型' in saved['error']
    assert (clip.parent.parent.parent / 'transcript.json').exists()
    assert 'Whisper small' in saved['source_label']


def test_local_clip_checkpoint_resumes_and_invalidates_on_source_change(isolated, monkeypatch):
    clip = wav(isolated / 'clip.wav', 1)
    config = {**storage.DEFAULTS, 'asr_engine': 'local'}
    calls = []
    def transcribe(*args, **kwargs):
        calls.append(1)
        return [{'start': 0, 'end': 1, 'text': '测试'}], False
    monkeypatch.setattr(pipeline, 'transcribe_audio', transcribe)
    for _ in range(2):
        pipeline.transcribe_clip(clip, config, 0, threading.Event())
    assert len(calls) == 1
    wav(clip, 2)
    pipeline.transcribe_clip(clip, config, 0, threading.Event())
    assert len(calls) == 2


def test_cancelled_clip_does_not_save_checkpoint(isolated, monkeypatch):
    clip = wav(isolated / 'clip.wav', 1)
    event = threading.Event()
    def transcribe(*args, **kwargs):
        event.set()
        return [], False
    monkeypatch.setattr(pipeline, 'transcribe_audio', transcribe)
    with pytest.raises(providers.Cancelled):
        pipeline.transcribe_clip(clip, {'asr_engine': 'local'}, 0, event)
    assert not clip.with_suffix('.local-transcript.json').exists()


def test_asr_settings_preserve_summary_and_reject_unknown_engine(isolated):
    storage.save_settings({'api_key': 'synthetic-unit-test-only', 'model': 'test-model'})
    with TestClient(app) as client:
        config = client.get('/api/settings').json()
        config['asr_engine'] = 'local'
        result = client.put('/api/settings', json=config)
        assert result.status_code == 200
        assert result.json()['has_api_key'] is True
        assert result.json()['model'] == 'test-model'
        assert 'api_key' not in result.json()
        assert client.get('/api/asr/local').json()['ready'] is False
        config['asr_engine'] = 'unknown'
        assert client.put('/api/settings', json=config).status_code == 422
        assert client.post('/api/asr/local/prepare', headers={'Origin': 'https://example.org'}).status_code == 403
