import json
import threading
from http.server import ThreadingHTTPServer
import httpx
from backend import mobile, pipeline


def test_mobile_inbox_only_accepts_paired_link(isolated,monkeypatch):
    monkeypatch.setattr(mobile,'PAIR_CODE','00001234')
    monkeypatch.setattr(pipeline,'start',lambda job:None)
    mobile.FAILED.clear()
    server=ThreadingHTTPServer(('127.0.0.1',0),mobile.InboxHandler)
    thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
    url='http://127.0.0.1:'+str(server.server_port)
    try:
        with httpx.Client(base_url=url,trust_env=False) as client:
            assert client.get('/').status_code==200
            assert client.get('/api/settings').status_code==404
            assert client.post('/submit',json={'text':'https://youtu.be/abc'}).status_code==401
            assert client.post('/submit',headers={'X-Pair-Code':'00001234'},json={'text':'https://youtu.be/abc'}).status_code==200
            assert client.post('/submit',headers={'X-Pair-Code':'00001234'},json={'text':'http://127.0.0.1:8765/api/settings'}).status_code==400
    finally:
        server.shutdown();server.server_close()
