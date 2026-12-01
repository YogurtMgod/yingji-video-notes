import io
import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace

import httpx
import pytest
import yt_dlp
from fastapi.testclient import TestClient

from backend import browser_sessions, media, mobile, pipeline, storage
from backend.server import app
from backend.session_worker import cookie_jar


def test_adapter_selection_filters_and_ranks(monkeypatch):
    monkeypatch.setattr(mobile, 'NETWORK_CACHE', (0, []))
    items = mobile.cache_addresses([
        {'ip': '10.0.0.3', 'name': 'VPN', 'kind': 6, 'gateway': True},
        {'ip': '172.17.10.5', 'name': 'WLAN', 'kind': 71, 'gateway': True},
        {'ip': '169.254.0.7', 'name': 'Ethernet', 'kind': 6},
        {'ip': '127.0.0.1', 'name': 'Loopback', 'kind': 24}])
    assert len(items) == 2
    assert items[0]['name'] == 'WLAN'
    assert items[1]['virtual'] is True


def test_receiver_self_check_does_not_fake_phone_visit(monkeypatch):
    server = ThreadingHTTPServer(('127.0.0.1', 0), mobile.InboxHandler)
    monkeypatch.setattr(mobile, 'SERVER', server)
    monkeypatch.setattr(mobile, 'LAST_PAGE', None)
    monkeypatch.setattr(mobile, 'LAST_SUBMISSION', None)
    monkeypatch.setattr(mobile, 'network_addresses', lambda **kw: [])
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        result = mobile.diagnose()
        assert result['local_ok'] is True
        assert result['last_page'] is None
        assert result['last_submission'] is None
    finally:
        server.shutdown()
        server.server_close()


def test_login_requires_explicit_retry_and_open_window(isolated, monkeypatch):
    monkeypatch.setattr(pipeline, 'start', lambda job: storage.save_job(job))
    monkeypatch.setattr(browser_sessions.sessions, 'status', lambda: [{'id': 'douyin', 'name': '抖音', 'opened': False}])
    with TestClient(app) as client:
        job = client.post('/api/jobs', json={'text': 'https://www.douyin.com/video/123'}).json()
        job['status'] = 'error'
        storage.save_job(job)
        assert not job.get('use_browser_session')
        assert client.post(f"/api/jobs/{job['id']}/retry-login").status_code == 400
        monkeypatch.setattr(browser_sessions.sessions, 'status', lambda: [{'id': 'douyin', 'name': '抖音', 'opened': True}])
        result = client.post(f"/api/jobs/{job['id']}/retry-login")
        assert result.status_code == 200
        assert storage.get_job(job['id'])['use_browser_session'] is True
        second = client.post('/api/jobs', json={'text': 'https://www.douyin.com/video/456'}).json()
        assert not second.get('use_browser_session')
        assert client.post('/api/platforms/douyin/open', headers={'Origin': 'https://example.org'}).status_code == 403
        assert client.post('/api/platforms/unknown/open').status_code == 400


@pytest.mark.parametrize('first,second,expected', [
    ('https://www.douyin.com/video/123', 'https://www.douyin.com/?modal_id=123', True),
    ('https://www.douyin.com/video/123', 'https://www.douyin.com/video/456', False),
    ('https://youtu.be/abc', 'https://www.youtube.com/watch?v=abc', True),
    ('https://youtu.be/abc', 'https://www.youtube.com/watch?v=def', False),
    ('https://www.bilibili.com/video/BV123', 'https://www.bilibili.com/video/BV456', False),
    ('https://www.douyin.com/video/123', 'https://example.org/video/123', False),
    ('https://www.xiaohongshu.com/explore', 'https://www.xiaohongshu.com/explore', False),
    ('https://www.bilibili.com/video/BV123?p=2', 'https://www.bilibili.com/video/BV123?p=1', False),
    ('https://www.douyin.com/video/123', 'https://www.douyin.com/user/123', False),
])
def test_direct_media_is_bound_to_video(first, second, expected):
    assert browser_sessions.same_video(first, second) is expected


def test_cookie_domain_scope_and_downloader_jar():
    synthetic = [{'name': 'unit-test-only', 'value': 'synthetic-secret', 'domain': '.douyin.com', 'path': '/', 'secure': True, 'expires': -1}]
    jar = cookie_jar(synthetic)
    with yt_dlp.YoutubeDL({'quiet': True, 'cachedir': False}) as downloader:
        downloader.cookiejar = jar
        assert downloader.cookiejar is jar
    with httpx.Client(cookies=jar) as client:
        assert 'cookie' in client.build_request('GET', 'https://www.douyin.com/video/123').headers
        assert 'cookie' not in client.build_request('GET', 'https://api.example.org').headers
        assert 'cookie' not in client.build_request('GET', 'http://www.douyin.com/video/123').headers


def test_session_worker_credentials_use_stdin_only(monkeypatch, tmp_path):
    synthetic = {'cookies': [{'name': 'fixture', 'value': 'unit-test-secret', 'domain': '.douyin.com'}], 'user_agent': 'fixture-browser', 'direct': None}
    monkeypatch.setattr(browser_sessions.sessions, 'snapshot', lambda *a: synthetic)
    captured = {}
    def run(args, event, **kwargs):
        captured.update(args=args, **kwargs)
        return 0, b'{}', b''
    monkeypatch.setattr(media, 'run_process', run)
    media.session_process('https://www.douyin.com/video/123', '抖音', 'metadata', None)
    assert 'unit-test-secret' not in ' '.join(captured['args'])
    assert json.loads(captured['input_data'])['cookies'][0]['value'] == 'unit-test-secret'
    assert not list(tmp_path.iterdir())


def test_process_stdin_survives_timeout_polling():
    payload = b'x' * 180000
    code, output, _ = media.run_process([sys.executable, '-B', '-c', 'import sys,time;time.sleep(.5);s=sys.stdin.buffer.read();print(len(s))'], input_data=payload, timeout=5)
    assert code == 0
    assert int(output) == len(payload)


def test_authenticated_fallback_and_drm_rejection(monkeypatch):
    monkeypatch.setattr(media, 'resolve_short', lambda u, e: u)
    direct = {'title': 'fixture', 'duration': 30, 'url': 'https://cdn.example.org/video.mp4'}
    monkeypatch.setattr(media, 'session_process', lambda *a, **kw: ((1, b'', b'login'), {'direct': direct, 'user_agent': 'fixture'}))
    info, _ = media.metadata('https://www.douyin.com/video/123', '抖音', None, use_session=True)
    assert info['_browser_direct'] == direct
    monkeypatch.setattr(media, 'run_process', lambda *a, **kw: (0, b'{"has_drm": true}', b''))
    with pytest.raises(ValueError, match='DRM'):
        media.metadata('https://www.douyin.com/video/123', '抖音', None)


def test_snapshot_excludes_other_platform_credentials():
    manager = browser_sessions.BrowserSessions()
    class Page:
        url = 'https://www.douyin.com/video/123'
        def evaluate(self, script): return 'fixture-browser'
        def locator(self, selector): return self
        def evaluate_all(self, script): return []
    class Context:
        pages = [Page()]
        def cookies(self):
            return [{'domain': '.douyin.com', 'name': 'fixture', 'value': 'synthetic-secret'}, {'domain': '.google.com', 'name': 'other', 'value': 'different-fixture'}]
    manager.contexts['douyin'] = Context()
    try:
        assert 'synthetic-secret' not in json.dumps(manager.status())
        result = manager.snapshot('抖音', 'https://www.douyin.com/video/123')
        assert len(result['cookies']) == 1
        assert result['cookies'][0]['domain'] == '.douyin.com'
    finally:
        manager.executor.shutdown()


def test_direct_download_rejects_local_address(tmp_path):
    with pytest.raises(ValueError, match='公网'):
        media.download_direct({'url': 'http://127.0.0.1/private', 'cookies': [], 'referer': 'https://www.douyin.com/video/123'}, 'fixture', tmp_path, None)
    assert not list(tmp_path.iterdir())


def test_blob_player_does_not_fall_back_to_preloaded_recommendation():
    manager = browser_sessions.BrowserSessions()
    class Page:
        url = 'https://www.douyin.com/video/123'
        def evaluate(self, script): return 'fixture'
        def locator(self, selector): return self
        def evaluate_all(self, script):
            return [{'url': 'blob:https://www.douyin.com/fixture', 'drm': False, 'playing': True},
                    {'url': 'https://cdn.example.org/recommendation.mp4', 'drm': False, 'playing': False}]
    manager.contexts['douyin'] = SimpleNamespace(pages=[Page()], cookies=lambda: [])
    try:
        assert manager.snapshot('抖音', 'https://www.douyin.com/video/123')['direct'] is None
    finally:
        manager.executor.shutdown()


def test_actual_authenticated_worker_uses_cookie_and_downloads(tmp_path):
    import wave
    audio = io.BytesIO()
    with wave.open(audio, 'wb') as output:
        output.setnchannels(1)
        output.setsampwidth(2)
        output.setframerate(16000)
        output.writeframes(b'\0\0' * 16000)
    body = audio.getvalue()
    received = []
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_): pass
        def do_GET(self):
            received.append(self.headers.get('Cookie', ''))
            if 'fixture=synthetic-session-only' not in received[-1]:
                self.send_response(403)
                self.end_headers()
                return
            self.send_response(200)
            self.send_header('Content-Type', 'audio/wav')
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)
    server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    payload = {'operation': 'metadata', 'url': f'http://127.0.0.1:{server.server_port}/fixture.wav',
               'cookies': [{'name': 'fixture', 'value': 'synthetic-session-only', 'domain': '127.0.0.1', 'secure': False}],
               'user_agent': 'fixture', 'target': str(tmp_path / 'source.%(ext)s')}
    try:
        args = [sys.executable, '-B', '-m', 'backend.session_worker']
        code, output, error = media.run_process(args, cwd=storage.ROOT, input_data=json.dumps(payload).encode(), timeout=30)
        assert code == 0, error.decode()
        assert json.loads(output)['title'] == 'fixture'
        payload['operation'] = 'download'
        code, _, error = media.run_process(args, cwd=storage.ROOT, input_data=json.dumps(payload).encode(), timeout=30)
        assert code == 0, error.decode()
        assert (tmp_path / 'source.wav').read_bytes() == body
        assert received and all('fixture=synthetic-session-only' in value for value in received)
    finally:
        server.shutdown()
        server.server_close()
