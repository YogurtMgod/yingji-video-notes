"""Folders and reversible deletion, using the existing job table without a migration."""
import json
import os
import re
import shutil
import stat
import uuid
from datetime import datetime, timezone
from pathlib import Path

from . import storage, pipeline, assistant


def now():
    return datetime.now(timezone.utc).isoformat()


def folders():
    with storage.LOCK:
        path = storage.DATA / 'folders.json'
        return json.loads(path.read_text('utf-8')) if path.exists() else []


def save_folder(name, folder_id=None):
    name = name.strip()
    if not name or len(name) > 40 or any(ord(c) < 32 for c in name):
        raise ValueError('文件夹名称须为 1–40 个可见字符。')
    with storage.LOCK:
        items = folders()
        if any(f['name'].casefold() == name.casefold() and f['id'] != folder_id for f in items):
            raise ValueError('已有同名文件夹，请换一个名称。')
        if folder_id:
            item = next((f for f in items if f['id'] == folder_id), None)
            if not item:
                raise ValueError('文件夹不存在。')
            item['name'] = name
        else:
            item = {'id': uuid.uuid4().hex, 'name': name, 'created': now()}
            items.append(item)
        path = storage.DATA / 'folders.json'
        pending = path.with_suffix('.pending')
        pending.write_text(json.dumps(items, ensure_ascii=False), 'utf-8')
        pending.replace(path)
        return item


def idle_job(job_id, *, trashed=False):
    # Caller holds EVENT_LOCK then storage.LOCK, the same order as pipeline.start.
    if not re.fullmatch(r'[a-f0-9]{32}', job_id):
        raise ValueError('笔记不存在。')
    job = storage.get_job(job_id)
    if not job or job['trashed'] != trashed:
        raise ValueError('请先恢复回收站中的笔记。' if job else '笔记不存在。')
    if job_id in pipeline.EVENTS or job['status'] not in pipeline.TERMINAL:
        raise ValueError('请等待当前任务结束或取消完成后再操作。')
    if job_id in assistant.PENDING:
        raise ValueError('助手正在回答这条视频的问题，请等待回答完成。')
    return job


def move(job_id, folder_id):
    with pipeline.EVENT_LOCK, storage.LOCK:
        job = idle_job(job_id)
        if folder_id and not any(f['id'] == folder_id for f in folders()):
            raise ValueError('文件夹不存在。')
        job['folder_id'] = folder_id or None
        storage.save_job(job)
        return {'ok': True, 'folder_id': job['folder_id']}


def rename(job_id, title):
    title = title.strip()
    if not title or len(title) > 200 or any(ord(c) < 32 for c in title):
        raise ValueError('标题须为 1–200 个可见字符。')
    with pipeline.EVENT_LOCK, storage.LOCK:
        job = idle_job(job_id)
        if job['source_kind'] == 'link' and not job.get('original_title'):
            job['original_title'] = job['title']
        job.update(title=title, auto_title=False, title_simplified=False)
        storage.save_job(job)
        # A manual title is authoritative for later retries and re-recognition.
        export_updated = True
        path = storage.DATA / 'exports' / (job_id + '.md')
        if path.exists():
            from .exports import markdown
            try:
                pending = path.with_suffix('.pending')
                pending.write_text(markdown(job), 'utf-8')
                pending.replace(path)
            except OSError:
                export_updated = False
        return {'ok': True, 'title': title, 'export_updated': export_updated}


def trash(job_id):
    with pipeline.EVENT_LOCK, storage.LOCK:
        job = idle_job(job_id)
        job['deleted_at'] = now()
        storage.save_job(job)
        storage.archive(job_id)
    return {'ok': True}


def restore(job_id):
    with pipeline.EVENT_LOCK, storage.LOCK:
        job = idle_job(job_id, trashed=True)
        job.pop('deleted_at', None)
        job['trashed'] = False
        storage.save_job(job)
        with storage.database() as db:
            db.execute('UPDATE jobs SET archived=0 WHERE id=?', (job_id,))
    return {'ok': True}


def checked_path(path, parent):
    """Refuse links/junctions before deleting any files, including nested reparse points."""
    path, parent = Path(path), Path(parent)
    if path.parent != parent or not path.resolve().is_relative_to(parent.resolve()):
        raise ValueError('文件路径超出笔记目录，已停止永久删除。')
    for item in (storage.DATA, parent, path):
        attributes = getattr(item.lstat(), 'st_file_attributes', 0) if item.exists() or item.is_symlink() else 0
        if item.is_symlink() or attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT:
            raise ValueError('目录含链接或联接点，已停止永久删除。')
    if path.is_dir():
        for directory, dirs, files in os.walk(path, followlinks=False):
            for name in dirs + files:
                item = Path(directory) / name
                if item.is_symlink() or getattr(item.lstat(), 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
                    raise ValueError('笔记目录含链接或联接点，已停止永久删除。')
    return path


def purge(job_id, confirmation):
    if confirmation != job_id:
        raise ValueError('请明确确认这条笔记的永久删除。')
    with pipeline.EVENT_LOCK, storage.LOCK:
        job = idle_job(job_id, trashed=True)
        root = storage.DATA / 'jobs'
        targets = [checked_path(root / job_id, root),
                   checked_path(storage.DATA / 'exports' / (job_id + '.md'), storage.DATA / 'exports')]
        if job.get('upload_path'):
            upload = Path(job['upload_path'])
            if upload.parent.parent != root or not re.fullmatch(r'upload-[a-f0-9]{32}', upload.parent.name):
                raise ValueError('上传文件不在应用管理的目录中，已停止永久删除。')
            # Retain a shared upload if another note still references it.
            others = storage.list_jobs(full=True) + storage.list_jobs(full=True, trashed=True)
            if not any(j['id'] != job_id and j.get('upload_path') == str(upload) for j in others):
                targets.append(checked_path(upload.parent, root))
        try:
            for path in targets:
                if path.is_dir():
                    shutil.rmtree(path)
                elif path.exists():
                    path.unlink()
            with storage.database() as db:
                db.execute('DELETE FROM jobs WHERE id=?', (job_id,))
        except OSError:
            raise ValueError('部分文件被占用，笔记仍在回收站。关闭占用文件后可再次永久删除。') from None
    return {'ok': True}
