import pytest
from fastapi.testclient import TestClient
from backend import storage,pipeline
from backend.server import app


def test_encrypted_settings_do_not_return_secrets(isolated):
    storage.save_settings({'api_key':'synthetic-unit-test-secret','model':'test-model'})
    public=storage.settings(public=True)
    assert public['has_api_key'] is True
    assert 'api_key' not in public
    assert 'synthetic-unit-test-secret' not in (isolated/'settings.json').read_text('utf-8')
    assert storage.settings()['api_key']=='synthetic-unit-test-secret'
    storage.save_settings({'base_url':'https://example.org/v1'})
    assert not storage.settings(public=True)['has_api_key']


def test_api_boundaries_and_upload(isolated,monkeypatch):
    monkeypatch.setattr(pipeline,'start',lambda job:None)
    with TestClient(app) as client:
        assert client.get('/api/health').json()['app']=='yingji'
        assert client.get('/api/settings').json()['model']==''
        assert client.post('/api/parse',json={'text':'https://v.douyin.com/public-demo/'}).json()['platform']=='抖音'
        assert client.post('/api/jobs',json={'transcript':'hi'},headers={'Origin':'https://evil.example'}).status_code==403
        assert client.get('/api/settings',headers={'Host':'evil.example'}).status_code==400
        assert client.get('/api/jobs/invalid').status_code==404
        assert client.post('/api/jobs/upload',files={'file':('file.exe',b'bad')}).status_code==400
        result=client.post('/api/jobs/upload',files={'file':('../../outside.txt','实际字幕'.encode('utf-8'))})
        assert result.status_code==201
        job=result.json()
        assert job['upload_path'].startswith(str(isolated))
        assert 'upload_path' not in client.get('/api/jobs/'+job['id']).json()
        assert client.get('/api/jobs/'+job['id']+'/export?format=json').status_code==200
        export=client.post('/api/jobs/'+job['id']+'/export-local')
        assert export.status_code==200
        assert export.json()['path'].startswith(str(isolated))
        assert client.get('/data/settings.json').status_code==404
        assert client.get('/docs').status_code==200
        assert client.get('/openapi.json').status_code==200


def test_archive_retains_files(isolated):
    job=pipeline.create_job(transcript='保留文件',enqueue=False)
    storage.archive(job['id'])
    assert not storage.list_jobs()
    assert storage.get_job(job['id']) is not None
    assert (isolated/'jobs'/job['id']/'input.txt').exists()
