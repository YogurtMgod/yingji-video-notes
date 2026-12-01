import asyncio
import json
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal
from uuid import UUID
from urllib.parse import urlsplit

import imageio_ffmpeg
import yt_dlp.version
from fastapi import FastAPI, UploadFile, File, Form, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from starlette.middleware.trustedhost import TrustedHostMiddleware

from . import storage, pipeline, mobile, local_asr, assistant, appearance, library, reprocessing
from .exports import markdown
from .providers import validate_base, validate_asr, transcribe_audio, call_model, ProviderError
from .transcript import extract_url, plain_text
from .browser_sessions import sessions, platform_slug


@asynccontextmanager
async def lifespan(app):
    storage.initialize()
    pipeline.recover_interrupted()
    yield
    with pipeline.EVENT_LOCK:
        for event in pipeline.EVENTS.values():
            event.set()
    mobile.disable()
    sessions.shutdown()


app = FastAPI(title='映记本地 API', description='仅监听本机。视频分享链接、字幕导入、任务状态、模型设置与笔记导出。', version='1.0.0', lifespan=lifespan, docs_url=None, redoc_url=None)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=['127.0.0.1', 'localhost', '[::1]', 'testserver'])


@app.middleware('http')
async def local_origin(request: Request, call_next):
    origin = request.headers.get('origin')
    permitted_origins = {str(request.base_url).rstrip('/'), 'http://127.0.0.1:5173', 'http://localhost:5173'}
    if request.url.path.startswith('/api/') and origin and origin not in permitted_origins:
        return JSONResponse({'detail': '拒绝来自其他网页的访问。'}, status_code=403)
    length = request.headers.get('content-length')
    if length:
        try:
            cap = 1024 * 1024 * 1024 + 1024 * 1024 if request.url.path == '/api/jobs/upload' else 8 * 1024 * 1024
            if int(length) > cap:
                return JSONResponse({'detail': '请求过大；音视频上限 1 GB，文字上限 200 万字。'}, status_code=413)
        except ValueError:
            return JSONResponse({'detail': '请求长度无效。'}, status_code=400)
    response = await call_next(request)
    response.headers['Cache-Control'] = 'no-store'
    response.headers['X-Content-Type-Options'] = 'nosniff'
    response.headers['Referrer-Policy'] = 'no-referrer'
    response.headers['Content-Security-Policy'] = "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; base-uri 'self'; form-action 'self'"
    return response


@app.exception_handler(ValueError)
async def value_error(_, exc):
    return JSONResponse({'detail': str(exc)}, status_code=400)


@app.get('/api/health')
def health():
    return {'app': 'yingji', 'version': '1.0.0', 'storage': str(storage.DATA), 'downloader': yt_dlp.version.__version__, 'ffmpeg': Path(imageio_ffmpeg.get_ffmpeg_exe()).exists()}


@app.get('/docs', response_class=HTMLResponse)
def documentation():
    return (storage.ROOT / 'api-docs.html').read_text('utf-8')


@app.get('/api/settings')
def read_settings():
    return storage.settings(public=True)


class AppearanceConfig(BaseModel):
    accent: str | None = Field(default=None, pattern=r'^#[0-9a-fA-F]{6}$')
    background: Literal['sage', 'paper', 'mist', 'rose'] | None = None
    sidebar_width: int | None = Field(default=None, ge=190, le=330)
    assistant_width: int | None = Field(default=None, ge=300, le=600)
    toc_width: int | None = Field(default=None, ge=150, le=300)
    composer_height: int | None = Field(default=None, ge=88, le=260)


@app.get('/api/appearance')
def read_appearance():
    return appearance.read()


@app.patch('/api/appearance')
def update_appearance(body: AppearanceConfig):
    return appearance.save(body.model_dump(exclude_none=True))


class AssistantQuestion(BaseModel):
    question: str = Field(min_length=1, max_length=4000)
    request_id: UUID
    job_id: str | None = Field(default=None, pattern=r'^[a-f0-9]{32}$')


@app.get('/api/assistant')
def read_assistant(job_id: str | None = None):
    return assistant.history(find_job(job_id) if job_id else None)


@app.post('/api/assistant')
def ask_assistant(body: AssistantQuestion):
    return assistant.ask(body.question, str(body.request_id), find_job(body.job_id) if body.job_id else None)


class Config(BaseModel):
    provider: str = 'openai'
    base_url: str = Field(max_length=500)
    model: str = Field(default='', max_length=160)
    api_key: str = Field(default='', max_length=2000)
    max_output_tokens: int = Field(default=6000, ge=1000, le=32000)
    chunk_seconds: int = Field(default=300, ge=60, le=600)
    asr_base_url: str = Field(default='https://api.openai.com/v1', max_length=500)
    asr_model: str = Field(default='whisper-1', max_length=160)
    asr_api_key: str = Field(default='', max_length=2000)
    asr_reuse_key: bool = False
    asr_engine: Literal['api', 'local'] = 'api'
    clear_api_key: bool = False
    clear_asr_api_key: bool = False


@app.put('/api/settings')
def update_settings(config: Config):
    if config.provider not in ('openai', 'compatible', 'anthropic', 'gemini'):
        raise ValueError('不支持此 API 协议。')
    config.base_url = validate_base(config.base_url)
    if config.asr_engine == 'api':
        config.asr_base_url = validate_base(config.asr_base_url)
    validate_asr(config.model_dump())
    if config.asr_engine == 'api' and config.asr_reuse_key and config.asr_base_url != config.base_url:
        raise ValueError('只有转写与总结使用相同基础 URL 时才能复用密钥；不同厂商请分别填写。')
    return storage.save_settings(config.model_dump())


@app.post('/api/settings/test')
def test_settings():
    call_model(storage.settings(), '只回复“连接成功”。', '测试连接。', max_tokens=1000)
    return {'ok': True, 'message': '总结模型连接成功；语音转写请单独测试。'}


@app.post('/api/settings/test-asr')
def test_asr_settings():
    config = storage.settings()
    if config.get('asr_engine') == 'local':
        raise ValueError('请先选择并保存 API 转写设置。')
    cues, _ = transcribe_audio(storage.ROOT / 'public' / 'asr-test.wav', config, 0, use_cache=False)
    text = ''.join(cue['text'] for cue in cues).strip()
    if not text:
        raise ProviderError('转写接口返回空文字，测试未通过。')
    return {'ok': True, 'model': config['asr_model'], 'text': text,
            'message': '语音转写连接成功，已识别应用自带的测试语音。'}


@app.get('/api/asr/local')
def local_asr_status():
    return local_asr.status()


@app.post('/api/asr/local/prepare')
def local_asr_prepare():
    return local_asr.prepare()


class NewJob(BaseModel):
    text: str = Field(default='', max_length=12000)
    transcript: str = Field(default='', max_length=2000000)
    title: str = Field(default='', max_length=200)


@app.post('/api/parse')
def parse_url(body: NewJob):
    url, platform = extract_url(body.text)
    return {'url': url, 'platform': platform}


@app.post('/api/jobs', status_code=201)
def create_job(body: NewJob):
    return pipeline.create_job(**body.model_dump())


@app.post('/api/jobs/upload', status_code=201)
async def upload_job(file: UploadFile = File(...), title: str = Form(''), text: str = Form('')):
    extension = Path(file.filename or '').suffix.lower()
    if extension not in ('.srt', '.vtt', '.txt', '.json', '.mp4', '.mov', '.mkv', '.webm', '.m4a', '.mp3', '.wav', '.aac', '.flac', '.ogg'):
        raise ValueError('不支持此格式，请上传字幕或常用音视频文件。')
    if len(title) > 200 or len(text) > 12000:
        raise ValueError('标题或分享文案过长。')
    if text.strip():
        extract_url(text)
    destination = storage.DATA / 'jobs' / ('upload-' + uuid.uuid4().hex)
    destination.mkdir()
    path = destination / ('input' + extension)
    size, cap = 0, (12 * 1024 * 1024 if extension in ('.srt', '.vtt', '.txt', '.json') else 1024 * 1024 * 1024)
    try:
        with path.open('wb') as output:
            while block := await file.read(1024 * 1024):
                size += len(block)
                if size > cap:
                    raise ValueError('文件过大：字幕上限 12 MB，音视频上限 1 GB。')
                output.write(block)
    finally:
        await file.close()
    if not size:
        raise ValueError('文件为空。')
    return pipeline.create_job(text=text, title=title or Path(file.filename or '本地文件').name[:200], upload=path)


@app.get('/api/jobs')
def all_jobs():
    return storage.list_jobs()


class FolderName(BaseModel):
    name: str = Field(min_length=1, max_length=40)


class FolderAssignment(BaseModel):
    folder_id: str | None = Field(default=None, pattern=r'^[a-f0-9]{32}$')


class NoteTitle(BaseModel):
    title: str = Field(min_length=1, max_length=200)


class PermanentDeletion(BaseModel):
    confirmation: str = Field(pattern=r'^[a-f0-9]{32}$')


@app.get('/api/folders')
def all_folders():
    return library.folders()


@app.post('/api/folders', status_code=201)
def create_folder(body: FolderName):
    return library.save_folder(body.name)


@app.patch('/api/folders/{folder_id}')
def rename_folder(folder_id: str, body: FolderName):
    return library.save_folder(body.name, folder_id)


@app.patch('/api/jobs/{job_id}/folder')
def move_job(job_id: str, body: FolderAssignment):
    return library.move(job_id, body.folder_id)


@app.patch('/api/jobs/{job_id}/title')
def rename_job(job_id: str, body: NoteTitle):
    return library.rename(job_id, body.title)


@app.get('/api/trash')
def trash_list():
    return storage.list_jobs(trashed=True)


@app.post('/api/jobs/{job_id}/trash')
def trash_job(job_id: str):
    return library.trash(job_id)


@app.post('/api/trash/{job_id}/restore')
def restore_job(job_id: str):
    return library.restore(job_id)


@app.delete('/api/trash/{job_id}')
def permanently_delete(job_id: str, body: PermanentDeletion):
    return library.purge(job_id, body.confirmation)


@app.post('/api/jobs/{job_id}/retranscribe')
def retranscribe_job(job_id: str):
    return reprocessing.start(job_id, lambda job: prepare_login_retry(job, ignore_transcript=True))


def find_job(job_id):
    if not job_id.isalnum() or len(job_id) != 32:
        raise HTTPException(404, '任务不存在')
    job = storage.get_job(job_id)
    if not job or job.get('trashed'):
        raise HTTPException(404, '任务不存在')
    return job


@app.get('/api/jobs/{job_id}')
def job_detail(job_id: str):
    job = find_job(job_id)
    job.pop('upload_path', None)
    job.pop('config_signature', None)
    return job


@app.post('/api/jobs/{job_id}/cancel')
def cancel_job(job_id: str):
    find_job(job_id)
    return {'requested': pipeline.cancel(job_id)}


@app.post('/api/jobs/{job_id}/retry')
def retry_job(job_id: str):
    job = find_job(job_id)
    if job['status'] not in pipeline.TERMINAL:
        raise ValueError('任务仍在处理，请等待取消生效后重试。')
    prepare_login_retry(job)
    pipeline.start(job)
    return job


def prepare_login_retry(job, require_session=False, ignore_transcript=False):
    """A normal retry must reuse the platform login the user has already opened."""
    if job['source_kind'] != 'link':
        return
    if not ignore_transcript and (storage.DATA / 'jobs' / job['id'] / 'transcript.json').exists():
        return
    if pipeline.cached_audio(storage.DATA / 'jobs' / job['id'], job.get('duration')):
        return
    slug = platform_slug(job['platform'])
    state = next((p for p in sessions.status() if p['id'] == slug), {})
    requested = require_session or job.get('use_browser_session', False)
    available = state.get('opened') or state.get('saved_profile')
    if requested and not available:
        raise ValueError('未找到此平台的映记专用会话，请先点击“打开视频并登录”。日常浏览器里的登录状态不会自动导入。')
    if available:
        if not state.get('opened'):
            # Restore only our own existing profile. Never fall back silently to anonymous mode.
            sessions.open(slug, job['url'])
        job['use_browser_session'] = True


@app.post('/api/jobs/{job_id}/archive')
def archive_job(job_id: str):
    return library.trash(job_id)


@app.get('/api/platforms')
def platform_status():
    return sessions.status()


@app.post('/api/platforms/{platform}/open')
def platform_open(platform: str):
    return sessions.open(platform)


@app.post('/api/platforms/{platform}/close')
def platform_close(platform: str):
    return sessions.close(platform)


@app.post('/api/jobs/{job_id}/open-login')
def job_login(job_id: str):
    job = find_job(job_id)
    if job['source_kind'] != 'link':
        raise ValueError('仅视频链接任务需要平台登录。')
    if job['status'] not in pipeline.TERMINAL:
        raise ValueError('请等待当前任务结束或取消完成后，再连接登录窗口。')
    result = sessions.open(platform_slug(job['platform']), job['url'])
    with pipeline.EVENT_LOCK, storage.LOCK:
        job = library.idle_job(job_id)
        job['use_browser_session'] = True
        storage.save_job(job)
    return {**result, 'use_browser_session': True}


@app.post('/api/jobs/{job_id}/retry-login')
def retry_with_login(job_id: str):
    job = find_job(job_id)
    if job['source_kind'] != 'link' or job['status'] not in pipeline.TERMINAL:
        raise ValueError('请等待视频链接任务结束或取消完成后重试。')
    prepare_login_retry(job, require_session=True)
    pipeline.start(job)
    return job


@app.get('/api/jobs/{job_id}/browser-status')
def job_browser_status(job_id: str):
    job = find_job(job_id)
    if job['source_kind'] != 'link':
        raise ValueError('仅视频链接任务提供播放器检查。')
    from .media import resolve_short
    return sessions.inspect(job['platform'], resolve_short(job['url'], None))


@app.get('/api/jobs/{job_id}/transcript')
def transcript(job_id: str):
    with storage.LOCK:
        find_job(job_id)
        path = storage.DATA / 'jobs' / job_id / 'transcript.json'
        return {'text': plain_text(json.loads(path.read_text('utf-8'))) if path.exists() else '', 'available': path.exists()}


@app.get('/api/jobs/{job_id}/export')
def export_job(job_id: str, format: str = 'md'):
    with storage.LOCK:
        return export_response(job_id, format)


def export_response(job_id, format):
    job = job_detail(job_id)
    if format == 'json':
        return PlainTextResponse(json.dumps(job, ensure_ascii=False, indent=2), media_type='application/json', headers={'Content-Disposition': f'attachment; filename="yingji-{job_id[:8]}.json"'})
    if format != 'md':
        raise ValueError('导出格式须为 md 或 json。')
    path = storage.DATA / 'exports' / (job_id + '.md')
    path.write_text(markdown(job), 'utf-8')
    return PlainTextResponse(markdown(job), media_type='text/markdown', headers={'Content-Disposition': f'attachment; filename="yingji-{job_id[:8]}.md"'})


@app.post('/api/jobs/{job_id}/export-local')
def export_local(job_id: str):
    with storage.LOCK:
        job = job_detail(job_id)
        path = storage.DATA / 'exports' / (job_id + '.md')
        path.write_text(markdown(job), 'utf-8')
        return {'ok': True, 'path': str(path)}


@app.get('/api/mobile')
def mobile_status():
    return mobile.info()


@app.post('/api/mobile/diagnose')
def mobile_diagnose():
    return mobile.diagnose()


@app.post('/api/mobile/enable')
def mobile_enable():
    return mobile.enable()


@app.post('/api/mobile/disable')
def mobile_disable():
    return mobile.disable()


@app.get('/')
def index():
    return FileResponse(storage.ROOT / 'dist' / 'index.html')


@app.get('/icon.svg')
def icon():
    return FileResponse(storage.ROOT / 'public' / 'icon.svg')


if (storage.ROOT / 'dist' / 'assets').exists():
    app.mount('/assets', StaticFiles(directory=storage.ROOT / 'dist' / 'assets'), name='assets')
