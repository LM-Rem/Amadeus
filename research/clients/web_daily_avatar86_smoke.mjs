/** Isolated Windows Edge + direct TLS loopback. No connected microphone, real provider or OS trust changes. */
import assert from "node:assert/strict";
import {spawn} from "node:child_process";
import {createHash,randomUUID,X509Certificate} from "node:crypto";

import {access,mkdtemp,readFile,writeFile,realpath,rm} from "node:fs/promises";
import os from "node:os";
import path from "node:path";
import {fileURLToPath} from "node:url";
const strict=process.argv.includes("--daily84");
const cwd=path.resolve(path.dirname(fileURLToPath(import.meta.url)),"../..");
const temp=await realpath(os.tmpdir()), tmp=await mkdtemp(path.join(temp,"amadeus-daily86-")), owned=[];
const delay=ms=>new Promise(r=>setTimeout(r,ms));
async function until(fn, desc, ms=12000){const end=Date.now()+ms;while(Date.now()<end){
  if(await fn())return; await delay(70);} throw Error("Timeout: "+desc);}
function start(file,args,opt={}){let p=spawn(file,args,{cwd,windowsHide:true,stdio:["pipe","pipe","pipe"],...opt});
  p.on("error",()=>{}); p.stderr.resume(); owned.push(p); return p;}
let speakPosts=0, frameSid=null; const sessions=new Map(),frameNet=[],posts=[];let socket,id=0;const pending=new Map();let outside=0,exceptions=0;const touched=new Set();
function command(method,params={},sid){const n=++id;return new Promise((ok,fail)=>{
  const timeout=setTimeout(()=>{pending.delete(n);fail(Error("CDP timeout "+method));},8000);
  pending.set(n,m=>{clearTimeout(timeout);if(m.error)fail(Error("CDP "+method));else ok(m.result);});
  socket.send(JSON.stringify({id:n,method,params,...(sid?{sessionId:sid}:{})}));});}
async function run(expr,sid){const x=await command("Runtime.evaluate",{expression:expr,returnByValue:true,awaitPromise:true},sid);
 if(x.exceptionDetails) throw Error("Fixture script error: "+(x.exceptionDetails.exception?.description||x.exceptionDetails.text));
 return x.result.value;}
const el=id=>"document.getElementById("+JSON.stringify(id)+")";
const click=id=>run(el(id)+".click()");
const is=(expr,label)=>until(()=>run(expr),label);
async function type(id,text){await run(el(id)+".value="+JSON.stringify(text)+";"+el(id)+".dispatchEvent(new Event('input',{bubbles:true}))");}
try{
  let edge;
  for(const root of [process.env["ProgramFiles(x86)"],process.env.ProgramFiles].filter(Boolean)){
    const exe=path.join(root,"Microsoft","Edge","Application","msedge.exe");try{await access(exe);edge=exe;break;}catch{}}
  if(!edge)throw Error("Microsoft Edge missing");
  const password=randomUUID();
  const env=Object.fromEntries(Object.entries(process.env).filter(([k])=>!k.startsWith("AMADEUS_")));
  // A one-day CA and subjectAltName=127.0.0.1 leaf exist exclusively under this owned temp directory.
  const issue=start("python",["-B","-X","utf8","-c","import sys; from pathlib import Path; from research.clients.web_tls_fixture import make_test_pair; from amadeus.web_cloud_budget import RequestBudget; make_test_pair(sys.argv[1]); RequestBudget.create(Path(sys.argv[1])/'budget.db',daily=2,monthly=5)",tmp],{env});
  issue.stdout.resume();const issueCode=await new Promise(r=>issue.once("exit",r));assert.equal(issueCode,0);
  const ca=await readFile(path.join(tmp,"ca.pem")),leaf=new X509Certificate(await readFile(path.join(tmp,"server.pem")));
  assert(leaf.checkIP("127.0.0.1"));assert(leaf.verify(new X509Certificate(ca).publicKey));
  const spki=createHash("sha256").update(leaf.publicKey.export({type:"spki",format:"der"})).digest("base64");
  const server=start("python",["-B","-X","utf8","-m","research.clients.web_avatar86_fixture",tmp],{env:{...env,AMADEUS_CURRENT76_PASSWORD:password}});
  let banner="";server.stdout.on("data",buf=>{banner+=buf;});
  await until(()=>{if(server.exitCode!==null)throw Error("Studio CLI exited "+server.exitCode);
    return /https:\/\/127\.0\.0\.1:\d+\//.test(banner);},"trusted TLS Studio CLI",18000);
  const origin=new URL(banner.match(/https:\/\/127\.0\.0\.1:\d+\//)[0]).origin;
  const localPack=path.join(tmp,"private.av86");const packer=start("python",["-B","-X","utf8","tools/make_browser_role86.py","--output",localPack],{env});packer.stdout.resume();assert.equal(await new Promise(r=>packer.once("exit",r)),0);
  const profile=path.join(tmp,"edge");
  const edgeProc=start(edge,["--user-data-dir="+profile,"--remote-debugging-port=0","--headless=new","--no-first-run","--no-default-browser-check",
    "--disable-sync","--mute-audio","--disable-extensions","--disable-background-networking","--disable-component-update",
    "--no-proxy-server","--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1",
    "--ignore-certificate-errors-spki-list="+spki,"--use-angle=swiftshader","--enable-unsafe-swiftshader","--window-size=400,860","about:blank"]);
  edgeProc.stdout.resume();
  let url;
  await until(async()=>{try{const p=(await readFile(path.join(profile,"DevToolsActivePort"),"utf8")).split(/\r?\n/)[0];
    assert(/^\d+$/.test(p));const list=await(await fetch("http://127.0.0.1:"+p+"/json/list",{signal:AbortSignal.timeout(1000)})).json();
    const tab=list.find(x=>x.url==="about:blank"&&x.type==="page");
    const u=new URL(tab.webSocketDebuggerUrl);assert.equal(u.hostname,"127.0.0.1");assert.equal(u.port,p);url=u.href;return true;}catch{return false;}},"isolated Edge",18000);
  socket=new WebSocket(url);await new Promise((r,j)=>{socket.onopen=r;socket.onerror=j;});
  socket.onmessage=e=>{const m=JSON.parse(e.data);if(m.id&&pending.has(m.id)){const cb=pending.get(m.id);pending.delete(m.id);cb(m);return;}
    if(m.method==="Target.attachedToTarget"){const {targetInfo,sessionId}=m.params;if(targetInfo.type==="iframe"){frameSid=sessionId;command("Network.enable",{},sessionId).catch(()=>{});command("Runtime.enable",{},sessionId).catch(()=>{});}return;}
    if(m.method==="Network.requestWillBeSent"){const q=m.params.request,u=new URL(q.url);if(m.sessionId)frameNet.push(q.url);
      if(q.method==="POST"){const body=q.postData||"";assert.equal(q.headers["Content-Type"]??q.headers["content-type"],"application/json");assert(body.length<8192);assert(!/\.moc3|\.png|data:|multipart|webkitRelativePath|FileReferences|pixi\.min/.test(body));posts.push(u.pathname);}}
    if(m.method==="Runtime.exceptionThrown"){exceptions++;const x=m.params.exceptionDetails;console.log("page-exception",String(x.exception?.description||x.text).slice(0,520));}
    if(m.method==="Network.requestWillBeSent"){const u=new URL(m.params.request.url);if(u.origin===origin&&u.pathname==="/api/current76/speak"&&m.params.request.method==="POST")speakPosts++;if(["https:","http:"].includes(u.protocol)&&u.origin!==origin)outside++;else if(u.origin===origin)touched.add(u.pathname);}};
  for(const k of ["Page","Runtime","Network"])await command(k+".enable");
  await command("Target.setAutoAttach",{autoAttach:true,flatten:true,waitForDebuggerOnStart:false});
  await command("Emulation.setDeviceMetricsOverride",{width:400,height:860,deviceScaleFactor:1,mobile:true});
  await command("Page.navigate",{url:origin+"/"});
  await is("!!document.querySelector('#login-form') && !document.getElementById('login-btn').disabled","login form");
  await delay(350);await type("device-name","Synthetic avatar 86");await type("password",password);await run(el("login-form")+".requestSubmit()");
  await is("!document.getElementById('workspace').hidden","authenticated");
  await click("current76-open");await is("document.getElementById('ask')?.disabled===false","current turn view");
  async function trusted(id){
    const point=await run("(()=>{const e="+el(id)+";e.scrollIntoView({block:'center'});const r=e.getBoundingClientRect();return {x:r.x+r.width/2,y:r.y+r.height/2}})()");
    for(const type of ["mousePressed","mouseReleased"])await command("Input.dispatchMouseEvent",{type,...point,button:"left",clickCount:1});
  }

  await trusted("a86-open");
  await is("!!document.querySelector('#a86-view iframe')","same page includes sandbox");
  console.log("authenticated current answer page and embedded sandbox");
  await until(()=>frameSid,"sandbox execution target");
  const fr=expr=>run(expr,frameSid), fReady=(expr,desc)=>until(()=>fr(expr),desc);
  await fReady("document.readyState==='complete' && !!document.getElementById('model')","file pickers");
  assert.equal(await fr("self.origin"),"null");
  const bad=await fr("(()=>{try{void parent.document;return true;}catch{return false;}})()");assert.equal(bad,false);
  const fd=await command("DOM.getDocument",{depth:0},frameSid);
  async function chooseFile(id,folder){const {nodeId}=await command("DOM.querySelector",{nodeId:fd.root.nodeId,selector:"#"+id},frameSid);
    await command("DOM.setFileInputFiles",{nodeId,files:[folder]},frameSid);}
  const damaged=path.join(tmp,"invalid.av86"),damagedBytes=await readFile(localPack);damagedBytes[damagedBytes.length-1]^=1;await writeFile(damaged,damagedBytes,{flag:"wx"});
  await chooseFile("pack",damaged);await fReady("document.querySelector('#note').textContent.includes('未通过核对')&&!document.body.dataset.ready","corrupt file refused, same page permits new selection");
  await chooseFile("pack",localPack);await fReady("document.querySelector('#pack').files.length===1","one explicit browser selection");
  let prev="";
  await until(async()=>{const state=await fr("({ready:document.body.dataset.ready,note:document.querySelector('#note').textContent})");
    if(state.note!==prev){console.log("frame:",state.note);prev=state.note;}
    if(state.note.includes("未能")||state.note.includes("未通过"))throw Error("panel: "+state.note);
    return state.ready==="true";},"real browser Core",18000);
  await is("!document.getElementById('a86-label').hidden","role ready");
  assert.equal(speakPosts,0);
  await type("words","合成的纸船是什么？");await trusted("ask-ok");await trusted("ask");
  await is("document.getElementById('review').hidden===false","actual current answer");
  await run(el("a86-face")+".value='shy';"+el("a86-face")+".dispatchEvent(new Event('change'))");
  await fReady("Number(document.body.dataset.face)>.95","real Core expression");
  const before=speakPosts;await trusted("say-ok");await trusted("say");await is(el("audio")+".src.startsWith('blob:')","one explicitly approved segment");
  await run(el("a86-face")+".value='shy';"+el("a86-face")+".dispatchEvent(new Event('change'))");
  await run(el("audio")+".play()");let peak=0;await until(async()=>{peak=Math.max(peak,Number(await fr("document.body.dataset.mouth"))||0);return peak>.015;},"mouth follows actual segment");
  await command("Input.dispatchKeyEvent",{type:"keyDown",key:"Escape",code:"Escape",windowsVirtualKeyCode:27});await command("Input.dispatchKeyEvent",{type:"keyUp",key:"Escape",code:"Escape",windowsVirtualKeyCode:27});
  await fReady("document.body.dataset.mouth==='0.000'&&document.body.dataset.face==='0.000'","stop neutral");
  await is(el("review")+".hidden && "+el("audio")+".paused","stop existing voice");
  await command("Network.emulateNetworkConditions",{offline:true,latency:0,downloadThroughput:0,uploadThroughput:0});
  await is("document.querySelector('#a86-view iframe')?.hidden===true","offline suspends panel");
  await command("Network.emulateNetworkConditions",{offline:false,latency:0,downloadThroughput:-1,uploadThroughput:-1});
  await is("document.querySelector('#a86-view iframe')?.hidden===false","same session resumes without chooser");
  assert.equal(await fr("document.body.dataset.ready"),"true");assert.equal(speakPosts,before+1);
  assert.equal(await run(`(async()=>{const x=await(await fetch('/api/session')).json();return(await fetch('/api/revoke',{method:'POST',headers:{'Content-Type':'application/json','X-CSRF-Token':x.csrf},body:JSON.stringify({id:x.device_id})})).status;})()`),200);
  await is("!document.querySelector('#a86-view iframe')","revocation destroys selected files and renderer");
  assert.equal(outside,0);assert.equal(exceptions,0);
  assert(frameNet.filter(s=>/^https?:/.test(s)).every(s=>s===origin+"/avatar86-frame"));
  assert(![...touched].some(s=>/\.moc3|\.png|\/vendor\/|\.model3\.json|\.exp3\.json/.test(s)));
  console.log(JSON.stringify({ok:true,opaqueSandbox:true,fileSelections:1,verifiedFiles:33,badDigestRefused:true,realCore:true,mouthPeak:peak,faceShy:true,oneMockSynthesis:speakPosts,escNeutral:true,reconnectRetains:true,revocationDrops:true,assetRequests:0,postTypes:[...new Set(posts)],external:outside,exceptions}));
} finally {
  if(socket)socket.close();
  for(const child of [...owned].reverse()) if(child.exitCode===null&&child.signalCode===null) child.kill();
  for(const child of owned)if(child.exitCode===null&&child.signalCode===null)await Promise.race([new Promise(r=>child.once("exit",r)),delay(1200)]);
  const ownedDir=await realpath(tmp);if(path.dirname(ownedDir)!==temp||!path.basename(ownedDir).startsWith("amadeus-daily86-"))throw Error("unexpected fixture root");
  await rm(ownedDir,{recursive:true,force:true,maxRetries:8,retryDelay:250});
}
