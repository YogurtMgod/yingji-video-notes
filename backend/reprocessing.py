"""Recognize into a separate revision; publish only after ASR and summary both succeed."""
import copy
import json
import re
import shutil
import threading
import uuid
from pathlib import Path

from . import storage, pipeline, library
from .providers import check_cancel, Cancelled, validate_asr


def write_json(path, value):
    pending = path.with_suffix('.pending')
    pending.write_text(json.dumps(value, ensure_ascii=False), 'utf-8')
    pending.replace(path)


class Revision:
    def __init__(self, job, config):
        self.original = copy.deepcopy(job)
        self.config = config  # In memory only. Never write provider credentials to revisions.
        self.id = uuid.uuid4().hex
        self.original_folder = storage.DATA / 'jobs' / job['id']
        self.base = self.original_folder / 'revisions' / self.id
        self.folder = self.base / 'current'
        self.previous = self.base / 'previous'
        self.folder.mkdir(parents=True)
        self.previous.mkdir()
        write_json(self.previous / 'job.json', job)
        for name in ('transcript.json', 'assistant.json'):
            source = self.original_folder / name
            if source.exists():
                shutil.copyfile(source, self.previous / name)
        export = storage.DATA / 'exports' / (job['id'] + '.md')
        if export.exists():
            shutil.copyfile(export, self.previous / 'note.md')
        else:
            from .exports import markdown
            (self.previous / 'note.md').write_text(markdown(job), 'utf-8')

    def save(self, working):
        write_json(self.folder / 'job.json', working)
        with storage.LOCK:
            live = storage.get_job(working['id'])
            # The previous result remains readable throughout processing.
            live.update({k: working[k] for k in ('status', 'stage', 'progress')})
            if working['status'] in pipeline.TERMINAL:
                live.update(status='summarizing', stage='正在校验重新识别结果')
            storage.save_job(live)

    def failed(self, message):
        with storage.LOCK:
            restored = copy.deepcopy(self.original)
            restored.update(reprocessing=False, reprocess_error=message, reprocess_run=None)
            storage.save_job(restored)

    def run(self, event):
        working = copy.deepcopy(self.original)
        working.update(sections=[], summary=None, warnings=[], error=None, config_signature=None)
        working.pop('reprocess_error', None)
        try:
            pipeline.process(working, event, self)
            check_cancel(event)
            if working['status'] != 'completed':
                self.failed(working.get('error') or '重新识别已取消，旧字幕和笔记仍保留。')
                return
            with storage.LOCK:
                check_cancel(event)
                # Journal marker allows startup recovery if the process exits mid-publication.
                (self.base / 'publishing').write_text('1', 'utf-8')
                for source, target in ((self.folder / 'transcript.json', self.original_folder / 'transcript.json'),
                                       (self.folder / 'note.md', storage.DATA / 'exports' / (working['id'] + '.md'))):
                    pending = target.with_suffix('.pending')
                    shutil.copyfile(source, pending)
                    pending.replace(target)
                working.update(reprocessing=False, reprocess_error=None, reprocess_run=None,
                               recognized_at=library.now(), last_revision=self.id,
                               revision_count=self.original.get('revision_count', 0) + 1,
                               asr_model=self.config['asr_model'] if self.config.get('asr_engine') != 'local' else 'Whisper small')
                storage.save_job(working)
        except Cancelled:
            self.failed('重新识别已取消，旧字幕和笔记仍保留。')
        except Exception:
            # Also repair partially replaced files using the persisted journal.
            recover(storage.get_job(working['id']), '重新识别未完成，已恢复旧字幕和笔记。')
        finally:
            with pipeline.EVENT_LOCK:
                pipeline.EVENTS.pop(working['id'], None)


def start(job_id, prepare=None):
    with pipeline.EVENT_LOCK, storage.LOCK:
        job = library.idle_job(job_id)
        if job['source_kind'] == 'text' or (job['source_kind'] == 'upload' and Path(job.get('upload_path', '')).suffix.lower() in ('.srt', '.vtt', '.txt', '.json')):
            raise ValueError('这份笔记只有文字或字幕，没有可重新识别的音频。请新建任务上传音视频。')
        if len(pipeline.EVENTS) >= 12:
            raise ValueError('队列已满，请稍后再试。')
        if not (storage.DATA / 'jobs' / job_id / 'transcript.json').exists():
            raise ValueError('这条视频尚未完成首次识别，请先使用“重试”获取音频和字幕。')
        config = storage.settings()
        validate_asr(config)
        if prepare:
            prepare(job)
        revision = Revision(job, config)
        event = threading.Event()
        pipeline.EVENTS[job_id] = event
        job.update(reprocessing=True, reprocess_run=revision.id, reprocess_error=None,
                   status='queued', stage='等待重新识别 · 旧结果已保留', progress=0, error=None)
        storage.save_job(job)
    try:
        pipeline.POOL.submit(revision.run, event)
    except Exception:
        revision.failed('未能启动重新识别，旧结果仍保留。')
        with pipeline.EVENT_LOCK:
            pipeline.EVENTS.pop(job_id, None)
        raise ValueError('未能启动重新识别，请重启应用后再试。') from None
    return {'ok': True}


def recover(job, message='上次重新识别被中断，旧字幕和笔记仍保留。可再次点击“重新识别”。'):
    run_id = job.get('reprocess_run', '')
    if not re.fullmatch(r'[a-f0-9]{32}', run_id or ''):
        raise ValueError('重新识别的备份编号无效。')
    folder = storage.DATA / 'jobs' / job['id']
    base = folder / 'revisions' / run_id
    previous = base / 'previous'
    with storage.LOCK:
        if (base / 'publishing').exists():
            for source, target in ((previous / 'transcript.json', folder / 'transcript.json'),
                                   (previous / 'note.md', storage.DATA / 'exports' / (job['id'] + '.md'))):
                if source.exists():
                    shutil.copyfile(source, target)
        original = json.loads((previous / 'job.json').read_text('utf-8'))
        original.update(reprocessing=False, reprocess_run=None, reprocess_error=message)
        storage.save_job(original)
