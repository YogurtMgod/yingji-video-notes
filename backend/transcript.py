import html
import json
import math
import re
from urllib.parse import urlsplit

PLATFORMS = {
    '哔哩哔哩': ('bilibili.com', 'b23.tv'),
    '抖音': ('douyin.com', 'iesdouyin.com'),
    'YouTube': ('youtube.com', 'youtu.be'),
    '小红书': ('xiaohongshu.com', 'xhslink.com', 'xhslink.cn'),
    'TikTok': ('tiktok.com',),
}


def extract_url(text):
    matches = re.findall(r'https?://[^\s<>\u3000]+', text or '', re.I)
    for match in matches:
        url = match.rstrip('，。；！!？?）)]}>、\"\'')
        parsed = urlsplit(url)
        if parsed.username or parsed.password:
            continue
        host = (parsed.hostname or '').lower()
        for name, domains in PLATFORMS.items():
            if any(host == d or host.endswith('.' + d) for d in domains):
                if parsed.port not in (None, 80, 443):
                    continue
                return url, name
    raise ValueError('没有找到支持的视频链接。请复制平台的“分享 → 复制链接”文案，或使用上传/粘贴字幕入口。')


def seconds(value):
    items = value.replace(',', '.').split(':')
    return sum(float(v) * 60 ** i for i, v in enumerate(reversed(items)))


def stamp(value):
    if value is None:
        return '无时间码'
    value = max(0, int(value))
    h, remainder = divmod(value, 3600)
    m, s = divmod(remainder, 60)
    return f'{h:02}:{m:02}:{s:02}' if h else f'{m:02}:{s:02}'


def clean(text):
    return html.unescape(re.sub(r'<[^>]+>', '', text)).strip()


_TIME = r'(?:\d+:[0-5]\d|\d{1,2}):[0-5]\d[.,]\d{1,3}'
_TIMING = re.compile(rf'^[ \t]*({_TIME})[ \t]*-->[ \t]*({_TIME})(?:[ \t]+[^\n]*)?[ \t]*$', re.M)


def timed_cues(text, extension):
    """Read cue blocks; a malformed later block invalidates the whole supplied file."""
    cues = []
    for index, block in enumerate(re.split(r'\n[ \t]*\n', text.strip()), 1):
        lines = block.strip().splitlines()
        if not lines:
            continue
        if extension == 'vtt' and re.match(r'^(?:NOTE|STYLE|REGION)(?:[ \t]|$)', lines[0]):
            continue
        if extension == 'vtt' and index == 1 and re.match(r'^WEBVTT(?:[ \t]|$)', lines[0]):
            lines = lines[1:]
            if not any('-->' in line for line in lines):
                continue
        timings = []
        for pos, line in enumerate(lines):
            match = _TIMING.fullmatch(line)
            if match:
                timings.append((pos, match))
            elif re.match(r'^[ \t]*\d[^ \t]*[ \t]*-->', line):
                raise ValueError(f'字幕第 {index} 块的时间码格式无效。')
        if not timings or timings[0][0] > 1:
            raise ValueError(f'字幕第 {index} 块缺少有效的起止时间码。')
        for num, (pos, match) in enumerate(timings):
            stop = timings[num + 1][0] if num + 1 < len(timings) else len(lines)
            body = lines[pos + 1:stop]
            if stop < len(lines) and len(body) > 1 and body[-1].strip().isdigit():
                body.pop()  # Number for the following cue when the blank separator is missing.
            cues.append({'start': seconds(match[1]), 'end': seconds(match[2]), 'text': clean('\n'.join(body))})
    return cues


def parse_transcript(text, extension='txt'):
    text = text.lstrip('\ufeff').replace('\r\n', '\n').replace('\r', '\n')
    extension = extension.lower()
    cues = []
    if extension == 'json':
        try:
            data = json.loads(text)
        except ValueError:
            raise ValueError('JSON 字幕语法无效，请检查括号和引号。') from None
        layout = next((key for key in ('body', 'events', 'segments') if isinstance(data, dict) and key in data), None)
        if layout is None or not isinstance(data[layout], list):
            raise ValueError('JSON 字幕格式不支持；可使用 B站 body、YouTube events 或 segments 数组。')
        for index, item in enumerate(data[layout], 1):
            try:
                if layout == 'events':
                    content = ''.join(seg.get('utf8', '') for seg in item.get('segs', []))
                    if not content.strip():
                        continue
                    start = float(item.get('tStartMs', 0)) / 1000
                    end = start + float(item.get('dDurationMs', 0)) / 1000
                elif layout == 'body':
                    start, end, content = float(item['from']), float(item['to']), item['content']
                else:
                    start, end, content = float(item['start']), float(item['end']), item['text']
                cues.append({'start': start, 'end': end, 'text': clean(content)})
            except (KeyError, TypeError, ValueError, AttributeError, OverflowError):
                raise ValueError(f'JSON 字幕第 {index} 条缺少有效的时间或文字字段。') from None
    elif extension in ('srt', 'vtt'):
        cues = timed_cues(text, extension)
    else:
        entries = list(_TIMING.finditer(text))
        for i, entry in enumerate(entries):
            body = text[entry.end():entries[i+1].start() if i+1 < len(entries) else len(text)].strip()
            body = re.split(r'\n\s*\n', body)[0]
            if i+1 < len(entries):
                body = re.sub(r'\n[ \t]*\d+[ \t]*$', '', body)
            cues.append({'start': seconds(entry[1]), 'end': seconds(entry[2]), 'text': clean(body)})
        if not entries:
            for paragraph in re.split(r'\n\s*\n|\n', text):
                if paragraph.strip():
                    cues.append({'start': None, 'end': None, 'text': clean(paragraph)})
    valid = []
    for cue in cues:
        if not cue['text']:
            continue
        if cue['start'] is not None and (not math.isfinite(cue['start']) or not math.isfinite(cue['end'])
                                         or cue['start'] < 0 or cue['end'] < cue['start']):
            raise ValueError('字幕时间码无效，请检查起止时间。')
        # Remove exact duplicate overlapping rolling captions, not repeated speech at different times.
        if valid and cue['text'] == valid[-1]['text'] and cue['start'] is not None and valid[-1]['end'] is not None and cue['start'] <= valid[-1]['end']:
            valid[-1]['end'] = max(cue['end'], valid[-1]['end'])
            continue
        valid.append(cue)
    if not valid:
        raise ValueError('未读取到有效字幕文字。')
    return valid


def chunks(cues, max_seconds=300, max_chars=7500):
    expanded = []
    for cue in cues:
        for offset in range(0, len(cue['text']), max_chars):
            expanded.append({**cue, 'text': cue['text'][offset:offset+max_chars]})
    groups, current, size = [], [], 0
    for cue in expanded:
        elapsed = cue['end'] - current[0]['start'] if current and cue['end'] is not None and current[0]['start'] is not None else 0
        if current and (size + len(cue['text']) > max_chars or elapsed > max_seconds):
            groups.append(current)
            current, size = [], 0
        current.append(cue)
        size += len(cue['text'])
    if current:
        groups.append(current)
    return groups


def plain_text(cues):
    return '\n'.join(f"[{stamp(c['start'])}–{stamp(c['end'])}] {c['text']}" if c['start'] is not None else c['text'] for c in cues)
