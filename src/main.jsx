import React, { useState, useEffect, useRef } from 'react';
import { createRoot } from 'react-dom/client';
import { Plus, Library, Settings2, Smartphone, ArrowUpRight, ArrowRight, ArrowLeft, Search, Sparkles, Link2, FileText, Upload, CircleCheck, CircleAlert, ChevronRight, Play, X, Loader2, Folder, BookOpen, ShieldCheck, MoreHorizontal, Menu, Clock3, PanelLeftClose, Trash2 } from 'lucide-react';
import { api, send, active, stamp, statusText } from './api';
import Settings from './settings';
import Mobile from './mobile';
import Reader from './reader';
import Platforms from './platforms';
import Assistant from './assistant';
import KnowledgeLibrary from './library';
import ResizeHandle from './resize-handle';
import {defaults,themeStyle} from './appearance';
import './style.css';
import './readability.css';
import './connections.css';
import './workspace.css';
import './library.css';

const platforms = [{name:'哔哩哔哩', short:'bili', cls:'bili'}, {name:'抖音',short:'♪',cls:'douyin'}, {name:'YouTube',short:'▶',cls:'youtube'}, {name:'小红书',short:'小红书',cls:'xhs'}, {name:'TikTok',short:'♪',cls:'douyin'}];

function App() {
  const [view, setView] = useState('new');
  const [jobs, setJobs] = useState([]);
  const [selected, setSelected] = useState(null);
  const [job, setJob] = useState(null);
  const [config, setConfig] = useState(null);
  const [health, setHealth] = useState(null);
  const [folders,setFolders]=useState([]);
  const [trash,setTrash]=useState([]);
  const [sidebar, setSidebar] = useState(false);
  const [toast, setToast] = useState('');
  const [connectionError, setConnectionError] = useState('');
  const [appearance,setAppearance]=useState(defaults);
  const [appearanceReady,setAppearanceReady]=useState(false);
  const [assistantOpen,setAssistantOpen]=useState(false);
  const [assistantVideo,setAssistantVideo]=useState(true);
  const [viewport,setViewport]=useState(window.innerWidth);
  const saveQueue=useRef(Promise.resolve());
  const previewAppearance=patch=>setAppearance(current=>({...current,...patch}));
  const saveAppearance=patch=>{
    const request=saveQueue.current.catch(()=>{}).then(()=>send('/appearance',patch,'PATCH'));
    saveQueue.current=request;
    return request;
  };
  useEffect(()=>{const resize=()=>setViewport(window.innerWidth);window.addEventListener('resize',resize);return()=>window.removeEventListener('resize',resize);},[]);
  const notify = text => setToast(text);
  const refresh = async () => { try { const [notes,groups,deleted]=await Promise.all([api('/jobs'),api('/folders'),api('/trash')]);setJobs(notes);setFolders(groups);setTrash(deleted);setConnectionError(''); } catch (e) { setConnectionError(e.message); } };
  const refreshJob=async()=>{await refresh();if(selected)setJob(await api('/jobs/'+selected));};
  useEffect(() => {
    refresh();
    api('/settings').then(setConfig).catch(e => setConnectionError(e.message));
    api('/health').then(setHealth).catch(e => setConnectionError(e.message));
    api('/appearance').then(value=>{setAppearance(value);setAppearanceReady(true);}).catch(e=>notify(e.message));
    const timer = setInterval(refresh, 2500);
    return () => clearInterval(timer);
  }, []);
  useEffect(() => {
    if (!selected) return;
    let current = true;
    const update = () => api('/jobs/' + selected).then(j => { if (current) setJob(j); }).catch(e => { if (current) notify(e.message); });
    update();
    const timer = setInterval(update, 2000);
    return () => { current = false; clearInterval(timer); };
  }, [selected]);
  useEffect(() => { if (!toast) return; const t = setTimeout(() => setToast(''), 6500); return () => clearTimeout(t); }, [toast]);
  const navigate = name => { setView(name); setSidebar(false); window.scrollTo({top:0}); };
  const openJob = j => { setSelected(j.id); setJob(j); setAssistantVideo(true); navigate('reader'); };
  const ready = config?.model && (config.has_api_key || /^http:\/\/(127\.0\.0\.1|localhost)(:|\/)/.test(config.base_url));
  const assistantWidth=Math.min(appearance.assistant_width,Math.max(300,viewport-appearance.sidebar_width-500));
  const sidebarMax=Math.max(190,Math.min(330,viewport-(assistantOpen&&viewport>=1160?assistantWidth:0)-500));
  return <div className={`app-shell ${assistantOpen?'assistant-open':''}`} style={{...themeStyle(appearance),'--sidebar-width':`${Math.min(appearance.sidebar_width,sidebarMax)}px`,'--assistant-width':`${assistantWidth}px`,'--toc-width':`${appearance.toc_width}px`}}>
    {sidebar && <button className="sidebar-scrim" aria-label="关闭侧栏" onClick={() => setSidebar(false)}/>}
    <aside className={`sidebar ${sidebar ? 'visible' : ''}`}>
      <a className="brand" href="#" onClick={e => {e.preventDefault(); navigate('new');}}><img src="/icon.svg" alt=""/><span>映记<small>YINGJI</small></span></a>
      <button className="new-button" onClick={() => navigate('new')}><Plus size={18}/> 新建总结 <span>↗</span></button>
      <nav className="primary-nav" aria-label="主导航">
        <button className={view === 'library' || view === 'reader' ? 'selected' : ''} onClick={() => navigate('library')}><Library size={19}/>我的知识库<span className="nav-count">{jobs.filter(j=>j.status==='completed').length}</span></button>
        <button className={view==='trash'?'selected':''} onClick={()=>navigate('trash')}><Trash2 size={19}/>回收站{trash.length>0&&<span className="nav-count">{trash.length}</span>}</button>
        <button className={view === 'mobile' ? 'selected' : ''} onClick={() => navigate('mobile')}><Smartphone size={19}/>手机投递</button>
        <button className={view === 'platforms' ? 'selected' : ''} onClick={() => navigate('platforms')}><ShieldCheck size={19}/>平台登录</button>
        <button className={assistantOpen?'selected':''} onClick={()=>{setAssistantOpen(!assistantOpen);setSidebar(false);}}><Sparkles size={19}/>AI 问答助手</button>
        <button className={view === 'settings' ? 'selected' : ''} onClick={() => navigate('settings')}><Settings2 size={19}/>模型设置{!ready && <span className="config-dot"/>}</button>
      </nav>
      <div className="recent-label"><span>最近记录</span><span>{jobs.length ? jobs.length : '—'}</span></div>
      <div className="recent-list">{jobs.slice(0, 8).map(j => <button className={view === 'reader' && selected === j.id ? 'current' : ''} key={j.id} onClick={() => openJob(j)}><FileText size={16}/><span>{j.title}</span>{active(j) && <i className="pulse-dot"/>}</button>)}{!jobs.length && <p className="recent-empty">你的第一份视频笔记<br/>会出现在这里。</p>}</div>
      <div className="sidebar-bottom"><div className="local-status"><i/><span>本地工作空间</span><ShieldCheck size={15}/></div><p>笔记和数据存储于 F 盘</p><button onClick={() => navigate('settings')}>v1.0 · 模型由你选择 <ArrowUpRight size={13}/></button></div>
    </aside>
    {appearanceReady&&<ResizeHandle className="sidebar-resizer" label="调整导航栏宽度" value={Math.min(appearance.sidebar_width,sidebarMax)} min={190} max={sidebarMax} onChange={n=>previewAppearance({sidebar_width:n})} onCommit={n=>saveAppearance({sidebar_width:n}).catch(e=>notify(e.message))}/>}
    <div className="workspace">
      <header className="topbar"><div><button className="icon-button mobile-menu" aria-label="打开侧栏" onClick={() => setSidebar(true)}><Menu size={20}/></button><span>工作空间</span><ChevronRight size={14}/><strong>{{new:'新建总结', library:'我的知识库', trash:'回收站', reader:'视频笔记', settings:'模型设置', mobile:'手机投递', platforms:'平台登录'}[view]}</strong></div><div className="topbar-actions"><button className="assistant-toggle" aria-expanded={assistantOpen} onClick={()=>setAssistantOpen(!assistantOpen)}><Sparkles size={16}/><span>问问 AI</span></button><button className="model-indicator" onClick={() => navigate('settings')}><i className={ready ? 'on' : ''}/>{ready ? config.model : '配置你的模型'}<Settings2 size={14}/></button></div></header>
      {connectionError && <div className="connection-error" role="alert"><CircleAlert size={16}/>{connectionError}</div>}
      <main>
        {view === 'new' && <Composer ready={ready} onSettings={()=>navigate('settings')} onCreated={j=>{refresh();openJob(j);}} onMobile={()=>navigate('mobile')} notify={notify}/>}
        {(view === 'library'||view === 'trash') && <KnowledgeLibrary jobs={jobs} folders={folders} trash={trash} showTrash={view==='trash'} onOpen={openJob} onNew={()=>navigate('new')} onRefresh={refresh} notify={notify}/> }
        {view === 'reader' && job && <Reader job={job} config={config} folders={folders} onChanged={refreshJob} notify={notify} appearance={appearance} onPreview={previewAppearance} onSaveAppearance={saveAppearance} onAsk={()=>{setAssistantVideo(true);setAssistantOpen(true);}} onSettings={()=>navigate('settings')} onArchive={()=>{refresh();navigate('library');setSelected(null);}}/>}
        {view === 'settings' && config && <Settings config={config} health={health} onSaved={setConfig} notify={notify} appearance={appearance} onPreviewAppearance={previewAppearance} onSaveAppearance={saveAppearance} appearanceReady={appearanceReady}/>}
        {view === 'mobile' && <Mobile notify={notify} onCreated={j=>{refresh();openJob(j);}}/>}
        {view === 'platforms' && <Platforms notify={notify}/>}
      </main>
      <footer className="workspace-footer"><span>映记 · 让看过的，真正留下来</span><span>LOCAL FIRST <span className="footer-dot">·</span> YOUR MODELS, YOUR NOTES</span></footer>
    </div>
    {assistantOpen&&<>{appearanceReady&&<ResizeHandle className="assistant-resizer" label="调整 AI 助手宽度" direction={-1} value={assistantWidth} min={300} max={Math.max(300,Math.min(600,viewport-appearance.sidebar_width-500))} onChange={n=>previewAppearance({assistant_width:n})} onCommit={n=>saveAppearance({assistant_width:n}).catch(e=>notify(e.message))}/>}<Assistant job={view==='reader'?job:null} model={config?.model} appearance={appearance} onPreview={previewAppearance} onSave={saveAppearance} notify={notify} onClose={()=>setAssistantOpen(false)} video={assistantVideo} onModeChange={setAssistantVideo}/></>}
    {toast && <div className="toast" role="status"><CircleAlert size={18}/><span>{toast}</span><button aria-label="关闭提示" onClick={()=>setToast('')}><X size={16}/></button></div>}
  </div>;
}

function Composer({ready, onSettings, onCreated, onMobile, notify}) {
  const [mode, setMode] = useState('link');
  const [text, setText] = useState('');
  const [transcript, setTranscript] = useState('');
  const [title, setTitle] = useState('');
  const [file, setFile] = useState(null);
  const [busy, setBusy] = useState(false);
  const [parsed, setParsed] = useState(null);
  const [error, setError] = useState('');
  useEffect(()=>{
    setParsed(null);
    if (!text.trim()) return;
    let current=true;
    const timer=setTimeout(()=>send('/parse',{text}).then(r=>{if(current)setParsed(r)}).catch(()=>{}),400);
    return ()=>{current=false;clearTimeout(timer)};
  },[text]);
  const submit = async e => {
    e.preventDefault(); setError(''); setBusy(true);
    try {
      let j;
      if (mode==='upload') {
        if (!file) throw new Error('请先选择字幕或音视频文件。');
        const form = new FormData(); form.append('file',file); form.append('title',title || file.name); form.append('text',text);
        j=await api('/jobs/upload',{method:'POST',body:form});
      } else {
        if (mode==='text' && !transcript.trim()) throw new Error('请粘贴字幕或逐字稿。');
        if (mode==='link' && !text.trim()) throw new Error('请粘贴视频链接或整段分享文案。');
        j=await send('/jobs',{text,transcript:mode==='text'?transcript:'',title});
      }
      onCreated(j);
    } catch(e) { setError(e.message); } finally { setBusy(false); }
  };
  return <section className="page composer-page">
    <div className="intro"><h1>好视频，值得<span>细细读。</span></h1><p>放入一个链接，让每一段内容都有条理，让每一个观点都被记住。</p></div>
    <form className="composer" onSubmit={submit}>
      <div className="input-tabs" role="tablist" aria-label="输入方式">{[{id:'link',label:'视频链接',Icon:Link2},{id:'upload',label:'上传文件',Icon:Upload},{id:'text',label:'粘贴字幕',Icon:FileText}].map(({id,label,Icon})=><button key={id} type="button" role="tab" aria-selected={mode===id} className={mode===id?'active':''} onClick={()=>{setMode(id);setError('')}}><Icon size={17}/>{label}</button>)}</div>
      <div className="composer-body">
        {mode==='link' ? <><label className="input-label" htmlFor="share-text">视频播放链接 / 分享文案</label><textarea id="share-text" className="share-text" value={text} onChange={e=>setText(e.target.value)} maxLength={12000} placeholder={'粘贴视频链接，或从手机复制的整段分享文案…\n例如：https://www.bilibili.com/video/…'} rows={4}/><div className="input-hint">{parsed ? <><CircleCheck size={15}/><span>已识别 {parsed.platform} 链接</span></> : <><Link2 size={15}/><span>自动提取分享文案里的链接，不用手动清理多余文字</span></>}</div></> : <>
          <label className="input-label" htmlFor="input-title">笔记标题 <span>可选</span></label><input id="input-title" className="text-input" value={title} onChange={e=>setTitle(e.target.value)} maxLength={200} placeholder="给这份笔记起个名字"/>
          {mode==='upload' ? <label className={`upload-zone ${file?'has-file':''}`}><Upload size={30} strokeWidth={1.5}/><strong>{file ? file.name : '点击选择字幕或音视频'}</strong><span>{file ? `${(file.size / 1024 / 1024).toFixed(2)} MB · 点击更换` : 'SRT / VTT / TXT / JSON · MP4 / MP3 / M4A / WAV 等'}</span><small>字幕最多 12 MB · 音视频最多 1 GB / 6 小时</small><input type="file" aria-label="选择字幕或音视频" accept=".srt,.vtt,.txt,.json,.mp4,.mov,.mkv,.webm,.m4a,.mp3,.wav,.aac,.flac,.ogg" onChange={e=>setFile(e.target.files[0]||null)}/></label> : <textarea aria-label="字幕内容" className="share-text transcript-input" rows={7} value={transcript} onChange={e=>setTranscript(e.target.value)} maxLength={2000000} placeholder="粘贴 SRT / VTT 字幕或纯文本逐字稿。有时间码会保留；纯文字不会虚构时间。"/>}
          <label className="input-label optional-link" htmlFor="source-url">原视频分享链接 <span>可选，便于回看</span></label><input id="source-url" className="text-input" value={text} onChange={e=>setText(e.target.value)} placeholder="https://…"/>
        </>}
        {error && <div className="form-error" role="alert"><CircleAlert size={17}/>{error}</div>}
      </div>
      <div className="composer-actions"><div><span className="depth-mark"><BookOpen size={16}/>详细总结</span><span className="action-caption">逐段讲解 + 总体总结</span></div><button className="button primary submit-button" disabled={busy}>{busy ? <Loader2 className="spin" size={18}/> : <Sparkles size={18}/>} {busy ? '正在提交…' : '开始总结'}<ArrowRight size={17}/></button></div>
    </form>
    <div className="platform-row"><span>连接你的视频世界</span><div>{platforms.map(p=><span className="platform" key={p.name}><b className={p.cls}>{p.short}</b>{p.name}</span>)}</div></div>
    {!ready && <div className="setup-notice"><div className="notice-icon"><Settings2 size={20}/></div><div><strong>第一次使用？连接你习惯的模型。</strong><p>支持 OpenAI、DeepSeek、通义千问、Claude、Gemini 及兼容接口。</p></div><button onClick={onSettings}>前往设置<ArrowUpRight size={17}/></button></div>}
    <section className="workflow"><div className="section-title"><h2>不止是摘要，更是读懂。</h2><span>从一条链接到一份完整笔记</span></div><div className="workflow-grid"><div><span className="step-number">01</span><h3>交给映记<ArrowRight size={18}/></h3><p>复制播放链接或整段分享文案。<br/>跨平台内容，统一收进来。</p></div><div><span className="step-number">02</span><h3>沿着时间，逐段讲清<ArrowRight size={18}/></h3><p>保留论点、例子和推导过程。<br/>长视频分块读，不遗漏后半段。</p></div><div><span className="step-number">03</span><h3>连成自己的知识<BookOpen size={18}/></h3><p>串联主线，形成总体总结。<br/>随时回看，也能导出 Markdown。</p></div></div></section>
    <button className="mobile-banner" onClick={onMobile}><span className="phone-line"><Smartphone size={26} strokeWidth={1.4}/></span><div><strong>在手机上刷到好内容？</strong><p>复制分享文案，通过文案接力或局域网投递到电脑。无需知道视频域名。</p></div><span>连接手机<ArrowUpRight size={17}/></span></button>
    <p className="source-note">优先读取字幕，无字幕时调用你配置的语音转写。平台登录与访问限制可能影响自动读取；可用本地文件补充。<br/>选择云端模型时，字幕或音频会发送给对应 API 厂商；应用本身在本机运行。</p>
  </section>;
}

createRoot(document.getElementById('root')).render(<App/>);
