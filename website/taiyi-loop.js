(() => {
  'use strict';
  const mm = document.querySelector('#metaMachine');
  if (!mm) return;
  const $ = selector => mm.querySelector(selector);
  const $$ = selector => [...mm.querySelectorAll(selector)];
const mmCaptions=[
'<b>01 展开目标</b>选择方法，拆解研究问题。',
'<b>02 构思与演化</b>生成、修正与融合候选方案。',
'<b>03 外部验证</b>实验与仿真结果进入证据状态。',
'<b>04 Monitoring</b>审视证据、假设与适用边界。',
'<b>05 Control</b>选择下一步目标、方法与分支。'];
const mmButtons=$$('[data-mm]'),mmStep=[4200,4600,3800,4800,4600],mmReduced=matchMedia('(prefers-reduced-motion: reduce)').matches;
let mmPhase=-1,mmPlaying=!mmReduced,mmTimer=0,mmVisible=false;
let mmStarted=false,mmRemaining=0,mmDeadline=0;
let mmLinkMotions=[];
function mmConnectionLayout(){
  const board=mm.querySelector('.loop-board'),svg=mm.querySelector('.loop-connections');
  if(!board||!svg)return;
  const bounds=board.getBoundingClientRect();if(bounds.width<1)return;const zoom=bounds.width/board.offsetWidth||1;const box={left:bounds.left,top:bounds.top,width:board.offsetWidth,height:board.offsetHeight};
  svg.setAttribute('viewBox',`0 0 ${box.width} ${box.height}`);
  const rect=s=>{const r=mm.querySelector(s).getBoundingClientRect();return {x:(r.left-box.left)/zoom,y:(r.top-box.top)/zoom,w:r.width/zoom,h:r.height/zoom,right:(r.right-box.left)/zoom};};
  const t=rect('.loop-target'),g=rect('.loop-ideas'),e=rect('.loop-evidence'),c=rect('.loop-state'),r=rect('.loop-repertoire');
  const mobile=c.x<t.right;
  const monitorX=mobile?18:t.right+36,controlX=mobile?box.width-18:c.x-36;
  const path=(id,x1,y1,x2,y2,lane)=>{
    // Orthogonal routing keeps both arrowheads attached to their destination.
    const d=`M${x1} ${y1} H${lane} V${y2} H${x2}`;
    mm.querySelector('#loop-route-'+id).setAttribute('d',d);
  };
  path('ideas-state',mobile?g.x:g.right,g.y+g.h*.38,c.x,c.y+c.h*.44,monitorX);
  path('evidence-state',mobile?e.x:g.right,e.y+e.h*.5,c.x,c.y+c.h*.44,monitorX);
  path('method-target',mobile?r.right:r.x,r.y+r.h*.35,t.right,t.y+t.h*.32,controlX);
  path('method-ideas',mobile?r.right:r.x,r.y+r.h*.66,g.right,g.y+g.h*.23,controlX);
  path('state-target',mobile?c.right:c.x,c.y+c.h*.77,t.right,t.y+t.h*.32,controlX);
  // External validation returns from the candidate graph to Evidence State.
  const a=mm.querySelector('.loop-idea-visual svg').getBoundingClientRect();
  const vx=(a.left-box.left+a.width*.8)/zoom,vy=(a.bottom-box.top)/zoom;
  mm.querySelector('#loop-route-validation').setAttribute('d',`M${vx} ${vy} V${e.y+2}`);
  const label=(s,x,y)=>mm.querySelector(s).setAttribute('transform',`translate(${x} ${y}) rotate(-90)`);
  label('.loop-title-monitor',monitorX-10,mobile?(g.y+c.y)*.5:(g.y+c.y+c.h*.44)*.5);
  label('.loop-title-control',controlX+16,(t.y+t.h*.32+r.y+r.h*.35)*.5);
}
function mmTransfer(v){
  mmLinkMotions.forEach(a=>a.cancel());mmLinkMotions=[];
  mmConnectionLayout();if(mmReduced)return;
  const routes=[['method-target'],['method-ideas'],['validation'],['ideas-state','evidence-state'],['state-target','method-target']][v]||[];
  routes.forEach((id,i)=>{
    const path=mm.querySelector('#loop-route-'+id),message=mm.querySelector(`[data-route="${id}"]`);
    const length=path.getTotalLength();if(!length)return;
    const frames=Array.from({length:81},(_,n)=>{
      const u=n/80,p=path.getPointAtLength(u*length);
      return {offset:u,transform:`translate(${p.x}px,${p.y}px)`,opacity:u<.08?u/.08:u>.92?(1-u)/.08:1};
    });
    const animation=message.animate(frames,{duration:id==='validation'?1500:2200,delay:150+i*800,fill:'both',easing:'linear'});
    mmLinkMotions.push(animation);mmMotions.push(animation);
  });
  mmMotionSync();
}
window.addEventListener('taiyi-loop-fit',mmConnectionLayout);
let mmLinkFrame=0;
new ResizeObserver(()=>{cancelAnimationFrame(mmLinkFrame);mmLinkFrame=requestAnimationFrame(mmConnectionLayout);}).observe(mm.querySelector('.loop-board'));

// Animate the existing five-step story inside the four-panel layout.
let mmMotions=[],mmMotionAllowed=true;
function mmMotionSync(){
  const run=mmMotionAllowed&&mmVisible&&!document.hidden;
  mmMotions.forEach(a=>{if(run){if(a.playState==='paused')a.play();}else if(a.playState==='running')a.pause();});
}
function mmEvolve(v){
  mmMotions.forEach(a=>a.cancel());mmMotions=[];mmMotionAllowed=true;
  if(mmReduced)return;
  const elements=s=>[...mm.querySelectorAll(s)];
  const motion=(el,frames,duration=650,delay=0)=>{
    if(!el)return;
    mmMotions.push(el.animate(frames,{duration,delay,fill:'both',easing:'cubic-bezier(.22,.61,.36,1)'}));
  };
  const appear=(s,delay=0,gap=160)=>elements(s).forEach((el,i)=>motion(el,[{opacity:.06,transform:'scale(.55)'},{opacity:1,transform:'scale(1)'}],650,delay+i*gap));
  const draw=(s,delay=0,gap=250)=>elements(s).forEach((el,i)=>motion(el,[{strokeDasharray:'100',strokeDashoffset:100},{strokeDasharray:'100',strokeDashoffset:0}],850,delay+i*gap));
  const pulse=(el,delay=0,color='#477c9e')=>motion(el,[{backgroundColor:'#ffffff',boxShadow:'0 0 0 0 transparent'},{backgroundColor:color+'24',boxShadow:'0 0 0 3px '+color+'20',offset:.5},{backgroundColor:color+'12',boxShadow:'0 0 0 0 transparent'}],1050,delay);
  const flow=(s,reverse=false)=>elements(s).forEach(el=>motion(el,[{left:reverse?'96%':'0%',opacity:0},{opacity:1,offset:.15},{opacity:1,offset:.85},{left:reverse?'0%':'96%',opacity:0}],1800,200));
  if(v===0){
    appear('.loop-root');draw('.loop-tree-art .loop-lines path',250,950);
    appear('.loop-tree-art .loop-middle circle',900,230);
    appear('.loop-leaves circle',1850,230);
  }else if(v===1){
    draw('.loop-idea-visual .loop-lines path',200,480);
    appear('.loop-idea-visual .loop-middle circle',100,420);
    appear('.loop-final',3000);
    elements('.loop-operations span').forEach((el,i)=>pulse(el,400+i*750));
    // A candidate is revised before the final branch is fused.
    const revised=mm.querySelector('.loop-idea-visual .loop-middle circle:last-child');
    motion(revised,[{transform:'translate(-18px,-12px)',opacity:.1},{transform:'translate(0,0)',opacity:1}],1100,2200);
  }else if(v===2){

    elements('.loop-evidence-bars i').forEach((el,i)=>motion(el,[{transform:'scaleY(.15)',opacity:.2},{transform:'scaleY(1)',opacity:1}],750,750+i*500));
    motion(mm.querySelector('.loop-evidence'),[{backgroundColor:'transparent'},{backgroundColor:'#dcebf3',offset:.65},{backgroundColor:'transparent'}],2600,200);
    motion(mm.querySelector('.loop-final'),[{fill:'#18134a'},{fill:'#477c9e',offset:.5},{fill:'#18134a'}],1800,600);
  }else if(v===3){

    elements('.loop-state-grid>div').forEach((el,i)=>pulse(el,650+i*650));
    appear('.loop-state-grid i',700,650);
  }else if(v===4){
    elements('.loop-heuristics>span').forEach((el,i)=>pulse(el,100+i*300,'#b58c30'));
    elements('.loop-operators>span').forEach((el,i)=>pulse(el,800+i*350,'#b58c30'));

    motion(mm.querySelector('.loop-tree-art .loop-middle circle:nth-child(2)'),[{fill:'#5d88a4',transform:'scale(1)'},{fill:'#d4ac48',transform:'scale(1.5)',offset:.55},{fill:'#b58c30',transform:'scale(1.15)'}],1800,2200);
    motion(mm.querySelector('.loop-leaves circle:nth-child(3)'),[{opacity:.3,transform:'scale(.7)'},{opacity:1,transform:'scale(1.25)',fill:'#b58c30'}],900,3100);
  }
  mmTransfer(v);
  mmMotionSync();
}

function mmPackets(v){
  mm.querySelectorAll('.pk').forEach(c=>{
    c.classList.remove('go');
    if(+c.dataset.phase!==v||mmReduced)return;
    const anim=c.querySelector('animateMotion'),dur=parseFloat(anim.getAttribute('dur'));
    setTimeout(()=>{if(mmPhase!==v||!mmVisible||document.hidden)return;c.style.setProperty('--dur',dur+'s');void c.getBBox();c.classList.add('go');try{anim.beginElement();}catch(e){}},+c.dataset.delay+250);
  });
}
function setMM(v){
  const back=v<mmPhase;mmPhase=v;mmStarted=true;mmRemaining=mmStep[v];mmDeadline=0;mm.dataset.phase=String(v);
  mmButtons.forEach(b=>{const on=+b.dataset.mm===v;b.classList.toggle('active',on);b.setAttribute('aria-pressed',String(on));});
  mm.querySelectorAll('[data-focus]').forEach(g=>g.classList.toggle('focus',g.dataset.focus.split(' ').includes(String(v))));
  // Restart the build when looping back to the first step.
  const groups=mm.querySelectorAll('[data-from]');
  if(back){groups.forEach(g=>g.classList.remove('shown'));void mm.getBoundingClientRect();}
  setTimeout(()=>groups.forEach(g=>g.classList.toggle('shown',v>=+g.dataset.from)),back?380:0);
  const cap=$('#mmCaption');cap.classList.add('fade');setTimeout(()=>{cap.innerHTML=mmCaptions[v];cap.classList.remove('fade');},180);
  mmPackets(v);mmEvolve(v);mmSchedule(true);
}
function mmSchedule(reset=false){
  if(mmDeadline)mmRemaining=Math.max(0,mmDeadline-performance.now());
  clearTimeout(mmTimer);mmTimer=0;mmDeadline=0;
  const bar=$('#mmBar');
  if(reset){bar.classList.remove('run','full');void bar.offsetWidth;bar.style.setProperty('--step',mmStep[mmPhase]+'ms');bar.classList.add('run');}
  const run=mmStarted&&mmPlaying&&mmVisible&&!document.hidden;
  bar.style.animationPlayState=run?'running':'paused';
  if(!run)return;
  mmDeadline=performance.now()+mmRemaining;
  mmTimer=setTimeout(()=>{mmTimer=0;mmDeadline=0;if(mmPlaying&&mmVisible&&!document.hidden)setMM((mmPhase+1)%5);},mmRemaining);
}
function mmPlayback(){mmMotionAllowed=mmPlaying;mmMotionSync();$('#mmPlay').textContent=mmPlaying?'Ⅱ':'▶';$('#mmPlay').setAttribute('aria-label',mmPlaying?'暂停循环动画':'播放循环动画');mmSchedule();}
mmButtons.forEach(b=>b.addEventListener('click',()=>{mmPlaying=false;mmPlayback();setMM(+b.dataset.mm);}));
$('#mmPlay').addEventListener('click',()=>{mmPlaying=!mmPlaying;mmPlayback();});
function mmVisibilitySync(){
  if(!mmStarted&&mmVisible&&!document.hidden){setMM(0);return;}
  mmMotionSync();mmSchedule();
}
new IntersectionObserver(es=>{const e=es[0];mmVisible=e.isIntersecting&&e.intersectionRatio>=.12;mmVisibilitySync();},{threshold:[0,.12],rootMargin:'-80px 0px -10% 0px'}).observe(mm);
document.addEventListener('visibilitychange',mmVisibilitySync);
mmPlayback();

})();
