(() => {
  "use strict";
  const $ = id => document.getElementById(id);
  const T = (zh,en) => document.documentElement.lang.startsWith("zh") ? zh : en;
  const field = name => $("mass-"+name);
  const root = $("studio"), form=$("mass-form"), result=field("result"), state=field("state");
  const initial=field("smiles").value;
  const tabs = [...root.querySelectorAll(".lab-tabs button")];
  const actions=field("actions");
  const source = "https://jiaqingxie.github.io/MindSpec.github.io/assets/service-config.json";
  let mode="predict", sample, last, lastMode, busy=false, simulation=false, example=false;
  const words = {
    predict:["预测质谱 →","Run prediction →","输入中性分子的 SMILES，预测归一化碎片峰。","Use a neutral molecule. Fragment intensities are normalized."],
    search:["检索结构 →","Rank structures →","留空候选时按前体质量查 MassSpecGym。提供候选时可留空前体。前体容差 10 ppm，最多评分 32 个结构。","Leave candidates blank for MassSpecGym or supply up to 32 SMILES. Precursor m/z filters at 10 ppm and is optional with candidates."],
    generate:["生成候选 →","Generate candidates →","需要前体 m/z 和至少两个碎片峰。分数用于排序，不代表鉴定概率。","Provide precursor m/z and at least two peaks. Ranking scores are not probabilities."]
  };
  function message(text){state.textContent=text;}
  function node(tag,text,parent=result){
    const n=document.createElement(tag);n.textContent=text;parent.append(n);return n;
  }
  function requestData(){
    const inputs={adduct:field("adduct").value,collision_energy:Number(field("energy").value)};
    if(mode!=="generate")inputs.instrument=field("instrument").value;
    let task="ms.forward.mechfragms";
    if(mode==="predict")inputs.smiles=field("smiles").value.trim();
    else {
      const rows=field("peaks").value.trim();
      inputs.peaks=rows?rows.split(/[;\n]+/).filter(s=>s.trim()).map(line=>line.trim().split(/[,，\s]+/).map(Number)):[];
      if(field("precursor").value)inputs.precursor_mz=Number(field("precursor").value);
      inputs.top_k=Number(field("top").value);
      if(mode==="generate"){
        task="ms.generation.casmi";
        inputs.tolerance_ppm=Number(field("tol").value);
      } else {
        task="ms.retrieval."+field("model").value.toLowerCase();
        const list=field("list").value.trim().split(/\n+/).map(s=>s.trim()).filter(Boolean);
        if(list.length)inputs.candidates=list;
      }
    }
    return {task,inputs};
  }
  function code(){
    const data=requestData();
    $("api-code").textContent=`import time, requests
base = requests.get("${source}", timeout=20).json()["api_base"]
url = base.rstrip("/") + "/api/v1/ms"
payload = ${JSON.stringify(data,null,2).replace(/\[\s+(\d[.\de+-]*),\s+(\d[.\de+-]*)\s+\]/g,"[$1, $2]")}
response = requests.post(url, json=payload, timeout=30)
response.raise_for_status()
job = response.json()
for _ in range(300):
    if job["status"] in ("completed", "failed"):
        break
    time.sleep(2)
    job = requests.get(url + "/" + job["id"], timeout=30).json()
print(job)`;
    $("copy-api").textContent=T("复制 Python","Copy Python");
  }
  function updateNote(){
    const w=words[mode];
    field("note").textContent=((simulation && mode!=="predict")?T("当前载入的是预测谱。","Using simulated peaks. "):"")+T(w[2],w[3]);
    field("run").textContent=busy?T("计算中…","Running…"):T(w[0],w[1]);
  }
  function chart(r){
    const pairs = r.predicted_peaks, max=Math.max(...pairs.map(p=>p[1]));
    const end=Math.ceil(Math.max(r.precursor_mz,...pairs.map(p=>p[0]))/50)*50;
    node("h3",example?T("青蒿素","Artemisinin"):r.formula);
    node("p",r.model+"　·　"+r.adduct+"　·　"+r.collision_energy+" eV　·　"+r.instrument);
    const svg=document.createElementNS("http://www.w3.org/2000/svg","svg");
    svg.setAttribute("viewBox","0 0 560 232");
    svg.setAttribute("aria-label","Predicted MS/MS");
    const px=m=>36+500*m/end;
    const py=i=>195-i/max*158;
    const top=[...pairs].sort((a,b)=>b[1]-a[1]).slice(0,4);
    const labels=[];
    for(const [m,i] of top)if(!labels.some(p=>Math.abs(px(p[0])-px(m))<53 && Math.abs(py(p[1])-py(i))<18))labels.push([m,i]);
    svg.innerHTML=[0,25,50,75,100].map(v=>`<path d="M36 ${py(v*max/100)}h500" stroke="#e1eae7"/><text x="25" y="${py(v*max/100)+4}" text-anchor="end">${v}</text>`).join("")+
      Array.from({length:6},(_,n)=>`<text x="${px(end*n/5)}" y="215" text-anchor="middle">${end*n/5}</text>`).join("")+
      pairs.map(([m,i])=>`<path d="M${px(m)} 195V${py(i)}" stroke="${i===max?"#dd6745":"#06786e"}" stroke-width="2.4"><title>${m.toFixed(4)} · ${(100*i/max).toFixed(2)}%</title></path>`).join("")+
      labels.map(([m,i])=>`<text x="${px(m)}" y="${py(i)-9}" text-anchor="middle">${m.toFixed(3)}</text>`).join("")+
      '<text x="280" y="231">m/z</text>';
    result.append(svg);
    node("p",T("前体 ","Precursor ") +r.precursor_mz.toFixed(5)+" m/z　 ·　"+pairs.length+T(" 个预测峰"," predicted peaks"));
  }
  function show(r,which){
    result.replaceChildren();actions.hidden=false;
    actions.querySelectorAll("[data-mode]").forEach(n=>n.hidden=which!=="predict");
    if(which==="predict"){
      message(example?T("示例  /  预先计算的模拟谱","Sample  /  Precomputed simulation"):T("预测结果  /  模拟谱","Prediction  /  Simulated spectrum"));
      chart(r);
    }else{
      const rows=r.top_k||r.candidates;
      message((simulation?T("模拟谱","Simulation"):T("输入谱图","Input spectrum"))+"　/　"+r.model+"　·　"+r.scored_count+T(" 个已评分"," scored"));
      node("h3",which==="search"?T("候选结构排序","Ranked candidates"):T("生成的结构假设","Generated hypotheses"));
      node("p",r.source+" · "+(which==="search"?T("余弦相似度","Cosine similarity"):T("指纹排序分数","Fingerprint ranking score")));
      if(!rows.length)node("p",T("当前条件下没有候选。请检查前体 m/z 和加合离子，或自行提供候选结构。","No candidates. Check precursor m/z and adduct or try a custom list."));
      if(r.failed_count)node("p",r.failed_count+T(" 个结构未能评分"," structures could not be scored"));
      const list=node("ol","");
      rows.forEach(row=>{
        const li=node("li","",list);
        node("strong",String(row.rank).padStart(2,"0"),li);
        const cell=node("div","",li);
        node("code",row.smiles,cell);
        node("small",row.formula+(row.mass_error_ppm!=null?"　"+row.mass_error_ppm+" ppm":"")+(row.matched_peaks!=null?"　"+row.matched_peaks+T(" 个匹配峰"," matches"):""),cell);
        node("b",row.score.toFixed(4),li);
      });
    }
  }
  function fill(r){
    field("peaks").value=r.predicted_peaks.map(p=>p.join("  ")).join("\n");
    field("precursor").value=r.precursor_mz;
    field("energy").value=r.collision_energy;
    field("instrument").value=r.instrument;
    field("adduct").value=r.adduct;
    field("list").value="";
    simulation=true;
  }
  function change(next,transfer){
    if(busy)return;
    mode=next;
    tabs.forEach(b=>b.setAttribute("aria-pressed",String(b.dataset.mode===mode)));
    root.querySelectorAll("[data-for]").forEach(n=>{
      n.hidden=!n.dataset.for.split(" ").includes(mode);
      if(n.matches("select,input,textarea"))n.disabled=n.hidden;
      n.querySelectorAll("input,textarea,select").forEach(v=>v.disabled=n.hidden);
    });
    if(transfer)fill(transfer);
    if(mode!=="predict" && !field("peaks").value && sample)fill(sample);
    if(mode!==lastMode){
      last=null;lastMode=null;result.replaceChildren();actions.hidden=true;
      message(T("等待运行","Ready to run"));
      node("h3",T("输入谱图，探索结构","From spectrum to structure"));
      node("p",T("可粘贴自己的实验峰表，或载入青蒿素模拟谱体验流程。","Paste experimental peaks or load the simulated artemisinin spectrum."));
    }
    if(mode==="predict" && !last && sample && field("smiles").value===initial){
      last=sample;lastMode=mode;example=true;show(last,mode);
    }
    updateNote();code();
  }
  root.querySelectorAll("button[data-mode]").forEach(b=>b.onclick=()=>change(b.dataset.mode,actions.contains(b)?last:null));
  field("reset").onclick=()=>{
    if(!sample)return;
    form.reset();field("smiles").value=initial;fill(sample);last=null;lastMode=null;change(mode);
  };
  field("save").onclick=()=>{
    const a=document.createElement("a");
    a.href=URL.createObjectURL(new Blob([JSON.stringify(last,null,2)],{type:"application/json"}));
    a.download="MindSpec-"+last.model+".json";a.click();setTimeout(()=>URL.revokeObjectURL(a.href),1000);
  };
  $("copy-api").onclick=async()=>{
    try{await navigator.clipboard.writeText($("api-code").textContent);$("copy-api").textContent=T("已复制","Copied");}
    catch{window.getSelection().selectAllChildren($("api-code"));}
  };
  $("api-link").onclick=()=>$("api").open=true;
  if(location.hash==="#api")$("api").open=true;
  form.oninput=e=>{
    if(e.target===field("peaks"))simulation=false;
    if(last && !busy){
      last=null;lastMode=null;
      result.replaceChildren();actions.hidden=true;
      message(T("参数已修改，请重新运行。","Inputs changed. Run again to refresh the result."));
    }
    code();updateNote();
  };
  form.onsubmit=async e=>{
    e.preventDefault();if(busy)return;
    const data=requestData();
    busy=true;last=null;example=false;
    actions.hidden=true;result.replaceChildren();
    root.querySelectorAll("#ms-lab button").forEach(b=>b.disabled=true);
    form.querySelectorAll("input,textarea,select").forEach(n=>n.disabled=true);
    updateNote();
    try{
      if(data.inputs.peaks?.some(p=>p.length!==2||!p.every(Number.isFinite)))throw Error(T("请每行填写一对 m/z 和强度。","Use two numbers per line."));
      message(T("正在提交任务…","Submitting…"));
      const api=window.mindspecPortal;
      const path="/api/v1/ms";
      let job=await api.request(path,data);
      const deadline=Date.now()+600000;
      while(["queued","running"].includes(job.status)){
        if(Date.now()>deadline)throw Error("Timed out · "+job.id);
        message(T("正在计算，首次加载模型可能需要几分钟…","Running. First use may take a few minutes…"));
        await new Promise(resolve=>setTimeout(resolve,1500));
        job=await api.request(path+"/"+job.id);
      }
      if(job.status!=="completed")throw Error(job.error||"MS/MS job failed");
      last=job.result;lastMode=mode;show(last,mode);
    }catch(err){message(T("本次未完成","Job incomplete"));node("p",err.message);}
    finally{
      busy=false;root.querySelectorAll("#ms-lab button").forEach(b=>b.disabled=false);
      form.querySelectorAll("input,textarea,select").forEach(n=>n.disabled=!!n.closest("[hidden]"));
      updateNote();
    }
  };
  function language(){
    root.querySelectorAll("[data-en]").forEach(n=>{n.dataset.zh??=n.textContent;n.textContent=T(n.dataset.zh,n.dataset.en);});
    updateNote();code();if(last)show(last,lastMode);
  }
  document.addEventListener("oms:language",language);
  language();
  fetch("assets/specimen/artemisinin-ms.json").then(r=>r.json()).then(r=>{
    sample=r;if(!busy && !last && form.matches(":not(:focus-within)"))change(mode);
  }).catch(()=>message(T("示例暂不可用，仍可提交预测。","Sample offline. Live prediction is available.")));
})();
