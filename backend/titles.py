"""Readable automatic titles; original platform titles are retained on the job."""
import re


def compact_title(value, fallback='未命名视频', limit=36):
    text = str(value or '').replace('＃', '#')
    text = re.split(r'https?://', text, maxsplit=1)[0]
    share = re.search(r'复制打开抖音[，,]?\s*看看【[^】]*】', text)
    if share:
        text = text[share.end():]
    # A literal C# in a title is not a social hashtag.
    text = re.sub(r'(?<![A-Za-z0-9])(?:#[^#\s]+)+', '', text)
    text = re.sub(r'\s*[-|｜_]\s*(?:抖音|哔哩哔哩|bilibili|YouTube|小红书|TikTok)\s*$', '', text, flags=re.I)
    text = re.sub(r'\s+', ' ', text).strip(' \t\r\n，,。;；|｜·-—')
    if not text:
        return fallback
    return text if len(text) <= limit else text[:limit - 1].rstrip('，,。;；:： ') + '…'
