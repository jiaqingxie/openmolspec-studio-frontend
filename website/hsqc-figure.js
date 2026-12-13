// The conformer and the curated reference share the input SMILES atom order.
(async () => {
  const root = document.getElementById("molecular-specimen");
  if (!root) return;
  const zh = () => document.documentElement.lang.startsWith("zh");
  const T = (a,b) => zh() ? a : b;
  const response = await fetch("assets/specimen/artemisinin.json");
  if (!response.ok) return;
  const {atoms, bonds, peaks, smiles} = await response.json();
  let ax = -.34, ay = -.51, selected = 1, start, projected;
  const paper = "https://research.reading.ac.uk/chemical-analysis-facility/wp-content/uploads/sites/252/2023/01/interpretationofexperimentsfromiconnmrpdf-1.pdf";
  const x = ppm => 24 + (180-ppm)*3.05;
  root.innerHTML = `
    <div class="art-head"><div><small>01 &nbsp; / &nbsp; ARTEMISININ</small><strong></strong></div>
      <a target="_blank" rel="noopener" href="https://pubchem.ncbi.nlm.nih.gov/compound/68827">C₁₅H₂₂O₅ ↗</a></div>
    <div class="art-view">
      <canvas width="860" height="490" tabindex="0" aria-label="Artemisinin 3D"></canvas>
      <div class="art-info"><span>δ ¹³C</span><b></b><span class="art-sub"></span><p></p></div>
    </div>
    <div class="art-key"><strong>¹³C NMR &nbsp; / &nbsp; CDCl₃</strong><a target="_blank" rel="noopener" href="${paper}"></a></div>
    <svg class="art-plot" viewBox="0 0 597 89" role="group" aria-label="¹³C NMR">
      ${[180,150,120,90,60,30,0].map(v=>`<path d="M${x(v)} 4v60" stroke="#d7e3df" stroke-dasharray="2 4"/><text x="${x(v)}" y="79" text-anchor="middle">${v}</text>`).join("")}
      <path d="M18 62H580" stroke="#97b1ae"/>
      ${peaks.map(([v],i)=>`<g tabindex="0" role="button" aria-label="${v} ppm"><path d="M${x(v)} 62V13" stroke="currentColor" stroke-width="2.1"/><circle cx="${x(v)}" cy="13" r="4" fill="currentColor"/></g>`).join("")}
    </svg>
    <div class="art-bottom"><span></span><a href="app/"></a></div>`;
  const el = sel => root.querySelector(sel);
  const canvas = el("canvas"), ctx = canvas.getContext("2d");
  const marks = [...root.querySelectorAll("g")];
  function render() {
    const [v,idx,hs] = peaks[selected];
    el(".art-info b").textContent = v.toFixed(1);
    el(".art-sub").textContent = "ppm   ·   C #" + idx;
    el(".art-info p").textContent = hs.length ? "HSQC · δ ¹H\n" + hs.join(" / ") : T("无直接相连氢","No bonded H");
    marks.forEach((g,i)=>g.setAttribute("aria-pressed",String(i===selected)));
    ctx.clearRect(0,0,860,490);
    projected = atoms.map(([e,x,y,z],i)=>{
      const X = Math.cos(ay)*x + Math.sin(ay)*z;
      const Z = -Math.sin(ay)*x + Math.cos(ay)*z;
      return {i,e,x:-(Math.cos(ax)*y-Math.sin(ax)*Z),y:X,z:Math.sin(ax)*y+Math.cos(ax)*Z};
    });
    const scale = Math.min(355/Math.max(...projected.map(a=>Math.abs(a.x))),196/Math.max(...projected.map(a=>Math.abs(a.y)),2.4));
    for(const atom of projected) {
      atom.x = 423 + scale * atom.x;
      atom.y = 245 + scale * atom.y;
    }
    const objects = [...projected,...bonds.map(([a,b,n])=>({a:projected[a],b:projected[b],n,z:(projected[a].z+projected[b].z)/2}))];
    for (const o of objects.sort((a,b)=>a.z-b.z)) {
      if(o.a) {
        const {a,b,n}=o, angle=Math.atan2(b.y-a.y,b.x-a.x);
        const dx = Math.cos(angle)*16, dy = Math.sin(angle)*16;
        const grad=ctx.createLinearGradient(a.x,a.y,b.x,b.y);
        grad.addColorStop(0,a.e==="O"?"#de624e":"#55767c");
        grad.addColorStop(1,b.e==="O"?"#de624e":"#55767c");
        ctx.strokeStyle=grad; ctx.lineWidth=n===2?7:12; ctx.lineCap="round";
        for(const off of n===2?[-7,7]:[0]){
          const px=Math.sin(angle)*off,py=-Math.cos(angle)*off;
          ctx.beginPath();ctx.moveTo(a.x+px+dx,a.y+py+dy);ctx.lineTo(b.x+px-dx,b.y+py-dy);ctx.stroke();
        }
      } else {
        const {x,y,i,e}=o, r=(e==="O"?26:23)+o.z*1.5;
        const g=ctx.createRadialGradient(x-r*.37,y-r*.46,r*.03,x,y,r);
        const palette=i===idx?["#fffbc2","#ffc344","#d57007"]:e==="O"?["#ffc2a9","#f47759","#ae3425"]:["#9dbdc5","#385560","#0f2d38"];
        palette.forEach((c,j)=>g.addColorStop(j*.5,c));
        ctx.beginPath();ctx.arc(x,y,r,0,Math.PI*2);ctx.fillStyle=g;ctx.fill();
      }
    }
    const a=projected[idx];
    ctx.beginPath();ctx.arc(a.x,a.y,35,0,Math.PI*2);ctx.lineWidth=3;ctx.strokeStyle="#e59322";ctx.stroke();
  }
  function labels() {
    el(".art-head strong").textContent=T("青蒿素","Artemisinin");
    el(".art-key a").textContent=T("实验峰位 · 雷丁大学 ↗","Experimental shifts · Reading ↗");
    el(".art-bottom span").textContent=T("拖动旋转 · 选峰看原子 · 等高示意","Drag to rotate · Select a peak · Equal heights");
    el(".art-bottom a").textContent=T("预测碳谱 →","Predict ¹³C →");
    const prompt = T("预测青蒿素在 CDCl3 中的 ¹³C NMR。","Predict the 13C NMR of artemisinin in CDCl3. ");
    el(".art-bottom a").href="app/?prompt="+encodeURIComponent(prompt+JSON.stringify({smiles,solvent:"CDCl3"}));
    render();
  }
  marks.forEach((g,i)=>{
    const pick=()=>{selected=i;render();};
    g.onfocus=pick;g.onclick=pick;
    g.onkeydown=e=>{if([" ","Enter"].includes(e.key)){e.preventDefault();pick();}};
  });
  el("svg").onpointermove=e=>{
    const rect=el("svg").getBoundingClientRect();
    const at=(e.clientX-rect.left)*597/rect.width;
    const best=peaks.reduce((a,p,i)=>Math.abs(x(p[0])-at)<Math.abs(x(peaks[a][0])-at)?i:a,0);
    if(Math.abs(x(peaks[best][0])-at)<12 && selected!==best){selected=best;render();}
  };
  canvas.onpointerdown=e=>{start=[e.clientX,e.clientY];canvas.setPointerCapture(e.pointerId);};
  canvas.onlostpointercapture=()=>start=null;
  canvas.onpointermove=e=>{
    if(start){
      ax+=(e.clientX-start[0])*.014;ay+=(e.clientY-start[1])*.014;
      start=[e.clientX,e.clientY];render();
    }else{
      const r=canvas.getBoundingClientRect();
      const hit=projected.filter(a=>a.e==="C" && Math.hypot(a.x-(e.clientX-r.left)*860/r.width,a.y-(e.clientY-r.top)*490/r.height)<28).sort((a,b)=>b.z-a.z)[0];
      if(hit){selected=peaks.findIndex(p=>p[1]===hit.i);render();}
    }
  };
  canvas.onkeydown=e=>{
    if(!e.key.startsWith("Arrow"))return;
    e.preventDefault();ay+=({"ArrowLeft":-.2,"ArrowRight":.2}[e.key]||0);
    ax+=({"ArrowUp":-.2,"ArrowDown":.2}[e.key]||0);render();
  };
  labels();
  document.addEventListener("oms:language",labels);
})().catch(()=>{document.getElementById("molecular-specimen").textContent="Artemisinin · C₁₅H₂₂O₅";});
