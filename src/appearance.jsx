import React, {useState} from 'react';
import {Palette, RotateCcw, Check} from 'lucide-react';

export const defaults={accent:'#176b50',background:'sage',sidebar_width:238,assistant_width:370,toc_width:190,composer_height:110};
const backgrounds={sage:'#f7f8f4',paper:'#ffffff',mist:'#f2f5fa',rose:'#fbf5f4'};
export function themeStyle(prefs) {
  const accent=/^#[0-9a-f]{6}$/i.test(prefs.accent)?prefs.accent:defaults.accent;
  const channels=[1,3,5].map(i=>parseInt(accent.slice(i,i+2),16)/255);
  const linear=channels.map(c=>c<=.04045?c/12.92:((c+.055)/1.055)**2.4);
  const luminance=.2126*linear[0]+.7152*linear[1]+.0722*linear[2];
  return {'--green':accent,'--green-dark':`color-mix(in srgb, ${accent} 80%, black)`,'--on-accent':luminance>.179?'#14251c':'#ffffff',
    '--accent-ink':`color-mix(in srgb, ${accent} ${luminance>.3?25:62}%, #16221c)`,'--pale':`color-mix(in srgb, ${accent} 8%, white)`,
    '--border':`color-mix(in srgb, ${accent} 14%, #e9eceb)`,'--page':backgrounds[prefs.background]||backgrounds.sage};
}

export default function AppearanceSettings({appearance,onPreview,onSave}) {
  const [busy,setBusy]=useState(false),[message,setMessage]=useState('');
  const save=async patch=>{setBusy(true);setMessage('');try{await onSave(patch);setMessage('外观设置已保存到 F 盘。');}catch(e){setMessage(e.message);}finally{setBusy(false);}};
  return <section className="settings-section appearance-settings"><div className="settings-section-title"><span><Palette size={24}/></span><div><h2>外观与分区</h2><p>调整你喜欢的颜色，也给阅读留出舒服的空间。</p></div></div>
    <div className="appearance-grid"><div><label className="appearance-label" htmlFor="accent-color">主题色</label><div className="color-options">{[['松林绿','#176b50'],['海湾蓝','#3166b1'],['鸢尾紫','#7954a1'],['陶土橘','#aa5437']].map(([name,color])=><button type="button" key={color} title={name} aria-label={name} aria-pressed={appearance.accent===color} style={{background:color}} onClick={()=>{onPreview({accent:color});setMessage('正在预览，点击下方保存。');}}>{appearance.accent===color&&<Check size={17}/>}</button>)}<input id="accent-color" type="color" aria-label="自选主题色" value={appearance.accent} onChange={e=>{onPreview({accent:e.target.value});setMessage('正在预览，点击下方保存。');}}/></div></div>
    <div><span className="appearance-label">页面背景</span><div className="background-options">{[['sage','浅苔'],['paper','纯白'],['mist','雾蓝'],['rose','暖粉']].map(([id,label])=><button type="button" key={id} aria-pressed={appearance.background===id} onClick={()=>{onPreview({background:id});setMessage('正在预览，点击下方保存。');}}><i style={{background:backgrounds[id]}}/>{label}</button>)}</div></div></div>
    <p className="source-note">拖动导航栏、AI 助手、内容目录之间的分隔线调整宽度；助手输入区上沿也能上下拖动。松开后自动保存。窄屏会自动调整布局。</p>
    <div className="appearance-actions"><button type="button" className="button primary" disabled={busy} onClick={()=>save({accent:appearance.accent,background:appearance.background})}>保存配色</button><button type="button" className="button secondary" disabled={busy} onClick={()=>{onPreview(defaults);save(defaults);}}><RotateCcw size={15}/>恢复默认外观与布局</button><span role="status">{message}</span></div>
  </section>;
}
