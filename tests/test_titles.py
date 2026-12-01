import json
import threading

import pytest
from backend import pipeline, storage
from backend.titles import compact_title
from backend.exports import markdown


@pytest.mark.parametrize('raw,expected', [
    ('25岁前要明白的事 #自我认知 #成长干货 - 抖音', '25岁前要明白的事'),
    ('#投资 #理财 小白如何开始投资 #赚钱 - 抖音', '小白如何开始投资'),
    ('学习方法＃效率＃自律', '学习方法'),
    ('1.51 复制打开抖音，看看【作者的作品】如何认识自己 #成长 https://v.douyin.com/abc/ H@I.vf 08/08 oQx:/', '如何认识自己'),
    ('C# 入门 #编程 - YouTube', 'C# 入门'),
    ('只讲内容 | 哔哩哔哩', '只讲内容'),
    ('#成长#学习', '视频'),
    ('学习方法 #study#2026#learning - TikTok', '学习方法'),
])
def test_remove_tags_share_suffix_and_preserve_meaning(raw, expected):
    assert compact_title(raw, fallback='视频') == expected


def test_long_title_is_bounded():
    title = compact_title('标题很长' * 50)
    assert len(title) <= 36 and title.endswith('…')


@pytest.mark.parametrize('manual', ['', '我手写的标题 #需要保留'])
@pytest.mark.parametrize('model_title', ['认识自己：选择、情绪与长期成长', None])
def test_new_link_gets_short_title_and_retains_original(isolated, monkeypatch, manual, model_title):
    original = '25岁前要明白的事 #自我认知 #人生感悟 - 抖音'
    monkeypatch.setattr(storage, 'settings', lambda: {**storage.DEFAULTS, 'model': 'test', 'api_key': 'synthetic'})
    monkeypatch.setattr(pipeline, 'metadata', lambda *a, **kw: ({'title': original, 'duration': 12}, 'https://www.douyin.com/video/123'))
    monkeypatch.setattr(pipeline, 'subtitle', lambda *a, **kw: ([{'start': 0, 'end': 12, 'text': '记录情绪，认识自己。'}], '平台字幕'))
    calls = []
    def answer(config, system, prompt, *args, **kwargs):
        calls.append(prompt)
        if '下面是第' in prompt:
            return json.dumps({'title': '认识自己', 'explanation': '记录情绪。', 'points': [], 'examples': []})
        return json.dumps({'overview': '记录情绪，了解自己。', 'takeaways': [], 'limitations': [], 'short_title': model_title})
    monkeypatch.setattr(pipeline, 'call_model', answer)
    job = pipeline.create_job(text='https://v.douyin.com/abc/', title=manual, enqueue=False)
    pipeline.process(job, threading.Event())
    saved = storage.get_job(job['id'])
    assert saved['status'] == 'completed'
    assert saved['original_title'] == original
    assert saved['title'] == (manual or model_title or '25岁前要明白的事')
    assert original in markdown(saved)
    assert len(calls) == 2  # A short title shares the existing final-summary request.
