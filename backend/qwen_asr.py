"""DashScope native audio input. No public file hosting or new SDK is required."""
import base64
import io
import json
import math
import re
import wave
from urllib.parse import urlsplit

import httpx

from .providers import ProviderError, check_cancel

MODEL = 'qwen-audio-3.0-asr-flash'
PART_SECONDS = 120  # PCM + Base64 remains safely below the documented 10 MB limit.


def is_qwen_endpoint(base):
    host = (urlsplit(base).hostname or '').lower()
    return host in ('dashscope.aliyuncs.com', 'dashscope-intl.aliyuncs.com', 'dashscope-us.aliyuncs.com') or bool(
        re.fullmatch(r'[a-z0-9-]+\.(cn-beijing|ap-southeast-1)\.maas\.aliyuncs\.com', host))


def validate_config(base, model):
    if 'filetrans' in model:
        raise ProviderError('当前 filetrans 是异步文件转写模型，需要公网音频地址。请在语音转写配置中选择“千问北京 · 音频直传”，使用 qwen-audio-3.0-asr-flash。')
    if model != MODEL:
        raise ProviderError('此千问直传接口目前支持 qwen-audio-3.0-asr-flash。请使用“千问北京 · 音频直传”预设，聊天、实时和 filetrans 模型不能混用。')
    if urlsplit(base).path.rstrip('/') not in ('/api/v1', '/compatible-mode/v1'):
        raise ProviderError('千问转写基础 URL 应以 /api/v1 结尾，不附加具体方法路径。')
    parts = urlsplit(base)
    if parts.scheme != 'https' or parts.port not in (None, 443):
        raise ProviderError('千问官方转写接口须使用 HTTPS 默认端口。')
    return parts._replace(path='/api/v1', query='', fragment='').geturl()


def error_message(status, body=None):
    # Never echo the service's raw message, request body, key, or audio.
    hints = {400: '请核对转写模型、音频格式与接口参数', 401: '密钥无效或与所选地域不匹配',
             403: '账号尚未获得模型权限或当前地域不可用', 404: '模型或接口路径不存在',
             413: '单次音频超过服务限制', 429: '配额不足或请求频率过高'}
    codes = {'InvalidApiKey': '密钥无效或与所选地域不匹配',
             'InvalidParameter': '请核对转写模型、音频格式与接口参数',
             'ModelNotFound': '模型不存在或当前地域不可用',
             'AccessDenied': '账号尚未获得模型权限',
             'Arrearage': '账号余额不足或服务已欠费'}
    code = body.get('code') if isinstance(body, dict) else None
    return f'千问语音转写返回 HTTP {status}：{codes.get(code, hints.get(status, "服务暂不可用，请稍后重试"))}。'


def output_parts(record):
    if not isinstance(record, dict):
        raise ProviderError('千问转写返回格式不正确。')
    if record.get('code') not in (None, '', '200', 200, 'Success', 'SUCCESS'):
        raise ProviderError(error_message(400, record))
    outer = record.get('output')
    if not isinstance(outer, dict):
        raise ProviderError('千问接口未返回音频识别结果，请检查转写模型和权限。')
    inner = outer.get('output') if isinstance(outer.get('output'), dict) else outer
    sentence = inner.get('sentence')
    text = outer.get('text', inner.get('text', ''))
    return text if isinstance(text, str) else '', sentence if isinstance(sentence, dict) else None


def parse_records(records, offset, duration):
    final, cumulative = {}, ''
    for record in records:
        text, sentence = output_parts(record)
        if text.strip():
            cumulative = text.strip()
        if sentence and sentence.get('sentence_end') is not False and sentence.get('text', '').strip():
            try:
                start, end = float(sentence['begin_time']) / 1000, float(sentence['end_time']) / 1000
                if not (math.isfinite(start) and math.isfinite(end) and 0 <= start <= end <= duration + 1):
                    continue
                identifier = sentence.get('sentence_id', (start, end))
                final[identifier] = {'start': offset + min(start, duration), 'end': offset + min(end, duration), 'text': sentence['text'].strip()}
            except (KeyError, TypeError, ValueError):
                continue
    cues = sorted(final.values(), key=lambda c: c['start'])
    # Some non-streaming responses carry only the LAST sentence alongside the full text.
    # Keep the whole transcript rather than silently discarding its beginning.
    compact = lambda value: re.sub(r'\s+', '', value)
    if cumulative and compact(''.join(c['text'] for c in cues)) != compact(cumulative):
        return [{'start': offset, 'end': offset + duration, 'text': cumulative}], True
    if cues:
        return cues, False
    if cumulative:
        return [{'start': offset, 'end': offset + duration, 'text': cumulative}], True
    return [], False


def request_audio(base, model, key, wav_data, event):
    payload = {'model': model, 'input': {'messages': [{'role': 'user', 'content': [
        {'type': 'input_audio', 'input_audio': {'data': 'data:audio/wav;base64,' + base64.b64encode(wav_data).decode('ascii')}}]}]},
        'parameters': {'format': 'wav', 'sample_rate': '16000'}}
    headers = {'Authorization': 'Bearer ' + key, 'X-DashScope-SSE': 'enable'}
    records, data_lines = [], []
    check_cancel(event)
    try:
        with httpx.Client(timeout=httpx.Timeout(240, connect=25), follow_redirects=False) as client:
            with client.stream('POST', base + '/services/aigc/multimodal-generation/generation', headers=headers, json=payload) as response:
                if not response.is_success:
                    raise ProviderError(error_message(response.status_code))
                if 'text/event-stream' not in response.headers.get('content-type', ''):
                    response.read()
                    return [response.json()]
                size = 0
                for line in response.iter_lines():
                    check_cancel(event)
                    size += len(line)
                    if size > 8 * 1024 * 1024:
                        raise ProviderError('千问单段转写响应过大，已停止。')
                    if line.startswith('data:'):
                        data_lines.append(line[5:].lstrip())
                    elif not line and data_lines:
                        data = '\n'.join(data_lines)
                        data_lines = []
                        if data != '[DONE]':
                            records.append(json.loads(data))
                if data_lines and '\n'.join(data_lines) != '[DONE]':
                    records.append(json.loads('\n'.join(data_lines)))
        check_cancel(event)
        if not records:
            raise ProviderError('千问接口返回空结果，请重试。')
        return records
    except (httpx.RequestError, httpx.InvalidURL):
        raise ProviderError('千问语音转写连接失败或超时，请检查 API 地址、地域与网络后重试。') from None
    except (ValueError, UnicodeError) as error:
        if isinstance(error, ProviderError):
            raise
        raise ProviderError('千问返回了无法解析的转写结果，请核对接口地址和模型。') from None


def transcribe(path, base, model, key, offset, event=None, progress=None, *, use_cache=True):
    base = validate_config(base, model)
    if not key:
        raise ProviderError('请先填写并保存千问语音转写密钥。')
    details = path.stat()
    signature = [base, model, details.st_size, details.st_mtime_ns, offset, PART_SECONDS, 1]
    cache = path.with_suffix('.qwen-transcript.json')
    saved = {'signature': signature, 'parts': {}}
    try:
        previous = json.loads(cache.read_text('utf-8')) if use_cache else {}
        if previous.get('signature') == signature and isinstance(previous.get('parts'), dict):
            saved = previous
    except (OSError, ValueError, TypeError, AttributeError):
        pass
    cues, coarse = [], False
    with wave.open(str(path), 'rb') as audio:
        if audio.getframerate() != 16000 or audio.getnchannels() != 1 or audio.getsampwidth() != 2:
            raise ProviderError('千问转写需要 16 kHz 单声道 PCM 音轨，请重新导入音视频。')
        total, block = audio.getnframes(), 16000 * PART_SECONDS
        for first in range(0, total, block):
            check_cancel(event)
            count = min(block, total - first)
            name = str(first)
            if name not in saved['parts']:
                audio.setpos(first)
                frames = audio.readframes(count)
                if len(frames) != count * 2:
                    raise ProviderError('音轨文件不完整，请重新导入音视频。')
                buffer = io.BytesIO()
                with wave.open(buffer, 'wb') as output:
                    output.setnchannels(1)
                    output.setsampwidth(2)
                    output.setframerate(16000)
                    output.writeframes(frames)
                records = request_audio(base, model, key, buffer.getvalue(), event)
                check_cancel(event)
                part, estimated = parse_records(records, offset + first / 16000, count / 16000)
                saved['parts'][name] = {'cues': part, 'coarse': estimated}
                if use_cache:
                    pending = cache.with_suffix('.pending')
                    pending.write_text(json.dumps(saved, ensure_ascii=False), 'utf-8')
                    pending.replace(cache)
            item = saved['parts'][name]
            cues.extend(item['cues'])
            coarse = coarse or item['coarse']
            if progress:
                progress((first + count) / 16000)
    check_cancel(event)
    return cues, coarse
