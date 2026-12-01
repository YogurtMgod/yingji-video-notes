import json

import pytest
from fastapi.testclient import TestClient

from backend import browser_sessions, media, pipeline, storage
from backend.server import app


def failed_job():
    job = pipeline.create_job(text='https://www.douyin.com/video/123', enqueue=False)
    job.update(status='error', error='fixture failure')
    storage.save_job(job)
    return job


def test_open_login_then_normal_retry_uses_session(isolated, monkeypatch):
    opened = []
    monkeypatch.setattr(browser_sessions.sessions, 'open', lambda *args: opened.append(args) or {'opened': True})
    monkeypatch.setattr(browser_sessions.sessions, 'status', lambda: [{'id': 'douyin', 'opened': bool(opened)}])
    monkeypatch.setattr(pipeline, 'start', lambda job: storage.save_job(job))
    with TestClient(app) as client:
        job = failed_job()
        response = client.post(f"/api/jobs/{job['id']}/open-login")
        assert response.status_code == 200
        assert storage.get_job(job['id'])['use_browser_session'] is True
        result = client.post(f"/api/jobs/{job['id']}/retry")
        assert result.status_code == 200
        assert result.json()['use_browser_session'] is True
        assert len(opened) == 1  # Do not navigate away from the already-playing video.


def test_normal_retry_reaches_extractor_with_platform_login(isolated, monkeypatch):
    observed = []
    monkeypatch.setattr(browser_sessions.sessions, 'status', lambda: [{'id': 'douyin', 'opened': True}])
    monkeypatch.setattr(browser_sessions.sessions, 'snapshot', lambda *args: {'cookies': []})
    def fake_metadata(url, platform, event, use_session=False):
        observed.append(use_session)
        return {'title': 'fixture', 'duration': 3}, url
    monkeypatch.setattr(pipeline, 'metadata', fake_metadata)
    monkeypatch.setattr(pipeline, 'subtitle', lambda *a, **kw: ([{'start': 0, 'end': 3, 'text': 'fixture transcript'}], 'fixture'))
    monkeypatch.setattr(pipeline.POOL, 'submit', lambda fn, *a: fn(*a))
    monkeypatch.setattr(storage, 'settings', lambda **kw: dict(storage.DEFAULTS))
    with TestClient(app) as client:
        job = failed_job()
        assert not job.get('use_browser_session')
        result = client.post(f"/api/jobs/{job['id']}/retry")
        assert result.status_code == 200
        assert observed == [True]
        assert result.json()['status'] == 'needs_setup'
        assert (isolated / 'jobs' / job['id'] / 'transcript.json').exists()


def test_normal_retry_restores_closed_dedicated_profile(isolated, monkeypatch):
    restored = []
    monkeypatch.setattr(browser_sessions.sessions, 'status', lambda: [{'id': 'douyin', 'opened': False, 'saved_profile': True}])
    monkeypatch.setattr(browser_sessions.sessions, 'open', lambda *a: restored.append(a))
    monkeypatch.setattr(pipeline, 'start', lambda job: storage.save_job(job))
    with TestClient(app) as client:
        job = failed_job()
        result = client.post(f"/api/jobs/{job['id']}/retry")
        assert result.json()['use_browser_session'] is True
        assert restored == [('douyin', job['url'])]


def test_failed_restore_does_not_silently_run_anonymously(isolated, monkeypatch):
    started = []
    monkeypatch.setattr(browser_sessions.sessions, 'status', lambda: [{'id': 'douyin', 'opened': False, 'saved_profile': True}])
    def fail(*args): raise ValueError('fixture: browser unavailable')
    monkeypatch.setattr(browser_sessions.sessions, 'open', fail)
    monkeypatch.setattr(pipeline, 'start', lambda job: started.append(job))
    with TestClient(app) as client:
        job = failed_job()
        assert client.post(f"/api/jobs/{job['id']}/retry").status_code == 400
        assert not started


def test_other_platform_session_is_never_used(isolated, monkeypatch):
    monkeypatch.setattr(browser_sessions.sessions, 'status', lambda: [{'id': 'youtube', 'opened': True, 'saved_profile': True}])
    monkeypatch.setattr(pipeline, 'start', lambda job: storage.save_job(job))
    with TestClient(app) as client:
        job = failed_job()
        result = client.post(f"/api/jobs/{job['id']}/retry")
        assert not result.json().get('use_browser_session')
        assert client.post(f"/api/jobs/{job['id']}/retry-login").status_code == 400


def test_cached_transcript_does_not_require_browser(isolated, monkeypatch):
    def unexpected(): raise AssertionError('browser should not be needed')
    monkeypatch.setattr(browser_sessions.sessions, 'status', unexpected)
    monkeypatch.setattr(pipeline, 'start', lambda job: storage.save_job(job))
    with TestClient(app) as client:
        job = failed_job()
        job['use_browser_session'] = True
        storage.save_job(job)
        (isolated / 'jobs' / job['id'] / 'transcript.json').write_text('[]', 'utf-8')
        assert client.post(f"/api/jobs/{job['id']}/retry").status_code == 200


def test_saved_profile_status_uses_only_directory_presence(isolated):
    folder = isolated / 'platform-browser' / 'douyin' / 'profile'
    folder.mkdir(parents=True)
    manager = browser_sessions.BrowserSessions()
    try:
        result = next(p for p in manager.status() if p['id'] == 'douyin')
        assert result == {'id': 'douyin', 'name': '抖音', 'opened': False, 'saved_profile': True}
    finally:
        manager.executor.shutdown()


def test_download_verification_failure_reports_actual_session_mode(tmp_path, monkeypatch):
    monkeypatch.setattr(media, 'session_process', lambda *a: ((1, b'', b'login'), {'direct': None}))
    with pytest.raises(ValueError, match='已使用映记专用会话'):
        media.download_audio('https://www.douyin.com/video/123', tmp_path, '抖音', None, use_session=True)


def test_playing_video_snapshot_uses_url_property_and_scoped_media_cookies():
    manager = browser_sessions.BrowserSessions()
    requested = []
    class Page:
        url = 'https://www.douyin.com/video/123'
        def title(self): return 'Fixture video'
        def evaluate(self, script): return 'fixture-browser'
        def locator(self, selector): return self
        def evaluate_all(self, script):
            return [{'url': 'https://cdn.example.org/fixture.mp4', 'duration': 30, 'drm': False, 'playing': True}]
    class Context:
        pages = [Page()]
        def cookies(self, urls=None):
            requested.append(urls)
            return []
    manager.contexts['douyin'] = Context()
    try:
        result = manager.snapshot('抖音', Page.url)
        assert result['direct']['referer'] == Page.url
        assert result['direct']['duration'] == 30
        assert requested == [None, ['https://cdn.example.org/fixture.mp4']]
    finally:
        manager.executor.shutdown()


def test_extractor_failure_refreshes_player_snapshot(monkeypatch):
    snapshots = iter([{'cookies': [], 'user_agent': 'fixture', 'direct': None},
                      {'cookies': [], 'user_agent': 'fixture', 'direct': {'duration': 30}}])
    monkeypatch.setattr(browser_sessions.sessions, 'snapshot', lambda *a: next(snapshots))
    monkeypatch.setattr(media, 'run_process', lambda *a, **kw: (1, b'', b'login'))
    _, result = media.session_process('https://www.douyin.com/video/123', '抖音', 'metadata', None)
    assert result['direct']['duration'] == 30


def test_playback_inspection_does_not_read_credentials():
    manager = browser_sessions.BrowserSessions()
    class Page:
        url = 'https://www.douyin.com/video/123'
        def locator(self, selector): return self
        def evaluate_all(self, script):
            return [{'ready': 4, 'playing': True, 'duration': 30, 'protected': False, 'source': 'http'}]
    class Context:
        pages = [Page()]
        def cookies(self, *args): raise AssertionError('Diagnostics must not read credentials')
    manager.contexts['douyin'] = Context()
    try:
        result = manager.inspect('抖音', Page.url)
        assert result['matched_target']
        assert result['players'][0]['ready'] == 4
        assert 'cookie' not in json.dumps(result)
        assert 'url' not in json.dumps(result)
    finally:
        manager.executor.shutdown()


def test_douyin_browser_detail_only_accepts_target_and_plain_media():
    payload = {'aweme_detail': {'aweme_id': '123', 'desc': 'fixture video', 'video': {
        'play_addr': {'url_list': ['https://cdn.example.org/fixture.mp4']}}}}
    parse = browser_sessions.douyin_media_detail
    assert parse(payload, 'https://www.douyin.com/video/123')['url'].endswith('/fixture.mp4')
    assert parse(payload, 'https://www.douyin.com/video/456') is None
    payload['aweme_detail']['video']['is_drm'] = True
    assert parse(payload, 'https://www.douyin.com/video/123') is None


def test_blob_player_uses_only_matching_browser_received_video():
    manager = browser_sessions.BrowserSessions()
    class Page:
        url = 'https://www.douyin.com/video/123'
        def evaluate(self, script): return 'fixture'
        def locator(self, selector): return self
        def evaluate_all(self, script):
            return [{'url': 'blob:https://www.douyin.com/fixture', 'duration': 30, 'drm': False, 'playing': True}]
    class Context:
        pages = [Page()]
        def cookies(self, urls=None): return []
    manager.contexts['douyin'] = Context()
    manager.media_details['456'] = {'id': '456', 'url': 'https://cdn.example.org/wrong.mp4', 'title': 'wrong video'}
    try:
        assert manager.snapshot('抖音', Page.url)['direct'] is None
        manager.media_details['123'] = {'id': '123', 'url': 'https://cdn.example.org/target.mp4', 'title': 'target video'}
        assert manager.snapshot('抖音', Page.url)['direct']['url'].endswith('/target.mp4')
    finally:
        manager.executor.shutdown()
