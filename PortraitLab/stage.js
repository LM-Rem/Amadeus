"use strict";
const el=id=>document.getElementById(id);
const ctx=el("view").getContext("2d");
const timeline=el("time");
let shot="scene",seed=17,t=0,cut=null,playing=false,last=0,request=0;
function pose() {
  const frameTime=Math.floor(t*24/1000+1e-8)*1000/24;
  return cut?Motion.interrupt(cut.pose,t-cut.at):Motion.sample(shot,frameTime,seed);
}
function render() {
  const p=pose();
  drawModel(ctx,p);
  timeline.value=t;
  el("stamp").textContent=(t/1000).toFixed(3)+" s　/　"+timeline.max/1000+" s　"+(cut?"已打断":"");
  el("readout").textContent=Object.entries(p).map(([k,v])=>k+" "+v.toFixed(2)).join("　");
}
function play(on) {
  cancelAnimationFrame(request);
  playing=on;
  if(on) {
    last=performance.now();
    request=requestAnimationFrame(tick);
  }
  el("play").textContent=playing?"暂停":t>=+timeline.max?"重播":"播放";
}
function tick(now) {
  t=Math.min(+timeline.max,t+Math.max(0,now-last));
  last=now;
  render();
  if(t>=+timeline.max) play(false);
  else request=requestAnimationFrame(tick);
}
function seek(ms) {
  shot=el("shot").value;
  seed=Number(el("seed").value);
  timeline.max=Motion.duration[shot];
  cut=null;
  t=Math.min(+timeline.max,Math.max(0,ms));
  play(false);
  render();
}
el("shot").onchange=el("seed").onchange=el("reset").onclick=()=>seek(0);
el("play").onclick=()=>{
  if(t>=+timeline.max) seek(0);
  play(!playing);
};
el("cut").onclick=()=>{
  cut={pose:pose(),at:t};
  timeline.max=Math.ceil(t+1300);
  render();
  play(true);
};
timeline.oninput=()=>seek(Number(timeline.value));
el("prev").onclick=()=>seek((Math.round(t*24/1000)-1)*1000/24);
el("next").onclick=()=>seek((Math.round(t*24/1000)+1)*1000/24);
el("show").onchange=()=>{el("readout").hidden=!el("show").checked;};
const marks=[];
el("mark").onclick=()=>{
  const entry={shot,seed,ms:Math.round(t),interrupted:Boolean(cut),pose:pose()};
  marks.push(entry);
  const line=document.createElement("li");
  line.textContent=shot+" / "+seed+"　"+entry.ms+" ms"+(cut?"　打断后":"");
  el("marks").append(line);
};
el("clear").onclick=()=>{
  marks.length=0;
  el("marks").replaceChildren();
};
el("save").onclick=()=>{
  const data={version:2,shot,seed,fps:24,source:"manual",marks,frames:Motion.frames(shot,seed)};
  const a=document.createElement("a");
  a.href=URL.createObjectURL(new Blob([JSON.stringify(data)],{type:"application/json"}));
  a.download=shot+"-"+seed+".json";
  a.click();
  setTimeout(()=>URL.revokeObjectURL(a.href),1000);
};
seek(0);
