import React, {useEffect,useRef,useState} from 'react';
import {Sparkles, X, Send, Loader2, BookOpen, MessageCircle, Copy} from 'lucide-react';
import {api,send} from './api';
import ResizeHandle from './resize-handle';

function Answer({text}) {
  return <div className="answer-text">{text.split('\n').map((line,i)=><p key={i} className={/^#{1,4} /.test(line)?'answer-heading':''}>{line.replace(/^#{1,4} /,'').split(/(\*\*[^*]+\*\*)/g).map((part,n)=>part.startsWith('**')?<strong key={n}>{part.slice(2,-2)}</strong>:part)||' '}</p>)}</div>;
}

function Conversation({job,model,appearance,onPreview,onSave,notify}) {
  const [turns,setTurns]=useState([]),[draft,setDraft]=useState(''),[busy,setBusy]=useState(false),[loading,setLoading]=useState(true),[pending,setPending]=useState(false),[error,setError]=useState('');
  const alive=useRef(true),list=useRef(null),retry=useRef(null),composing=useRef(false),sending=useRef(false);
  const scope=job?.id;
  useEffect(()=>{alive.current=true;let timer;const load=()=>api('/assistant'+(scope?'?job_id='+scope:'')).then(data=>{if(!alive.current)return;setTurns(data.turns);setPending(data.pending);setLoading(false);if(data.pending)timer=setTimeout(load,2500);}).catch(e=>{if(alive.current){setError(e.message);setLoading(false);}});load();return()=>{alive.current=false;clearTimeout(timer);};},[scope]);
  useEffect(()=>{if(list.current)list.current.scrollTop=list.current.scrollHeight;},[turns.length,busy]);
  const submit=async e=>{e?.preventDefault();const question=draft.trim();if(!question||busy||loading||pending||sending.current)return;sending.current=true;setBusy(true);setError('');const request=retry.current?.question===question?retry.current:{question,request_id:crypto.randomUUID(),job_id:scope||null};retry.current=request;
    try{const data=await send('/assistant',request);if(alive.current){setTurns(data.turns);setDraft('');retry.current=null;}}
    catch(e){if(alive.current)setError(e.message);}finally{sending.current=false;if(alive.current)setBusy(false);}};
  const copy=async text=>{try{await navigator.clipboard.writeText(text);notify('回答已复制。');}catch{notify('复制失败，请选中文字复制。');}};
  const suggestions=job?['用一个生活中的例子解释这条视频的核心观点。','哪些建议有前提或局限？','把视频内容整理成一份可执行清单。']:['帮我把一个复杂问题拆成几个小问题。','怎样把视频笔记变成有效的学习计划？'];
  return <><div className="assistant-context"><BookOpen size={16}/><div><strong>{job?'正在参考这条视频':'通用问答'}</strong><p title={job?.title}>{job?.title||'不附加任何视频内容，可以自由提问。'}</p></div></div>
    <div className="chat-history" ref={list} aria-label="问答记录" aria-busy={busy||pending}>
      {loading?<p className="chat-status">正在读取对话…</p>:!turns.length&&<div className="assistant-welcome"><div className="assistant-orb"><Sparkles size={25}/></div><h3>{job?'从看懂，到想明白':'一起把问题想清楚'}</h3><p>{job?'解释难点、追问依据，或把观点变成行动。':'直接使用你已配置的总结模型，无需另填密钥。'}</p><div className="suggested-questions">{suggestions.map(text=><button key={text} onClick={()=>setDraft(text)}>{text}<span>↗</span></button>)}</div></div>}
      {turns.map(turn=><div className="chat-turn" key={turn.request_id}><div className="chat-question"><span>你</span><p>{turn.question}</p></div><div className="chat-answer"><div className="answer-meta"><Sparkles size={14}/><strong>映记助手</strong><button className="icon-button" aria-label="复制这条回答" title="复制回答" onClick={()=>copy(turn.answer)}><Copy size={13}/></button></div><Answer text={turn.answer}/><div className="answer-source">{turn.context_note} · {turn.model}</div></div></div>)}
      {(busy||pending)&&<div className="chat-pending" role="status"><Loader2 size={16} className="spin"/>{busy?'正在整理回答，请稍候…':'正在完成上次的提问…'}</div>}
    </div>
    <ResizeHandle label="调整问答输入区高度" horizontal direction={-1} value={appearance.composer_height} min={88} max={260} onChange={n=>onPreview({composer_height:n})} onCommit={n=>onSave({composer_height:n}).catch(e=>notify(e.message))}/>
    <form className="chat-compose" onSubmit={submit}>{error&&<p className="chat-error" role="alert">{error} 输入内容已保留。</p>}<textarea aria-label="向 AI 助手提问" placeholder={job?'围绕这条视频继续问…':'输入你的问题…'} value={draft} maxLength={4000} style={{height:appearance.composer_height}} disabled={loading||busy||pending} onChange={e=>setDraft(e.target.value)} onCompositionStart={()=>{composing.current=true;}} onCompositionEnd={()=>{composing.current=false;}} onKeyDown={e=>{if(e.key==='Enter'&&!e.shiftKey&&!e.nativeEvent.isComposing&&!composing.current&&e.keyCode!==229){e.preventDefault();submit();}}}/><div className="chat-compose-actions"><small>Enter 发送 · Shift + Enter 换行</small><button className="button primary compact" disabled={!draft.trim()||busy||loading||pending}>{busy?<Loader2 size={15} className="spin"/>:<Send size={15}/>}发送</button></div><p className="chat-privacy">使用 {model||'总结模型'}；发送问题、最近对话{job?'及视频文字资料':''}。回答供参考，不会联网搜索。</p></form>
  </>;
}

export default function Assistant({job,model,appearance,onPreview,onSave,onClose,notify,video,onModeChange}) {
  const selected=video?job:null;
  return <aside className="assistant-panel" aria-label="AI 问答助手"><header className="assistant-header"><div><span className="assistant-mark"><Sparkles size={19}/></span><div><h2>AI 问答助手</h2><p>让理解再往前一步</p></div></div><button className="icon-button" aria-label="关闭 AI 助手" onClick={onClose}><X size={18}/></button></header><div className="assistant-modes"><button disabled={!job} className={selected?'active':''} aria-pressed={!!selected} onClick={()=>onModeChange(true)}><BookOpen size={14}/>当前视频</button><button className={!selected?'active':''} aria-pressed={!selected} onClick={()=>onModeChange(false)}><MessageCircle size={14}/>通用问答</button></div><Conversation key={selected?.id||'general'} job={selected} model={model} appearance={appearance} onPreview={onPreview} onSave={onSave} notify={notify}/></aside>;
}
