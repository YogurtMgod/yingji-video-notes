import React, {useRef} from 'react';

export default function ResizeHandle({label,value,min,max,onChange,onCommit,direction=1,horizontal=false,className=''}) {
  const drag=useRef(null);
  const clamp=n=>Math.round(Math.max(min,Math.min(max,n)));
  const finish=e=>{if(!drag.current)return;const next=drag.current.latest;drag.current=null;if(e.currentTarget.hasPointerCapture(e.pointerId))e.currentTarget.releasePointerCapture(e.pointerId);onCommit(next);};
  return <div role="separator" aria-label={label} aria-orientation={horizontal?'horizontal':'vertical'} aria-valuemin={min} aria-valuemax={max} aria-valuenow={Math.round(value)} tabIndex={0} title={`${label}：拖动或使用方向键调整`}
    className={`resize-handle ${horizontal?'horizontal':''} ${className}`}
    onPointerDown={e=>{if(e.button!==0)return;e.preventDefault();e.currentTarget.setPointerCapture(e.pointerId);drag.current={origin:horizontal?e.clientY:e.clientX,value,latest:value};}}
    onPointerMove={e=>{if(!drag.current)return;const next=clamp(drag.current.value+((horizontal?e.clientY:e.clientX)-drag.current.origin)*direction);drag.current.latest=next;onChange(next);}}
    onPointerUp={finish} onPointerCancel={finish}
    onKeyDown={e=>{const negative=horizontal?'ArrowUp':'ArrowLeft',positive=horizontal?'ArrowDown':'ArrowRight';if(![negative,positive,'Home','End'].includes(e.key))return;e.preventDefault();const next=e.key==='Home'?min:e.key==='End'?max:clamp(value+(e.key===positive?1:-1)*direction*10);onChange(next);onCommit(next);}}><span/></div>;
}
