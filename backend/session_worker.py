"""Downloader subprocess. Session material travels via stdin, never command-line/files."""
import http.cookiejar
import json
import sys

import yt_dlp
from yt_dlp.cookies import YoutubeDLCookieJar

from .storage import ROOT


def cookie_jar(cookies):
    jar = YoutubeDLCookieJar()
    for item in cookies:
        domain = item['domain']
        expires = item.get('expires', -1)
        jar.set_cookie(http.cookiejar.Cookie(
            0, item['name'], item['value'], None, False, domain, domain.startswith('.'), domain.startswith('.'),
            item.get('path', '/'), True, item.get('secure', False), int(expires) if expires > 0 else None,
            expires <= 0, None, None, {}, False))
    return jar


class QuietLogger:
    category = 'unavailable'

    def debug(self, *_):
        pass

    def warning(self, *_):
        pass

    def error(self, message):
        text = str(message).lower()
        if any(term in text for term in ('cookie', 'login', 'sign in', '403', 'verify', 'not a bot')):
            self.category = 'login'


def main():
    sys.stdin.reconfigure(encoding='utf-8')
    sys.stdout.reconfigure(encoding='utf-8')
    payload = json.load(sys.stdin)
    logger = QuietLogger()
    options = {'logger': logger, 'quiet': True, 'no_warnings': True, 'noprogress': True,
               'noplaylist': True, 'cachedir': False, 'socket_timeout': 25, 'retries': 1,
               'extractor_retries': 1, 'http_headers': {'User-Agent': payload['user_agent']},
               'js_runtimes': {'node': {'path': str(ROOT / '.runtime' / 'node.exe')}},
               'allow_unplayable_formats': False}
    if payload['operation'] == 'download':
        options.update(format='bestaudio/best', outtmpl=payload['target'], max_filesize=1024 ** 3)
    try:
        with yt_dlp.YoutubeDL(options) as downloader:
            downloader.cookiejar = cookie_jar(payload['cookies'])
            info = downloader.extract_info(payload['url'], download=payload['operation'] == 'download')
            if payload['operation'] == 'metadata':
                fields = ('title', 'duration', 'uploader', 'is_live', 'live_status', '_type', 'has_drm', 'subtitles', 'automatic_captions')
                result = {k: info[k] for k in fields if k in info}
                result['http_headers'] = {'User-Agent': payload['user_agent']}
                print(json.dumps(result, ensure_ascii=False))
    except Exception:
        print(logger.category, file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
