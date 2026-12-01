import React,{useEffect,useState} from 'react';
import {api,send} from './api';
import {ShieldCheck,ArrowUpRight,Loader2,Monitor} from 'lucide-react';

export default function Platforms({notify}){
  const [platforms,setPlatforms]=useState([]),[busy,setBusy]=useState('');
  useEffect(()=>{let current=true;const refresh=()=>api('/platforms').then(r=>{if(current)setPlatforms(r)}).catch(()=>{});refresh();const timer=setInterval(refresh,5000);return()=>{current=false;clearInterval(timer)};},[]);
  const act=async(p,action)=>{setBusy(p.id);try{const r=await send(`/platforms/${p.id}/${action}`);if(r.message)notify(r.message);setPlatforms(await api('/platforms'));}catch(e){notify(e.message)}finally{setBusy('')}};
  return <section className="page platforms-page"><div className="page-heading"><div><h1>平台登录<span className="heading-period">.</span></h1><p>你在平台页面完成验证，映记继续读取视频。</p></div><ShieldCheck size={34} strokeWidth={1.2}/></div>
    <div className="login-intro"><h2>使用映记专用 Edge 窗口</h2><p>每个平台有独立的 F 盘浏览器目录。在窗口中手动登录或扫码，并确认视频可以正常播放。窗口已打开仅表示浏览器可用，不代表登录成功。</p><ol><li>打开下方平台窗口，或在失败的笔记中点击“打开视频并登录”。</li><li>手动完成平台登录、验证码，播放你要总结的那条视频。</li><li>回到该笔记，点击“重试”，自动复用此平台的专用登录状态。</li></ol></div>
    <div className="platform-login-grid">{platforms.map(p=><article key={p.id}><div className="platform-card-title"><Monitor size={23}/><h2>{p.name}</h2></div><p className={p.opened?'session-open':''}>{p.opened?'专用窗口已打开 · 重试会使用此会话':p.saved_profile?'专用会话已保存 · 重试时自动恢复':'专用窗口未打开'}</p><div className="connection-actions"><button className="button primary compact" disabled={!!busy} onClick={()=>act(p,'open')}>{busy===p.id?<Loader2 size={15} className="spin"/>:<ArrowUpRight size={15}/>}打开登录窗口</button>{p.opened&&<button className="button secondary compact" disabled={!!busy} onClick={()=>act(p,'close')}>关闭窗口</button>}</div></article>)}</div>
    <div className="mobile-help"><h3>登录状态如何使用</h3><p>登录数据保存在 F 盘 data/platform-browser。应用不导入你日常 Edge / Chrome 的账号状态；你点击笔记中的“重试”后，应用会自动使用该平台已打开或已保存的专用会话。会话不会发给总结模型，也不会通过本机 API 回传或导出为 Cookie 文本。</p><p>关闭窗口会保留登录状态；若想退出账号，请在对应平台页面退出登录。只处理你有权访问和使用的内容。登录仍不能保证提取成功，应用不绕过验证码、付费墙或 DRM；纯画面内容仍需补充文字。</p></div>
  </section>;
}
