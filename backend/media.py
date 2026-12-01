import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path
from urllib.parse import urlsplit

import httpx
import imageio_ffmpeg

from .providers import check_cancel, ProviderError
from .storage import DATA, ROOT
from .transcript import parse_transcript

MAX_DURATION = 6 * 3600


def run_process(args, event=None, timeout=240, cwd=None, input_data=None):
    """No shell, no inherited downloader config, no raw remote output in errors."""
    process = subprocess.Popen(args, stdin=subprocess.PIPE if input_data is not None else subprocess.DEVNULL,
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE, cwd=cwd,
                               creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0)
    started = time.monotonic()
    try:
        while True:
            check_cancel(event)
            if time.monotonic() - started > timeout:
                raise ValueError('视频处理超时，请稍后重试或上传本地音视频/字幕。')
            try:
                output, error = process.communicate(input=input_data, timeout=0.3)
                return process.returncode, output, error
            except subprocess.TimeoutExpired:
                input_data = None
                continue
    finally:
        if process.poll() is None:
            process.kill()
            process.communicate()


def downloader_args():
    runtime = ROOT / '.runtime' / 'node.exe'
    js_args = ['--js-runtimes', 'node:' + str(runtime)] if runtime.exists() else []
    return [sys.executable, '-m', 'yt_dlp', '--ignore-config', '--no-cache-dir', '--no-playlist', '--no-warnings',
            '--socket-timeout', '25', '--retries', '1', '--extractor-retries', '1', '--no-call-home', '--no-progress'] + js_args


def classify_failure(stderr, platform, use_session=False):
    text = stderr.decode('utf-8', 'replace').lower()
    if any(s in text for s in ('cookies', 'login', 'sign in', 'fresh cookies', 'not a bot', '403', '412', 'verify', 'verification')):
        if use_session:
            return f'已使用映记专用会话，但{platform}仍拒绝了提取请求；这不等于账号未登录。请在专用窗口确认目标视频能播放并完成平台验证后重试。'
        return f'{platform}要求登录或触发了访问验证。请点击“打开视频并登录”，在映记专用 Edge 中手动完成验证并播放视频，再点击“使用登录状态重试”。登录仍可能受平台限制。'
    if 'unsupported url' in text:
        return '当前链接形态暂不支持。请打开分享链接，复制单条视频的完整播放网址再试，或上传本地文件。'
    if 'timed out' in text or 'unable to download' in text or 'proxy' in text:
        return f'暂时无法连接{platform}或下载内容。请检查网络后重试，也可以上传本地音视频或字幕。'
    return f'{platform}暂未返回可读取的视频内容，可能是私密、失效或图文链接。请更换单条视频链接，或上传本地文件。'


def resolve_short(url, event):
    host = urlsplit(url).hostname
    if host not in ('v.douyin.com', 'b23.tv', 'xhslink.com', 'xhslink.cn'):
        return url
    check_cancel(event)
    try:
        # Requests only to explicit public platform domains; do not follow arbitrary redirect destinations.
        from .transcript import extract_url
        with httpx.Client(timeout=25, follow_redirects=False) as client:
            current = url
            for _ in range(6):
                response = client.get(current)
                if response.is_redirect:
                    from urllib.parse import urljoin
                    current, _ = extract_url(urljoin(current, response.headers['location']))
                else:
                    break
            return current
    except (httpx.HTTPError, ValueError, KeyError):
        return url


def session_process(url, platform, operation, event, folder=None):
    from .browser_sessions import sessions
    session = sessions.snapshot(platform, url)
    payload = {'operation': operation, 'url': url, 'cookies': session['cookies'], 'user_agent': session['user_agent']}
    if folder:
        payload['target'] = str(folder / 'source.%(ext)s')
    result = run_process([sys.executable, '-B', '-m', 'backend.session_worker'], event,
                         timeout=180 if operation == 'metadata' else 1800, cwd=ROOT,
                         input_data=json.dumps(payload).encode('utf-8'))
    if result[0]:
        # The player may have finished loading while the extractor was working.
        # An earlier snapshot is not evidence that the browser still has no media.
        session = sessions.snapshot(platform, url)
    return result, session


def metadata(url, platform, event, use_session=False):
    url = resolve_short(url, event)
    session = None
    if use_session:
        (code, output, error), session = session_process(url, platform, 'metadata', event)
    else:
        code, output, error = run_process(downloader_args() + ['--dump-single-json', '--skip-download', '--', url], event, timeout=180)
    if code:
        if session and session['direct']:
            direct = session['direct']
            if direct['duration'] > MAX_DURATION:
                raise ValueError('单个视频最长支持 6 小时，请分集提交。')
            return {'title': direct['title'], 'duration': direct['duration'], '_browser_direct': direct,
                    '_browser_agent': session['user_agent']}, url
        if use_session:
            raise ValueError('已使用映记专用会话，但平台仍未提供可读取的内容；这不等于账号未登录。请在专用 Edge 中播放同一条视频并确认平台验证已完成。当前提取器可能仍不支持该内容或播放器格式。')
        raise ValueError(classify_failure(error, platform, use_session=use_session))
    try:
        info = json.loads(output)
    except (json.JSONDecodeError, UnicodeDecodeError):
        raise ValueError('平台解析结果无效，请更换链接或上传本地文件。') from None
    if info.get('is_live') or info.get('live_status') == 'is_live':
        raise ValueError('暂不支持直播，请等待回放生成后提交。')
    if info.get('_type') in ('playlist', 'multi_video'):
        raise ValueError('请提交单条视频链接，不支持整份合集。')
    if info.get('has_drm'):
        raise ValueError('此视频带有 DRM 保护，应用不处理加密内容。')
    if (info.get('duration') or 0) > MAX_DURATION:
        raise ValueError('单个视频最长支持 6 小时，请分集提交。')
    return info, url


def subtitle(info, event, session=None):
    for source, label in ((info.get('subtitles') or {}, '平台字幕'), (info.get('automatic_captions') or {}, '平台自动字幕')):
        languages = sorted(source, key=lambda k: (0 if k.startswith(('zh', 'ai-zh')) else 1 if k.startswith('en') else 2, k))
        for language in languages:
            if language == 'live_chat':
                continue
            entries = sorted(source[language], key=lambda x: {'json3': 0, 'json': 1, 'srt': 2, 'vtt': 3}.get(x.get('ext'), 10))
            for entry in entries:
                check_cancel(event)
                if entry.get('ext') not in ('json', 'json3', 'srt', 'vtt'):
                    continue
                try:
                    from .session_worker import cookie_jar
                    with httpx.Client(timeout=30, follow_redirects=True, cookies=cookie_jar(session['cookies']) if session else None) as client:
                        headers = {k: v for k, v in (info.get('http_headers') or {}).items() if k.lower() in ('user-agent', 'referer', 'accept')}
                        with client.stream('GET', entry['url'], headers=headers) as response:
                            response.raise_for_status()
                            raw = bytearray()
                            for block in response.iter_bytes():
                                check_cancel(event)
                                raw.extend(block)
                                if len(raw) > 12 * 1024 * 1024:
                                    raise ValueError('字幕文件过大')
                    return parse_transcript(raw.decode('utf-8'), 'json' if entry['ext'] in ('json', 'json3') else entry['ext']), label + ' · ' + language
                except (httpx.HTTPError, ValueError, KeyError):
                    continue
    return None, None


def download_audio(url, folder, platform, event, use_session=False, info=None):
    if info and info.get('_browser_direct'):
        return download_direct(info['_browser_direct'], info['_browser_agent'], folder, event)
    target = str(folder / 'source.%(ext)s')
    if use_session:
        (code, _, error), session = session_process(url, platform, 'download', event, folder)
        if code and session['direct']:
            return download_direct(session['direct'], session['user_agent'], folder, event)
    else:
        code, _, error = run_process(downloader_args() + ['-f', 'bestaudio/best', '--max-filesize', '1G', '--output', target, '--', url], event, timeout=1800, cwd=folder)
    if code:
        raise ValueError(classify_failure(error, platform, use_session=use_session))
    files = [f for f in folder.glob('source.*') if f.suffix not in ('.part', '.ytdl')]
    if not files:
        raise ValueError('平台未提供音频，或文件超过 1 GB 下载限制。请上传字幕或较小的音视频。')
    return files[0]


def download_direct(direct, user_agent, folder, event):
    """Fallback for one normal, unencrypted HTTP media file currently playing in Edge."""
    import ipaddress
    import socket
    from urllib.parse import urljoin
    from .session_worker import cookie_jar
    url = direct['url']
    target = folder / 'source.browser-media'
    deadline = time.monotonic() + 1800
    try:
        with httpx.Client(timeout=30, follow_redirects=False, cookies=cookie_jar(direct['cookies'])) as client:
            for _ in range(6):
                check_cancel(event)
                parsed = urlsplit(url)
                if parsed.scheme not in ('http', 'https') or parsed.username or parsed.password or parsed.port not in (None, 80, 443):
                    raise ValueError('媒体地址不是可用的公开视频地址。')
                addresses = socket.getaddrinfo(parsed.hostname, None)
                if not addresses or any(not ipaddress.ip_address(a[4][0]).is_global for a in addresses):
                    raise ValueError('媒体地址不是公网地址，已停止读取。')
                with client.stream('GET', url, headers={'User-Agent': user_agent, 'Referer': direct['referer']}) as response:
                    if response.is_redirect:
                        url = urljoin(url, response.headers['location'])
                        continue
                    response.raise_for_status()
                    mime = response.headers.get('content-type', '').split(';')[0]
                    if mime not in ('video/mp4', 'video/webm', 'audio/mp4', 'audio/mpeg', 'audio/webm', 'application/octet-stream'):
                        raise ValueError('播放器未提供完整音视频文件，暂不处理分片或加密流。')
                    if int(response.headers.get('content-length', '0')) > 1024 ** 3:
                        raise ValueError('视频超过 1 GB 下载限制。')
                    size = 0
                    with target.open('wb') as output:
                        for block in response.iter_bytes(256 * 1024):
                            check_cancel(event)
                            size += len(block)
                            if size > 1024 ** 3 or time.monotonic() > deadline:
                                raise ValueError('下载超过 1 GB 或 30 分钟限制。')
                            output.write(block)
                    if not size:
                        raise ValueError('播放器返回了空文件。')
                    return target
            raise ValueError('媒体地址跳转次数过多，请刷新视频后重试。')
    except (httpx.HTTPError, OSError, KeyError):
        raise ValueError('播放器文件读取失败，请重新播放视频后重试，或上传有权使用的字幕/音视频。') from None


def audio_clips(path, folder, event):
    ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
    # 300 s * 16 kHz * 16 bits = 9.6 MB; safely below common 25 MB ASR limits.
    clip_dir = folder / 'audio'
    clip_dir.mkdir(exist_ok=True)
    args = [ffmpeg, '-hide_banner', '-nostdin', '-loglevel', 'error', '-i', str(path), '-t', str(MAX_DURATION + 1),
            '-vn', '-ac', '1', '-ar', '16000', '-c:a', 'pcm_s16le', '-f', 'segment', '-segment_time', '300',
            '-reset_timestamps', '1', str(clip_dir / 'clip-%04d.wav')]
    code, _, _ = run_process(args, event, timeout=1800)
    if code:
        raise ValueError('无法读取音轨，请确认文件是未加密的有效音视频，并换一个文件重试。')
    clips = sorted(clip_dir.glob('clip-*.wav'))
    if len(clips) > 72:
        raise ValueError('文件超过 6 小时，请拆分后提交。')
    if not clips:
        raise ValueError('文件中没有可识别的音轨。')
    return clips
