/** Disposable Windows Edge/HTTPS acceptance, synthetic content only; no OS trust changes. */
import assert from "node:assert/strict";
import {spawn} from "node:child_process";
import {createHash, randomUUID, X509Certificate} from "node:crypto";
import {access,mkdtemp,readFile,realpath,rm} from "node:fs/promises";
import os from "node:os";
import path from "node:path";
import {fileURLToPath} from "node:url";
const cwd=path.resolve(path.dirname(fileURLToPath(import.meta.url)),"../..");
const temp=await realpath(os.tmpdir()), tmp=await mkdtemp(path.join(temp,"amadeus-memory57-")), owned=[];
const delay=ms=>new Promise(r=>setTimeout(r,ms));
async function until(fn, desc, ms=12000){const end=Date.now()+ms;while(Date.now()<end){
  if(await fn())return; await delay(70);} throw Error("Timeout: "+desc);}
function start(file,args,opt={}){let p=spawn(file,args,{cwd,windowsHide:true,stdio:["pipe","pipe","pipe"],...opt});
  p.on("error",()=>{}); p.stderr.resume(); owned.push(p); return p;}
let socket,id=0;const pending=new Map();let outside=0,exceptions=0;
function command(method,params={}){const n=++id;return new Promise((ok,fail)=>{
  const timeout=setTimeout(()=>{pending.delete(n);fail(Error("CDP timeout "+method));},8000);
  pending.set(n,m=>{clearTimeout(timeout);if(m.error)fail(Error("CDP "+method));else ok(m.result);});
  socket.send(JSON.stringify({id:n,method,params}));});}
async function run(expr){const x=await command("Runtime.evaluate",{expression:expr,returnByValue:true,awaitPromise:true});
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
  const code=[
    "from pathlib import Path","import os,sys","from uuid import uuid4",
    "from research.clients.web_host_smoke import make_certificate",
    "from tests.test_web_lan import _OPENSSL","from amadeus.web_unified import UnifiedPair,make_browser",
    "folder=Path(sys.argv[1]);cert,key=make_certificate(_OPENSSL,folder)",
    "p=UnifiedPair(folder/'temporary.db','cloud');new=str(uuid4())",
    "p.state('agenda',{'op_id':new,'title':'Fixture Polaris','date':'2036-08-03'})",
    "p.state('agenda',{'id':new,'op_id':str(uuid4()),'title':'Fixture Polaris','date':'2036-08-09'})",
    "s=make_browser(p,os.environ['AMADEUS_MEMORY_FIXTURE_PASSWORD'],cert,key)",
    "print(str(s.server_port)+' '+new,flush=True)","s.serve_forever()"].join("\n");
  const server=start("python",["-B","-X","utf8","-c",code,tmp],{env:{...process.env,AMADEUS_MEMORY_FIXTURE_PASSWORD:password}});
  let banner="";server.stdout.on("data",buf=>{banner+=buf;});await until(()=>/^\d+ [a-f0-9-]+\s*$/.test(banner),"fixture service");
  const [port,item]=banner.trim().split(" "),origin="https://127.0.0.1:"+port;
  const cert=new X509Certificate(await readFile(path.join(tmp,"test.cert.pem")));
  const spki=createHash("sha256").update(cert.publicKey.export({type:"spki",format:"der"})).digest("base64");
  const profile=path.join(tmp,"edge");
  const edgeProc=start(edge,["--user-data-dir="+profile,"--remote-debugging-port=0","--headless=new","--no-first-run","--no-default-browser-check",
    "--disable-sync","--mute-audio","--disable-extensions","--disable-background-networking","--disable-component-update",
    "--no-proxy-server","--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1",
    "--ignore-certificate-errors-spki-list="+spki,"--window-size=360,800","about:blank"]);
  edgeProc.stdout.resume();
  let url;
  await until(async()=>{try{const p=(await readFile(path.join(profile,"DevToolsActivePort"),"utf8")).split(/\r?\n/)[0];
    assert(/^\d+$/.test(p));const list=await(await fetch("http://127.0.0.1:"+p+"/json/list",{signal:AbortSignal.timeout(1000)})).json();
    const tab=list.find(x=>x.url==="about:blank"&&x.type==="page");
    const u=new URL(tab.webSocketDebuggerUrl);assert.equal(u.hostname,"127.0.0.1");assert.equal(u.port,p);url=u.href;return true;}catch{return false;}},"isolated Edge",18000);
  socket=new WebSocket(url);await new Promise((r,j)=>{socket.onopen=r;socket.onerror=j;});
  socket.onmessage=e=>{const m=JSON.parse(e.data);if(m.id&&pending.has(m.id)){const cb=pending.get(m.id);pending.delete(m.id);cb(m);return;}
    if(m.method==="Runtime.exceptionThrown")exceptions++;
    if(m.method==="Network.requestWillBeSent"){const u=new URL(m.params.request.url);if(["https:","http:"].includes(u.protocol)&&u.origin!==origin)outside++;}};
  for(const k of ["Page","Runtime","Network"])await command(k+".enable");
  await command("Emulation.setDeviceMetricsOverride",{width:360,height:800,deviceScaleFactor:1,mobile:true});
  await command("Page.navigate",{url:origin+"/"});
  await is("!!document.querySelector('#login-form') && !document.getElementById('login-btn').disabled","login form");
  await type("device-name","Synthetic browser 57");await type("password",password);await run(el("login-form")+".requestSubmit()");
  await is("!!document.querySelector('#memory-jump:not([hidden]) a[href=\u0022/memory\u0022]')","memory link");
  await run("document.querySelector('#memory-jump a').click()");await is("location.pathname==='/memory' && !!document.querySelector('#load')","memory page");
  assert.equal(await run("document.getElementById('pick').hidden"),true);
  async function choose(){await click("load");await is("document.querySelectorAll('#choices input').length>0","visible selection");
    await run("document.querySelector('#choices input').click()");await type("query","Fixture Polaris");await click("prepare");
    await is("!document.getElementById('approval').hidden","confirm scope");}
  async function verify(){await choose();assert.equal(await run("document.querySelectorAll('#evidence li').length"),0);
    await click("confirm");await is("document.querySelectorAll('#evidence li').length===2","verified dates");
    const result=await run("document.getElementById('evidence').textContent");assert(result.includes("原定：2036-08-03"));assert(result.includes("当前：2036-08-09"));
    assert(result.includes(item));assert.equal(await run("document.documentElement.scrollWidth<=window.innerWidth+1"),true);}
  await verify();await click("clear");assert.equal(await run("document.getElementById('choices').childElementCount"),0);
  await verify();
  // Simulate the tab's actual networking outage; ensure the UI cannot keep displaying old evidence.
  await command("Network.emulateNetworkConditions",{offline:true,latency:0,downloadThroughput:0,uploadThroughput:0});
  await is("document.getElementById('pick').hidden && !document.querySelector('#evidence li')","offline clear");
  await command("Network.emulateNetworkConditions",{offline:false,latency:0,downloadThroughput:-1,uploadThroughput:-1});
  await verify();await run("(async()=>{const s=await(await fetch('/api/session')).json();const r=await fetch('/api/delete',{method:'POST',headers:{'Content-Type':'application/json','X-CSRF-Token':s.csrf},body:JSON.stringify({op_id:crypto.randomUUID(),id:"+JSON.stringify(item)+"})});return r.status})()").then(v=>assert.equal(v,200));
  await is("document.getElementById('pick').hidden&&!document.querySelector('#evidence li')&&document.getElementById('query').value===''","tombstone clear");
  await click("load");await is("!document.getElementById('pick').hidden","reload picks");assert.equal(await run("document.querySelectorAll('#choices input').length"),0);
  assert.equal(outside,0);assert.equal(exceptions,0);
  console.log("PASS: unified login → memory link → explicit scope+consent → original/current dates → clear → offline clear → withdrawal clear; mobile viewport; no external requests.");
} finally {
  if(socket)socket.close();
  for(const child of [...owned].reverse()) if(child.exitCode===null&&child.signalCode===null) child.kill();
  for(const child of owned)if(child.exitCode===null&&child.signalCode===null)await Promise.race([new Promise(r=>child.once("exit",r)),delay(1200)]);
  const ownedDir=await realpath(tmp);if(path.dirname(ownedDir)!==temp||!path.basename(ownedDir).startsWith("amadeus-memory57-"))throw Error("unexpected fixture root");
  await rm(ownedDir,{recursive:true,force:true,maxRetries:8,retryDelay:250});
}
