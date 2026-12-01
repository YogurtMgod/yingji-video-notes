import json
import threading
import wave
from backend import storage, pipeline
from backend.providers import ProviderError
from backend.media import audio_clips


def fake_config(monkeypatch):
    monkeypatch.setattr(storage,'settings',lambda **kw:{**storage.DEFAULTS,'model':'test-model','api_key':'unit-test-only'})


def response(config,system,prompt,event=None,**kwargs):
    if '下面是第' in prompt:
        return json.dumps({'title':'测试分段','explanation':'测试解释，非真实模型输出。','points':['要点'],'examples':[]},ensure_ascii=False)
    return json.dumps({'overview':'这是测试汇总。','takeaways':['收获'],'limitations':[]},ensure_ascii=False)


def test_full_pipeline_and_exports(isolated,monkeypatch):
    fake_config(monkeypatch)
    prompts=[]
    def fake_call(*args,**kw):
        prompts.append(args[2]);return response(*args,**kw)
    monkeypatch.setattr(pipeline,'call_model',fake_call)
    text='\n'.join('段落'+str(i)+'内容'*1800 for i in range(10))
    job=pipeline.create_job(transcript=text,title='测试',enqueue=False)
    pipeline.process(job,threading.Event())
    saved=storage.get_job(job['id'])
    assert saved['status']=='completed'
    assert len(saved['sections'])==5
    assert len(prompts)==6
    assert (isolated/'exports'/(job['id']+'.md')).exists()
    assert all(s['start'] is None for s in saved['sections'])
    assert '总体总结' in (isolated/'exports'/(job['id']+'.md')).read_text('utf-8')


def test_failure_preserves_transcript_and_retry_resumes(isolated,monkeypatch):
    fake_config(monkeypatch)
    counter={'n':0}
    def failure(*args,**kwargs):
        counter['n']+=1
        if counter['n']==2:raise ProviderError('测试连接失败')
        return response(*args,**kwargs)
    monkeypatch.setattr(pipeline,'call_model',failure)
    job=pipeline.create_job(transcript='字'*16000,enqueue=False)
    pipeline.process(job,threading.Event())
    saved=storage.get_job(job['id'])
    assert saved['status']=='error'
    assert len(saved['sections'])==1
    assert (isolated/'jobs'/job['id']/'transcript.json').exists()
    counter['n']=0
    monkeypatch.setattr(pipeline,'call_model',response)
    pipeline.process(saved,threading.Event())
    assert storage.get_job(job['id'])['status']=='completed'
    assert len(storage.get_job(job['id'])['sections'])==3


def test_no_key_saves_source_instead_of_fabricating(isolated,monkeypatch):
    monkeypatch.setattr(storage,'settings',lambda:{**storage.DEFAULTS})
    job=pipeline.create_job(transcript='这里是真实输入。',enqueue=False)
    pipeline.process(job,threading.Event())
    saved=storage.get_job(job['id'])
    assert saved['status']=='needs_setup'
    assert saved['summary'] is None
    assert (isolated/'jobs'/job['id']/'transcript.json').exists()


def test_cancel_before_model_request(isolated,monkeypatch):
    event=threading.Event();event.set()
    job=pipeline.create_job(transcript='文字',enqueue=False)
    pipeline.process(job,event)
    assert storage.get_job(job['id'])['status']=='cancelled'


def test_actual_ffmpeg_audio_split(isolated):
    sample=isolated/'sample.wav'
    with wave.open(str(sample),'wb') as file:
        file.setnchannels(1);file.setsampwidth(2);file.setframerate(16000);file.writeframes(b'\0\0'*16000)
    clips=audio_clips(sample,isolated,threading.Event())
    assert len(clips)==1
    with wave.open(str(clips[0]),'rb') as file:
        assert file.getframerate()==16000
        assert file.getnframes()==16000
