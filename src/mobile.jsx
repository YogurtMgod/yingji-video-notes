import React,{useState,useEffect} from 'react';
import QRCode from 'qrcode';
import {Smartphone,Wifi,RefreshCw,ClipboardPaste,Loader2,ShieldCheck,ArrowRight,Link2,CheckCircle2} from 'lucide-react';
import {api,send} from './api';
export default function Mobile({notify,onCreated}){
  const [mode,setMode]=useState('relay'),[state,setState]=useState(null),[busy,setBusy]=useState('');
  const [qr,setQr]=useState(''),[address,setAddress]=useState(''),[diagnostic,setDiagnostic]=useState(null);
  const [text,setText]=useState(''),[parsed,setParsed]=useState(null),[error,setError]=useState('');
  const receive=r=>{setState(r);setAddress(old=>r.addresses.includes(old)?old:r.addresses[0]||'');};
  useEffect(()=>{let current=true;const refresh=()=>api('/mobile').then(r=>{if(current)receive(r)}).catch(()=>{});refresh();const timer=setInterval(refresh,5000);return()=>{current=false;clearInterval(timer)};},[]);
  useEffect(()=>{let current=true;setQr('');if(state?.enabled&&address)QRCode.toDataURL(address+'/#'+state.code,{width:232,margin:1,color:{dark:'#164e3f',light:'#ffffff'}}).then(r=>{if(current)setQr(r)}).catch(()=>{});return()=>{current=false};},[state?.enabled,state?.code,address]);
  useEffect(()=>{setParsed(null);if(!text.trim())return;let current=true;const timer=setTimeout(()=>send('/parse',{text}).then(r=>{if(current)setParsed(r)}).catch(()=>{}),350);return()=>{current=false;clearTimeout(timer)};},[text]);
  const toggle=async()=>{setBusy('toggle');try{receive(await send('/mobile/'+(state?.enabled?'disable':'enable')));setDiagnostic(null);}catch(e){notify(e.message)}finally{setBusy('')}};
  const diagnose=async()=>{setBusy('diagnose');try{const r=await send('/mobile/diagnose');receive(r);setDiagnostic(r);}catch(e){notify(e.message)}finally{setBusy('')}};
  const paste=async()=>{try{setText((await navigator.clipboard.readText()).slice(0,12000));setError('');}catch{notify('浏览器未允许读取剪贴板，请点击输入框后按 Ctrl+V 粘贴。')}};
  const submit=async e=>{e.preventDefault();setBusy('submit');setError('');try{onCreated(await send('/jobs',{text}));}catch(e){setError(e.message)}finally{setBusy('')}};
  const clock=value=>new Date(value*1000).toLocaleTimeString('zh-CN');
  return <section className="page mobile-page">
    <div className="page-heading"><div><h1>手机刷到，电脑读懂<span className="heading-period">.</span></h1><p>复制整段分享文案就可以，不需要知道域名。</p></div><Smartphone size={35} strokeWidth={1.2}/></div>
    <div className="connection-modes" role="tablist" aria-label="手机连接方式">
      <button role="tab" aria-selected={mode==='relay'} className={mode==='relay'?'active':''} onClick={()=>setMode('relay')}><ClipboardPaste size={20}/><span><strong>分享文案接力</strong><small>校园网 / 跨网络 · 推荐先用</small></span></button>
      <button role="tab" aria-selected={mode==='lan'} className={mode==='lan'?'active':''} onClick={()=>setMode('lan')}><Wifi size={20}/><span><strong>局域网直接投递</strong><small>同一热点 / 可互访的 Wi-Fi</small></span></button>
    </div>
    {mode==='relay'?<div className="relay-card">
      <div className="section-title"><h2>扫码打不开，也能把链接交过来。</h2></div>
      <p>校园网可能禁止设备之间互相访问。这条路径使用你已有的聊天工具传递文案，手机无需访问电脑网页。</p>
      <ol className="relay-steps"><li><b>01</b><div><strong>手机复制分享文案</strong><p>视频 App → 分享 → 复制链接。</p></div></li><li><b>02</b><div><strong>发送给自己的电脑</strong><p>发到微信“文件传输助手”或 QQ“我的电脑”，在电脑端复制收到的文案。文案会经过你选择的聊天服务。</p></div></li><li><b>03</b><div><strong>粘贴、确认、开始总结</strong><p>只需传链接，无需先把视频保存到手机。</p></div></li></ol>
      <form onSubmit={submit}><div className="relay-input-heading"><label className="input-label" htmlFor="relay-text">从手机传来的分享文案</label><button type="button" className="button secondary compact" onClick={paste}><ClipboardPaste size={16}/>从剪贴板粘贴</button></div>
        <textarea id="relay-text" className="share-text" rows={4} maxLength={12000} value={text} onChange={e=>setText(e.target.value)} placeholder="在电脑端复制收到的整段文案，粘贴到这里…"/>
        <div className="input-hint">{parsed?<><CheckCircle2 size={16}/>已识别 {parsed.platform} 链接</>:<><Link2 size={16}/>粘贴后会自动识别视频链接</>}</div>
        {error&&<div role="alert" className="form-error">{error}</div>}
        <button className="button primary" disabled={!!busy||!parsed}>{busy==='submit'?<Loader2 size={17} className="spin"/>:<ArrowRight size={17}/>}确认链接，开始总结</button>
      </form>
    </div>:<>
      <div className="mobile-setup"><div className="mobile-explanation"><h2>先让两台设备能够互相访问。</h2><p>同一个 Wi-Fi 名称，不代表设备之间一定连得通。校园网、访客网络和 VPN 都可能影响连接。</p>
        <ol><li><span>1</span><div><strong>校园网下，优先换成手机热点</strong><p>手机开启个人热点，电脑连接该热点；也可在电脑 Windows 设置中开启移动热点，让手机连接。保持视频平台可正常上网。</p></div></li><li><span>2</span><div><strong>刷新地址，再扫码</strong><p>点击“诊断并刷新地址”，选择与热点或 Wi-Fi 对应的网卡。尽量避开标注为虚拟 / VPN 的接口。</p></div></li><li><span>3</span><div><strong>在手机浏览器打开</strong><p>用系统相机或浏览器扫码，避免停留在聊天 App 内置浏览器中。发送后可在电脑端查看任务。</p></div></li></ol>
        <div className="connection-actions"><button className="button primary" disabled={!!busy||!state} onClick={toggle}>{busy==='toggle'?<Loader2 size={17} className="spin"/>:<Wifi size={17}/>} {state?.enabled?'关闭手机接收':'开启手机接收'}</button><button className="button secondary" disabled={!!busy} onClick={diagnose}><RefreshCw size={16} className={busy==='diagnose'?'spin':''}/>诊断并刷新地址</button></div><small className="mobile-privacy"><ShieldCheck size={15}/>仅开放链接投递，配对码关闭后失效</small>
      </div><div className="pairing-panel">{state?.enabled?<><div className="pair-status"><i/>手机接收已开启</div>{qr?<img className="qr-code" src={qr} alt="手机投递二维码"/>:<div className="qr-placeholder"><Wifi size={40}/><span>未发现可用地址，请连接热点后刷新</span></div>}<strong>选择手机所在网络的地址</strong><select aria-label="选择局域网地址" value={address} onChange={e=>setAddress(e.target.value)}>{state.interfaces?.map(a=><option key={a.url} value={a.url}>{a.name} · {a.kind} · {a.url}</option>)}</select><code>{address}</code><div className="pair-code"><span>配对码</span><b>{state.code}</b></div><small>手机也可手动输入地址和配对码。</small></>:<><Wifi size={48} strokeWidth={1.2}/><h3>电脑准备好后，开启接收</h3><p>仅在你开启时监听局域网端口 8766。</p></>}</div></div>
      <div className="connection-diagnostic"><h3>连接检查</h3><div className="diagnostic-grid"><div><span>接收服务</span><strong>{state?.enabled?'已开启':'未开启'}</strong></div><div><span>电脑本机自检</span><strong>{diagnostic?diagnostic.local_ok?'通过':'未通过 / 服务未开启':'点击诊断后检查'}</strong></div><div><span>局域网设备访问记录</span><strong>{state?.last_page?'已访问 · '+clock(state.last_page):'本次尚未收到访问'}</strong></div><div><span>成功投递记录</span><strong>{state?.last_submission?'已收到 · '+clock(state.last_submission):'本次尚未收到投递'}</strong></div></div><p>本机自检通过，只能说明接收服务在电脑上可用，不能证明手机能连通。若始终没有设备访问记录，问题可能发生在地址选择、网络隔离或防火墙；这时换热点，或使用“分享文案接力”。</p></div>
      <div className="mobile-help"><h3>换热点后仍打不开？</h3><p>在 Windows 安全中心检查本应用是否允许在你信任的网络上接收连接。不要为排查问题关闭整个防火墙。应用不会自动修改网络类别、防火墙或 VPN 设置。</p><p>投递页使用局域网 HTTP，请只在可信网络开启并妥善保管配对码。电脑需要保持运行；此功能不提供公网部署。</p></div>
    </>}
  </section>;
}
