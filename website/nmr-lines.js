// Draw a visual envelope of broadened peak positions, never a simulated acquisition.
// Each line includes its original center. Overlaps use max, not a sum that could
// move an apex or imply measured intensities for a list of shifts.
(() => {
  let sequence=0;
  window.drawNmrLines=(svg,peaks,{left,right,base,width=2,color="#007b70",stroke=1.65})=>{
    if(!peaks.length)return;
    const add=(parent,tag,attrs)=>{
      const el=document.createElementNS(svg.namespaceURI,tag);
      for(const [key,value] of Object.entries(attrs))el.setAttribute(key,value);
      parent.append(el);
      return el;
    };
    const id="nmr-fill-"+(++sequence);
    const gradient=add(add(svg,"defs",{}),"linearGradient",{id,x1:0,x2:0,y1:0,y2:1});
    for(const [offset,opacity] of [[0,.49],[.68,.22],[1,.055]]){
      add(gradient,"stop",{offset,"stop-color":color,"stop-opacity":opacity});
    }
    const grid=new Set([left,right]);
    const direction=Math.sign(peaks.find(([,h])=>h)?.[1]||1);
    for(let px=left;px<right;px+=.4)grid.add(px);
    for(const [x] of peaks)if(x>=left&&x<=right)grid.add(x);
    const samples=[...grid].sort((a,b)=>a-b).map(x=>[x,0]);
    // Evaluate the envelope on the shared grid, including all neighboring centers.
    for(const [x,h] of peaks){
      if(!Number.isFinite(x+h))continue;
      let lo=0,hi=samples.length;
      while(lo<hi){
        const m=(lo+hi)>>1;
        if(samples[m][0]<x-16*width)lo=m+1;
        else hi=m;
      }
      for(let j=lo;j<samples.length&&samples[j][0]<=x+16*width;j++){
        const s=samples[j],q=((s[0]-x)/width)**2;
        s[1]=Math.max(s[1],Math.abs(h)*(.91/(1+q)+.09/(1+q/10))*(1-q/256));
      }
    }
    const d=samples.map(([x,h],i)=>(i?"L":"M")+x.toFixed(3)+" "+(base-direction*h).toFixed(2)).join("");
    add(svg,"path",{d:d+"L"+right+" "+base+"H"+left+"Z",fill:"url(#"+id+")","pointer-events":"none"});
    add(svg,"path",{class:"nmr-trace",d,stroke:color,"stroke-width":stroke,fill:"none","stroke-linejoin":"round","pointer-events":"none"});
  };
})();
