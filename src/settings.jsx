import React, {useEffect,useState} from 'react';
import { Settings2, ArrowRight, CircleCheck, Loader2, ShieldCheck, Folder, PlugZap, ChevronDown, ExternalLink } from 'lucide-react';
import {api,send} from './api';
import AppearanceSettings from './appearance';

const presets=[
  {id:'openai',name:'OpenAI',protocol:'openai',base:'https://api.openai.com/v1',hint:'填写你账号可用的模型 ID'},
  {id:'deepseek',name:'DeepSeek',protocol:'compatible',base:'https://api.deepseek.com',hint:'例如 deepseek-chat'},
  {id:'qwen',name:'通义千问',protocol:'compatible',base:'https://dashscope.aliyuncs.com/compatible-mode/v1',hint:'例如 qwen-plus'},
  {id:'moonshot',name:'Kimi / Moonshot',protocol:'compatible',base:'https://api.moonshot.cn/v1',hint:'填写控制台中的模型 ID'},
  {id:'anthropic',name:'Claude',protocol:'anthropic',base:'https://api.anthropic.com/v1',hint:'填写你账号可用的 Claude 模型 ID'},
  {id:'gemini',name:'Gemini',protocol:'gemini',base:'https://generativelanguage.googleapis.com/v1beta',hint:'填写可用的 Gemini 模型 ID'},
  {id:'custom',name:'自定义 / 本机模型',protocol:'compatible',base:'http://127.0.0.1:11434/v1',hint:'Ollama 或任意 OpenAI 兼容模型'},
];
export default function Settings({config,health,onSaved,notify,appearance,onPreviewAppearance,onSaveAppearance,appearanceReady}) {
  const [form,setForm]=useState({...config,api_key:'',asr_api_key:''});
  const [preset,setPreset]=useState(presets.find(p=>p.base===config.base_url)?.id||'custom');
  const [busy,setBusy]=useState(false);
  const [testing,setTesting]=useState(false);
  const [asrTesting,setAsrTesting]=useState(false);
  const [asrMessage,setAsrMessage]=useState('');
  const [message,setMessage]=useState('');
  const [advanced,setAdvanced]=useState(false);
  const [error,setError]=useState('');
  const [localAsr,setLocalAsr]=useState(null);
  const [preparing,setPreparing]=useState(false);
  useEffect(()=>{
    let mounted=true;
    const refresh=()=>api('/asr/local').then(result=>{if(mounted)setLocalAsr(result);}).catch(e=>{if(mounted)setError(e.message);});
    refresh();
    const timer=setInterval(refresh,3000);
    return ()=>{mounted=false;clearInterval(timer);};
  },[]);
  const prepareLocal=async()=>{setPreparing(true);setError('');try{setLocalAsr(await send('/asr/local/prepare'));}catch(e){setError(e.message);}finally{setPreparing(false);}};
  const change=(name,value)=>{setForm(f=>({...f,[name]:value}));setMessage('');setAsrMessage('');setError('');};
  const chooseQwenAsr=()=>{
    setForm(f=>{const oldBase=f.asr_base_url.trim().replace(/\/$/,'').toLowerCase();
      const retain=oldBase==='https://dashscope.aliyuncs.com/api/v1'||oldBase==='https://{workspaceid}.cn-beijing.maas.aliyuncs.com/api/v1'||oldBase==='https://%7bworkspaceid%7d.cn-beijing.maas.aliyuncs.com/api/v1';
      return {...f,asr_engine:'api',asr_base_url:'https://dashscope.aliyuncs.com/api/v1',asr_model:'qwen-audio-3.0-asr-flash',asr_reuse_key:false,asr_api_key:retain?f.asr_api_key:'',has_asr_api_key:retain&&f.has_asr_api_key};});
    setMessage('');setAsrMessage('');setError('');
  };
  const choose=id=>{const p=presets.find(x=>x.id===id);setPreset(id);setForm(f=>({...f,provider:p.protocol,base_url:p.base,model:'',api_key:'',has_api_key:false,asr_reuse_key:false}));setMessage('');};
  const save=async e=>{e?.preventDefault();setBusy(true);setError('');try{const result=await send('/settings',form,'PUT');onSaved(result);setForm({...result,api_key:'',asr_api_key:''});setMessage('设置已保存到 F 盘。');return true;}catch(e){setError(e.message);return false;}finally{setBusy(false);}};
  const test=async()=>{setTesting(true);setError('');try{if(await save()){const result=await send('/settings/test');setMessage(result.message);}}catch(e){setError(e.message);}finally{setTesting(false);}};
  const testAsr=async()=>{setAsrTesting(true);setAsrMessage('');setError('');try{if(await save()){const result=await send('/settings/test-asr');setAsrMessage(`${result.message} 识别结果：${result.text}`);}}catch(e){setError(e.message);}finally{setAsrTesting(false);}};
  const current=presets.find(p=>p.id===preset);
  return <section className="page settings-page"><div className="page-heading"><div><h1>模型，由你选择<span className="heading-period">.</span></h1><p>连接熟悉的模型，让它按照你的方式读懂视频。</p></div><div className="page-heading-icon"><Settings2 size={28} strokeWidth={1.3}/></div></div>
    {appearanceReady&&<AppearanceSettings appearance={appearance} onPreview={onPreviewAppearance} onSave={onSaveAppearance}/>}
    <form onSubmit={save}>
      <section className="settings-section"><div className="settings-section-title"><span>01</span><div><h2>总结模型</h2><p>用于分段详解和最后的总体总结</p></div></div><div className="provider-options">{presets.map(p=><button type="button" className={preset===p.id?'chosen':''} key={p.id} onClick={()=>choose(p.id)}>{p.name}{preset===p.id && <CircleCheck size={15}/>}</button>)}</div>
        <div className="form-grid"><label>API 协议<select value={form.provider} onChange={e=>change('provider',e.target.value)}><option value="openai">OpenAI Chat Completions</option><option value="compatible">OpenAI 兼容（DeepSeek / 千问等）</option><option value="anthropic">Claude Messages</option><option value="gemini">Gemini Generate Content</option></select></label><label>模型名称<input required value={form.model} onChange={e=>change('model',e.target.value)} placeholder={current.hint}/></label><label className="full-width">API 基础 URL<input required value={form.base_url} onChange={e=>{change('base_url',e.target.value);change('has_api_key',false);change('asr_reuse_key',false)}} placeholder="https://…/v1"/><small>填写基础地址，不附加 /chat/completions；代理地址也可以在这里填写。</small></label><label className="full-width">API 密钥<div className="secret-field"><input type="password" autoComplete="new-password" value={form.api_key} onChange={e=>change('api_key',e.target.value)} placeholder={form.has_api_key?'已加密保存 · 留空保留原密钥':'在此粘贴 API 密钥；本机模型可留空'}/>{form.has_api_key && <ShieldCheck size={18}/>}</div><small>密钥由 Windows 加密后存入 F 盘，不会回传到页面。更换接口地址后需重新填写密钥。</small></label></div>
      </section>
      <section className="settings-section"><div className="settings-section-title"><span>02</span><div><h2>语音转写</h2><p>仅在没有字幕、或上传音视频时使用</p></div></div>
        <div className="provider-options" aria-label="语音转写方式"><button type="button" className={form.asr_engine==='local'?'chosen':''} onClick={()=>change('asr_engine','local')}>本地转写{form.asr_engine==='local'&&<CircleCheck size={15}/>}</button><button type="button" className={form.asr_engine!=='local'?'chosen':''} onClick={()=>change('asr_engine','api')}>API 转写{form.asr_engine!=='local'&&<CircleCheck size={15}/>}</button></div>
        {form.asr_engine==='local'?<>
          <div className="inline-note">音频由电脑本地识别，无需转写密钥。生成的文字仍会发送给上方配置的总结模型。</div>
          <div className="storage-panel"><Folder size={23}/><div><strong>Whisper small · 多语言 · CPU</strong><code>{localAsr?.path||'F 盘 / data / models / faster-whisper-small'}</code><p>自动识别中文、英文等语言，保留逐句时间。模型约 486 MB；运行速度取决于电脑性能。</p><p role="status">{localAsr?.ready?'模型已就绪，可离线转写音频。':localAsr?.state==='downloading'?'正在下载模型，请保持映记后台运行…':localAsr?.error||'首次使用请下载模型；模型和下载缓存均保存到 F 盘。'}</p>{localAsr&&!localAsr.ready&&<button type="button" className="button secondary" onClick={prepareLocal} disabled={preparing||localAsr.state==='downloading'}>{preparing||localAsr.state==='downloading'?<Loader2 size={16} className="spin"/>:<ArrowRight size={16}/>}下载本地模型</button>}</div><span className={'status-badge '+(localAsr?.ready?'completed':'needs_setup')}>{localAsr?.ready?'已就绪':'准备模型'}</span></div>
          <p className="source-note">完整音轨和每个已完成的转写段都会保留，重试时继续使用。自动识别可能听错人名和数字，请结合原片核对。切换方式后点击“保存设置”。</p>
        </>:<><div className="provider-options"><button type="button" onClick={chooseQwenAsr} disabled={busy||testing||asrTesting}>千问北京 · 音频直传</button></div><div className="inline-note">支持千问音频直传，或兼容 OpenAI Audio Transcriptions 的服务。千问预设会将音频发到北京官方接口，无需公网存储；请使用北京地域密钥。filetrans、实时模型和聊天模型不能混用。</div><div className="form-grid"><label>转写 API 基础 URL<input value={form.asr_base_url} onChange={e=>{change('asr_base_url',e.target.value);change('has_asr_api_key',false);change('asr_reuse_key',false)}}/><small>地址不能含 {'{WorkspaceId}'} 等文档占位符。千问可点击上方预设自动填写。</small></label><label>转写模型名称<input value={form.asr_model} onChange={e=>change('asr_model',e.target.value)} placeholder="whisper-1 / qwen-audio-3.0-asr-flash"/></label><label className="full-width">转写 API 密钥<input type="password" autoComplete="new-password" disabled={form.asr_reuse_key} value={form.asr_api_key} onChange={e=>change('asr_api_key',e.target.value)} placeholder={form.has_asr_api_key?'已加密保存 · 留空保留原密钥':'填写提供语音识别服务的 API 密钥'}/></label></div><label className="checkbox-label"><input type="checkbox" checked={form.asr_reuse_key} onChange={e=>change('asr_reuse_key',e.target.checked)}/>与总结接口使用相同密钥（基础 URL 必须相同）</label><p className="source-note">测试只提交应用自带的语音：“你好，这是一条语音识别连接测试。” 处理视频时会发送视频音轨；已完成的千问转写段保存在 F 盘，重试可以继续。</p><button type="button" className="button secondary" disabled={busy||testing||asrTesting} onClick={testAsr}>{asrTesting?<Loader2 size={17} className="spin"/>:<PlugZap size={17}/>}保存并测试语音</button>{asrMessage&&<div className="success-message" role="status"><CircleCheck size={17}/>{asrMessage}</div>}</>}
      </section>
      <section className="advanced-section"><button className="advanced-toggle" type="button" onClick={()=>setAdvanced(!advanced)}>分段与输出设置<ChevronDown size={17} className={advanced?'rotated':''}/></button>{advanced && <div className="form-grid advanced-content"><label>每段最长时长（秒）<input type="number" min="60" max="600" value={form.chunk_seconds} onChange={e=>change('chunk_seconds',Number(e.target.value))}/><small>默认 300 秒；字幕过长时会进一步拆分。</small></label><label>单次最大输出 tokens<input type="number" min="1000" max="32000" step="1000" value={form.max_output_tokens} onChange={e=>change('max_output_tokens',Number(e.target.value))}/><small>需符合模型支持范围；长输出可能增加 API 费用。</small></label><label className="checkbox-label"><input type="checkbox" checked={!!form.clear_api_key} onChange={e=>change('clear_api_key',e.target.checked)}/>保存时移除总结密钥</label><label className="checkbox-label"><input type="checkbox" checked={!!form.clear_asr_api_key} onChange={e=>change('clear_asr_api_key',e.target.checked)}/>保存时移除转写密钥</label></div>}</section>
      {error && <div className="form-error" role="alert">{error}</div>}{message && <div className="success-message" role="status"><CircleCheck size={17}/>{message}</div>}
      <div className="settings-actions"><span>云端 API 按厂商规则计费，连接测试会发起一次真实请求。</span><button type="button" className="button secondary" disabled={busy||testing||asrTesting} onClick={test}>{testing?<Loader2 size={17} className="spin"/>:<PlugZap size={17}/>}保存并测试总结</button><button className="button primary" disabled={busy||testing||asrTesting}>{busy?<Loader2 size={17} className="spin"/>:<CircleCheck size={17}/>}保存设置</button></div>
    </form>
    <div className="storage-panel"><Folder size={23}/><div><strong>本地数据目录</strong><code>{health?.storage||'F 盘 / video-notes / data'}</code><p>视频、字幕、数据库、导出笔记和缓存都保存在这里。解密密钥需要当前 Windows 账户。</p></div><span className="status-badge completed">F 盘</span></div>
    <p className="source-note">接口适配：<a href="https://api-docs.deepseek.com/" target="_blank" rel="noreferrer">DeepSeek</a> · <a href="https://help.aliyun.com/zh/model-studio/compatibility-of-openai-with-dashscope" target="_blank" rel="noreferrer">通义千问</a> · <a href="https://platform.claude.com/docs/en/api/http/messages/create" target="_blank" rel="noreferrer">Claude</a> · <a href="https://ai.google.dev/api/generate-content" target="_blank" rel="noreferrer">Gemini</a>。模型 ID 以各厂商控制台当前可用列表为准。<br/><a href="/docs" target="_blank" rel="noreferrer">查看本机 API 文档</a></p>
  </section>;
}
