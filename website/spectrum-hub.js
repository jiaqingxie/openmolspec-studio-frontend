(() => {
  "use strict";
  const $=id=>document.getElementById(id);
  const text=(zh,en)=>document.documentElement.lang.startsWith("zh")?zh:en;
  const methods=[
    ["nmr","核磁","NMR","M1 23h5l1-6 1 6h4l1-18 1 18h3l1-13 1 13h2l1-8 1 8h8"],
    ["hsqc","二维核磁","2D NMR","M3 4v20h27M9 10h.4m6-4h.4m0 11h.4m6-5h.4m5 7h.4"],
    ["ir","红外","IR","M1 5h4l2 12L10 5h4l2 18 2-14 2 4 2-6 2 12 2-13 2 5 3-5"],
    ["raman","拉曼","Raman","M1 22Q6 22 7 16T10 9Q11 21 14 22L17 3 19 21Q22 24 24 15T28 21L31 22"],
    ["uv","紫外可见","UV-Vis","M1 23C6 22 5 4 11 4S15 23 20 15 26 21 31 22"],
    ["ms","质谱","MS/MS","M2 23h28M6 23V13m5 10V5m4 18v-6m6 6V9m4 14v-4"],
    ["hplc","液相色谱","HPLC","M1 23h4C9 23 7 4 10 4S10 23 16 23C20 23 18 13 21 13S21 23 30 23"]
  ];
  const tasks={nmr:"nmr.forward.13C",proton:"nmr.forward.1H",hsqc:"nmr.hsqc.transpeaknet",ir:"vibrational.forward",
    raman:"vibrational.forward",uv:"uvvis.forward",hplc:"chromatography.hplc_rt"};
  const names={nmr:"¹³C NMR",proton:"¹H NMR",hsqc:"¹H–¹³C HSQC",ir:"IR",raman:"Raman",uv:"UV-Vis",hplc:"HPLC"};
  const examples={nmr:["青蒿素","Artemisinin"],hsqc:["青蒿素","Artemisinin"],proton:["阿司匹林","Aspirin"],
    ir:["阿司匹林","Aspirin"],raman:["阿司匹林","Aspirin"],uv:["咖啡因","Caffeine"],hplc:["咖啡因","Caffeine"]};
  const drafts=new Map();
  let mode, samples, carbon=true;
  const form=$("spectrum-input"),smiles=$("spec-smiles"),plot=$("spec-plot");
  const link=prompt=>"app/?prompt="+encodeURIComponent(prompt);
  const state=()=>drafts.get(mode);
  const sample=()=>samples?.[tasks[mode]];
  for(const [id,zh,en,path] of methods){
    const b=document.createElement("button");
    b.type="button";b.dataset.method=id;
    b.innerHTML=`<svg aria-hidden="true" viewBox="0 0 32 28"><path d="${path}"/>${id==="hsqc"?'<g fill="currentColor" stroke="none"><circle cx="9" cy="10" r="2"/><circle cx="15" cy="6" r="2"/><circle cx="15" cy="17" r="2"/><circle cx="21" cy="12" r="2"/><circle cx="26" cy="19" r="2"/></g>':""}</svg><span><strong></strong><small>${en}</small></span>`;
    b.onclick=()=>select(id);
    $("methods").append(b);
  }
  function select(id){
    const method=methods.find(m=>m[0]===id)?id:"nmr";
    mode=method==="nmr"&&!carbon?"proton":method;
    for(const b of $("methods").children){
      const m=methods.find(row=>row[0]===b.dataset.method);
      b.setAttribute("aria-pressed",String(m[0]===method));
      b.querySelector("strong").textContent=text(m[1],m[2]);
      b.querySelector("small").hidden=text(false,true);
    }
    $("mass-pane").hidden=mode!=="ms";
    $("spectrum-panel").hidden=mode==="ms";
    if(mode==="ms")return;
    if(!state())reset();
    else show();
  }
  function reset(){
    if(!sample()){
      $("spec-run").disabled=true;
      $("spec-message").textContent=text("正在加载示例…","Loading example…");
      return;
    }
    const {inputs,result}=sample();
    drafts.set(mode,{inputs:{...inputs},result,preview:true});
    show();
  }
  function prepare(){
    const s=state();
    const original=sample()?.inputs;
    const label=s.inputs.smiles===original?.smiles?text(...examples[mode]):text("自定义分子","Custom molecule");
    $("sample-name").textContent=label;
    const name=mode==="hplc"?text("HPLC 保留时间","HPLC retention time"):names[mode];
    $("spec-agent").href=link(text("请预测","Predict ")+name+" "+JSON.stringify(s.inputs));
    $("plot-title").textContent=name;
  }
  function update(){
    const s=state();
    if(!s)return;
    s.inputs.smiles=smiles.value.trim();
    for(const input of $("spec-conditions").querySelectorAll("[name]"))s.inputs[input.name]=input.value.trim();
    s.range=null;s.result=null;s.error="";s.preview=false;
    prepare();render();
  }
  function show(){
    const s=state();
    smiles.value=s.inputs.smiles;
    const options=$("spec-options");
    options.replaceChildren();
    if(["nmr","proton"].includes(mode)){
      for(const c of [true,false]){
        const button=document.createElement("button");
        button.type="button";button.textContent=c?text("¹³C 碳谱","¹³C NMR"):text("¹H 氢谱","¹H NMR");
        button.setAttribute("aria-pressed",String(c===carbon));
        button.onclick=()=>{carbon=c;select("nmr");};
        options.append(button);
      }
    }
    const cond=$("spec-conditions");
    cond.replaceChildren();
    for(const [key,zh,en] of [["solvent","溶剂","Solvent"],["column","色谱柱","Column"],["mobile_phase","流动相","Mobile phase"]]){
      if(!(key in s.inputs))continue;
      const l=document.createElement("label"), n=document.createElement("input");
      l.textContent=text(zh,en);
      n.name=key;n.required=true;n.maxLength=100;n.value=s.inputs[key];l.append(n);cond.append(l);
    }
    prepare();render();
  }
  const zoom=$("zoom-shifts");
  function shiftChart(peaks){
    const carbonMode=mode==="nmr",s=state();
    const sorted=peaks.slice().sort((a,b)=>b.shift_ppm-a.shift_ppm);
    const min=sorted.at(-1).shift_ppm,max=sorted[0].shift_ppm;
    const full=[Math.min(0,Math.floor(min)),Math.max(carbonMode?210:12,Math.ceil(max))];
    const span=carbonMode?20:2;
    // The default close-up centers on the densest window of the current result.
    let best=0,mid=0;
    for(let i=0,j=0;i<sorted.length;i++){
      while(sorted[j].shift_ppm-sorted[i].shift_ppm>span*.8)j++;
      if(i-j+1>best){best=i-j+1;mid=(sorted[j].shift_ppm+sorted[i].shift_ppm)/2;}
    }
    const start=Math.max(full[0],Math.min(full[1]-span,Math.round((mid-span/2)*10)/10));
    const [lo,hi]=s.range||full;
    zoom.hidden=false;
    zoom.textContent=s.range?text("查看全谱","Full spectrum"):text("放大密集区","Zoom cluster");
    zoom.setAttribute("aria-pressed",String(!!s.range));
    const change=range=>{s.range=range;render();zoom.focus({preventScroll:true});};
    zoom.onclick=()=>change(s.range?null:[start,start+span]);
    const X=v=>34+555*(hi-v)/(hi-lo);
    const weight=p=>carbonMode?1:p.integral||1;
    const norm=Math.max(...sorted.map(weight));
    const visible=sorted.filter(p=>p.shift_ppm>=lo&&p.shift_ppm<=hi);
    const pts=visible.map(p=>[X(p.shift_ppm),136*weight(p)/norm]);
    const svg=document.createElementNS("http://www.w3.org/2000/svg","svg");
    svg.setAttribute("viewBox","0 0 620 243");
    svg.setAttribute("role","group");svg.setAttribute("aria-label",names[mode]);
    const add=(tag,attrs,txt)=>{
      const el=document.createElementNS(svg.namespaceURI,tag);
      for(const [k,v] of Object.entries(attrs))el.setAttribute(k,v);
      if(txt!==undefined)el.textContent=txt;
      svg.append(el);return el;
    };
    const ticks=s.range?5:carbonMode?7:6;
    for(let i=0;i<=ticks;i++){
      const v=lo+(hi-lo)*i/ticks;
      add("path",{d:"M"+X(v)+" 40V190",class:"grid"});
      add("text",{x:X(v),y:210},+v.toFixed(2));
    }
    add("text",{x:312,y:237},(carbonMode?"δ ¹³C":"δ ¹H")+" / ppm");
    drawNmrLines(svg,pts,{left:25,right:598,base:190,width:2.65,stroke:1.65});
    let last=-Infinity;
    pts.forEach(([x,h],i)=>{
      const gap=pts[i+1]?.[0]-x;
      if(x-last<51 || gap<20)return;
      add("text",{class:"shift-label",x,y:174-h},visible[i].shift_ppm.toFixed(2));
      last=x;
    });
    const dot=add("circle",{r:4.4,fill:"#e6842a",stroke:"white","stroke-width":1.6,opacity:0});
    const detail=$("spec-detail");
    const caption=(s.range?visible.length+" / ":"")+peaks.length+text(" 组预测信号"," predicted signals")+
      (carbonMode?text(" · 等高展宽示意"," · Equal-height illustration"):text(" · 展宽示意，峰高按积分绘制"," · Broadened, heights show integrals"));
    const clear=()=>{detail.textContent=caption;dot.setAttribute("opacity",0);};
    visible.forEach((p,i)=>{
      const [x,h]=pts[i],v=p.shift_ppm;
      const left=Math.max(x-20,i?(pts[i-1][0]+x)/2:20);
      const right=Math.min(x+20,i+1<pts.length?(x+pts[i+1][0])/2:603);
      const label=[v.toFixed(3)+" ppm",p.multiplicity,p.atom_indices?.length?text("原子 #","Atom #")+p.atom_indices.join(", "):""].filter(Boolean).join("  ·  ");
      const hit=add("rect",{class:"shift-hit",x:left,y:20,width:right-left,height:174,fill:"transparent",
        tabindex:0,role:"button","aria-label":label+text("，点击放大"," · Zoom")});
      hit.onpointerenter=hit.onfocus=()=>{
        dot.setAttribute("cx",x);dot.setAttribute("cy",190-h);dot.setAttribute("opacity",1);
        detail.textContent=label;
      };
      hit.onblur=hit.onpointerleave=clear;
      hit.onclick=()=>{
        const half=s.range?Math.max(.1,(hi-lo)/6):span/2;
        change([v-half,v+half]);
      };
      hit.onkeydown=e=>{if(["Enter"," "].includes(e.key)){e.preventDefault();hit.onclick();}};
    });
    plot.append(svg);
    return caption;
  }
  function chart(r){
    const is2d=mode==="hsqc",vib=["ir","raman"].includes(mode);
    if(mode==="hplc"||mode==="uv"){
      const uv=mode==="uv";
      const metric=document.createElement("div");metric.className="readout";
      const caption=document.createElement("span"),value=document.createElement("strong"),unit=document.createElement("small");
      caption.textContent=uv?text("预测最大吸收波长","Predicted absorption maximum"):text("预测保留时间","Predicted retention time");
      value.textContent=uv?r.experimental_lambda_max_nm:r.retention_time_min;
      unit.textContent=uv?"nm":"min";
      value.append(unit);metric.append(caption,value);plot.append(metric);
      return uv?text("理论吸收带","Theoretical bands")+" · "+r.tddft_main_bands.map(x=>x.wavelength_nm).join(" / ")+" nm":
        text("保留时间受实验条件影响，需用标样核对。","Check against a standard under the same conditions.");
    }
    if(!is2d&&!vib){
      const peaks=r.records[0].peaks;
      return peaks.length?shiftChart(peaks):text("无预测峰","No predicted peaks");
    }
    const pairs=is2d?r.hsqc_predicted.map(p=>[p.ppm[1],p.ppm[0]]):r.wavenumber.map((x,i)=>[x,r[mode][i]]);
    if(!pairs.length)return text("无预测峰","No predicted peaks");
    const axis=vib?[400,4000,6]:[0,12,6];
    const low=Math.min(axis[0],Math.floor(Math.min(...pairs.map(a=>a[0]))));
    const high=Math.max(axis[1],Math.ceil(Math.max(...pairs.map(a=>a[0]))));
    const ymax=is2d?Math.max(200,...pairs.map(a=>a[1])):Math.max(.00001,...pairs.map(a=>a[1]));
    const X=v=>45+(high-v)*544/(high-low);
    const Y=v=>is2d?17+v*175/ymax:192-v*160/ymax;
    const svg=document.createElementNS("http://www.w3.org/2000/svg","svg");
    svg.setAttribute("viewBox","0 0 620 243");svg.setAttribute("role","img");svg.setAttribute("aria-label",names[mode]);
    function add(tag,attrs,txt,parent=svg){
      const el=document.createElementNS(svg.namespaceURI,tag);
      for(const [k,v] of Object.entries(attrs))el.setAttribute(k,v);
      if(txt!==undefined)el.textContent=txt;
      parent.append(el);return el;
    }
    for(let i=0;i<=axis[2];i++){
      const v=low+i*(high-low)/axis[2];
      add("path",{d:`M${X(v)} 15V192`,class:"grid"});
      add("text",{x:X(v),y:213},+v.toFixed(1));
    }
    for(let i=0;i<=4;i++){
      const y=17+i*43.75;
      add("path",{d:`M45 ${y}H589`,class:i===4?"baseline":"grid"});
      if(is2d)add("text",{x:23,y:y+4},Math.round(ymax*i/4));
    }
    add("text",{x:317,y:238},vib?text("波数","Wavenumber")+" / cm⁻¹":"δ ¹H / ppm");
    if(is2d)add("text",{x:20,y:10},"¹³C");
    if(vib){
      const d=pairs.map(([x,y])=>X(x).toFixed(2)+","+Y(y).toFixed(2)).join(" ");
      add("polyline",{points:d,fill:"none",stroke:"currentColor","stroke-width":1.7});
    }else for(const [x,y] of pairs){
      const g=add("ellipse",{cx:X(x),cy:Y(y),rx:4,ry:3.5,fill:"currentColor"});
      add("title",{},`δH ${x.toFixed(2)} · δC ${y.toFixed(2)}`,g);
    }
    plot.append(svg);
    return is2d?pairs.length+text(" 个预测交叉峰"," predicted cross-peaks"):
      text("理论光谱 · 相对强度","Calculated spectrum · Relative intensity");
  }
  function render(){
    const s=state();
    for(const c of form.elements)c.disabled=!!s.busy;
    const run=$("spec-run");
    run.textContent=s.busy?text("正在计算…","Running…"):text("运行预测 →","Predict →");
    $("plot-badge").textContent=s.result?(s.preview?text("预计算示例","Precomputed example"):text("模型预测","Model prediction")):"";
    $("save-sample").hidden=!s.result;
    zoom.hidden=true;
    if(!s.result)s.range=null;
    plot.replaceChildren();
    $("spec-detail").textContent=s.result?chart(s.result):"";
    $("spec-message").textContent=s.result?"":s.error||(s.busy?text("正在计算，请稍候…","Running prediction…"):text("输入已更新，请运行预测。","Inputs changed. Run to update the result."));
  }
  $("spectrum-input").oninput=update;
  $("reset-example").onclick=reset;
  form.onsubmit=async e=>{
    e.preventDefault();
    const s=state(), key=mode;
    if(s.busy)return;
    s.busy=true;s.result=null;s.preview=false;s.error="";render();
    try{
      const api=window.mindspecPortal;
      let job=await api.request("/api/runs",{kind:"tool",task:tasks[key],inputs:s.inputs});
      const deadline=Date.now()+420000;
      while(["running","queued"].includes(job.status)){
        if(Date.now()>deadline)throw Error(text("计算超时","Prediction timed out"));
        await new Promise(resolve=>setTimeout(resolve,1200));
        job=await api.request("/api/runs/"+job.id);
      }
      if(job.status!=="completed")throw Error(job.error||text("预测未完成","Job incomplete"));
      s.result=job.result;
    }catch(err){s.error=err.message;}
    finally{s.busy=false;if(mode===key)render();}
  };
  $("save-sample").onclick=()=>{
    const a=document.createElement("a"),s=state();
    const data={task:tasks[mode],inputs:s.inputs,result:s.result,precomputed:!!s.preview};
    a.href=URL.createObjectURL(new Blob([JSON.stringify(data,null,2)],{type:"application/json"}));
    a.download="MindSpec-"+mode+".json";a.click();setTimeout(()=>URL.revokeObjectURL(a.href),1000);
  };
  function route(){
    if(["#api","#ms-lab","#ms"].includes(location.hash)){
      select("ms");
      if(location.hash==="#api")$("api").open=true;
      requestAnimationFrame(()=>(location.hash==="#api"?$("api"):$("studio")).scrollIntoView());
    }
  }
  function language(){
    select(mode==="proton"?"nmr":mode);
    $("joint-link").href=link(text("请预测阿司匹林的 ¹H NMR、¹³C NMR、红外及拉曼光谱。","Predict the 1H NMR, 13C NMR, IR and Raman spectra of aspirin. ")+JSON.stringify({smiles:"CC(=O)Oc1ccccc1C(=O)O",solvent:"CDCl3"}));
  }
  $("api-link").addEventListener("click",()=>{
    select("ms");$("api").open=true;
    requestAnimationFrame(()=>$("api").scrollIntoView());
  });
  window.addEventListener("hashchange",route);
  document.addEventListener("oms:language",language);
  language();route();
  $("spec-run").disabled=true;
  fetch("assets/specimen/spectra.json").then(r=>r.json()).then(d=>{
    samples=d;
    if(mode!=="ms")reset();
  }).catch(()=>{$("spec-message").textContent=text("示例载入失败，请刷新或打开工作台。","Unable to load examples. Refresh or open the workspace.");});
})();
