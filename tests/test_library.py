import threading
import uuid
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from backend import storage, pipeline, library, assistant
from backend.server import app


def note():
    job = pipeline.create_job(transcript='可恢复的知识', title='测试笔记', enqueue=False)
    job.update(status='completed', stage='总结完成')
    storage.save_job(job)
    return job


def test_folder_create_rename_assign_persists_and_validates(isolated):
    job = note()
    folder = library.save_folder('  投资学习  ')
    assert folder['name'] == '投资学习'
    library.move(job['id'], folder['id'])
    assert storage.list_jobs()[0]['folder_id'] == folder['id']
    assert library.save_folder('金融知识', folder['id'])['id'] == folder['id']
    assert library.folders()[0]['name'] == '金融知识'
    for name in ('金融知识', ' ', '字' * 41, '无效\n名称'):
        with pytest.raises(ValueError):
            library.save_folder(name)
    with pytest.raises(ValueError):
        library.move(job['id'], 'a' * 32)
    library.move(job['id'], None)
    assert storage.get_job(job['id'])['folder_id'] is None


def test_manual_title_persists_and_updates_existing_export(isolated):
    job = note()
    job.update(source_kind='link', auto_title=True)
    storage.save_job(job)
    path = isolated / 'exports' / (job['id'] + '.md')
    path.write_text('旧导出', 'utf-8')
    result = library.rename(job['id'], '  我的学习笔记  ')
    assert result['export_updated'] and result['title'] == '我的学习笔记'
    saved = storage.get_job(job['id'])
    assert not saved['auto_title'] and saved['original_title'] == '测试笔记'
    assert path.read_text('utf-8').startswith('# 我的学习笔记')
    for title in (' ', '字' * 201, '多行\n标题'):
        with pytest.raises(ValueError):
            library.rename(job['id'], title)
    library.trash(job['id'])
    with pytest.raises(ValueError):
        library.rename(job['id'], '回收站不可改')


def test_title_api_validation_and_manual_state(isolated):
    with TestClient(app) as client:
        job = note()
        path = f"/api/jobs/{job['id']}/title"
        assert client.patch(path, json={'title': '自定义标题'}).status_code == 200
        assert client.get('/api/jobs').json()[0]['title'] == '自定义标题'
        assert client.patch(path, json={'title': ''}).status_code == 422
        assert client.patch(path, json={'title': ' '}).status_code == 400


def test_trash_retains_every_file_restore_keeps_folder(isolated):
    job = note()
    group = library.save_folder('生活知识')
    library.move(job['id'], group['id'])
    source = isolated / 'jobs' / job['id'] / 'input.txt'
    before = source.read_bytes()
    library.trash(job['id'])
    assert not storage.list_jobs()
    assert storage.list_jobs(trashed=True)[0]['deleted_at']
    assert source.read_bytes() == before
    with pytest.raises(ValueError):
        pipeline.start(storage.get_job(job['id']))
    library.restore(job['id'])
    assert storage.list_jobs()[0]['folder_id'] == group['id']
    assert not storage.list_jobs(trashed=True)
    assert source.read_bytes() == before


def test_existing_archives_are_recoverable(isolated):
    job = note()
    storage.archive(job['id'])
    assert storage.list_jobs(trashed=True)[0]['id'] == job['id']
    library.restore(job['id'])
    assert storage.list_jobs()[0]['id'] == job['id']


@pytest.mark.parametrize('busy', ['processing', 'assistant', 'event'])
def test_in_flight_note_cannot_move_or_delete(isolated, busy):
    job = note()
    if busy == 'processing':
        job['status'] = 'transcribing'
        storage.save_job(job)
    elif busy == 'assistant':
        assistant.PENDING.add(job['id'])
    else:
        pipeline.EVENTS[job['id']] = threading.Event()
    try:
        for operation in (lambda: library.move(job['id'], None), lambda: library.trash(job['id']), lambda: library.rename(job['id'], '新标题')):
            with pytest.raises(ValueError):
                operation()
    finally:
        assistant.PENDING.discard(job['id'])
        pipeline.EVENTS.pop(job['id'], None)


def test_purge_only_confirmed_trashed_note_and_owned_files(isolated):
    job, other = note(), note()
    directory = isolated / 'jobs' / job['id']
    (directory / 'assistant.json').write_text('{"turns":[]}', 'utf-8')
    (directory / 'revisions').mkdir()
    (directory / 'revisions' / 'old.txt').write_text('旧版', 'utf-8')
    export = isolated / 'exports' / (job['id'] + '.md')
    export.write_text('导出笔记', 'utf-8')
    with pytest.raises(ValueError):
        library.purge(job['id'], job['id'])
    library.trash(job['id'])
    with pytest.raises(ValueError):
        library.purge(job['id'], other['id'])
    assert directory.exists()
    library.purge(job['id'], job['id'])
    assert storage.get_job(job['id']) is None and not directory.exists() and not export.exists()
    assert storage.get_job(other['id']) and (isolated / 'jobs' / other['id'] / 'input.txt').exists()


def test_purge_rejects_external_upload_before_deleting_anything(isolated):
    job = note()
    external = isolated.parent / 'keep.txt'
    external.write_text('不可删除', 'utf-8')
    job['upload_path'] = str(external)
    storage.save_job(job)
    library.trash(job['id'])
    with pytest.raises(ValueError, match='目录'):
        library.purge(job['id'], job['id'])
    assert external.exists() and (isolated / 'jobs' / job['id']).exists()


def test_purge_uploaded_media_respects_shared_references(isolated):
    first, second = note(), note()
    upload = isolated / 'jobs' / ('upload-' + uuid.uuid4().hex) / 'input.wav'
    upload.parent.mkdir()
    upload.write_bytes(b'fixture audio')
    for job in (first, second):
        job['upload_path'] = str(upload)
        storage.save_job(job)
        library.trash(job['id'])
    library.purge(first['id'], first['id'])
    assert upload.exists()
    library.purge(second['id'], second['id'])
    assert not upload.parent.exists()


def test_purge_rejects_reparse_points_before_deleting(isolated, monkeypatch):
    import stat
    from types import SimpleNamespace
    job = note()
    library.trash(job['id'])
    child = isolated / 'jobs' / job['id'] / 'input.txt'
    original = Path.lstat
    def details(path, *args, **kwargs):
        result = original(path, *args, **kwargs)
        if path == child:
            return SimpleNamespace(st_mode=result.st_mode, st_file_attributes=stat.FILE_ATTRIBUTE_REPARSE_POINT)
        return result
    monkeypatch.setattr(Path, 'lstat', details)
    with pytest.raises(ValueError, match='联接点'):
        library.purge(job['id'], job['id'])
    assert child.exists()


def test_api_trash_boundaries_and_confirmation(isolated):
    with TestClient(app) as client:
        job = note()
        group = client.post('/api/folders', json={'name': 'API 文件夹'}).json()
        assert client.patch(f"/api/jobs/{job['id']}/folder", json={'folder_id': group['id']}).status_code == 200
        assert client.post(f"/api/jobs/{job['id']}/trash").status_code == 200
        assert client.get('/api/trash').json()[0]['id'] == job['id']
        assert client.get(f"/api/jobs/{job['id']}").status_code == 404
        assert client.post(f"/api/jobs/{job['id']}/retry").status_code == 404
        assert client.delete(f"/api/trash/{job['id']}").status_code == 422
        assert client.post(f"/api/trash/{job['id']}/restore").status_code == 200
        assert client.get(f"/api/jobs/{job['id']}").status_code == 200
        assert client.post('/api/jobs/bad/trash').status_code == 400
