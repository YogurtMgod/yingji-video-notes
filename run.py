"""Local-only default. Run through start.ps1 for a desktop app window."""
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
from backend.storage import DATA

if os.name == 'nt' and DATA.drive.upper() != 'F:' and not os.environ.get('YINGJI_DATA_DIR'):
    raise SystemExit('请在 F 盘运行，或显式设置 YINGJI_DATA_DIR 指定数据目录。')
for folder in ('temp', 'cache', 'logs'):
    (DATA / folder).mkdir(parents=True, exist_ok=True)
os.environ['TEMP'] = os.environ['TMP'] = str(DATA / 'temp')
os.environ['XDG_CACHE_HOME'] = str(DATA / 'cache')
sys.dont_write_bytecode = True
os.chdir(ROOT)

if __name__ == '__main__':
    import uvicorn
    uvicorn.run('backend.server:app', host='127.0.0.1', port=8765, access_log=False, log_level='warning')
