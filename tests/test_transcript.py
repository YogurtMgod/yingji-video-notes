import json
from pathlib import Path

import pytest
from backend.transcript import extract_url, parse_transcript, chunks, stamp


CASES = json.loads(Path(__file__).with_name('transcript_cases.json').read_text('utf-8'))


@pytest.mark.parametrize('case', CASES, ids=[case['name'] for case in CASES])
def test_public_transcript_case(case):
    if case['expected'] is None:
        with pytest.raises(ValueError, match='字幕|时间码'):
            parse_transcript(case['input'], case['format'])
        return
    cues = parse_transcript(case['input'], case['format'])
    assert [[cue['start'], cue['end'], cue['text']] for cue in cues] == case['expected']


@pytest.mark.parametrize('url,name', [
    ('https://v.douyin.com/public-demo/', '抖音'),
    ('https://www.douyin.com/video/1234567890123456789', '抖音'),
    ('https://b23.tv/abc', '哔哩哔哩'),
    ('https://www.bilibili.com/video/BV123', '哔哩哔哩'),
    ('https://youtu.be/abc', 'YouTube'),
    ('https://www.youtube.com/watch?v=abc', 'YouTube'),
    ('https://xhslink.com/a/abc', '小红书'),
    ('https://www.xiaohongshu.com/explore/abc', '小红书'),
    ('https://www.tiktok.com/@name/video/123', 'TikTok'),
])
def test_share_platform(url, name):
    assert extract_url(f'1.51 复制打开平台 【视频标题】 {url}。 H@I.vf 08/08') == (url, name)


@pytest.mark.parametrize('url', ['file:///C:/test', 'http://127.0.0.1:8765/api/settings', 'https://douyin.com.evil.test/video/1', 'https://douyin.com@evil.test/video/1', 'https://www.douyin.com:8765/video/1', 'https://v.kuaishou.com/abc'])
def test_reject_unknown_or_private_urls(url):
    with pytest.raises(ValueError):
        extract_url(url)


def test_srt_and_vtt():
    text = 'WEBVTT\n\n1\n00:00:01.250 --> 00:00:05.000\n<b>第一段</b>\n\n2\n00:00:06.000 --> 00:00:11.500\n第二段\n补充\n'
    result = parse_transcript(text, 'vtt')
    assert result[0] == {'start': 1.25, 'end': 5, 'text': '第一段'}
    assert result[1]['text'] == '第二段\n补充'
    assert result[1]['end'] == 11.5


def test_bilibili_and_youtube_json():
    assert parse_transcript('{"body":[{"from":1,"to":2,"content":"文字"}]}', 'json')[0]['text'] == '文字'
    assert parse_transcript('{"events":[{"tStartMs":1000,"dDurationMs":2000,"segs":[{"utf8":"字幕"}]}]}', 'json')[0]['end'] == 3


def test_plain_text_never_invents_timestamps():
    cues = parse_transcript('第一段\n第二段')
    assert all(c['start'] is None for c in cues)
    assert stamp(None) == '无时间码'


def test_chunking_preserves_every_character_and_order():
    cues = [{'start': i*20, 'end': (i+1)*20, 'text': str(i) + '内'*900} for i in range(200)]
    result = chunks(cues, 300, 7500)
    assert ''.join(c['text'] for group in result for c in group) == ''.join(c['text'] for c in cues)
    assert len(result) > 20
    assert all(sum(len(c['text']) for c in group) <= 7500 for group in result)
    huge = parse_transcript('长'*25000)
    split = chunks(huge)
    assert len(split) == 4
    assert sum(len(c['text']) for group in split for c in group) == 25000


def test_duplicate_captions_only_merge_overlaps():
    cues = parse_transcript('1\n00:00:01,000 --> 00:00:03,000\n你好\n\n2\n00:00:02,000 --> 00:00:04,000\n你好\n\n3\n00:00:06,000 --> 00:00:08,000\n你好')
    assert len(cues) == 2
    assert cues[0]['end'] == 4
