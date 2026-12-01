"""Multilingual Whisper on CPU; weights and download state live in app data on F:."""
import importlib.util
import json
import os
import threading

from . import storage
from .providers import Cancelled, ProviderError, check_cancel

REPOSITORY = 'Systran/faster-whisper-small'
REVISION = '536b0662742c02347bc0e980a01041f333bce120'
FILES = ('config.json', 'model.bin', 'tokenizer.json', 'vocabulary.txt')
DOWNLOAD_LOCK = threading.Lock()
MODEL_LOCK = threading.Lock()
DOWNLOAD = {'state': 'missing', 'error': None}
_model = None
_model_path = None


def model_dir():
    return storage.DATA / 'models' / 'faster-whisper-small'


def model_ready():
    folder = model_dir()
    try:
        receipt = json.loads((folder / 'ready.json').read_text('utf-8'))
        return receipt['revision'] == REVISION and all(
            receipt['sizes'][name] > 0 and (folder / name).stat().st_size == receipt['sizes'][name]
            for name in FILES)
    except (OSError, ValueError, KeyError, TypeError):
        return False


def status():
    ready = model_ready()
    installed = importlib.util.find_spec('faster_whisper') is not None
    return {'ready': ready and installed, 'installed': installed,
            'state': 'ready' if ready and installed else DOWNLOAD['state'],
            'error': DOWNLOAD['error'], 'model': 'Whisper small · 多语言',
            'path': str(model_dir()), 'cache': str(storage.DATA / 'cache' / 'huggingface'),
            'device': 'CPU / int8', 'download_mb': 486}


def download_model():
    """Public model only. No account token or custom remote code is used."""
    from huggingface_hub import snapshot_download
    folder = model_dir()
    folder.mkdir(parents=True, exist_ok=True)
    snapshot_download(REPOSITORY, revision=REVISION, local_dir=str(folder),
                      cache_dir=str(storage.DATA / 'cache' / 'huggingface' / 'hub'),
                      allow_patterns=list(FILES), token=False, max_workers=2)
    receipt = {'revision': REVISION, 'sizes': {name: (folder / name).stat().st_size for name in FILES}}
    if any(size <= 0 for size in receipt['sizes'].values()):
        raise ValueError('模型文件不完整。')
    pending = folder / 'ready.pending'
    pending.write_text(json.dumps(receipt), 'utf-8')
    pending.replace(folder / 'ready.json')


def prepare():
    with DOWNLOAD_LOCK:
        if status()['ready'] or DOWNLOAD['state'] == 'downloading':
            return status()
        if not status()['installed']:
            raise ValueError('本地识别依赖未安装，请按 README 在应用 F 盘独立环境安装 requirements.txt。')
        DOWNLOAD.update(state='downloading', error=None)

        def work():
            try:
                download_model()
                DOWNLOAD.update(state='ready', error=None)
            except Exception:
                DOWNLOAD.update(state='error', error='模型下载未完成，请检查网络与 F 盘空间后重试。已下载的部分保留在 F 盘。')
        threading.Thread(target=work, name='yingji-model-download', daemon=True).start()
    return status()


def transcribe(path, offset, event=None, progress=None):
    global _model, _model_path
    check_cancel(event)
    if not model_ready():
        raise ProviderError('请先在模型设置的“本地转写”中下载模型，再重试。')
    # A single CPU decoder avoids competing inference jobs and unbounded RAM use.
    with MODEL_LOCK:
        check_cancel(event)
        try:
            from faster_whisper import WhisperModel
            folder = str(model_dir())
            if _model is None or _model_path != folder:
                _model = WhisperModel(folder, device='cpu', compute_type='int8',
                                      cpu_threads=min(4, os.cpu_count() or 2), num_workers=1,
                                      local_files_only=True, download_root=folder)
                _model_path = folder
            check_cancel(event)
            segments, _ = _model.transcribe(str(path), beam_size=5, task='transcribe',
                                           vad_filter=True, condition_on_previous_text=False)
            cues = []
            for segment in segments:
                check_cancel(event)
                if segment.text.strip():
                    cues.append({'start': offset + float(segment.start),
                                 'end': offset + float(segment.end), 'text': segment.text.strip()})
                if progress:
                    progress(float(segment.end))
            check_cancel(event)
            return cues, False
        except (Cancelled, ProviderError):
            raise
        except ImportError:
            raise ProviderError('本地识别依赖不可用，请检查 F 盘应用的 requirements.txt 安装。') from None
        except Exception:
            raise ProviderError('本地语音识别失败，请确认音轨有效、内存足够及 F 盘模型文件完整后重试。') from None
