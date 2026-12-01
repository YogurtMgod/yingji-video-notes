"""Appearance preferences are independent of model settings and their secrets."""
import json
from . import storage

DEFAULTS = {'accent': '#176b50', 'background': 'sage', 'sidebar_width': 238,
            'assistant_width': 370, 'toc_width': 190, 'composer_height': 110}


def read():
    with storage.LOCK:
        path = storage.DATA / 'appearance.json'
        return {**DEFAULTS, **(json.loads(path.read_text('utf-8')) if path.exists() else {})}


def save(changes):
    with storage.LOCK:
        data = {**read(), **changes}
        path = storage.DATA / 'appearance.json'
        pending = path.with_suffix('.pending')
        pending.write_text(json.dumps(data, ensure_ascii=False), 'utf-8')
        pending.replace(path)
        return data
