"""All application writes are confined to this project's F-drive data directory."""
import base64
import copy
import ctypes
import json
import os
import sqlite3
import threading
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import unquote

ROOT = Path(__file__).resolve().parents[1]
DATA = Path(os.environ.get('YINGJI_DATA_DIR') or ROOT / 'data').resolve()
LOCK = threading.RLock()
DEFAULTS = {
    'provider': 'openai', 'base_url': 'https://api.openai.com/v1', 'model': '',
    'api_key': '', 'max_output_tokens': 6000, 'chunk_seconds': 300,
    'asr_base_url': 'https://api.openai.com/v1', 'asr_model': 'whisper-1',
    'asr_api_key': '', 'asr_reuse_key': False, 'asr_engine': 'api',
}


def initialize():
    if os.name == 'nt' and DATA.drive.upper() != 'F:' and not os.environ.get('YINGJI_DATA_DIR'):
        raise RuntimeError('请在 F 盘运行，或显式设置 YINGJI_DATA_DIR 指定数据目录。')
    for name in ('', 'temp', 'jobs', 'exports', 'logs', 'cache', 'models'):
        (DATA / name).mkdir(parents=True, exist_ok=True)
    os.environ['TEMP'] = os.environ['TMP'] = str(DATA / 'temp')
    os.environ['XDG_CACHE_HOME'] = str(DATA / 'cache')
    os.environ['HF_HOME'] = str(DATA / 'cache' / 'huggingface')
    os.environ['HF_HUB_CACHE'] = str(DATA / 'cache' / 'huggingface' / 'hub')
    os.environ['HF_XET_CACHE'] = str(DATA / 'cache' / 'huggingface' / 'xet')
    os.environ['HF_HUB_DISABLE_IMPLICIT_TOKEN'] = '1'
    os.environ['HF_HUB_DISABLE_TELEMETRY'] = '1'
    with database() as db:
        db.execute('CREATE TABLE IF NOT EXISTS jobs (id TEXT PRIMARY KEY, created TEXT, archived INTEGER DEFAULT 0, body TEXT)')


@contextmanager
def database():
    db = sqlite3.connect(DATA / 'library.sqlite3', timeout=20)
    db.execute('PRAGMA journal_mode=WAL')
    try:
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


class Blob(ctypes.Structure):
    _fields_ = [('size', ctypes.c_ulong), ('data', ctypes.POINTER(ctypes.c_ubyte))]


def protect(value, decrypt=False):
    if not value:
        return ''
    if os.name != 'nt':
        raise ValueError('密钥持久化仅支持 Windows DPAPI。')
    raw = base64.b64decode(value) if decrypt else value.encode('utf-8')
    buffer = ctypes.create_string_buffer(raw)
    source = Blob(len(raw), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_ubyte)))
    target = Blob()
    func = ctypes.windll.crypt32.CryptUnprotectData if decrypt else ctypes.windll.crypt32.CryptProtectData
    if not func(ctypes.byref(source), None, None, None, None, 1, ctypes.byref(target)):
        raise ValueError('Windows 无法解锁本机密钥，请在设置中重新填写。')
    try:
        result = ctypes.string_at(target.data, target.size)
        return result.decode('utf-8') if decrypt else base64.b64encode(result).decode('ascii')
    finally:
        ctypes.windll.kernel32.LocalFree(target.data)


def settings(public=False):
    with LOCK:
        path = DATA / 'settings.json'
        saved = json.loads(path.read_text('utf-8')) if path.exists() else {}
    result = copy.deepcopy(DEFAULTS)
    result.update(saved)
    for key in ('api_key', 'asr_api_key'):
        if public:
            result['has_' + key] = bool(result.get(key))
            result.pop(key, None)
        else:
            result[key] = protect(result.get(key, ''), decrypt=True)
    return result


def save_settings(changes):
    with LOCK:
        path = DATA / 'settings.json'
        saved = json.loads(path.read_text('utf-8')) if path.exists() else copy.deepcopy(DEFAULTS)
        endpoint_changed = any(k in changes and changes[k] != saved.get(k) for k in ('provider', 'base_url'))
        asr_changed = 'asr_base_url' in changes and changes['asr_base_url'] != saved.get('asr_base_url')
        # Do not silently forward an existing secret to a newly selected endpoint.
        if endpoint_changed:
            saved['api_key'] = ''
        # Repair this one invalid Beijing documentation placeholder to the same
        # vendor's official Beijing shared endpoint. All other host changes still clear the key.
        qwen_placeholder_repair = (
            unquote(saved.get('asr_base_url', '')).strip().rstrip('/').lower()
            == 'https://{workspaceid}.cn-beijing.maas.aliyuncs.com/api/v1'
            and changes.get('asr_base_url') == 'https://dashscope.aliyuncs.com/api/v1'
            and changes.get('asr_model') == 'qwen-audio-3.0-asr-flash'
        )
        if asr_changed and not qwen_placeholder_repair:
            saved['asr_api_key'] = ''
        for key, value in changes.items():
            if key not in DEFAULTS:
                continue
            if key in ('api_key', 'asr_api_key'):
                if value:
                    saved[key] = protect(value)
            else:
                saved[key] = value
        for key in ('api_key', 'asr_api_key'):
            if changes.get('clear_' + key):
                saved[key] = ''
        temporary = path.with_suffix('.pending')
        temporary.write_text(json.dumps(saved, ensure_ascii=False, indent=2), 'utf-8')
        temporary.replace(path)
    return settings(public=True)


def save_job(job):
    with LOCK, database() as db:
        db.execute('INSERT INTO jobs(id,created,body) VALUES(?,?,?) ON CONFLICT(id) DO UPDATE SET body=excluded.body',
                   (job['id'], job['created'], json.dumps(job, ensure_ascii=False)))


def get_job(job_id):
    with database() as db:
        row = db.execute('SELECT body,archived FROM jobs WHERE id=?', (job_id,)).fetchone()
    return {**json.loads(row[0]), 'trashed': bool(row[1])} if row else None


def list_jobs(full=False, trashed=False):
    with database() as db:
        rows = db.execute('SELECT body FROM jobs WHERE archived=? ORDER BY created DESC', (int(trashed),)).fetchall()
    jobs = [{**json.loads(r[0]), 'trashed': trashed} for r in rows]
    if full:
        return jobs
    return [{k: j.get(k) for k in ('id', 'created', 'title', 'platform', 'status', 'stage', 'progress', 'duration', 'error', 'source_kind', 'url', 'folder_id', 'trashed', 'deleted_at', 'source_label', 'reprocessing')} for j in jobs]


def archive(job_id):
    with LOCK, database() as db:
        db.execute('UPDATE jobs SET archived=1 WHERE id=?', (job_id,))
