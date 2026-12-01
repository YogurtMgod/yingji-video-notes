"""Exercise the upload, worker, retry and export with fixed model responses."""
import argparse
import json
import os
from pathlib import Path
import sys
import tempfile
import time
from unittest.mock import patch


def run(work_dir):
    work_dir.mkdir(parents=True, exist_ok=True)
    folder = Path(tempfile.mkdtemp(prefix='video-demo-', dir=work_dir))
    os.environ['YINGJI_DATA_DIR'] = str(folder)
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from fastapi.testclient import TestClient
    from backend.server import app

    def wait(client, identity, expected):
        for _ in range(150):
            detail = client.get(f'/api/jobs/{identity}').json()
            if detail['status'] == expected:
                return detail
            if detail['status'] in ('completed', 'needs_setup', 'error', 'cancelled'):
                raise AssertionError((expected, detail['status'], detail.get('error')))
            time.sleep(0.1)
        raise TimeoutError('任务未在预计时间内完成')

    section = {'title':'计算平均数', 'explanation':'先把 2 和 4 相加，再把和除以 2。',
               'points':['两个数的平均数等于和除以 2。'], 'examples':['(2 + 4) / 2 = 3']}
    final = {'overview':'用一组观测值演示算术平均数。', 'takeaways':['2 和 4 的均值是 3。'], 'limitations':[]}
    with TestClient(app) as client:
        def upload(name, content):
            response = client.post('/api/jobs/upload', files={'file':(name, content, 'text/plain')})
            response.raise_for_status()
            return response.json()['id']
        bad = upload('broken.srt', b'1\n00:xx --> 00:04\ninvalid')
        if '时间码' not in wait(client, bad, 'error')['error']:
            raise AssertionError('缺少可定位的字幕错误')
        note = upload('mean.srt', Path(__file__).with_name('mean.srt').read_bytes())
        wait(client, note, 'needs_setup')
        client.put('/api/settings', json={'provider':'compatible', 'base_url':'http://127.0.0.1',
                                        'model':'fixture-replay'}).raise_for_status()
        with patch('backend.pipeline.call_model', side_effect=[json.dumps(section), json.dumps(final)]) as model:
            client.post(f'/api/jobs/{note}/retry').raise_for_status()
            done = wait(client, note, 'completed')
            if model.call_count != 2 or len(done['sections']) != 1:
                raise AssertionError('固定样例的调用次数或分段数不符')
        response = client.get(f'/api/jobs/{note}/export')
        response.raise_for_status()
        if '2 和 4 的均值是 3' not in response.text:
            raise AssertionError('导出文件缺少样例结论')
        result = folder / 'demo-note.md'
        result.write_bytes(response.content)
        print(json.dumps({'status':done['status'], 'model':'fixture-replay', 'sections':len(done['sections']),
                          'calls':model.call_count, 'export':str(result)}, ensure_ascii=False))


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--work-dir', type=Path, required=True)
    run(parser.parse_args().work_dir.resolve())
