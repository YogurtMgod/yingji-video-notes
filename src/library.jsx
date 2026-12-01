import React, {useEffect, useRef, useState} from 'react';
import {Folder, FolderPlus, FileText, Search, Plus, Trash2, RotateCcw, ChevronRight, Pencil, X} from 'lucide-react';
import {send, active, stamp, statusText} from './api';

export function ConfirmDialog({title, children, onClose, onConfirm, busy, destructive=false, permanent=false, confirmText='确认'}) {
  const ref=useRef(null);
  const [typed,setTyped]=useState('');
  useEffect(()=>{ref.current.showModal();return()=>ref.current?.close();},[]);
  return <dialog ref={ref} className="note-dialog" aria-labelledby="note-dialog-title" onCancel={e=>{e.preventDefault();if(!busy)onClose();}}>
    <header><h2 id="note-dialog-title">{title}</h2><button className="icon-button" aria-label="关闭对话框" disabled={busy} onClick={onClose}><X size={18}/></button></header>
    <div className="note-dialog-body">{children}{permanent&&<label className="confirm-input">输入“永久删除”以确认<input autoComplete="off" className="text-input" value={typed} onChange={e=>setTyped(e.target.value)} placeholder="永久删除"/></label>}</div>
    <footer><button className="button secondary" disabled={busy} onClick={onClose}>取消</button><button className={`button ${destructive?'danger':'primary'}`} disabled={busy||(permanent&&typed!=='永久删除')} onClick={onConfirm}>{busy?'正在处理…':confirmText}</button></footer>
  </dialog>;
}

export function FolderPicker({job,folders,notify,onChanged}) {
  const [busy,setBusy]=useState(false);
  const move=async e=>{const folder_id=e.target.value||null;setBusy(true);try{await send(`/jobs/${job.id}/folder`,{folder_id},'PATCH');await onChanged?.(folder_id);notify('笔记分类已保存。');}catch(e){notify(e.message)}finally{setBusy(false)}};
  return <label className="folder-picker"><Folder size={15}/><select aria-label={`移动笔记到文件夹：${job.title}`} disabled={busy||active(job)} value={job.folder_id||''} onChange={move}><option value="">未分类</option>{folders.map(f=><option key={f.id} value={f.id}>{f.name}</option>)}</select></label>;
}

export function TitleEditor({job,notify,onChanged}) {
  const [editing,setEditing]=useState(false);
  const [title,setTitle]=useState(job.title);
  const [busy,setBusy]=useState(false);
  const save=async e=>{e.preventDefault();setBusy(true);try{const result=await send(`/jobs/${job.id}/title`,{title},'PATCH');await onChanged();setEditing(false);notify(result.export_updated?'标题已保存，之后重新识别也会保留。':'标题已保存；导出文件被占用，请关闭文件后重新导出。');}catch(e){notify(e.message)}finally{setBusy(false)}};
  return editing?<form className="title-edit-form" onSubmit={save}><label>修改笔记标题<input autoFocus aria-label="笔记新标题" className="text-input" value={title} maxLength={200} onChange={e=>setTitle(e.target.value)}/></label><small>{title.length}/200 · 手动标题不会被自动总结覆盖</small><div><button className="button secondary compact" type="button" disabled={busy} onClick={()=>setEditing(false)}>取消修改</button><button className="button primary compact" disabled={busy||active(job)||!title.trim()}>{busy?'正在保存…':'保存标题'}</button></div></form>:<div className="reader-heading"><h1 className="reader-title">{job.title}</h1><button className="button secondary compact title-edit-button" disabled={active(job)} onClick={()=>{setTitle(job.title);setEditing(true)}}><Pencil size={14}/>修改标题</button></div>;
}

export default function KnowledgeLibrary({jobs,folders,trash,showTrash,onOpen,onNew,onRefresh,notify}) {
  const [filter,setFilter]=useState('all');
  const [search,setSearch]=useState('');
  const [editing,setEditing]=useState(null);
  const [name,setName]=useState('');
  const [busy,setBusy]=useState(false);
  const [confirm,setConfirm]=useState(null);
  const selectedFolder=folders.find(f=>f.id===filter);
  const filtered=(showTrash?trash:jobs).filter(j=>(showTrash||filter==='all'||(filter==='none'?!j.folder_id:j.folder_id===filter))&&(j.title+' '+j.platform+' '+j.url).toLowerCase().includes(search.toLowerCase()));
  useEffect(()=>{setSearch('');setConfirm(null);setEditing(null);},[showTrash]);
  const saveFolder=async e=>{e.preventDefault();setBusy(true);try{const f=await send(editing.id?`/folders/${editing.id}`:'/folders',{name},editing.id?'PATCH':'POST');await onRefresh();setFilter(f.id);setEditing(null);notify('文件夹已保存。');}catch(e){notify(e.message)}finally{setBusy(false)}};
  const action=async(type,job)=>{setBusy(true);try{if(type==='restore')await send(`/trash/${job.id}/restore`);else if(type==='purge')await send(`/trash/${job.id}`,{confirmation:job.id},'DELETE');else await send(`/jobs/${job.id}/trash`);await onRefresh();setConfirm(null);notify(type==='restore'?'笔记已恢复到原文件夹。':type==='purge'?'笔记及其本地文件已永久删除。':'笔记已移入回收站，可以随时恢复。');}catch(e){notify(e.message)}finally{setBusy(false)}};
  return <section className="page library-page">
    <div className="page-heading"><div><h1>{showTrash?'回收站':'我的知识库'}<span className="heading-period">.</span></h1><p>{showTrash?'先留一份后悔的余地。恢复笔记，或确认后永久删除。':'给知识一个归处，想用的时候，随时找得到。'}</p></div>{!showTrash&&<button className="button primary" onClick={onNew}><Plus size={17}/>新建总结</button>}</div>
    {!showTrash&&<section className="folder-section" aria-label="知识文件夹"><div className="folder-section-heading"><span>知识文件夹</span><button className="text-button" onClick={()=>{setEditing({});setName('')}}><FolderPlus size={16}/>新建文件夹</button></div><div className="folder-filters"><button aria-pressed={filter==='all'} onClick={()=>setFilter('all')}><FileText size={17}/>全部笔记 <span>{jobs.length}</span></button><button aria-pressed={filter==='none'} onClick={()=>setFilter('none')}><Folder size={17}/>未分类 <span>{jobs.filter(j=>!j.folder_id).length}</span></button>{folders.map(f=><button key={f.id} aria-pressed={filter===f.id} title={f.name} onClick={()=>setFilter(f.id)}><Folder size={17}/><b>{f.name}</b><span>{jobs.filter(j=>j.folder_id===f.id).length}</span></button>)}</div>{selectedFolder&&<button className="text-button folder-rename" onClick={()=>{setEditing(selectedFolder);setName(selectedFolder.name)}}><Pencil size={13}/>重命名当前文件夹</button>}{editing&&<form className="folder-form" onSubmit={saveFolder}><label>{editing.id?'重命名文件夹':'新建文件夹'}<input autoFocus className="text-input" aria-label="文件夹名称" maxLength={40} value={name} onChange={e=>setName(e.target.value)} placeholder="例如：投资学习、生活技巧"/></label><button className="button primary compact" disabled={busy||!name.trim()}>保存文件夹</button><button type="button" className="button secondary compact" disabled={busy} onClick={()=>setEditing(null)}>取消</button></form>}</section>}
    {showTrash&&<p className="trash-explainer"><Trash2 size={17}/>回收站保留音频、字幕、笔记、旧版和问答记录，不会自动清空。以前归档的笔记也可以在这里恢复。</p>}
    <label className="searchbox"><Search size={18}/><input placeholder="搜索标题、平台或链接" value={search} onChange={e=>setSearch(e.target.value)}/></label>
    <div className="knowledge-list">{filtered.map(j=><article className="knowledge-row" key={j.id}><button className="knowledge-open" onClick={()=>!showTrash&&onOpen(j)} disabled={showTrash}><div className="file-symbol"><FileText size={21}/></div><div className="library-title"><h3>{j.title}</h3><p>{j.platform} · {new Date(j.created).toLocaleDateString('zh-CN')}{j.duration?` · ${stamp(j.duration)}`:''}</p>{showTrash&&<small>{j.deleted_at?`${new Date(j.deleted_at).toLocaleString('zh-CN')} 移入回收站`:'此前归档的笔记'}</small>}</div>{!showTrash&&<ChevronRight size={17}/>}</button><div className="knowledge-actions">{showTrash?<><button className="button secondary compact" disabled={busy} onClick={()=>action('restore',j)}><RotateCcw size={14}/>恢复</button><button className="text-button danger-text" disabled={busy} onClick={()=>setConfirm({type:'purge',job:j})}>永久删除</button></>:<><span className={`status-badge ${j.status}`}>{j.reprocessing?'重新识别中':statusText[j.status]}</span><FolderPicker job={j} folders={folders} notify={notify} onChanged={onRefresh}/><button className="icon-button" aria-label={`删除笔记：${j.title}`} title="移入回收站" disabled={active(j)||busy} onClick={()=>setConfirm({type:'trash',job:j})}><Trash2 size={16}/></button></>}</div></article>)}</div>
    {!filtered.length&&<div className="empty-library"><Folder size={38} strokeWidth={1.2}/><h2>{showTrash?'回收站是空的':search?'没有找到匹配的笔记':filter==='all'?'从一份视频笔记开始':'这个文件夹还没有笔记'}</h2><p>{showTrash?'删除的笔记会先来到这里。':filter!=='all'?'在“全部笔记”中，用每条笔记旁的文件夹菜单进行分类。':'粘贴视频链接，让看过的知识留下来。'}</p></div>}
    {confirm&&<ConfirmDialog title={confirm.type==='purge'?'永久删除这份笔记？':'移入回收站？'} busy={busy} destructive permanent={confirm.type==='purge'} confirmText={confirm.type==='purge'?'永久删除':'移入回收站'} onClose={()=>setConfirm(null)} onConfirm={()=>action(confirm.type,confirm.job)}><p className="dialog-note-title">{confirm.job.title}</p><p>{confirm.type==='purge'?'将删除本应用保存的音频、字幕、笔记、旧版本和该视频的问答记录，无法撤销。你另行复制到其他位置的文件不会删除。':'笔记会从知识库隐藏，内容和文件夹归属仍保留，之后可以在回收站恢复。'}</p></ConfirmDialog>}
  </section>;
}

export function ReprocessControls({job,config,notify,onChanged}) {
  const [confirm,setConfirm]=useState(false);
  const [busy,setBusy]=useState(false);
  const eligible=job.source_kind!=='text'&&!job.source_label?.includes('上传的字幕');
  const model=config?.asr_engine==='local'?'本地 Whisper small':config?.asr_model||'尚未配置的转写模型';
  const submit=async()=>{setBusy(true);try{await send(`/jobs/${job.id}/retranscribe`);setConfirm(false);await onChanged();notify('已开始重新识别，完成前仍显示旧笔记。');}catch(e){notify(e.message)}finally{setBusy(false)}};
  return <section className="reprocess-panel"><div><h3><RotateCcw size={16}/>重新识别视频</h3><p>{job.reprocessing?'正在重新转写并生成总结；下方仍是旧版内容。':job.recognized_at?`上次重新识别：${new Date(job.recognized_at).toLocaleString('zh-CN')}。旧版已备份在 F 盘。`:'更换转写模型后，可以重新听一遍音频，同时更新分段详解和总体总结。'}</p>{job.reprocess_error&&<p className="reprocess-error" role="alert">{job.reprocess_error}</p>}{!eligible&&<p>这份笔记来自文字或字幕；重新识别需要原始音视频。</p>}</div>{eligible&&<button className="button secondary compact" disabled={active(job)||busy} onClick={()=>setConfirm(true)}><RotateCcw size={15}/>重新识别</button>}{confirm&&<ConfirmDialog title="使用当前模型重新识别？" busy={busy} onClose={()=>setConfirm(false)} onConfirm={submit} confirmText="开始重新识别"><p>转写模型：<strong>{model}</strong><br/>总结模型：<strong>{config?.model||'尚未配置'}</strong></p><p>优先使用 F 盘已保存的音频，跳过旧字幕和旧转写缓存。重新生成全部详解和总体总结，成功后替换当前结果；失败或取消会保留旧版。</p><p>{config?.asr_engine==='local'?'音频由本地模型处理，转写文字会交给总结接口。':'音频会发送到你已配置的语音转写接口，识别文字会发送到总结接口，按厂商规则计费。'}</p></ConfirmDialog>}</section>;
}
