// The conformer and the curated reference share the input SMILES atom order.
(async () => {
  const root = document.getElementById("molecular-specimen");
  if (!root) return;
  const zh = () => document.documentElement.lang.startsWith("zh");
  const T = (a,b) => zh() ? a : b;
  const response = await fetch("assets/specimen/artemisinin.json?view=2d-1");
  if (!response.ok) return;
  const {atoms, bonds, peaks, smiles, diagram} = await response.json();
  let ax = -.34, ay = -.51, selected = 2, start, projected;
  const paper = "https://research.reading.ac.uk/chemical-analysis-facility/wp-content/uploads/sites/252/2023/01/interpretationofexperimentsfromiconnmrpdf-1.pdf";
  const x = ppm => 24 + (180-ppm)*3.05;
  root.innerHTML = `
    <div class="art-head"><div><small>ARTEMISININ</small><strong></strong></div>
      <a target="_blank" rel="noopener" href="https://pubchem.ncbi.nlm.nih.gov/compound/68827">C₁₅H₂₂O₅ ↗</a></div>
    <div class="art-view">
      <div class="art-model">
        <svg class="art-structure" viewBox="45 0 270 255" role="group" aria-label="Artemisinin 2D">
          <circle class="atom-halo" r="14" fill="#ffe4be"/>
          ${diagram.paths}
          ${peaks.map(([,i],k)=>`<circle data-carbon="${k}" cx="${diagram.coords[i][0]}" cy="${diagram.coords[i][1]}" r="10" fill="transparent"/>`).join("")}
          <circle class="atom-dot" r="5.6" fill="#ed762b" stroke="#fff" stroke-width="1.8" pointer-events="none"/>
        </svg>
        <canvas hidden width="860" height="490" tabindex="0" aria-label="Artemisinin 3D"></canvas>
      </div>
      <div class="art-info">
        <div class="art-switch"><button aria-pressed="true">2D</button><button aria-pressed="false">3D</button></div>
        <span class="art-sub"></span><div><b></b> ppm</div><p></p>
        <div class="art-step"><button>←</button><span></span><button>→</button></div>
      </div>
    </div>
    <div class="art-key"><strong>¹³C NMR &nbsp; / &nbsp; CDCl₃</strong><a target="_blank" rel="noopener" href="${paper}"></a></div>
    <svg class="art-plot" viewBox="0 0 597 89" role="group" aria-label="¹³C NMR">
      ${[180,150,120,90,60,30,0].map(v=>`<path d="M${x(v)} 4v60" stroke="#d7e3df" stroke-dasharray="2 4"/><text x="${x(v)}" y="79" text-anchor="middle">${v}</text>`).join("")}
      <path d="M18 62H580" stroke="#97b1ae"/>
      ${peaks.map(([v],i)=>`<g tabindex="0" role="button" aria-label="${v} ppm"><rect x="${x(v)-3}" width="6" y="6" height="56" fill="transparent"/><circle cx="${x(v)}" cy="13" r="4" fill="currentColor"/></g>`).join("")}
    </svg>
    <div class="art-bottom"><span></span><a href="app/"></a></div>`;
  const el = sel => root.querySelector(sel);
  const canvas = el("canvas"), ctx = canvas.getContext("2d");
  drawNmrLines(el(".art-plot"),peaks.map(([ppm])=>[x(ppm),49]),{left:18,right:580,base:62,width:1.55,stroke:1.45});
  const marks = [...root.querySelectorAll(".art-plot g")];
  marks.forEach(g=>el(".art-plot").append(g));
  const pick=i=>{ selected=(i+peaks.length)%peaks.length;render(); };
  el(".art-step button").onclick=()=>pick(selected-1);
  el(".art-step button:last-child").onclick=()=>pick(selected+1);
  root.querySelectorAll(".art-switch button").forEach((button,i)=>button.onclick=()=>{
    canvas.hidden=i===0;
    el(".art-structure").style.display=i?"none":"block";
    root.querySelectorAll(".art-switch button").forEach(n=>n.setAttribute("aria-pressed",String(n===button)));
    labels();
  });
  root.querySelectorAll("[data-carbon]").forEach(node=>{
    node.onpointerenter=node.onclick=()=>pick(+node.dataset.carbon);
  });
  function render() {
    const [v,idx,hs] = peaks[selected];
    el(".art-info b").textContent = v.toFixed(1);
    el(".art-sub").textContent = "δ ¹³C   ·   C #" + idx;
    el(".art-step span").textContent = (selected+1)+" / "+peaks.length;
    for(const selector of [".atom-dot",".atom-halo"]){
      const dot=el(selector);
      dot.setAttribute("cx",diagram.coords[idx][0]);
      dot.setAttribute("cy",diagram.coords[idx][1]);
    }
    el(".art-info p").textContent = hs.length ? "HSQC · δ ¹H\n" + hs.join(" / ") : T("无直接相连氢","No bonded H");
    marks.forEach((g,i)=>g.setAttribute("aria-pressed",String(i===selected)));
    if(canvas.hidden)return;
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
    el(".art-head small").hidden=!zh();
    el(".art-head strong").textContent=T("青蒿素","Artemisinin");
    el(".art-key a").textContent=T("实验峰位 · 雷丁大学 ↗","Experimental shifts · Reading ↗");
    el(".art-bottom span").textContent=canvas.hidden?T("选择原子或谱峰联动查看 · 等高展宽示意","Select an atom or peak · Equal-height illustration"):T("拖动旋转 · 选峰看原子 · 等高展宽示意","Drag to rotate · Select a peak · Equal-height illustration");
    el(".art-step button").setAttribute("aria-label",T("上一个峰","Previous peak"));
    el(".art-step button:last-child").setAttribute("aria-label",T("下一个峰","Next peak"));
    el(".art-bottom a").textContent=T("预测碳谱 →","Predict ¹³C →");
    const prompt = T("预测青蒿素在 CDCl3 中的 ¹³C NMR。","Predict the 13C NMR of artemisinin in CDCl3. ");
    el(".art-bottom a").href="app/?prompt="+encodeURIComponent(prompt+JSON.stringify({smiles,solvent:"CDCl3"}));
    render();
  }
  marks.forEach((g,i)=>{
    const choose=()=>{selected=i;render();};
    g.onfocus=choose;g.onclick=choose;
    g.onkeydown=e=>{if([" ","Enter"].includes(e.key)){e.preventDefault();choose();}};
  });
  el(".art-plot").onpointermove=e=>{
    const rect=el(".art-plot").getBoundingClientRect();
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
