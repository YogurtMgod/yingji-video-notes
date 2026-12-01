"""Small, explicit adapters; provider secrets never appear in errors or logs."""
import json
import time
from urllib.parse import urlsplit, quote, unquote

import httpx


class Cancelled(Exception):
    pass


class ProviderError(ValueError):
    pass


def check_cancel(event):
    if event and event.is_set():
        raise Cancelled()


def validate_base(value):
    value = value.strip().rstrip('/')
    if any(c in unquote(value) for c in '{}<>'):
        raise ProviderError('API 地址仍含 WorkspaceId 等文档占位符，请选择千问北京预设，或填写真实的业务空间地址后保存。')
    parsed = urlsplit(value)
    if parsed.username or parsed.password or parsed.query or parsed.fragment or not parsed.hostname:
        raise ValueError('API 地址必须是没有密钥、查询参数的基础 URL。')
    if parsed.scheme != 'https' and not (parsed.scheme == 'http' and parsed.hostname in ('localhost', '127.0.0.1', '::1')):
        raise ValueError('远程模型接口必须使用 HTTPS；本机模型可使用 http://127.0.0.1。')
    return value


def validate_asr(config):
    if config.get('asr_engine') == 'local':
        return
    base = validate_base(config['asr_base_url'])
    if not config.get('asr_model', '').strip():
        raise ProviderError('请先配置语音转写模型名称。')
    from .qwen_asr import is_qwen_endpoint, validate_config
    if is_qwen_endpoint(base):
        validate_config(base, config['asr_model'])


def request_json(url, headers, body=None, event=None, files=None, data=None):
    for attempt in range(3):
        check_cancel(event)
        try:
            if files:
                for item in files.values():
                    if hasattr(item[1], 'seek'):
                        item[1].seek(0)
            with httpx.Client(timeout=httpx.Timeout(240, connect=25), follow_redirects=False) as client:
                response = client.post(url, headers=headers, json=body, files=files, data=data)
            if response.status_code in (429, 500, 502, 503, 504) and attempt < 2:
                if event:
                    if event.wait(2 ** (attempt + 1)):
                        raise Cancelled()
                else:
                    time.sleep(2 ** (attempt + 1))
                continue
            if not response.is_success:
                hints = {401: '密钥无效或未填写', 403: '账号无权限或地区受限', 404: '基础 URL 或模型名不正确', 413: '音频超过接口大小限制', 429: '配额不足或请求频率过高'}
                raise ProviderError(f'模型接口返回 HTTP {response.status_code}：{hints.get(response.status_code, "请核对模型、接口协议及参数支持情况")}。')
            check_cancel(event)
            return response.json()
        except (httpx.TimeoutException, httpx.NetworkError):
            if attempt == 2:
                raise ProviderError('模型接口连接失败或超时，请检查网络、基础 URL 和代理可用性。') from None
        except json.JSONDecodeError:
            raise ProviderError('模型接口未返回 JSON，请核对基础 URL 和接口协议。') from None
        except (httpx.InvalidURL, httpx.UnsupportedProtocol, httpx.ProtocolError):
            raise ProviderError('模型接口地址或连接协议无效，请检查占位符、域名和基础 URL。') from None
    raise ProviderError('模型接口暂时不可用，请稍后重试。')


def call_model(config, system, prompt, event=None, max_tokens=None):
    base = validate_base(config['base_url'])
    model = config.get('model', '').strip()
    if not model:
        raise ProviderError('请先在“模型设置”中填写模型名称并保存。')
    key = config.get('api_key', '')
    if not key and urlsplit(base).hostname not in ('localhost', '127.0.0.1', '::1'):
        raise ProviderError('请先在“模型设置”中填写 API 密钥并保存。')
    limit = max_tokens or config['max_output_tokens']
    protocol = config['provider']
    if protocol == 'anthropic':
        response = request_json(base + '/messages', {'x-api-key': key, 'anthropic-version': '2023-06-01'}, {
            'model': model, 'max_tokens': limit, 'system': system,
            'messages': [{'role': 'user', 'content': prompt}],
        }, event)
        if response.get('stop_reason') == 'max_tokens':
            raise ProviderError('本段输出达到上限，已保留先前结果；请提高输出上限或缩短分段后重试。')
        result = '\n'.join(c.get('text', '') for c in response.get('content', []) if c.get('type') == 'text')
    elif protocol == 'gemini':
        response = request_json(base + '/models/' + quote(model.removeprefix('models/'), safe='') + ':generateContent', {'x-goog-api-key': key}, {
            'systemInstruction': {'parts': [{'text': system}]},
            'contents': [{'role': 'user', 'parts': [{'text': prompt}]}],
            'generationConfig': {'maxOutputTokens': limit},
        }, event)
        candidates = response.get('candidates', [])
        if not candidates:
            raise ProviderError('Gemini 未生成内容，可能被内容过滤或参数不受支持。')
        if candidates[0].get('finishReason') == 'MAX_TOKENS':
            raise ProviderError('本段输出达到上限，请提高输出上限或缩短分段后重试。')
        result = '\n'.join(p.get('text', '') for p in candidates[0].get('content', {}).get('parts', []) if not p.get('thought'))
    else:
        token_field = 'max_completion_tokens' if protocol == 'openai' else 'max_tokens'
        payload = {
            'model': model, token_field: limit,
            'messages': [{'role': 'system', 'content': system}, {'role': 'user', 'content': prompt}],
        }
        # DeepSeek V4 defaults to thinking, which shares the output allowance.
        # Transcript notes use standard generation; do not send this vendor field to other APIs.
        if protocol == 'compatible' and urlsplit(base).hostname == 'api.deepseek.com' and model in ('deepseek-v4-flash', 'deepseek-v4-pro', 'deepseek-flash'):
            payload['thinking'] = {'type': 'disabled'}
        response = request_json(base + '/chat/completions', {'Authorization': 'Bearer ' + key} if key else {}, payload, event)
        choices = response.get('choices', [])
        if not choices:
            raise ProviderError('接口未返回 choices，请选择正确的 API 协议。')
        if choices[0].get('finish_reason') == 'length':
            raise ProviderError('本段输出达到上限，请提高输出上限或缩短分段后重试。')
        result = choices[0].get('message', {}).get('content', '')
        if isinstance(result, list):
            result = '\n'.join(p.get('text', '') for p in result if isinstance(p, dict))
    if not isinstance(result, str) or not result.strip():
        raise ProviderError('模型返回空内容，请检查模型的文本输出能力与参数。')
    return result.strip()


def transcribe_audio(path, config, offset, event=None, progress=None, *, use_cache=True):
    if config.get('asr_engine') == 'local':
        from .local_asr import transcribe
        return transcribe(path, offset, event, progress)
    validate_asr(config)
    base = validate_base(config['asr_base_url'])
    key = config.get('api_key') if config.get('asr_reuse_key') else config.get('asr_api_key')
    if not key and urlsplit(base).hostname not in ('localhost', '127.0.0.1', '::1'):
        raise ProviderError('此视频没有可用字幕。请在模型设置里配置语音转写接口和密钥，或上传字幕文件。')
    model = config['asr_model']
    from .qwen_asr import is_qwen_endpoint, transcribe
    if is_qwen_endpoint(base):
        return transcribe(path, base, model, key, offset, event, progress, use_cache=use_cache)
    payload = {'model': model, 'response_format': 'verbose_json' if model == 'whisper-1' else 'json'}
    with path.open('rb') as file:
        response = request_json(base + '/audio/transcriptions', {'Authorization': 'Bearer ' + key} if key else {}, event=event,
                                files={'file': (path.name, file, 'audio/wav')}, data=payload)
    segments = response.get('segments') or []
    if segments:
        return [{'start': offset + float(c['start']), 'end': offset + float(c['end']), 'text': c['text']} for c in segments if c.get('text', '').strip()], False
    text = response.get('text', '').strip()
    if not text:
        return [], True
    import wave
    with wave.open(str(path), 'rb') as clip:
        duration = clip.getnframes() / clip.getframerate()
    return [{'start': offset, 'end': offset + duration, 'text': text}], True
