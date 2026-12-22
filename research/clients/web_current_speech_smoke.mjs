/** Isolated Windows Edge + direct TLS loopback. No connected microphone, real provider or OS trust changes. */
import assert from "node:assert/strict";
import {spawn} from "node:child_process";
import {createHash,randomUUID,X509Certificate} from "node:crypto";

import {access,mkdtemp,readFile,realpath,rm} from "node:fs/promises";
import os from "node:os";
import path from "node:path";
import {fileURLToPath} from "node:url";
const strict=process.argv.includes("--daily84"),soft=process.argv.includes("--metered89");
const whole=process.argv.includes("--turn95");
const nextText=process.argv.includes("--successor98");
assert([strict,soft,whole,nextText].filter(Boolean).length<=1);
const cwd=path.resolve(path.dirname(fileURLToPath(import.meta.url)),"../..");
const temp=await realpath(os.tmpdir()), tmp=await mkdtemp(path.join(temp,"amadeus-current76-")), owned=[];
const delay=ms=>new Promise(r=>setTimeout(r,ms));
async function until(fn, desc, ms=12000){const end=Date.now()+ms;while(Date.now()<end){
  if(await fn())return; await delay(70);} throw Error("Timeout: "+desc);}
function start(file,args,opt={}){let p=spawn(file,args,{cwd,windowsHide:true,stdio:["pipe","pipe","pipe"],...opt});
  p.on("error",()=>{}); p.stderr.resume(); owned.push(p); return p;}
const status98=new Map();
let speakPosts=0;let socket,id=0;const pending=new Map();let outside=0,exceptions=0;const touched=new Set();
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
  const env=Object.fromEntries(Object.entries(process.env).filter(([k])=>!k.startsWith("AMADEUS_")));
  // A one-day CA and subjectAltName=127.0.0.1 leaf exist exclusively under this owned temp directory.
  const issue=start("python",["-B","-X","utf8","-c",`import sys; from pathlib import Path; from research.clients.web_tls_fixture import make_test_pair; from amadeus.web_cloud_budget import RequestBudget; make_test_pair(sys.argv[1]); RequestBudget.create(Path(sys.argv[1])/'budget.db',daily=${whole?8:2},monthly=${whole?10:5})`,tmp],{env});
  issue.stdout.resume();const issueCode=await new Promise(r=>issue.once("exit",r));assert.equal(issueCode,0);
  const ca=await readFile(path.join(tmp,"ca.pem")),leaf=new X509Certificate(await readFile(path.join(tmp,"server.pem")));
  assert(leaf.checkIP("127.0.0.1"));assert(leaf.verify(new X509Certificate(ca).publicKey));
  const spki=createHash("sha256").update(leaf.publicKey.export({type:"spki",format:"der"})).digest("base64");
  const server=start("python",["-B","-X","utf8","-m",...(nextText?["research.clients.web_successor98_fixture",tmp]:soft?["research.clients.web_metered_speech89_fixture",tmp]:strict?["research.clients.web_daily_speech84_fixture",tmp]:[whole?"amadeus.web_turn_reading":"amadeus.web_current_speech","--db",path.join(tmp,"fixture.sqlite3"),
    "--cert",path.join(tmp,"server.pem"),"--key",path.join(tmp,"server.key"),"--port","0",
    "--ledger",path.join(tmp,"budget.db")])],{env:{...env,AMADEUS_CURRENT76_PASSWORD:password}});
  let banner="";server.stdout.on("data",buf=>{banner+=buf;});
  await until(()=>{if(server.exitCode!==null)throw Error("Studio CLI exited "+server.exitCode);
    return /https:\/\/127\.0\.0\.1:\d+\//.test(banner);},"trusted TLS Studio CLI",18000);
  const origin=new URL(banner.match(/https:\/\/127\.0\.0\.1:\d+\//)[0]).origin;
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
    if(nextText&&m.method==="Network.responseReceived"){const u=new URL(m.params.response.url);
      if(u.origin===origin&&u.pathname.startsWith("/api/"))status98.set(u.pathname,m.params.response.status);}
    if(m.method==="Network.requestWillBeSent"){const u=new URL(m.params.request.url);if(u.origin===origin&&u.pathname==="/api/current76/speak"&&m.params.request.method==="POST")speakPosts++;if(["https:","http:"].includes(u.protocol)&&u.origin!==origin)outside++;else if(u.origin===origin)touched.add(u.pathname);}};
  for(const k of ["Page","Runtime","Network"])await command(k+".enable");
  await command("Emulation.setDeviceMetricsOverride",{width:360,height:800,deviceScaleFactor:1,mobile:true});
  await command("Page.navigate",{url:origin+"/"});
  await is("!!document.querySelector('#login-form') && !document.getElementById('login-btn').disabled","login form");
  if(nextText)await until(async()=>status98.get("/api/session")===401 && await run(el("login-btn")+".disabled===false && "+el("login-status")+".textContent===\u0027\u0027"),"initial anonymous session settled");
  await type("device-name","Synthetic voice 76");await type("password",password);await run(el("login-form")+".requestSubmit()");
  try{await is("!document.getElementById('workspace').hidden","authenticated");}
  catch(err){if(nextText)console.error("inert fixture HTTP statuses",Object.fromEntries(status98),"visible login state",await run(el("login-status")+".textContent"));throw err;}
  await click("current76-open");await is("document.getElementById('ask')?.disabled===false","current turn view");
  if(nextText)assert(await run("document.body.textContent.includes(\u0027qwen3.8-flash\u0027) && document.body.textContent.includes(\u0027不产生费用\u0027)"));
  async function trusted(id){
    const point=await run("(()=>{const e="+el(id)+";e.scrollIntoView({block:'center'});const r=e.getBoundingClientRect();return {x:r.x+r.width/2,y:r.y+r.height/2}})()");
    for(const type of ["mousePressed","mouseReleased"])await command("Input.dispatchMouseEvent",{type,...point,button:"left",clickCount:1});
  }
  await type("words","合成的纸船是什么？");await trusted("ask-ok");await trusted("ask");
  await is("document.getElementById('review').hidden===false","exact segments");
  assert.equal(speakPosts,0);assert.equal(await run(el("segment")+".options.length"),3);
  if(whole){
    const {verify95}=await import("./web_turn_reading_browser95.mjs");
    await verify95({run,is,el,trusted,type,command,getNetwork:()=>({outside,exceptions})});
  }else{
  await run(el("segment")+".selectedIndex=1;"+el("segment")+".dispatchEvent(new Event('change'))");
  assert(await run(el("ja")+".textContent.includes('紙')"));assert(await run(el("say")+".disabled"));
  if(soft){
    assert(await run(el("route")+".textContent.includes('软预算')"));
    assert(await run(el("consent-text")+".textContent.includes('账单可能超额')"));
  }
  if(strict){
    assert(await run(el("route")+".textContent.includes('Maia')"));
    assert(await run(el("consent-text")+".textContent.includes('预留 1 分')"));
  }
  await trusted("say-ok");await trusted("say");await is("document.getElementById('audio').src.startsWith('blob:')","audio confirmed");
  assert.equal(speakPosts,1);
  await run("document.getElementById('audio').play()");await is("document.getElementById('audio').currentTime>0","muted playback advanced");
  await command("Input.dispatchKeyEvent",{type:"keyDown",key:"Escape",code:"Escape",windowsVirtualKeyCode:27});
  await command("Input.dispatchKeyEvent",{type:"keyUp",key:"Escape",code:"Escape",windowsVirtualKeyCode:27});
  await is("document.getElementById('review').hidden && document.getElementById('audio').paused && !document.getElementById('audio').hasAttribute('src')","stop and clear");
  assert.equal(speakPosts,1);assert.equal(exceptions,0);assert.equal(outside,0);
  console.log(JSON.stringify({ok:true,mode:nextText?"accepted-successor-text-local-tls-mock-audio":soft?"advisory-provider-adapter-inert-online-format":strict?"strict-provider-adapter-injected-inert-wire":"local-mock",segments:3,requestsBeforeConsent:0,requestsAfterOneClick:speakPosts,chosenJapaneseOnly:true,mutedAudioAdvanced:true,escapeCleared:true,outside,exceptions}));
  }
} finally {
  if(socket)socket.close();
  for(const child of [...owned].reverse()) if(child.exitCode===null&&child.signalCode===null) child.kill();
  for(const child of owned)if(child.exitCode===null&&child.signalCode===null)await Promise.race([new Promise(r=>child.once("exit",r)),delay(1200)]);
  const ownedDir=await realpath(tmp);if(path.dirname(ownedDir)!==temp||!path.basename(ownedDir).startsWith("amadeus-current76-"))throw Error("unexpected fixture root");
  await rm(ownedDir,{recursive:true,force:true,maxRetries:8,retryDelay:250});
}
