// Read only the dedicated, fresh headless renderer started by the Python fixture.
import fs from "node:fs/promises";
import path from "node:path";
const [profile, expected, out, trial] = process.argv.slice(2);
const wait = ms => new Promise(resolve=>setTimeout(resolve,ms));
const stem = expected.slice(0,expected.lastIndexOf("/") + 1);
const locationOrigin = new URL(expected).origin;
const deadline = Date.now() + 25000;
let target, port;
while (Date.now() < deadline && !target) {
  try {
    port=(await fs.readFile(path.join(profile,"DevToolsActivePort"),"utf8")).split("\n")[0];
    if (!/^\d{1,5}$/.test(port)) throw Error("Invalid debug port");
    const targets=await (await fetch("http://127.0.0.1:"+port+"/json/list")).json();
    target=targets.find(page=>page.type==="page" && page.url===expected);
  } catch (_) {}
  if (!target) await wait(75);
}
if (!target) throw Error("No owned role renderer");
const endpoint=new URL(target.webSocketDebuggerUrl);
if (endpoint.protocol!=="ws:" || endpoint.hostname!=="127.0.0.1" || endpoint.port!==port) {
  throw Error("Unexpected browser endpoint");
}
const socket=new WebSocket(endpoint);
const calls=new Map();
let number=0;
const requests=new Set();
const must=(truth,label)=>{if(!truth) throw Error(label);};
socket.addEventListener("message", e=>{
  const r=JSON.parse(e.data);
  if (r.method==="Network.requestWillBeSent") requests.add(r.params.request.url);
  const previous=calls.get(r.id);
  if (!previous) return;
  calls.delete(r.id);
  if (r.error) previous[1](Error(r.error.message)); else previous[0](r.result);
});
await new Promise((resolve,reject)=>{
  socket.addEventListener("open",resolve,{once:true});
  socket.addEventListener("error",reject,{once:true});
});
function call(method,params={}){
  return new Promise((resolve,reject)=>{
    const id=++number;
    calls.set(id,[resolve,reject]);
    socket.send(JSON.stringify({id,method,params}));
  });
}
async function evaluate(expression){
  const r=await call("Runtime.evaluate",{expression,returnByValue:true,awaitPromise:true});
  if (r.exceptionDetails) throw Error(r.exceptionDetails.exception?.description || r.exceptionDetails.text);
  return r.result.value;
}
const stateText = `({
  ready:document.body?.dataset.ready==="true",
  params:document.body?.dataset.params||"",
  mouth:Number(document.body?.dataset.mouth||0),
  checked:[...document.querySelectorAll('#framing [aria-pressed="true"]')].map(e=>e.dataset.frame),
  enabled:[...document.querySelectorAll('#framing button:not(:disabled)')].map(e=>e.dataset.frame),
  canvas:[document.querySelector('canvas')?.width,document.querySelector('canvas')?.height],
  overlays:['#framing','output'].map(s=>{const r=document.querySelector(s)?.getBoundingClientRect();return r&&[r.left,r.top,r.right,r.bottom]}),
  error:document.body?.dataset.error||""
})`;
let state;
async function until(predicate,note){
  const end=Date.now()+4000;
  while(Date.now()<end){
    state=await evaluate(stateText);
    if (state.error) throw Error("Role initialization failed: "+state.error);
    if (predicate(state)) return;
    await wait(28);
  }
  throw Error(note+" "+JSON.stringify(state));
}
async function size(width,height){
  await call("Emulation.setDeviceMetricsOverride",{width,height,deviceScaleFactor:1,mobile:false});
  await until(s=>s.canvas[0]===width && s.canvas[1]===height,"Canvas did not refit");
  for (const [x,y,r,b] of state.overlays){
    must(x>=0&&y>=0&&r<=width&&b<=height,"Framing/status controls off screen");
  }
  const [a,b]=state.overlays;
  must(a[2]<=b[0]||b[2]<=a[0]||a[3]<=b[1]||b[3]<=a[1],"Framing and readiness surfaces overlap");
}
async function select(mode){
  await evaluate(`document.querySelector('[data-frame="${mode}"]').click(); null`);
  await until(s=>s.checked.join()==mode,"Selection did not change");
  await wait(90);
}
async function capture(name,canvas=true){
  await evaluate(`for (const e of document.querySelectorAll('header,output,#framing')) e.style.visibility="hidden";
    document.querySelector("canvas").style.visibility=${JSON.stringify(canvas?"visible":"hidden")}; null`);
  await wait(60);
  const shot=await call("Page.captureScreenshot",{format:"png",fromSurface:true});
  await fs.writeFile(path.join(out,name+".png"),Buffer.from(shot.data,"base64"));
  await evaluate(`for (const e of document.querySelectorAll('header,output,#framing,canvas')) e.style.visibility=""; null`);
}
try {
  await call("Network.enable");
  await until(s=>s.ready&&s.params.includes("ParamMouthOpenY"),"No real role frame");
  must(state.checked.join()==="fit"&&state.enabled.join()==="fit,half,close","Wrong cold default or disabled controls");
  const params=state.params;
  await size(520,710);
  if(trial==="cold"){
    await capture("cold");
    console.log(JSON.stringify({cold:true,params}));
  } else {
    await until(s=>s.mouth>.5,"The numeric pose never arrived");
    for (const mode of ["half","close","fit"]) {
      await select(mode);
      must(state.mouth>.5&&state.params===params,"Framing interrupted the existing numeric pose");
    }
    console.log(JSON.stringify({event:"neutral"}));
    await until(s=>s.mouth===0,"Role did not return to a neutral mouth");
    await capture("bg",false);
    await capture("fit");
    await select("half");
    await capture("half");
    await select("close");
    await capture("close");
    await size(340,520);
    must(state.checked.join()==="close"&&state.mouth===0&&state.params===params,"Narrow window changed neutral scope/selection");
    await capture("small_bg",false);
    await capture("small_close");
    await size(800,450);
    must(state.checked.join()==="close","Wide window changed selection");
    await select("half");
    await capture("wide_bg",false);
    await capture("wide_half");
    await size(520,710);
    await select("fit");
    await capture("restored");
    must(state.mouth===0&&state.params===params,"Framing changed pose/parameter binding");
    const site = await evaluate(`({
      url:location.href,
      keys:[...Object.keys(localStorage),...Object.keys(sessionStorage)],
      cookies:document.cookie,
      resources:performance.getEntriesByType("resource").map(e=>e.name)
    })`);
    must(site.url===expected&&site.keys.length===0&&!site.cookies,"Framing left persisted data");
    for (const request of site.resources) requests.add(request);
    const suffixes=[...requests].filter(url=>url!=="data:,").map(url=>{
      const loc=new URL(url);
      const kind=loc.protocol==="data:" ? "inline data" : loc.origin===locationOrigin ? loc.pathname.split("/").at(-1) : loc.origin;
      must(url.startsWith(stem),"Unexpected role resource type: "+kind);
      return url.slice(stem.length);
    });
    must(suffixes.includes("pose.json"),"Pose route missing");
    console.log(JSON.stringify({params,paths:suffixes.sort()}));
  }
} finally {
  if (socket.readyState===WebSocket.OPEN) {
    await new Promise(resolve=>{
      const t=setTimeout(resolve,650);
      socket.addEventListener("close",()=>{clearTimeout(t);resolve();},{once:true});
      socket.close();
    });
  }
}
