"""User-operated Edge windows. Only this application's dedicated profiles are used."""
import concurrent.futures
import json
import os
import re
from pathlib import Path
from urllib.parse import urlsplit, parse_qs

from . import storage
from .transcript import PLATFORMS, extract_url

PLATFORM_PAGES = {
    'bilibili': ('哔哩哔哩', 'https://www.bilibili.com'),
    'douyin': ('抖音', 'https://www.douyin.com'),
    'youtube': ('YouTube', 'https://www.youtube.com'),
    'xiaohongshu': ('小红书', 'https://www.xiaohongshu.com'),
    'tiktok': ('TikTok', 'https://www.tiktok.com'),
}


def platform_slug(name):
    for slug, (label, _) in PLATFORM_PAGES.items():
        if label == name:
            return slug
    raise ValueError('此来源不支持平台登录。')


def same_video(first, second):
    """Direct-media fallback must belong to the requested video, not a recommendation."""
    def identity(url):
        parsed = urlsplit(url)
        _, name = extract_url(url)
        path = parsed.path.rstrip('/')
        query = parse_qs(parsed.query)
        if name == 'YouTube':
            key = query.get('v', [''])[0] if path == '/watch' else path[1:] if parsed.hostname == 'youtu.be' else ''
            if path.startswith(('/shorts/', '/live/')):
                key = path.split('/')[-1]
        elif name == '抖音':
            match = re.fullmatch(r'/(?:share/)?video/(\d+)', path)
            key = query.get('modal_id', [''])[0] or (match[1] if match else '')
        elif name == '哔哩哔哩':
            match = re.fullmatch(r'/video/((?:BV|av)[A-Za-z0-9]+)', path)
            key = (match[1] + ':' + query.get('p', ['1'])[0]) if match else ''
        elif name == '小红书':
            match = re.fullmatch(r'/(?:explore|discovery/item)/([A-Za-z0-9]+)', path)
            key = match[1] if match else ''
        else:
            match = re.fullmatch(r'/@[^/]+/video/(\d+)', path)
            key = match[1] if match else ''
        return name, key
    try:
        a, b = identity(first), identity(second)
        return bool(a[1]) and a == b
    except ValueError:
        return False


def douyin_media_detail(payload, page_url):
    """Whitelist only the current video's public media from a response the page received."""
    detail = payload.get('aweme_detail') or {}
    video_id = str(detail.get('aweme_id', ''))
    if not video_id.isdigit() or not same_video(page_url, 'https://www.douyin.com/video/' + video_id):
        return None
    video = detail.get('video') or {}
    if video.get('is_drm') or video.get('has_drm') or video.get('drm_type') not in (None, 0, '0'):
        return None
    for field in ('play_addr', 'play_addr_h264', 'download_addr'):
        address = video.get(field) or {}
        for url in address.get('url_list') or []:
            parsed = urlsplit(url)
            if parsed.scheme in ('https', 'http') and parsed.hostname and not parsed.username and not parsed.password and not parsed.path.endswith(('.m3u8', '.mpd', '.m4s')):
                return {'id': video_id, 'url': url, 'title': str(detail.get('desc') or '抖音视频')[:200]}
    return None


class BrowserSessions:
    def __init__(self):
        # Playwright's sync objects must stay on the thread that created them.
        self.executor = concurrent.futures.ThreadPoolExecutor(max_workers=1, thread_name_prefix='platform-edge')
        self.driver = None
        self.contexts = {}
        self.media_details = {}

    def run(self, function, *args):
        try:
            return self.executor.submit(function, *args).result(timeout=50)
        except ValueError:
            raise
        except Exception:
            # Browser exceptions can contain URLs/session data; never forward raw messages.
            raise ValueError('平台窗口操作未完成。请关闭映记专用的平台窗口，再点击打开登录窗口重试。') from None

    def status(self):
        return self.run(self._status)

    def _status(self):
        result = []
        for slug, (name, _) in PLATFORM_PAGES.items():
            context = self.contexts.get(slug)
            try:
                opened = bool(context and context.pages)
                if opened:
                    context.pages[0].evaluate('1')
            except Exception:
                opened = False
            result.append({'id': slug, 'name': name, 'opened': opened,
                           'saved_profile': (storage.DATA / 'platform-browser' / slug / 'profile').is_dir()})
        return result

    def open(self, slug, url=''):
        if slug not in PLATFORM_PAGES:
            raise ValueError('不支持此平台。')
        if url and extract_url(url)[1] != PLATFORM_PAGES[slug][0]:
            raise ValueError('视频链接与登录平台不一致。')
        return self.run(self._open, slug, url or PLATFORM_PAGES[slug][1])

    def _open(self, slug, url):
        from playwright.sync_api import sync_playwright
        if not self.driver:
            self.driver = sync_playwright().start()
        context = self.contexts.get(slug)
        try:
            usable = bool(context and context.pages)
            if usable:
                context.pages[0].evaluate('1')
        except Exception:
            usable = False
        if not usable:
            if context:
                try:
                    context.close()
                except Exception:
                    pass
            paths = [Path(os.environ.get('PROGRAMFILES(X86)', r'C:\Program Files (x86)')) / 'Microsoft/Edge/Application/msedge.exe',
                     Path(os.environ.get('PROGRAMFILES', r'C:\Program Files')) / 'Microsoft/Edge/Application/msedge.exe']
            edge = next((p for p in paths if p.is_file()), None)
            if not edge:
                raise ValueError('未找到 Microsoft Edge，请先确认机器已安装 Edge。')
            folder = storage.DATA / 'platform-browser' / slug
            folder.mkdir(parents=True, exist_ok=True)
            context = self.driver.chromium.launch_persistent_context(
                str(folder / 'profile'), executable_path=str(edge), headless=False,
                accept_downloads=False, downloads_path=str(folder / 'downloads'),
                no_viewport=True, timeout=25000,
                args=['--disk-cache-dir=' + str(folder / 'cache'), '--no-first-run'])
            self.contexts[slug] = context
            if slug == 'douyin':
                context.on('response', self._observe_douyin_media)
        page = context.pages[0] if context.pages else context.new_page()
        warning = ''
        try:
            page.goto(url, wait_until='domcontentloaded', timeout=18000)
        except Exception:
            warning = '页面加载较慢，请在 Edge 中检查网络并刷新。'
        page.bring_to_front()
        return {'opened': True, 'message': '已打开映记专用 Edge。请手动登录并播放目标视频，然后回到笔记点击“重试”，本任务会复用此窗口的登录状态。' + warning}

    def snapshot(self, platform, url):
        return self.run(self._snapshot, platform_slug(platform), url)

    def inspect(self, platform, url):
        """Public playback diagnostics only: no account details, URLs, or credentials."""
        return self.run(self._inspect, platform_slug(platform), url)

    def _inspect(self, slug, url):
        context = self.contexts.get(slug)
        if not context or not context.pages:
            return {'opened': False, 'matched_target': False, 'players': []}
        for page in context.pages:
            if same_video(page.url, url):
                players = page.locator('video').evaluate_all("els => els.map(v => ({ready:v.readyState, playing:!v.paused, duration:Number.isFinite(v.duration)?v.duration:null, protected:!!v.mediaKeys, source:v.currentSrc.startsWith('blob:')?'blob':v.currentSrc.startsWith('http')?'http':'none'}))")
                observed = any(same_video(url, 'https://www.douyin.com/video/' + key) for key in self.media_details) if slug == 'douyin' else False
                return {'opened': True, 'matched_target': True, 'players': players, 'browser_media_available': observed}
        return {'opened': True, 'matched_target': False, 'players': []}

    def _observe_douyin_media(self, response):
        # Observe only the normal detail response already requested by the user's page.
        # No signed API fabrication, challenge solving, extra requests, or whole-response storage.
        try:
            parsed = urlsplit(response.url)
            if parsed.hostname != 'www.douyin.com' or parsed.path != '/aweme/v1/web/aweme/detail/' or response.status != 200:
                return
            raw = response.body()
            if len(raw) > 2 * 1024 * 1024:
                return
            item = douyin_media_detail(json.loads(raw), response.frame.page.url)
            if item:
                self.media_details[item['id']] = item
                while len(self.media_details) > 5:
                    self.media_details.pop(next(iter(self.media_details)))
        except Exception:
            pass

    def _snapshot(self, slug, url):
        context = self.contexts.get(slug)
        if not context or not context.pages:
            raise ValueError('请先打开此视频的映记专用登录窗口，手动登录后再使用登录状态重试。')
        name = PLATFORM_PAGES[slug][0]
        domains = PLATFORMS[name]
        # No personal profile imports, plaintext cookie exports, or credential API responses.
        cookies = [c for c in context.cookies() if any(c['domain'].lstrip('.') == d or c['domain'].lstrip('.').endswith('.' + d) for d in domains)]
        page = next((p for p in context.pages if same_video(p.url, url)), context.pages[0])
        user_agent = page.evaluate('navigator.userAgent')
        direct = None
        if same_video(page.url, url):
            videos = page.locator('video').evaluate_all("els => els.filter(v => v.readyState >= 2 && v.duration > 0 && Number.isFinite(v.duration)).map(v => ({url:v.currentSrc, duration:v.duration, drm:!!v.mediaKeys, playing:!v.paused}))")
            playing = [v for v in videos if v['playing']]
            chosen = playing if playing else videos
            if len(chosen) == 1 and not chosen[0]['drm']:
                if chosen[0]['url'].startswith(('http://', 'https://')):
                    direct = {**chosen[0], 'title': page.title()[:200], 'referer': page.url}
                elif slug == 'douyin' and chosen[0]['url'].startswith('blob:'):
                    item = next((v for key, v in self.media_details.items() if same_video(url, 'https://www.douyin.com/video/' + key)), None)
                    if item:
                        direct = {**chosen[0], 'url': item['url'], 'title': item['title'], 'referer': page.url}
                if direct:
                    # Only cookies matching this exact media URL are added for a direct request.
                    direct['cookies'] = context.cookies([direct['url']])
        return {'cookies': cookies, 'user_agent': user_agent, 'direct': direct}

    def close(self, slug):
        if slug not in PLATFORM_PAGES:
            raise ValueError('不支持此平台。')
        return self.run(self._close, slug)

    def _close(self, slug):
        context = self.contexts.pop(slug, None)
        if slug == 'douyin':
            self.media_details.clear()
        if context:
            try:
                context.close()
            except Exception:
                pass
        return {'ok': True}

    def shutdown(self):
        def close_all():
            for slug in list(self.contexts):
                self._close(slug)
            if self.driver:
                self.driver.stop()
                self.driver = None
        self.run(close_all)


sessions = BrowserSessions()
