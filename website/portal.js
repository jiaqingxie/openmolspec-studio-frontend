/* MindSpec (书生·析微) tool workspace and dataset preview.
 * Expandable tool steps adapt the interaction in Luffy202's workspace.tsx,
 * codex/next-fastapi-migration, commit 11577df2236241ee28f7c8940faf6ebab5f78476.
 */
(async function(){
 'use strict';
 const $=(s,parent=document)=>parent.querySelector(s);
 const el=(tag,cls,text)=>{const n=document.createElement(tag);if(cls)n.className=cls;if(text!==undefined)n.textContent=text;return n;};
 const local=['127.0.0.1','localhost'].includes(location.hostname);
 let api=local?'http://127.0.0.1:8721':'';
 function timeoutSignal(ms){
  if(typeof AbortSignal.timeout==='function')return AbortSignal.timeout(ms);
  const controller=new AbortController();
  setTimeout(()=>controller.abort(),ms);
  return controller.signal;
 }
 async function configuredAPI(){
  const response=await fetch('assets/service-config.json',{cache:'no-store',signal:timeoutSignal(10000)});
  if(!response.ok)throw Error('Service configuration unavailable');
  const config=await response.json();
  const base=new URL(config.api_base);
  if(base.protocol!=='https:'||base.username||base.password||base.search||base.hash)
   throw Error('Invalid model service address');
  return base.href.replace(/\/+$/,'');
 }
 let connected=false,agentAvailable=true,active='structure',busy=false,availableTools=null;
 const solutionNuclei={
  '31P':{label:'³¹P',symbol:'P',element:'phosphorus',smiles:'CCOP(=O)(OCC)OCC',example:'triethyl phosphate'},
  '11B':{label:'¹¹B',symbol:'B',element:'boron',smiles:'OB(O)c1ccccc1',example:'phenylboronic acid'},
  '29Si':{label:'²⁹Si',symbol:'Si',element:'silicon',smiles:'C[Si](C)(C)C',example:'tetramethylsilane'},
  '19F':{label:'¹⁹F',symbol:'F',element:'fluorine',smiles:'Fc1ccccc1',example:'fluorobenzene'}
 };
 const quickMolecules=[
  {label:'Ethanol',zh:'乙醇',smiles:'CCO',solvent:'CDCl3'},
  {label:'Aspirin',zh:'阿司匹林',smiles:'CC(=O)Oc1ccccc1C(=O)O',solvent:'CDCl3'},
  {label:'Caffeine',zh:'咖啡因',smiles:'Cn1cnc2c1c(=O)n(C)c(=O)n2C',solvent:'CDCl3'},
  {label:'Quercetin',zh:'槲皮素',smiles:'O=c1c(O)c(-c2ccc(O)c(O)c2)oc2cc(O)cc(O)c12',solvent:'CD3OD'},
  {label:'Ibuprofen',zh:'布洛芬',smiles:'CC(C)Cc1ccc(C(C)C(=O)O)cc1',solvent:'CDCl3'},
  {label:'Sucrose',zh:'蔗糖',smiles:'C([C@@H]1[C@H]([C@@H]([C@H]([C@H](O1)O[C@]2([C@H]([C@@H]([C@H](O2)CO)O)O)CO)O)O)O)O',solvent:'D2O'},
 ];
 const commonMoleculeMap={
  ethanol:'CCO','乙醇':'CCO',methanol:'CO','甲醇':'CO',acetone:'CC(=O)C','丙酮':'CC(=O)C',
  benzene:'c1ccccc1','苯':'c1ccccc1',toluene:'Cc1ccccc1','甲苯':'Cc1ccccc1',
  aspirin:'CC(=O)Oc1ccccc1C(=O)O','阿司匹林':'CC(=O)Oc1ccccc1C(=O)O',
  caffeine:'Cn1cnc2c1c(=O)n(C)c(=O)n2C','咖啡因':'Cn1cnc2c1c(=O)n(C)c(=O)n2C',
  ibuprofen:'CC(C)Cc1ccc(C(C)C(=O)O)cc1','布洛芬':'CC(C)Cc1ccc(C(C)C(=O)O)cc1',
  quercetin:'O=c1c(O)c(-c2ccc(O)c(O)c2)oc2cc(O)cc(O)c12','槲皮素':'O=c1c(O)c(-c2ccc(O)c(O)c2)oc2cc(O)cc(O)c12',
  sucrose:'C([C@@H]1[C@H]([C@@H]([C@H]([C@H](O1)O[C@]2([C@H]([C@@H]([C@H](O2)CO)O)O)CO)O)O)O)O','蔗糖':'C([C@@H]1[C@H]([C@@H]([C@H]([C@H](O1)O[C@]2([C@H]([C@@H]([C@H](O2)CO)O)O)CO)O)O)O)O',
  butanenitrile:'CCCC#N','丁腈':'CCCC#N',vanillin:'COc1cc(C=O)ccc1O','香草醛':'COc1cc(C=O)ccc1O',
  paracetamol:'CC(=O)Nc1ccc(O)cc1','对乙酰氨基酚':'CC(=O)Nc1ccc(O)cc1',
  'benzoic acid':'O=C(O)c1ccccc1','苯甲酸':'O=C(O)c1ccccc1',
  'ethyl acetate':'CCOC(C)=O','乙酸乙酯':'CCOC(C)=O',
 };
 function normalizePunct(s){
  return String(s||'').replace(/\ufeff/g,'').replace(/，/g,',').replace(/；/g,';').replace(/：/g,':').replace(/（/g,'(').replace(/）/g,')').trim();
 }
 function normalizeStructureInput(raw){
  const t=normalizePunct(raw);
  if(!t)return {smiles:'',solvent:null,peaks:null,source:'empty'};
  if(t.startsWith('{')){
   try{
    const obj=JSON.parse(t);
    const smi=normalizeStructureInput(obj.smiles||obj.molecule||'').smiles;
    return {smiles:smi,solvent:obj.solvent||null,peaks:obj.peaks_ppm??null,
     nucleus:obj.nucleus,channels:{'1H':obj['1H'],'13C':obj['13C']},source:'json'};
   }catch{return {smiles:'',source:'invalid'};}
  }
  let clean=t;
  const colon=clean.match(/^(?:smiles|mol|structure|分子)\s*:\s*(.+)$/i);
  if(colon)clean=colon[1].trim();
  const mapped=commonMoleculeMap[clean.toLowerCase()];
  if(mapped)return {smiles:mapped,solvent:null,peaks:null,source:'name',name:clean};
  const first=clean.startsWith('[')?clean:clean.split(/\s+/)[0];
  return {smiles:first,solvent:null,peaks:null,source:'smiles'};
 }
 function normalizePeakListInput(raw){
  const t=normalizePunct(raw);
  if(!t)return [];
  const numeric=/^[+-]?(?:[0-9]+(?:\.[0-9]+)?|\.[0-9]+)(?:e[+-]?[0-9]+)?$/i;
  const valid=value=>Number.isFinite(value)&&Math.abs(value)<=10000;
  if(t.startsWith('[')){
   try{
    const values=JSON.parse(t).map(item=>{
     const value=item&&typeof item==='object'?(item.ppm??item.shift_ppm):item;
     if(typeof value==='number')return value;
     const text=typeof value==='string'?value.trim().replaceAll('−','-'):'';
     return numeric.test(text)?Number(text):NaN;
    });
    return values.every(valid)?values:[];
   }catch{return [];}
  }
  const afterDelta=t.replaceAll('−','-').replace(/^.*?(?:δ|delta)\s*/i,'');
  const noParens=afterDelta.replace(/\([^)]*\)/g,' ');
  const values=(noParens.match(/[+-]?(?:[0-9]+(?:\.[0-9]+)?|\.[0-9]+)(?:e[+-]?[0-9]+)?/gi)||[]).map(Number);
  return values.every(valid)?values:[];
 }
 const workspace=$('#tool-workspace');
 let lastStatus=null;
 const runIdPattern=/^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i;
 async function fetchJSON(path,body,base=api){
  if(!base)throw new TypeError('The model service is not configured.');
  const response=await fetch(base+path,{method:body?'POST':'GET',headers:body?{'Content-Type':'application/json'}:undefined,body:body?JSON.stringify(body):undefined,signal:timeoutSignal(20000)});
  let result;
  try{result=await response.json();}catch(e){if(response.ok)throw e;}
  if(!response.ok){
   const failure=Error(result?.error||'The service could not complete this request');
   failure.status=response.status;
   failure.retryable=response.status>=500;
   throw failure;
  }
  if(path==='/api/status'&&(typeof result?.connected!=='boolean'||!Array.isArray(result.tools)
     ||result.tools.some(task=>typeof task!=='string')))throw new TypeError('Invalid model service status.');
  if(path==='/api/runs'&&!runIdPattern.test(result?.id))throw new TypeError('The service returned no valid run ID.');
  if(path==='/api/spectra/resolve'&&(!['missing','experimental','prediction'].includes(result?.origin)
     ||result.modality!==body.modality
     ||(result.origin==='experimental'&&(!Array.isArray(result.records)||!result.records.length
       ||result.records.some(r=>!Array.isArray(r?.peaks)||!r.peaks.length)))
     ||(result.origin==='prediction'&&!runIdPattern.test(result.run?.id)))){
   throw new TypeError('The service returned an incomplete spectrum lookup.');
  }
  if(path.startsWith('/api/runs/')){
   const id=path.split('?')[0].slice('/api/runs/'.length);
   if(result?.id!==id||!['queued','running','completed','failed'].includes(result.status)
      ||!Array.isArray(result.events)||(result.status==='completed'&&!result.result)){
    throw new TypeError('The service returned an incomplete or mismatched run.');
   }
  }
  return result;
 }
 const retryable=error=>error.retryable||['TimeoutError','AbortError','TypeError','SyntaxError'].includes(error.name);
 // Keep only a digest and the pending ID across a lost acknowledgement or a tab reload.
 const uncertain=new Map();
 async function submissionKey(path,body){
  if(!window.crypto?.subtle)return null;
  const provider=body.provider&&{base_url:body.provider.base_url,model:body.provider.model};
  const data=new TextEncoder().encode(JSON.stringify([path,{...body,provider}]));
  const hash=await crypto.subtle.digest('SHA-256',data);
  return 'mindspec.pending.'+Array.from(new Uint8Array(hash),x=>x.toString(16).padStart(2,'0')).join('');
 }
 function pendingSubmission(key){
  if(!key)return;
  let pending=uncertain.get(key);
  try{pending??=JSON.parse(sessionStorage.getItem(key));}catch{}
  if(pending?.until>Date.now()&&runIdPattern.test(pending.id))return pending;
 }
 function rememberSubmission(key,pending){
  if(!key)return;
  if(pending)uncertain.set(key,pending);else uncertain.delete(key);
  try{if(pending)sessionStorage.setItem(key,JSON.stringify(pending));else sessionStorage.removeItem(key);}catch{}
 }
 async function request(path,body){
  const submit=body&&(path==='/api/runs'||path==='/api/spectra/resolve');
  if(!api||(submit&&!connected))await status();
  if(!submit)return fetchJSON(path,body);
  if(!connected)throw new TypeError('Model service is reconnecting');
  if(body.kind==='agent'&&!agentAvailable)throw Error('The agent is offline. The spectroscopy tools are available.');
  if(body.task&&availableTools&&!availableTools.has(body.task))throw Error('This workflow is temporarily unavailable on the model service.');
  // Capture the endpoint and its capabilities together. A status refresh may
  // change them while a submission is waiting for an acknowledgement.
  const base=api,canRetry=lastStatus?.supports_request_id===true&&typeof window.crypto?.randomUUID==='function';
  const key=body.request_id?null:await submissionKey(path,body).catch(()=>null);
  const pending=pendingSubmission(key);
  if(pending&&(!canRetry||pending.base!==base))throw Error('Waiting for the service to reconnect before retrying this submission.');
  if(!canRetry)return fetchJSON(path,body,base);
  const submission={...body,request_id:body.request_id??pending?.id??window.crypto.randomUUID()};
  rememberSubmission(key,pending||{id:submission.request_id,base,until:Date.now()+86400000});
  for(let attempt=0; ;attempt++){
   try{
    if(attempt&&base!==api)throw Error('Waiting for the service to reconnect before retrying this submission.');
    const response=await fetchJSON(path,submission,base);
    rememberSubmission(key,null);
    return response;
   }
   catch(error){
    if(!retryable(error)){
     if(!attempt&&!pending)rememberSubmission(key,null);
     throw error;
    }
    if(attempt>=2)throw error;
    await new Promise(resolve=>setTimeout(resolve,500*2**attempt));
   }
  }
 }
 function showAvailability(){
  const indicator=$('#service-status');
  const llmLive=Boolean(lastStatus?.server_llm_configured);
  const label=!connected?'Model service is reconnecting':!agentAvailable?'Model tools online · live agent offline':
    llmLive?'MindSpec tools & LLM agent online':'MindSpec tools & Harness online (Direct / BYOK API)';
  const dot=el('span','status-dot');dot.setAttribute('aria-hidden','true');
  indicator.replaceChildren(dot,document.documentElement.lang.startsWith('zh')?(connected?'模型服务在线':'正在连接模型服务…'):label);
  indicator.dataset.state=connected?'connected':'error';
  indicator.dataset.ready=String(connected);
  const go=$('#run-agent');
  if(go){go.disabled=busy||!connected||!agentAvailable;go.title='';}
  const hint=$('#agent-availability');
  if(hint){hint.hidden=connected&&agentAvailable;hint.textContent=connected?'The agent is offline. The spectroscopy tools are available.':'Model service is reconnecting';}
  window.dispatchEvent(new CustomEvent('mindspec:status',{detail:{connected,agentAvailable,status:lastStatus,api}}));
 }
 let checkingStatus;
 function status(){
  if(!checkingStatus)checkingStatus=refreshStatus().finally(()=>{checkingStatus=null;});
  return checkingStatus;
 }
 async function refreshStatus(){
  try{
   let base=api||await configuredAPI();
   let s;
   try{s=await fetchJSON('/api/status',null,base);}
   catch(error){
    if(local||!api)throw error;
    const updated=await configuredAPI();
    if(updated===base)throw error;
    base=updated;
    s=await fetchJSON('/api/status',null,base);
   }
   api=base;lastStatus=s;connected=s.connected;availableTools=new Set(s.tools);agentAvailable=s.agent_available!==false;
  }catch{lastStatus=null;connected=false;availableTools=null;agentAvailable=false;}
  showAvailability();
 }
 window.mindspecPortal={
  get api(){return api;},
  get connected(){return connected;},
  get statusData(){return lastStatus;},
  request, retryable, renderResult, renderEvents, downloadRun, plot, normalizeStructureInput, normalizePeakListInput, refreshStatus: status, openStructure,
 };
 document.addEventListener('oms:language',showAvailability);
 status();setInterval(status,30000);
 window.addEventListener('online',status);
 let preview={datasets:[],samples:[]},selected;
 const dataFilter=$('#dataset-filter'),search=$('#dataset-search'),recordList=$('#dataset-records'),detail=$('#dataset-detail');
 function download(value,name){const link=el('a');link.href=URL.createObjectURL(new Blob([JSON.stringify(value,null,2)],{type:'application/json'}));link.download=name;link.click();setTimeout(()=>URL.revokeObjectURL(link.href),1000);}
 function downloadRun(run){download(run,'mindspec-'+run.id+'.json');}
 function plot(positions,values,label,unit,reverse=false,options={}){
  const ns='http://www.w3.org/2000/svg',svg=document.createElementNS(ns,'svg');
  const hasIntegrals=Array.isArray(options.integrals)&&options.integrals.length===positions.length&&options.integrals.some(v=>Number(v)>0);
  const compact=unit==='ppm'&&!hasIntegrals&&options.preview;
  svg.setAttribute('viewBox',hasIntegrals?'0 0 640 262':compact?'0 0 640 168':'0 0 640 232');
  svg.setAttribute('class','spectrum-plot');svg.setAttribute('role','img');svg.setAttribute('aria-label',label);
  const draw=(type,attrs,text)=>{const n=document.createElementNS(ns,type);Object.entries(attrs).forEach(([k,v])=>n.setAttribute(k,String(v)));if(text!==undefined)n.textContent=text;svg.append(n);return n;};
  const finite=positions.map(Number).filter(Number.isFinite);if(!finite.length)return svg;
  let lo=Math.min(...finite),hi=Math.max(...finite);const margin=Math.max((hi-lo)*.08,unit==='ppm'?.8:1);lo-=margin;hi+=margin;
  if(unit==='ppm'){lo=Math.min(lo,0);hi=Math.max(hi,label.includes('13C')||label.includes('¹³C')?210:11);}
  const baseY=hasIntegrals?214:compact?120:183;
  const peakH=hasIntegrals?132:compact?78:140;
  const x=v=>48+(reverse?(hi-v):(v-lo))/(hi-lo)*575;
  const weights=hasIntegrals?options.integrals.map(Number):values?values.map(Number):positions.map(()=>1);
  const max=Math.max(...weights.filter(Number.isFinite),.000001);
  // Subtle grid lines
  for(let i=0;i<=5;i++){
   const v=lo+(hi-lo)*i/5, px=x(v);
   draw('line',{x1:px,x2:px,y1:30,y2:baseY,stroke:'#e5edf5','stroke-width':1,'stroke-dasharray':'2 3'});
   draw('line',{x1:px,x2:px,y1:baseY,y2:baseY+6,stroke:'#91a6a1'});
   draw('text',{x:px,y:baseY+21,'text-anchor':'middle',fill:'#516861','font-size':11,'font-family':'Arial'},Math.abs(v)>100?v.toFixed(0):v.toFixed(1));
  }
  draw('line',{x1:48,y1:baseY,x2:623,y2:baseY,stroke:'#8aa0b2','stroke-width':1.2});
  const pairs=positions.map((p,i)=>[Number(p),Number(weights[i])/max,Number(weights[i])]).filter(p=>p.every(Number.isFinite));
  if(pairs.length>300&&values&&unit!=='m/z'){
   draw('path',{d:pairs.map(([p,v],i)=>(i?'L':'M')+x(p).toFixed(2)+','+(baseY-3-v*peakH).toFixed(2)).join(' '),fill:'none',stroke:'#138575','stroke-width':1.55});
  }else if(hasIntegrals&&unit==='ppm'){
   // Render Lorentzian-broadened 1H spectrum scaled by proton integral + cumulative integral step curve!
   const nGrid=420, gamma=(hi-lo)*0.0055;
   const curve=[], cum=[];
   let acc=0;
   for(let gi=0;gi<=nGrid;gi++){
    const ppm=reverse?(hi-(hi-lo)*gi/nGrid):(lo+(hi-lo)*gi/nGrid);
    let yVal=0;
    for(const [p,,w] of pairs){const d=ppm-p;yVal+=w*(gamma*gamma)/(d*d+gamma*gamma);}
    curve.push([ppm,yVal]);
    acc+=yVal;
    cum.push([ppm,acc]);
   }
   const maxY=Math.max(...curve.map(c=>c[1]),1e-6);
   const maxCum=Math.max(acc,1e-6);
   const dSpec=curve.map(([ppm,yv],i)=>(i?'L':'M')+x(ppm).toFixed(2)+','+(baseY-2-(yv/maxY)*peakH).toFixed(2)).join(' ');
   draw('path',{d:dSpec+`L${x(curve.at(-1)[0]).toFixed(2)},${baseY-1}L${x(curve[0][0]).toFixed(2)},${baseY-1}Z`,fill:'rgba(19, 133, 117, 0.12)'});
   draw('path',{d:dSpec,fill:'none',stroke:'#0f7b6c','stroke-width':1.65});
   // Stick accents & peak labels
   pairs.forEach(([p,v,w],idx)=>{
    const px=x(p), py=baseY-2-v*peakH*0.92;
    draw('line',{x1:px,x2:px,y1:baseY-1,y2:py,stroke:'#0b5d52','stroke-width':1.2,opacity:0.45});
    const mult=options.multiplicities?.[idx]?` (${options.multiplicities[idx]})`:'';
    const lbl=`${w}H${mult}`;
    draw('text',{x:px,y:Math.max(42,py-6),'text-anchor':'middle',fill:'#b45309','font-size':10.5,'font-weight':'600','font-family':'Arial'},lbl);
   });
   // Cumulative sigmoidal integration step curve (∫)
   const intTop=38, intBot=baseY-14;
   const dInt=cum.map(([ppm,c],i)=>(i?'L':'M')+x(ppm).toFixed(2)+','+(intBot-(c/maxCum)*(intBot-intTop)).toFixed(2)).join(' ');
   draw('path',{d:dInt,fill:'none',stroke:'#d97706','stroke-width':1.85,'stroke-dasharray':'5 2.5',opacity:0.92});
   const totalH=options.integrals.reduce((a,b)=>a+Number(b||0),0);
   draw('text',{x:620,y:20,'text-anchor':'end',fill:'#b45309','font-size':11.5,'font-weight':'650','font-family':'Arial'},`∫ Integral curve · Total ${totalH}H`);
  }else if(unit==='ppm'){
   drawNmrLines(svg,pairs.map(([p,v])=>[x(p),v*peakH]),{left:48,right:623,base:baseY,width:2.15});
  }else{
   pairs.forEach(([p,v])=>draw('line',{x1:x(p),x2:x(p),y1:baseY-2,y2:baseY-2-v*peakH,stroke:'#138575','stroke-width':values?2:1.6}));
  }
  draw('text',{x:50,y:20,fill:'#14293d','font-size':12,'font-weight':'600','font-family':'Arial'},label+(hasIntegrals?' · Lorentzian + ∫ integral':unit==='ppm'?' · broadened peak positions':values?' · normalized intensity':' · peak positions'));
  draw('text',{x:623,y:baseY+38,'text-anchor':'end',fill:'#516861','font-size':11,'font-family':'Arial'},unit);
  return svg;
 }
 function openStructure(smiles,task='nmr.forward.13C'){
  if(busy)return false;
  if(!workspace){
   const spectrum=task==='vibrational.forward'?'IR / Raman':task==='ms.forward.glacier'?'MS/MS':task.split('.').pop()+' NMR';
   const zh=document.documentElement.lang.startsWith('zh');
   const prompt=zh?'请预测分子 '+smiles+' 的 '+spectrum+' 谱。':'Predict the '+spectrum+' spectrum of '+smiles+'.';
   location.href='app/?prompt='+encodeURIComponent(prompt);
   return true;
  }
  window.mindspecStudio?.setStudioTab('workbench',{scroll:true});
  switchTab('structure');
  const selector=$('#tool-task'),input=$('#tool-smiles');
  selector.value=task;
  selector.dispatchEvent(new Event('change'));
  input.value=smiles;
  input.dispatchEvent(new Event('input'));
  location.hash='tool';
  return true;
 }
 let channel='';
 function showSample(sample){
  selected=sample;detail.replaceChildren();
  detail.append(el('p','eyebrow',sample.modality+' · experimental'),el('h3','',sample.formula));
  const image=el('img','sample-molecule');image.src=sample.structure_svg;image.alt='Molecular structure for '+sample.formula;detail.append(image);
  const smiles=el('code','sample-smiles',sample.smiles);detail.append(smiles);
  const preferred=search.value.trim().normalize('NFKC').toUpperCase();
  const spectra=sample.spectra.slice().sort((a,b)=>Number(b.modality===preferred)-Number(a.modality===preferred));
  spectra.forEach(s=>{
   const paired=Array.isArray(s.peaks[0]),positions=paired?s.peaks.map(p=>p[0]):s.peaks;
   const intensities=paired?s.peaks.map(p=>p[1]):s.intensities;
   detail.append(plot(positions,intensities,s.modality,s.units,s.units==='ppm',{preview:true}));
   const text=[s.solvent?'Solvent: '+s.solvent:null,s.frequency?'Frequency: '+s.frequency:null,s.source_id?'Source: '+s.source_id:null].filter(Boolean).join(' · ');
   if(text)detail.append(el('p','sample-meta',text));
   if(s.conditions?.length>1)detail.append(el('p','sample-meta','Combined peak list from '+s.conditions.length+' acquisitions.'));
  });
  const actions=el('div','sample-actions');const save=el('button','save-record','Download record');save.type='button';save.onclick=()=>download(sample,sample.id+'.json');
  const use=el('button','use-structure','Use this structure');use.type='button';
  use.onclick=()=>{
   const query=search.value.trim().normalize('NFKC').toUpperCase();
   const modality=sample.modality==='1H + 13C'?(['1H','13C'].includes(query)?query:channel||'13C'):sample.modality;
   const task=modality==='MS'?'ms.forward.glacier':['IR','Raman'].includes(modality)?'vibrational.forward':'nmr.forward.'+modality;
   if(!openStructure(sample.smiles,task))error('Please wait for the current run to finish.',detail);
  };
  actions.append(use,save);detail.append(actions);
  const fields=el('details','sample-fields');fields.append(el('summary','','Inspect record fields'));fields.append(el('pre','',JSON.stringify(sample,null,2)));detail.append(fields);
  recordList.querySelectorAll('button').forEach(b=>b.setAttribute('aria-pressed',String(b.dataset.id===sample.id)));
 }
 function filterSamples(){
  const query=search.value.trim().normalize('NFKC').toLowerCase(),dataset=dataFilter.value;
  const isChannel=['1h','13c','11b','19f','29si','31p','ir','raman','ms'].includes(query);
  const samples=preview.samples.filter(s=>{
   if(dataset!=='all'&&s.dataset!==dataset)return false;
   if(isChannel)return s.spectra.some(p=>p.modality.toLowerCase()===query);
   return [s.smiles,s.formula,s.modality,s.source_id,...s.spectra.map(p=>p.source_id)].join(' ').toLowerCase().includes(query);
  });
  recordList.replaceChildren();
  samples.forEach(sample=>{const button=el('button','dataset-record');button.type='button';button.dataset.id=sample.id;button.setAttribute('aria-pressed',String(selected?.id===sample.id));const molecule=el('img');molecule.src=sample.structure_svg;molecule.alt='';molecule.loading='lazy';const text=el('span');text.append(el('strong','',sample.formula),el('small','',sample.modality+' · '+sample.spectra.reduce((n,s)=>n+s.peaks.length,0)+' peaks'));button.append(molecule,text);button.onclick=()=>showSample(sample);recordList.append(button);});
  const view=preview.datasets.find(d=>d.id===dataset);
  $('#preview-count').textContent=samples.length+' real preview records'+(view?' · '+view.spectra.toLocaleString()+' spectra / '+view.molecules.toLocaleString()+' molecules':' across '+preview.datasets.length+' experimental views');
  if(samples.length){
   const current=samples.find(s=>s.id===selected?.id);
   if(!current||isChannel)showSample(current||samples[0]);
  }
  if(!samples.length){
   recordList.append(el('p','empty-state','No records match this filter.'));
   detail.replaceChildren(); selected=null;
  }
 }
 async function loadPreview(){
  if(!dataFilter||!search||!recordList||!detail||!$('#preview-count'))return;
  const controls=document.querySelectorAll('[data-collection]');
  dataFilter.disabled=search.disabled=true;
  controls.forEach(control=>control.disabled=true);
  try{
   const response=await fetch('assets/dataset-preview.json',{signal:timeoutSignal(10000)});
   const data=await response.json();
   if(!response.ok||!Array.isArray(data?.datasets)||!Array.isArray(data.samples)||!data.samples.length)
    throw Error('Invalid preview');
   preview=data;
   dataFilter.replaceChildren(new Option('All spectroscopy datasets','all'));
   preview.datasets.forEach(d=>dataFilter.add(new Option(d.name,d.id)));
   filterSamples();
   dataFilter.addEventListener('change',()=>{
    if(search.value===channel)search.value='';
    channel='';filterSamples();
   });
   search.addEventListener('input',()=>{channel='';filterSamples();});
   controls.forEach(control=>control.addEventListener('click',()=>{
    dataFilter.value=control.dataset.collection;
    channel=control.dataset.nucleus.normalize('NFKC');
    search.value=channel;
    filterSamples();
    $('#measured-records')?.scrollIntoView();
    dataFilter.focus({preventScroll:true});
   }));
   dataFilter.disabled=search.disabled=false;
   controls.forEach(control=>control.disabled=false);
  }catch{
   $('#preview-count').textContent='Preview data could not be loaded. Please reload this page.';
   recordList.replaceChildren();detail.replaceChildren();
  }
 }
 loadPreview();
 function field(label,id,value,type='text'){const holder=el('label','tool-field',label);const input=el(type==='textarea'?'textarea':'input');input.id=id;if(type!=='textarea')input.type=type;input.value=value;holder.append(input);return holder;}
 function button(text,cls='button-primary'){const b=el('button',cls,text);b.type='button';return b;}
 function selectField(label,id,choices){
  const holder=el('label','tool-field',label), select=el('select');
  select.id=id;
  choices.forEach(([value,text])=>select.add(new Option(text,value)));
  holder.append(select);
  return holder;
 }
 function error(text,parent=workspace){let box=$('.tool-error',parent);if(!box){box=el('p','tool-error');box.setAttribute('role','alert');parent.prepend(box);}box.textContent=text;}
 function resultsBox(){const box=el('section','tool-results');box.id='tool-results';box.setAttribute('aria-live','polite');box.append(el('p','empty-state','Your model output will appear here.'));return box;}
 // Render the small Markdown subset used by model answers using DOM text nodes.
 // Provider output never becomes executable HTML.
 function answerView(text){
  const host=el('div','agent-answer');
  const inline=(target,value)=>{value.split(/(\*\*[^*]+\*\*|`[^`]+`)/g).forEach(part=>{if(part.startsWith('**')&&part.endsWith('**'))target.append(el('strong','',part.slice(2,-2)));else if(part.startsWith('`')&&part.endsWith('`'))target.append(el('code','',part.slice(1,-1)));else target.append(document.createTextNode(part));});};
  const lines=String(text).split('\n');let list=null;
  for(let i=0;i<lines.length;i++){
   const line=lines[i].trim();if(!line){list=null;continue;}
   if(line.startsWith('|')&&lines[i+1]?.trim().match(/^\|?[\s:|-]+\|$/)){
    const wrap=el('div','answer-table'),table=el('table','prediction-table');
    const row=(value,tag)=>{const tr=el('tr');value.replace(/^\||\|$/g,'').split('|').forEach(v=>{const td=el(tag);inline(td,v.trim());tr.append(td);});table.append(tr);};
    row(line,'th');i++;while(lines[i+1]?.trim().startsWith('|'))row(lines[++i].trim(),'td');wrap.append(table);host.append(wrap);list=null;
   }else if(/^#{1,6}\s/.test(line)){const h=el('h4');inline(h,line.replace(/^#+\s/,''));host.append(h);list=null;
   }else if(/^[-*]\s/.test(line)){if(!list){list=el('ul');host.append(list);}const item=el('li');inline(item,line.slice(2));list.append(item);
   }else{const p=el('p');inline(p,line);host.append(p);list=null;}
  }return host;
 }
 function renderEvents(events,target,status){
  target.replaceChildren();
  const calls=new Map();
  for(const event of events){
   const v=event.data;
   if(event.type==='tool_start')calls.set(v.id,{...v,status:'running'});
   if(event.type==='tool_end')calls.set(v.id,{...calls.get(v.id),...v,status:'completed'});
   if(event.type==='tool_error'||event.type==='error'){
    const open=[...calls.values()].reverse().find(call=>call.status==='running'&&(!v.name||call.name===v.name||call.args?.task===v.name));
    if(open){open.status='failed';open.error=v.error||v.message;}
   }
  }
  calls.forEach(call=>{
   if(call.status==='running'&&(status==='failed'||status==='completed')){
    call.status='failed';
    call.error='This call ended without a result.';
   }
   const d=el('details','tool-step');d.dataset.state=call.status;d.dataset.tool=call.name;
   const label=call.status==='running'?'Running…':call.status==='failed'?'Failed':Number(call.elapsed_seconds||0).toFixed(2)+' s';
   const summary=el('summary');summary.append(el('span','tool-dot'),el('strong','',call.name),el('small','',label));d.append(summary);
   const content=el('div','tool-data');content.append(el('strong','','Input'),el('pre','',JSON.stringify(call.args||{},null,2)));
   if(call.result!==undefined)content.append(el('strong','','Tool output'),el('pre','',JSON.stringify(call.result,null,2)));
   if(call.error)content.append(el('strong','','Error'),el('pre','',call.error));
   d.append(content);target.append(d);
  });
  if(!calls.size&&status!=='failed'&&status!=='completed'){const discovery=events.find(e=>e.type==='discovery');target.append(el('p','run-status',discovery?'Connected tools: '+discovery.data.tools.join(', '):'Connecting the model and spectroscopy tools…'));}
 }
 function renderResult(result,target){
  try{renderResultContent(result,target);}
  catch(error){
   if(!(error instanceof TypeError || error instanceof RangeError))throw error;
   const zh=document.documentElement.lang.toLowerCase().startsWith('zh');
   target.replaceChildren(
    el('p','tool-note',zh?'此结果无法绘图，以下为原始数据。':'This result could not be plotted. Raw data follows.'),
    el('pre','numerical-result',JSON.stringify(result,null,2))
   );
  }
 }
 function renderResultContent(result,target){
  target.replaceChildren();const value=result?.result||result;
  if(result?.answer){
   target.append(answerView(result.answer));
   for(const item of result.results||[]){const panel=el('div','tool-result');renderResult(item,panel);target.append(panel);}
   return;
  }
  if(solutionNuclei[value?.records?.[0]?.nucleus]&&value.records[0].environments){
   const record=value.records[0],environments=record.environments,nucleus=solutionNuclei[record.nucleus];
   target.append(el('h3','',nucleus.label+' solution chemical shifts'),
    el('p','result-label',({phosphorus_gnn:'Graph neural network',solution_gnn:'Graph neural network',solution_ensemble:'Model ensemble'}[value.model]||'LightGBM')+' · '+(record.solvent||'Unspecified solvent')),
    resultTable([nucleus.symbol+' atom indices','Predicted shift / ppm'],environments.map(e=>[e.atom_indices.join(', '),e.prediction_ppm.toFixed(3)])),
    plot(environments.map(e=>e.prediction_ppm),null,nucleus.label,'ppm',true),
    el('p','tool-note','Atom indices start at zero in the input SMILES. Each row groups equivalent atoms of the selected nucleus.'));
   return;
  }
  if(['peak_spectrum','NMRNet++'].includes(value?.model)&&value.records?.[0]?.peaks){
   const r=value.records[0], isH=r.nucleus==='1H', label=isH?'¹H':'¹³C';
   const integrals=r.peaks.map(p=>Number(p.integral ?? p.atom_count ?? p.atom_indices?.length ?? 1));
   const mults=r.peaks.map(p=>p.multiplicity||'');
   const totalInt=r.total_protons ?? integrals.reduce((a,b)=>a+b,0);
   const heading=el('h3','',label+' chemical shifts'+(isH?' & integrals':''));
   const summary=el('div','ms-integral-summary',isH
    ? `∫ Total ${totalInt}H · ${r.peaks.length} resolved signals · Lorentzian + integral curve`
    : `${totalInt} carbons · ${r.peaks.length} resolved ¹³C peaks`);
   const headers=isH
    ? ['Predicted δ / ppm','Integral','Mult.','Attached heavy-atom indices']
    : ['Predicted δ / ppm','Equiv. C','Type','Carbon atom indices'];
   const rows=r.peaks.map((p,i)=>isH
    ? [p.shift_ppm.toFixed(3), p.integral_label||(integrals[i]+'H'), p.multiplicity||'—', p.atom_indices.join(', ')]
    : [p.shift_ppm.toFixed(2), String(integrals[i]), p.multiplicity||'C', p.atom_indices.join(', ')]);
   const chart=isH
    ? plot(r.prediction_ppm, integrals, label+' NMR', 'ppm', true, {integrals, multiplicities: mults})
    : plot(r.prediction_ppm, integrals, label+' NMR', 'ppm', true);
   target.append(heading, summary, chart, resultTable(headers, rows),
    el('p','tool-note',value.model==='NMRNet++'
     ? 'NMRNet++ · five folds. Each row groups symmetry-equivalent carbons. Indices start at zero in the input SMILES.'
     : (isH ? 'Proton integrals (nH) and first-order N+1 multiplicities are derived directly from the RDKit molecular graph. Indices start at zero in the input SMILES.'
            : 'Indices start at zero in the input SMILES. Sites predicted to give an unresolved peak share one row.')));
   return;
  }
  if(value?.hsqc_measured){renderHsqc(value,target);return;}
  if(typeof value?.predicted_target_ppm==='number'){
   target.append(el('h3','','Estimated target shift'),el('p','gap-number',value.predicted_target_ppm.toFixed(3)+' ppm'),
    el('p','result-label',[value.nucleus,value.source_solvent,value.target_solvent].filter(Boolean).join(' · ')),
    el('p','tool-note','Shift change: '+value.predicted_delta_ppm.toFixed(3)+' ppm'));
   if(value.reference)target.append(el('p','tool-note','Reference: '+value.reference.identity+' · similarity '+value.tanimoto_similarity.toFixed(3)));
   else if(value.method)target.append(el('p','tool-note',value.method));
   return;
  }
  const candidates=value?.candidates||value?.records?.[0]?.candidates;
  if(Array.isArray(candidates)){
   target.append(el('h3','','Molecular candidates'));
   const rows=candidates.map((v,i)=>[i+1,v.smiles||'(empty)',typeof v.score==='number'?v.score.toFixed(5):'—']);
   target.append(resultTable(['Rank','SMILES','Model score'],rows),el('p','tool-note',result.task==='nmr.retrieval.hc.s2m'
    ?'Ranking covers the candidate SMILES you supplied.'
    :'Scores rank candidates within this request. Verify candidates against the experimental spectra.'));
   return;
  }
  if(value?.assignment||Array.isArray(value?.assignments)){
   const a=value.assignment||value;target.append(el('h3','','Candidate peak-to-atom assignments'));
   const wrap=el('div','answer-table'),table=el('table','prediction-table'),head=el('tr');
   ['Input peak / ppm','Atom indices','Predicted / ppm','Difference / ppm'].forEach(v=>head.append(el('th','',v)));table.append(head);
   a.assignments.forEach(v=>{const row=el('tr');[v.observed_ppm,v.atom_indices.join(', '),v.predicted_ppm.toFixed(4),v.absolute_error_ppm.toFixed(4)].forEach(v=>row.append(el('td','',String(v))));table.append(row);});
   wrap.append(table);target.append(wrap,el('p','tool-note','Predicted mapping. '+a.unmatched_peak_indices.length+' unmatched peaks; atom indices are zero based. Experimental atom labels were not supplied.'));return;
  }
  if(value?.records){
   value.records.forEach(record=>{target.append(el('h3','',record.nucleus+' chemical shifts'));const table=el('table','prediction-table');const header=el('tr');['Atom index','Predicted shift / ppm'].forEach(t=>header.append(el('th','',t)));table.append(header);record.prediction_ppm.forEach((v,i)=>{const row=el('tr');row.append(el('td','',String(record.atom_indices[i])),el('td','',Number(v).toFixed(4)));table.append(row);});target.append(table,plot(record.prediction_ppm,null,record.nucleus,'ppm',true));});
  }else if(typeof value?.gap_ev==='number'){target.append(el('p','result-label','Predicted HOMO–LUMO gap'),el('p','gap-number',value.gap_ev.toFixed(4)+' eV'));
  }else if(value?.predicted_peaks){target.append(el('h3','',(value.model||'Model').toUpperCase()+' · predicted MS/MS'),plot(value.predicted_peaks.map(p=>p[0]),value.predicted_peaks.map(p=>p[1]),'MS/MS','m/z'),el('p','tool-note',value.instrument+' · '+value.adduct+' · collision energy '+value.collision_energy));
  }else if(value?.ir&&value?.raman){if(value.reference_profile==='qm9s')target.append(el('p','result-label','QM9S · Raman 532 nm, 298 K'));target.append(plot(value.wavenumber,value.ir,'IR','cm⁻¹'),plot(value.wavenumber,value.raman,'Raman','cm⁻¹'));
  }else{target.append(el('pre','numerical-result',JSON.stringify(value,null,2)));}
 }
 function resultTable(columns,rows){
  const wrap=el('div','answer-table'),table=el('table','prediction-table'),header=el('tr');
  columns.forEach(column=>header.append(el('th','',column)));
  table.append(header);
  rows.forEach(values=>{const row=el('tr');values.forEach(v=>row.append(el('td','',String(v))));table.append(row);});
  wrap.append(table);
  return wrap;
 }
 function renderHsqc(value,target){
  const svg=document.createElementNS('http://www.w3.org/2000/svg','svg');
  svg.setAttribute('viewBox','0 0 620 285');svg.setAttribute('class','hsqc-plot');
  svg.setAttribute('role','img');svg.setAttribute('aria-label','HSQC cross-peaks, observed and predicted');
  function draw(tag,attributes,text){
   const node=document.createElementNS(svg.namespaceURI,tag);
   Object.entries(attributes).forEach(([k,v])=>node.setAttribute(k,v));
   if(text!==undefined)node.textContent=text;
   svg.append(node);
  }
  const points=[...value.hsqc_measured,...value.hsqc_predicted.map(p=>p.ppm)];
  const carbon=points.map(p=>p[0]), hydrogen=points.map(p=>p[1]);
  const cMax=Math.ceil(Math.max(...carbon)+2),cMin=Math.floor(Math.min(...carbon)-2);
  const hMax=Math.ceil((Math.max(...hydrogen)+.1)*10)/10,hMin=Math.floor((Math.min(...hydrogen)-.1)*10)/10;
  const x=h=>65+500*(hMax-h)/(hMax-hMin),y=c=>26+205*(c-cMin)/(cMax-cMin);
  const color='#517464';
  for(let i=0;i<=4;i++){
   const h=hMax-(hMax-hMin)*i/4,c=cMax-(cMax-cMin)*i/4;
   draw('line',{x1:x(h),x2:x(h),y1:26,y2:231,stroke:'#deebe3'});
   draw('line',{x1:65,x2:565,y1:y(c),y2:y(c),stroke:'#deebe3'});
   draw('text',{x:x(h),y:248,'text-anchor':'middle',fill:color,'font-size':11},h.toFixed(2));
   draw('text',{x:55,y:y(c)+4,'text-anchor':'end',fill:color,'font-size':11},c.toFixed(1));
  }
  draw('text',{x:315,y:272,'text-anchor':'middle',fill:color,'font-size':12},'¹H chemical shift / ppm');
  draw('text',{x:17,y:125,transform:'rotate(-90 17 125)','text-anchor':'middle',fill:color,'font-size':12},'¹³C chemical shift / ppm');
  value.hsqc_measured.forEach(([c,h])=>draw('circle',{cx:x(h),cy:y(c),r:4,fill:'#168c7c'}));
  value.hsqc_predicted.forEach(({ppm:[c,h]})=>draw('circle',{cx:x(h),cy:y(c),r:6,fill:'none',stroke:'#bc5b27','stroke-width':2}));
  if(!value.hsqc_measured.length){
   const peaks=value.hsqc_predicted.map(p=>[p.carbon_atom_index,...p.ppm.map(x=>x.toFixed(3))]);
   target.append(el('h3','','Predicted HSQC cross-peaks'),svg,
    resultTable(['C atom index (zero based)','¹³C (ppm)','¹H (ppm)'],peaks),el('code','sample-smiles',value.mapped_smiles));
   return;
  }
  const rows=value.hsqc_assignments.map(row=>[row.peak_index+1,row.carbon_atom_index,...row.measured_ppm.map(x=>x.toFixed(3)),...row.predicted_ppm.map(x=>x.toFixed(3))]);
  target.append(el('h3','','TransPeakNet HSQC peak assignment'),svg,el('p','tool-note','Filled dots: measured. Outlined dots: predicted.'),
   resultTable(['Peak','C atom index','Observed C','Observed H','Predicted C','Predicted H'],rows),
   el('p','tool-note',value.unmatched_peak_indices.length+' unmatched peaks. Carbon indices are zero based; SMILES map labels are index + 1.'),
   el('p','tool-note',value.matcher),
   el('code','sample-smiles',value.mapped_smiles));
 }
 function nmrGenerationFollowup(payload,output,trace){
  if(payload?.task!=='nmr.retrieval.hc.s2m'||!payload.inputs?.query)return;
  if(availableTools&&!availableTools.has('nmr.generation.hc'))return;
  const measured=payload.inputs.query;
  const section=el('section','tool-form');
  section.append(el('h3','','None of these structures fit?'),
   el('p','tool-note','Generate new structures from the same ¹H and ¹³C spectra. Enter the molecular formula from your experiment.'));
  const formula=el('input');formula.type='text';formula.autocomplete='off';
  const label=el('label','tool-field','Molecular formula');label.append(formula);
  const generate=button('Generate alternatives');
  generate.dataset.run='true';
  const generated=el('div','tool-result');
  generate.onclick=()=>{
   const value=formula.value.trim();
   if(!value){error('Enter a molecular formula.',generated);formula.focus();return;}
   const query={h_nmr:measured.h_nmr,c_nmr:measured.c_nmr,formula:value};
   run({kind:'tool',task:'nmr.generation.hc',inputs:{query}},generated,trace);
  };
  section.append(label,generate,generated);output.append(section);
 }
 async function run(payload,output,trace,existingId=null){
  if(busy)return;busy=true;output.dataset.complete='false';workspace.querySelectorAll('button[data-run]').forEach(b=>b.disabled=true);
  workspace.querySelector('.tool-panel > .tool-error')?.remove();
  trace?.replaceChildren();
  const started=performance.now();
  const stage=el('p','run-status','Submitting your request…');output.replaceChildren(stage);
  try{
   const id=existingId||(await request('/api/runs',payload)).id;
   const permalink=el('a','tool-note','Open this run');permalink.href='#run-'+id;permalink.target='_blank';permalink.rel='noopener';output.append(permalink);
   let job,consecutiveErrors=0;
   for(let tick=0;tick<900;tick++){
    try{
     job=await request('/api/runs/'+id+'?poll='+Date.now());consecutiveErrors=0;
    }catch(e){
     if(!retryable(e)||++consecutiveErrors>6)throw e;
     stage.textContent='Reconnecting to the submitted run…';
     await new Promise(resolve=>setTimeout(resolve,Math.min(1000*2**consecutiveErrors,8000)));continue;
    }
    if(trace)renderEvents(job.events,trace,job.status);
    const latest=job.events.filter(e=>['tool_start','tool_end','status'].includes(e.type)).at(-1);
    const elapsed=Math.round((performance.now()-started)/1000)+' s elapsed';
    const toolStages={spectra_tasks:'Reading available tools',spectra_validate:'Validating inputs',spectra_predict:'Running the spectroscopy model','vibrational.forward':'Predicting vibrational spectra','nmr.solvent_transfer':'Finding an experimental reference','nmr.hsqc.transpeaknet':'Predicting and assigning HSQC cross-peaks','nmr.forward.31P':'Predicting phosphorus chemical shifts'};
    const label=job.status==='queued'?'Waiting for the model worker':latest?.type==='tool_start'?(toolStages[latest.data.name]||'Running a spectroscopy tool'):latest?.data.label||'Processing your request';
    stage.textContent=label+' · '+elapsed;
    if(job.status==='completed'||(job.status==='failed'&&job.result?.answer)){
     renderResult(job.result,output);
     const save=button('Download result and trace','button-secondary');
     const completedRun=existingId?job:{...job,request:payload};
     save.onclick=()=>downloadRun(completedRun);
     output.append(save,permalink);
     if(job.status==='failed'){
      output.prepend(el('p','run-status','Unfinished tasks · '+elapsed));
      return;
     }
     nmrGenerationFollowup(completedRun.request,output,trace);
     output.dataset.complete='true';
     return;
    }
    if(job.status==='failed')throw Error(job.error||'Model execution failed');
    await new Promise(resolve=>setTimeout(resolve,tick<4?200:tick<12?400:750));
   }
   throw Error('The run is still processing. Keep its run ID to continue later.');
  }catch(e){
   stage.remove();
   if(trace?.querySelector('[data-state="running"]'))trace.replaceChildren();
   error(e.message||'The model service could not be reached.',output);
  }
  finally{busy=false;workspace.querySelectorAll('button[data-run]').forEach(b=>b.disabled=false);if(active==='agent')showAvailability();}
 }
 function runButton(form,label,payload,output,trace){
  const go=button(label);
  go.dataset.run='true';
  go.onclick=()=>{try{run(payload(),output,trace);}catch(e){error(e.message,form);}};
  form.append(go);
 }
 function nmrStructureForm(form,output,trace){
  form.append(el('h3','','Search or generate a structure from NMR'));
  form.append(selectField('Workflow','nmr-mode',[['retrieve','Rank candidate structures'],['generate','Generate from a known formula']]));
  const h=field('¹H chemical shifts / ppm','nmr-h','','textarea');
  const c=field('¹³C chemical shifts / ppm','nmr-c','','textarea');
  const formula=field('Molecular formula','nmr-formula','');
  const pool=field('Candidate SMILES, one per line (2–32)','nmr-candidates','','textarea');
  const read=id=>$('#'+id,form).value.trim();
  const mode=$('#nmr-mode',form);
  const load=button('Load a measured example','button-secondary');
  let example=null;
  load.onclick=async()=>{
   try{
    const samples=await fetch('assets/nmr-workspace-examples.json').then(r=>r.json());
    example=samples[mode.value].query;
    for(const nucleus of ['h','c'])$('#nmr-'+nucleus,form).value=example[nucleus+'_nmr'][0].chemical_shift;
    $('#nmr-formula',form).value=example.formula||'';
    $('#nmr-candidates',form).value=(samples[mode.value].candidates||[]).join('\n');
   }catch(e){error(e.message,form);}
  };
  form.append(load,h,c,formula,pool);
  mode.onchange=()=>{formula.hidden=mode.value!=='generate';pool.hidden=mode.value==='generate';};
  mode.onchange();
  runButton(form,'Run NMR model',()=>{
   const input={query:{}};
   for(const nucleus of ['h','c']){
    const text=read('nmr-'+nucleus), key=nucleus+'_nmr';
    if(!text)throw Error('Enter measured shifts for both nuclei.');
    const original=example?.[key]?.[0];
    input.query[key]=[original?.chemical_shift===text?original:{type:nucleus==='h'?'1H NMR':'13C NMR',chemical_shift:text}];
   }
   if(mode.value==='generate'){
    input.query.formula=read('nmr-formula');
    if(!input.query.formula)throw Error('Structure generation requires a molecular formula.');
   }else{
    input.candidates=read('nmr-candidates').split('\n').map(v=>v.trim()).filter(Boolean);
    if(input.candidates.length<2||input.candidates.length>32)throw Error('Enter 2–32 candidate SMILES.');
   }
   return {kind:'tool',task:mode.value==='generate'?'nmr.generation.hc':'nmr.retrieval.hc.s2m',inputs:input};
  },output,trace);
 }
 function parseHsqc(text){
  if(!text.trim())throw Error('Enter measured carbon–proton shift pairs.');
  if(text.trim().startsWith('['))return JSON.parse(text);
  const rows=text.trim().split(/\r?\n/).filter(line=>line.trim());
  const header=rows[0].split(',').map(value=>value.replace(/[\s"]/g,''));
  const c=header.indexOf('C'), h1=header.indexOf('H1'), h2=header.indexOf('H2');
  if(c>=0&&h1>=0){
   return rows.slice(1).flatMap(line=>{
    const values=line.split(',').map(value=>value.trim().replace(/^"|"$/g,''));
    const first=values[h1] ? Number(values[h1]) : NaN;
    const carbon=values[c] ? Number(values[c]) : NaN;
    const peak=[[carbon,first]];
    if(h2>=0&&values[h2]&&Number(values[h2])!==first)peak.push([carbon,Number(values[h2])]);
    return peak;
   });
  }
  return rows.map(line=>line.trim().split(/[,\s]+/).filter(Boolean).map(Number));
 }
 function hsqcForm(form,output,trace){
  form.append(el('h3','','Predict HSQC cross-peaks'),field('Known molecular SMILES','hsqc-smiles',''),
   selectField('Solvent class','hsqc-solvent',['CDCl3','DMSO-d6','acetone-d6','acid','C6D6','CD3OD','pyridine-d5','D2O','unknown'].map(x=>[x,x])),
   field('Measured peaks for assignment (optional), ¹³C ppm then ¹H ppm','hsqc-peaks','','textarea'));
  $('#hsqc-peaks',form).placeholder='Enter one C,H pair per line, or load an annotation CSV';
  const file=el('input');file.type='file';file.accept='.csv,.json,.txt';file.setAttribute('aria-label','Import HSQC peak list');
  file.onchange=async()=>{
   const selected=file.files[0];
   if(!selected)return;
   try{
    const text=await selected.text();
    if(file.files[0]===selected)$('#hsqc-peaks',form).value=text;
   }catch{error('Could not read the peak list. Please select the file again.',form);}
  };
  const source=el('a','','Author test data ↗');source.href='#dataset-hsqc';
  const example=el('button','','Load butanenitrile example');example.type='button';example.id='hsqc-example';
  example.onclick=()=>{
   $('#hsqc-smiles',form).value='CCCC#N';$('#hsqc-solvent',form).value='CDCl3';
   $('#hsqc-peaks',form).value='13.3, 1.081\n19.04, 1.699\n19.26, 2.339';file.value='';
  };
  const note=el('p','tool-note','Butanenitrile in CDCl3, spectrum 32869. ');note.append(source);
  const guide=el('a','','HSQC task guide');guide.href='docs/tasks/nmr-hsqc-transpeaknet.html';
  const zhGuide=el('a','','中文指南');zhGuide.href='docs/zh/tasks/nmr-hsqc-transpeaknet.html';zhGuide.lang='zh';
  const simple=el('a','','simpleNMR worked assignment');simple.href='https://github.com/jiaqingxie/openmolspec-studio-frontend/blob/release/openmolspec-v1/README.md#simplenmr-归属样例';
  note.append(' · ',guide,' · ',zhGuide,' · ',simple);
  form.append(file,example,note);
  runButton(form,'Run TransPeakNet',()=>{
   const smiles=$('#hsqc-smiles',form).value.trim();
   if(!smiles)throw Error('Enter the known molecular SMILES.');
   const inputs={smiles,solvent:$('#hsqc-solvent',form).value};
   if($('#hsqc-peaks',form).value.trim()){
    inputs.hsqc_peaks=parseHsqc($('#hsqc-peaks',form).value);
    if(!Array.isArray(inputs.hsqc_peaks)||!inputs.hsqc_peaks.length||inputs.hsqc_peaks.some(p=>!Array.isArray(p)||p.length!==2||!p.every(Number.isFinite)))throw Error('Enter measured ¹³C and ¹H ppm pairs.');
   }
   return {kind:'tool',task:'nmr.hsqc.transpeaknet',inputs};
  },output,trace);
 }
 function solventForm(form,output,trace){
  form.append(el('h3','','Estimate shifts across solvents'),field('SMILES','transfer-smiles','C1CCCCC1'),
   selectField('Nucleus','transfer-nucleus',[['1H','¹H'],['13C','¹³C']]),
   field('Source solvent','source-solvent','CD3OD'),field('Target solvent','target-solvent','acetone-d6'),
   field('Observed shift in the source solvent / ppm','source-ppm','1.45','number'),
   el('p','tool-note','The result identifies the fitted solvent model or paired experimental reference used for your inputs.'));
  runButton(form,'Estimate target shift',()=>{
   const read=id=>$('#'+id,form).value.trim();
   if(!read('source-ppm'))throw Error('Enter an observed shift.');
   return {kind:'tool',task:'nmr.solvent_transfer',inputs:{smiles:read('transfer-smiles'),nucleus:read('transfer-nucleus'),
    source_solvent:read('source-solvent'),target_solvent:read('target-solvent'),source_ppm:Number(read('source-ppm'))}};
  },output,trace);
 }
 const workflowGuides={
  structure:['Which spectrum should this structure produce?', 'Molecular SMILES and the spectrum type. MS/MS also needs acquisition conditions.', 'NMR shifts in ppm, an MS/MS peak list, or IR and Raman intensity curves.'],
  nmr:['Which structures fit my measured NMR peaks?', '¹H and ¹³C peak lists. Supply a candidate library to search, or a formula to generate structures.', 'Ranked molecular structures, with SMILES and model scores.'],
  hsqc:['Which carbon is associated with each C–H cross-peak?', 'Known SMILES and solvent. Add measured (¹³C, ¹H) pairs to request assignments.', 'Predicted cross-peaks and carbon indices, with a measured/predicted overlay for assignment.'],
  solvent:['How might this shift change in another solvent?', 'SMILES, nucleus, measured shift, source solvent and target solvent.', 'An estimated target shift, its change in ppm and the estimation method.'],
  gap:['What molecular energy gap do the spectra predict?', 'IR, Raman, both channels, or the full set with ¹H and ¹³C shifts.', 'A predicted HOMO–LUMO energy gap in electronvolts.'],
  generate:['Which structures fit my spectra?', 'Choose the available channels. For retrieval or reranking, also provide a candidate SMILES list.', 'Generated structures or a ranked candidate list.'],
  agent:['Can an agent run a spectroscopy workflow for me?', 'A question with a SMILES or spectral peaks and the task you want to run.', 'An answer with model results and an inspectable record of MCP tool calls.'],
 };
 function showWorkflowGuide(name){
  const [question,input,output]=workflowGuides[name];
  const items=el('dl');
  for(const [label,value] of [['Input',input],['Output',output]]){
   const item=el('div');item.append(el('dt','',label),el('dd','',value));items.append(item);
  }
  $('#workflow-guide').replaceChildren(el('p','',question),items);
 }
 function switchTab(name){
  if(busy)return;active=name;showWorkflowGuide(name);document.querySelectorAll('[data-tool-tab]').forEach(b=>b.setAttribute('aria-selected',String(b.dataset.toolTab===name)));workspace.replaceChildren();
  const form=el('div','tool-panel');const output=resultsBox();const trace=el('div','tool-progress');trace.id='live-tool-progress';
  if(name==='structure'){
   if(workspace.dataset.exampleShifts?.startsWith('[')){
    const shifts=JSON.parse(workspace.dataset.exampleShifts);
    output.replaceChildren(el('p','preview-spectrum-label','Recorded example · NMRNet++ (five folds)'),
    el('h3','','Ethanol ¹³C shifts'),plot(shifts,null,'¹³C','ppm',true),
    el('p','preview-spectrum-values',shifts.map(shift=>shift.toFixed(2)).join('  /  ')+' ppm'));
   }
   form.append(el('h3','','Start with a molecular structure'));
   const chips=el('div','ms-quick-chips');
   const parsePill=el('div','ms-parse-pill');
   const smilesField=field('SMILES / Molecule name / MindSpec JSON','tool-smiles','CCO');
   const updateParsePreview=()=>{
    const parsed=normalizeStructureInput($('#tool-smiles',form).value);
    if(!parsed.smiles){parsePill.className='ms-parse-pill ms-parse-warn';parsePill.textContent='Enter SMILES, a common name (e.g. aspirin / 阿司匹林), or MindSpec JSON';return;}
    parsePill.className='ms-parse-pill';
    parsePill.textContent='✓ MindSpec SMILES: '+parsed.smiles+(parsed.name?' ('+parsed.name+')':'')+(parsed.solvent?' · '+parsed.solvent:'');
   };
   quickMolecules.forEach(m=>{
    const c=el('button','ms-chip',m.label+' · '+m.zh);c.type='button';
    c.onclick=()=>{$('#tool-smiles',form).value=m.smiles;if($('#phosphorus-solvent',form))$('#phosphorus-solvent',form).value=m.solvent;updateParsePreview();};
    chips.append(c);
   });
   form.append(chips,smilesField,parsePill);
   $('#tool-smiles',form).addEventListener('input',updateParsePreview);
   updateParsePreview();
   const select=el('select');select.id='tool-task';[['nmr.forward.13C','Predict ¹³C NMR'],['nmr.forward.1H','Predict ¹H NMR'],...Object.entries(solutionNuclei).map(([key,v])=>['nmr.forward.'+key,'Predict '+v.label+' solution NMR']),['nmr.assignment','Assign measured ¹H or ¹³C peaks'],['ms.forward.glacier','Predict MS/MS · GLACIER'],['ms.forward.iceberg','Predict MS/MS · ICEBERG'],['vibrational.forward','Predict IR and Raman from a conformer']].forEach(([v,t])=>select.add(new Option(t,v)));const label=el('label','tool-field','Task');label.append(select);form.append(label);
   const assignNucleus=selectField('Nucleus','assign-nucleus',[['13C','¹³C'],['1H','¹H']]);
   const observed=field('Measured peaks / ppm','tool-peaks','18.2, 58.3');
   observed.hidden=true;assignNucleus.hidden=true;form.append(assignNucleus,observed);
   const loadInputPeaks=(inferNucleus)=>{
    const parsed=normalizeStructureInput($('#tool-smiles',form).value);
    if(parsed.source!=='json')return false;
    const nuclei=Object.keys(parsed.channels).filter(key=>parsed.channels[key]!=null);
    const selector=$('#assign-nucleus',form);
    if(inferNucleus){
     if(['1H','13C'].includes(parsed.nucleus))selector.value=parsed.nucleus;
     else if(nuclei.length===1)selector.value=nuclei[0];
    }
    if(!nuclei.length&&parsed.peaks==null)return false;
    const peaks=parsed.channels[selector.value]??(parsed.nucleus&&parsed.nucleus!==selector.value?null:parsed.peaks);
    $('#tool-peaks',form).value=peaks==null?'':typeof peaks==='string'?peaks:JSON.stringify(peaks);
    return true;
   };
   $('#tool-smiles',form).addEventListener('input',()=>loadInputPeaks(true));
   $('#assign-nucleus',form).onchange=()=>{
    if(loadInputPeaks(false))return;
    if(['18.2, 58.3','1.2, 3.6'].includes($('#tool-peaks').value))$('#tool-peaks').value=$('#assign-nucleus').value==='1H'?'1.2, 3.6':'18.2, 58.3';
   };
   const convention=el('label','tool-field','IR/Raman reference convention');convention.hidden=true;
   const profile=el('select');profile.id='vibrational-profile';
   profile.add(new Option('openSpec · 400–4,000 cm⁻¹','openspec'));
   profile.add(new Option('QM9S · 500–4,000 cm⁻¹','qm9s'));
   convention.append(profile);form.append(convention);
   const phosphorus=el('div','phosphorus-inputs');phosphorus.hidden=true;
   const solvent=field('NMR solvent (optional)','phosphorus-solvent','');
   const example=button('Use example','button-secondary');
   const guide=el('a'),note=el('p','tool-note');
   const selectedNucleus=()=>solutionNuclei[select.value.split('.').pop()];
   example.onclick=()=>{$('#tool-smiles').value=selectedNucleus().smiles;$('#phosphorus-solvent').value='CDCl3';updateParsePreview();};
   phosphorus.append(solvent,example,note,guide);form.append(phosphorus);
   const acquisition=el('div','ms-acquisition');acquisition.hidden=true;acquisition.append(field('Adduct','ms-adduct','[M+H]+'),field('Collision energy (checkpoint convention)','ms-energy','40','number'),field('Instrument category','ms-instrument','QTOF'),el('p','tool-note','Specify the acquisition conditions for your spectrum. The defaults are an example, and are not inferred from SMILES.'));form.append(acquisition);
   select.onchange=()=>{if(output.querySelector('.preview-spectrum-label'))output.replaceChildren(el('p','empty-state','Your model output will appear here.'));const nucleus=selectedNucleus();phosphorus.hidden=!nucleus;convention.hidden=select.value!=='vibrational.forward';
    if(nucleus){
     guide.textContent=nucleus.label+' model and accuracy';guide.href='docs/tasks/nmr-forward-'+select.value.split('.').pop()+'.html';
     example.textContent='Use '+nucleus.example+' example';note.textContent='Enter a SMILES containing '+nucleus.element+'. Equivalent sites share a predicted shift.';
    }
    const smiles=$('#tool-smiles');if(nucleus&&(smiles.value==='CCO'||Object.values(solutionNuclei).some(n=>n.smiles===smiles.value)))smiles.value=nucleus.smiles;
    updateParsePreview();
    observed.hidden=select.value!=='nmr.assignment';assignNucleus.hidden=observed.hidden;acquisition.hidden=!select.value.startsWith('ms.forward.');};
   const go=button('Run model');go.dataset.run='true';go.onclick=()=>{
    const parsed=normalizeStructureInput($('#tool-smiles').value);
    if(!parsed.smiles){error('Enter a valid SMILES, common name, or MindSpec JSON.',form);return;}
    const inputs={smiles:parsed.smiles};
    if(parsed.solvent)inputs.solvent=parsed.solvent;
    if(select.value==='vibrational.forward')inputs.reference_profile=profile.value;
    if(selectedNucleus()&&$('#phosphorus-solvent').value.trim())inputs.solvent=$('#phosphorus-solvent').value.trim();
    if(select.value==='nmr.assignment'){
     inputs.nucleus=$('#assign-nucleus').value;
     inputs.peaks_ppm=normalizePeakListInput($('#tool-peaks').value);
     if(!inputs.peaks_ppm.length){error('Enter measured peaks in ppm (supports numbers, comma lists, or journal NMR text).',form);return;}
    }
    if(select.value.startsWith('ms.forward.')){
     inputs.adduct=$('#ms-adduct').value.trim();inputs.instrument=$('#ms-instrument').value.trim();
     inputs.collision_energy=$('#ms-energy').valueAsNumber;
     if(!inputs.adduct||!inputs.instrument||!Number.isFinite(inputs.collision_energy)||inputs.collision_energy<0){
      error('Enter an adduct, a non-negative collision energy and an instrument.',form);return;
     }
    }
    run({kind:'tool',task:select.value,inputs},output,trace);
   };form.append(go,el('p','tool-note','Chemical shifts are returned in ppm with atom indices. MS/MS returns m/z and relative intensity. IR/Raman use the generated molecular conformer.'));
  }else if(name==='nmr'){
   nmrStructureForm(form,output,trace);
  }else if(name==='hsqc'){
   hsqcForm(form,output,trace);
  }else if(name==='solvent'){
   solventForm(form,output,trace);
  }else if(name==='gap'||name==='generate'){
   form.append(el('h3','',name==='gap'?'Predict a molecular energy gap':'Generate or rank molecular structures'));
   const channels=selectField('Spectral channels','vib-channels',[['four','IR + Raman + ¹H + ¹³C'],['both','IR + Raman'],['ir','IR'],['raman','Raman']]);
   form.append(channels);
   const input=el('textarea','spectral-json');input.id='tool-spectral-input';input.rows=8;input.setAttribute('aria-label','Spectral input JSON');
   const inspect=el('details','spectral-editor');inspect.append(el('summary','','Inspect or edit numerical inputs'),input);
   const channelStatus=el('p','channel-status','Load an example or import a JSON file.');
   channelStatus.id='channel-status';
   let revision=0;
   input.oninput=()=>{revision++;channelStatus.textContent='';};
   async function loadSpectrum(source){
    const current=++revision;
    try{
     const data=source?JSON.parse(await source.text()):await fetch('assets/tool-sample.json',{signal:timeoutSignal(10000)}).then(r=>r.json());
     if(current!==revision||!form.isConnected)return;
     const fields=data?.inputs??data;
     if(!['ir','raman','nmr_h','nmr_c'].some(k=>Array.isArray(fields?.[k])&&fields[k].length))throw Error();
     input.value=JSON.stringify(fields,null,2);
     if(!source)file.value='';
     $('.tool-error',form)?.remove();
     channelStatus.textContent=source?'Your spectral file is loaded':'IR: 1,024 points · Raman: 1,024 points · H/C shifts loaded';
    }catch{
     if(current!==revision||!form.isConnected)return;
     input.value='';file.value='';channelStatus.textContent='';
     error(source?'Choose a JSON file with ir, raman, nmr_h and nmr_c arrays.':'Could not load the example. Please try again.',form);
    }
   }
   const load=button('Load a real spectral example','button-secondary');
   load.onclick=()=>loadSpectrum();
   const file=el('input');file.type='file';file.accept='.json,application/json';file.setAttribute('aria-label','Import spectral JSON');
   file.onchange=()=>{if(file.files[0])loadSpectrum(file.files[0]);};
   form.append(load,file,el('p','tool-note','The example comes from a computed IR/Raman/H/C benchmark. Only the selected channels are sent to the model.'),channelStatus,inspect);
   const mode=selectField('Workflow','generation-mode',[['generate','Generate molecular candidates'],['retrieve','Rank a candidate list'],['rerank','Rerank a candidate shortlist']]);
   const candidates=field('Candidate SMILES, one per line','candidate-smiles','CCO\nCCCO\nCC(=O)O','textarea');
   const channelSelect=$('select',channels),modeSelect=$('select',mode);
   if(name==='generate')form.append(mode,candidates);
   function updateModes(){
    const view=channelSelect.value;
    modeSelect.options[0].disabled=view!=='four';
    modeSelect.options[2].disabled=!['four','both'].includes(view);
    if(modeSelect.selectedOptions[0].disabled)modeSelect.value='retrieve';
    candidates.hidden=modeSelect.value==='generate';
   }
   channelSelect.onchange=modeSelect.onchange=updateModes;updateModes();
   runButton(form,name==='gap'?'Predict gap':'Run structure model',()=>{
    let all;
    try{all=JSON.parse(input.value);}catch{throw Error('Load the example or enter valid spectral JSON.');}
    const view=channelSelect.value;
    const keys={four:['ir','raman','nmr_h','nmr_c'],both:['ir','raman'],ir:['ir'],raman:['raman']}[view];
    const inputs={};
    for(const key of keys){
     if(!Array.isArray(all?.[key])||!all[key].length)throw Error('Missing spectral input: '+key);
     inputs[key]=all[key];
    }
    let task;
    if(name==='gap')task='vibrational.gap.'+({four:'ir_raman_hc',both:'ir_raman',ir:'ir',raman:'raman'}[view]);
    else if(modeSelect.value==='generate')task='vibrational.generation.hc';
    else{
     inputs.candidates=$('textarea',candidates).value.trim().split(/\r?\n/).map(v=>v.trim()).filter(Boolean);
     if(inputs.candidates.length<2)throw Error('Enter at least two candidate SMILES.');
     inputs.top_k=Math.min(10,inputs.candidates.length);
     if(modeSelect.value==='rerank'){
      task='spectroscopy.reranking'+(view==='four'?'.hc':'');
      inputs.shortlist=Math.min(32,inputs.candidates.length);
     }else task='vibrational.retrieval'+({four:'.hc',both:'',ir:'.ir',raman:'.raman'}[view]);
    }
    return {kind:'tool',task,inputs};
   },output,trace);
  }else{
   form.classList.add('agent-composer');form.append(el('h3','','Ask the spectroscopy agent'),el('p','','Watch the agent discover tools, validate your inputs, call a model and explain its output.'));
   const prompts=['Assign the 14 measured carbon peaks of quercetin.','Compare the carbon assignments at 115.0 and 115.6 ppm.'];
   const spectrum={smiles:'O=c1c(O)c(-c2ccc(O)c(O)c2)oc2cc(O)cc(O)c12',nucleus:'13C',solvent:'CD3OD',
    peaks_ppm:[94.5,98.2,103,115,115.6,121.9,124.5,135.7,145,147.8,156.1,160.7,163.9,176.8]};
   form.append(field('Your question','agent-prompt','','textarea'));
   const question=$('#agent-prompt',form),examples=el('div','prompt-examples');
   const useExample=label=>{
    question.dataset.exampleLabel=label;
    question.dataset.exampleInputs=JSON.stringify(spectrum);
    question.value=window.omsTranslate(label)+'\n'+question.dataset.exampleInputs;
   };
   useExample(prompts[0]);
   prompts.forEach(label=>{const b=button(label,'prompt-example');b.onclick=()=>useExample(label);examples.append(b);});form.append(examples);
   const go=button('Run Agent Harness');go.id='run-agent';go.dataset.run='true';go.onclick=()=>run({kind:'agent',prompt:$('#agent-prompt').value},output,trace);const openChat=el('a','ms-try-live-btn','Open multi-turn Agent Harness Chat Studio ↓');openChat.href='#agent-demo';form.append(openChat);const hint=el('p','tool-note','Connected to MindSpec Agent Harness (supports TokenPlan, OpenAI-compatible APIs and Direct Tool mode).');
   hint.id='agent-availability';form.append(hint);form.append(go,el('p','tool-note','Model API → MCP tool discovery → input validation → model execution. Expand each tool call to inspect its input and output.'));
  }
  const response=el('div','tool-response');response.append(trace,output);workspace.append(form,response);if(name==='agent')showAvailability();
 }
 if (!workspace) return;
 document.querySelectorAll('[data-tool-tab]').forEach(b=>b.onclick=()=>switchTab(b.dataset.toolTab));switchTab('structure');
 async function loadLinkedExample(){
  if(busy)return;
  const saved=location.hash.match(/^#run-([0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12})$/i);
  if(saved){
   window.mindspecStudio?.setStudioTab('workbench');
   switchTab('structure');
   run({},$('#tool-results'),$('#live-tool-progress'),saved[1].toLowerCase());
   $('#tool-workspace').scrollIntoView();
   return;
  }
  const nucleus=Object.keys(solutionNuclei).find(key=>location.hash==='#tool-'+key.toLowerCase());
  if(nucleus){
   switchTab('structure');const task=$('#tool-task');task.value='nmr.forward.'+nucleus;task.onchange();
   $('.phosphorus-inputs button').click();$('#tool-workspace').scrollIntoView();return;
  }
  if(location.hash==='#tool-ir-raman'){
   switchTab('structure');const task=$('#tool-task');task.value='vibrational.forward';task.onchange();$('#vibrational-profile').value='qm9s';$('#tool-workspace').scrollIntoView();return;
  }
  if(location.hash==='#tool-1h'||location.hash==='#tool-13c'){
   switchTab('structure');const task=$('#tool-task');task.value=location.hash==='#tool-1h'?'nmr.forward.1H':'nmr.forward.13C';task.onchange();$('#tool-smiles').value='CCO';$('#tool-workspace').scrollIntoView();return;
  }
  if(location.hash==='#tool-artemisinin'){
   switchTab('hsqc');
   const form=$('#hsqc-smiles').parentElement.parentElement;
   try{
    const response=await fetch('assets/specimen/artemisinin.json');
    if(!response.ok)throw Error('Could not load the artemisinin record.');
    const sample=await response.json();
    if(!form.isConnected)return;
    $('#hsqc-smiles',form).value=sample.smiles;
    $('#hsqc-solvent',form).value=sample.solvent;
    $('#hsqc-peaks',form).value=sample.peaks.flatMap(([c,_,hs])=>hs.map(h=>[c,h])).map(row=>row.join(', ')).join('\n');
    const note=el('p','tool-note','Artemisinin in CDCl₃ · University of Reading.');
    $('#hsqc-example',form).before(note);
   }catch(e){error(e.message,form);}
   return;
  }
  if(location.hash!=='#tool-hsqc')return;
  switchTab('hsqc');
  $('#hsqc-example').click();
 }
 window.addEventListener('hashchange',loadLinkedExample);
 document.querySelector('.hero-text-link')?.addEventListener('click',event=>{
  if(location.hash===event.currentTarget.hash)loadLinkedExample();
 });
 loadLinkedExample();
 document.querySelectorAll('[data-open-workflow]').forEach(control=>control.onclick=()=>{
  if(busy)return;
  window.mindspecStudio?.setStudioTab('workbench',{scroll:true});
  switchTab(control.dataset.openWorkflow);
  location.hash='tool';
 });
 document.addEventListener('openmolspec:structure',event=>{
  if(openStructure(event.detail))$('#tool-smiles').focus({preventScroll:true});
 });
 async function replay(){
  const host=$('#agent-demo-player');if(!host)return;
  try{
   const run=await fetch('assets/harness/quercetin-agent.json').then(r=>{if(!r.ok)throw Error('No recorded run');return r.json();});
   const controls=el('div','replay-controls'),stage=el('div','recorded-trace'),text=el('div','recorded-answer');
   host.replaceChildren(el('p','recording-label','Recorded API run · '+new Date(run.created_at*1000).toLocaleString()),controls,stage,text);
   const ends=run.events.filter(e=>e.type==='tool_end');const frames=[run.events.findIndex(e=>e.type==='discovery')+1,run.events.findIndex(e=>e.type==='tool_start'&&e.data.name==='spectra_predict')+1,run.events.length];
   ['01 · Discover','02 · Execute','03 · Explain'].forEach((label,index)=>{const b=button(label,'replay-step');b.dataset.replayStep=String(index);b.onclick=()=>{
    controls.querySelectorAll('button').forEach((v,i)=>v.setAttribute('aria-pressed',String(i===index)));
    renderEvents(run.events.slice(0,frames[index]||run.events.length),stage);text.replaceChildren();
    if(index===2){
     const prediction=run.events.findLast(e=>e.type==='tool_end'&&e.data.name==='spectra_predict');
     if(prediction){const values=el('div','recorded-prediction');renderResult(prediction.data.result,values);text.append(values);}
     const explanation=el('details','recorded-explanation');explanation.append(el('summary','','Read the full agent explanation'),answerView(run.result.answer));text.append(explanation);
    }else text.append(answerView(run.request.prompt));
    stage.querySelectorAll('details').forEach(d=>d.open=index===1&&d.dataset.tool==='spectra_predict');
   };controls.append(b);});controls.firstChild.click();
   const save=button('Download the recorded run','button-secondary');save.onclick=()=>download(run,'openmolspec-agent-recording.json');host.append(save);
  }catch{host.append(el('p','tool-note','The Agent tab shows the intermediate steps of a live model request.'));}
 }
 replay();
})();
