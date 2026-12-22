/** Studio CLI on loopback TLS + pinned ephemeral Edge profile. Real local Core; only synthetic text/PCM. */
import assert from "node:assert/strict";
import {spawn} from "node:child_process";
import {createHash,randomUUID,X509Certificate} from "node:crypto";
import {request} from "node:https";
import {access,mkdtemp,readFile,realpath,rm} from "node:fs/promises";
import os from "node:os";
import path from "node:path";
import {fileURLToPath} from "node:url";
const cwd=path.resolve(path.dirname(fileURLToPath(import.meta.url)),"../..");
const temp=await realpath(os.tmpdir()), tmp=await mkdtemp(path.join(temp,"amadeus-studio67-")), owned=[];
const delay=ms=>new Promise(r=>setTimeout(r,ms));
async function until(fn, desc, ms=12000){const end=Date.now()+ms;while(Date.now()<end){
  if(await fn())return; await delay(70);} throw Error("Timeout: "+desc);}
function start(file,args,opt={}){let p=spawn(file,args,{cwd,windowsHide:true,stdio:["pipe","pipe","pipe"],...opt});
  p.on("error",()=>{}); p.stderr.resume(); owned.push(p); return p;}
let socket,id=0;const pending=new Map();let outside=0,exceptions=0;const touched=new Set();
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
  const issue=start("python",["-B","-X","utf8","-c","import sys; from research.clients.web_tls_fixture import make_test_pair; make_test_pair(sys.argv[1])",tmp],{env});
  issue.stdout.resume();const issueCode=await new Promise(r=>issue.once("exit",r));assert.equal(issueCode,0);
  const ca=await readFile(path.join(tmp,"ca.pem")),leaf=new X509Certificate(await readFile(path.join(tmp,"server.pem")));
  assert(leaf.checkIP("127.0.0.1"));assert(leaf.verify(new X509Certificate(ca).publicKey));
  const spki=createHash("sha256").update(leaf.publicKey.export({type:"spki",format:"der"})).digest("base64");
  const server=start("python",["-B","-X","utf8","-m","amadeus.web_studio","--db",path.join(tmp,"fixture.sqlite3"),
    "--cert",path.join(tmp,"server.pem"),"--key",path.join(tmp,"server.key"),"--port","0",
    "--model-dir",path.join(cwd,"assets","live2d","kurisu-new"),"--runtime-dir",path.join(cwd,"assets","live2d","runtime")],
    {env:{...env,AMADEUS_STUDIO_PASSWORD:password}});
  let banner="";server.stdout.on("data",buf=>{banner+=buf;});
  await until(()=>{if(server.exitCode!==null)throw Error("Studio CLI exited "+server.exitCode);
    return /https:\/\/127\.0\.0\.1:\d+\//.test(banner);},"trusted TLS Studio CLI",18000);
  const origin=new URL(banner.match(/https:\/\/127\.0\.0\.1:\d+\//)[0]).origin;
  const adminReq=(action,value,extra={})=>new Promise((ok,fail)=>{
    const body=value?JSON.stringify(value):null;
    const req=request(origin+"/api/"+action,{ca,method:body?"POST":"GET",timeout:4000,agent:false,
      headers:{...(body?{"Content-Type":"application/json","Content-Length":Buffer.byteLength(body),Origin:origin}:{}),...extra}},
      res=>{let raw="";res.setEncoding("utf8");res.on("data",chunk=>{raw+=chunk;});
        res.on("end",()=>ok({status:res.statusCode,raw,headers:res.headers}));});
    req.on("error",fail);req.on("timeout",()=>req.destroy(Error("TLS timeout")));req.end(body);
  });
  // Node validates this connection including chain, lifetime and host explicitly; no global TLS override.
  assert.equal((await adminReq("voice/avatar/model/model.model3.json")).status,404);
  const profile=path.join(tmp,"edge");
  const edgeProc=start(edge,["--user-data-dir="+profile,"--remote-debugging-port=0","--headless=new","--no-first-run","--no-default-browser-check",
    "--disable-sync","--mute-audio","--disable-extensions","--disable-background-networking","--disable-component-update",
    "--no-proxy-server","--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1",
    "--ignore-certificate-errors-spki-list="+spki,"--use-angle=swiftshader","--enable-unsafe-swiftshader","--window-size=360,800","about:blank"]);
  edgeProc.stdout.resume();
  let url;
  await until(async()=>{try{const p=(await readFile(path.join(profile,"DevToolsActivePort"),"utf8")).split(/\r?\n/)[0];
    assert(/^\d+$/.test(p));const list=await(await fetch("http://127.0.0.1:"+p+"/json/list",{signal:AbortSignal.timeout(1000)})).json();
    const tab=list.find(x=>x.url==="about:blank"&&x.type==="page");
    const u=new URL(tab.webSocketDebuggerUrl);assert.equal(u.hostname,"127.0.0.1");assert.equal(u.port,p);url=u.href;return true;}catch{return false;}},"isolated Edge",18000);
  socket=new WebSocket(url);await new Promise((r,j)=>{socket.onopen=r;socket.onerror=j;});
  socket.onmessage=e=>{const m=JSON.parse(e.data);if(m.id&&pending.has(m.id)){const cb=pending.get(m.id);pending.delete(m.id);cb(m);return;}
    if(m.method==="Runtime.exceptionThrown")exceptions++;
    if(m.method==="Network.requestWillBeSent"){const u=new URL(m.params.request.url);if(["https:","http:"].includes(u.protocol)&&u.origin!==origin)outside++;else if(u.origin===origin)touched.add(u.pathname);}};
  for(const k of ["Page","Runtime","Network"])await command(k+".enable");
  await command("Emulation.setDeviceMetricsOverride",{width:360,height:800,deviceScaleFactor:1,mobile:true});
  await command("Page.navigate",{url:origin+"/"});
  await is("!!document.querySelector('#login-form') && !document.getElementById('login-btn').disabled","login form");
  const modelPath="/api/voice/avatar/model/model.model3.json";
  const status=()=>run("(async()=> (await fetch("+JSON.stringify(modelPath)+",{cache:'no-store'})).status)()");
  assert.equal(await status(),404);
  await type("device-name","Synthetic avatar 67");await type("password",password);await run(el("login-form")+".requestSubmit()");
  await is("!document.getElementById('avatar-toggle').hidden && !document.getElementById('workspace').hidden","login avatar switch");
  await is("!!document.querySelector('#studio-open') && !document.querySelector('#studio-open').hidden","Studio launcher");
  await click("studio-open");await is("location.pathname==='/studio' && !document.getElementById('avatar-toggle')?.hidden && !document.getElementById('workspace')?.hidden","current session inside Studio");
  await click("avatar-toggle");
  const fd="document.querySelector('#avatar-box iframe')?.contentDocument";
  const mouth="Number("+fd+"?.body?.dataset?.mouth)";
  const face="Number("+fd+"?.body?.dataset?.faceLevel)";
  await is("document.querySelector('#avatar-box iframe')?.dataset.ready==='true' && "+mouth+"===0","Core ready and mouth neutral");
  assert(touched.has(modelPath));assert([...touched].some(p=>p.endsWith(".moc3")));assert([...touched].some(p=>p.endsWith(".png")));
  await run("(()=>{const sel="+fd+".getElementById('face');sel.value='shy';sel.dispatchEvent(new Event('change'));})()");
  await is(face+">.99","authored shy acquired Core parameter");
  await delay(1400);assert.equal(await run(face),1);
  // Operate the Studio's conversation controls; no pre-seeded transcript, injected reply, or direct DB call.
  await is("!!document.querySelector('#compute-route option[value=fixture-b]')","synthetic dialogue route");
  await run("(()=>{const r=document.getElementById('compute-route');r.value='fixture-b';r.dispatchEvent(new Event('change'));})()");
  await type("chat-text","合成纸张演示");await run(el("chat-form")+".requestSubmit()");
  await is("!!document.querySelector('[data-voice-id]:not([hidden])')","Studio produced a speakable bilingual reply");
  const xy=await run("(()=>{const b=document.querySelector('[data-voice-id]');b.scrollIntoView({block:'center'});const r=b.getBoundingClientRect();return{x:r.left+r.width/2,y:r.top+r.height/2}})()");
  for(const t of ["mousePressed","mouseReleased"])await command("Input.dispatchMouseEvent",{type:t,...xy,button:"left",clickCount:1});
  let peak=0;await until(async()=>{const value=await run(mouth);if(Number.isFinite(value))peak=Math.max(peak,value);
    return peak>.015;},"PCM opened Core mouth");
  await command("Input.dispatchKeyEvent",{type:"keyDown",key:"Escape",code:"Escape",windowsVirtualKeyCode:27});
  await is(mouth+"===0 && "+face+"===0 && document.getElementById('voice-captions').hidden","Esc stopped face and mouth");
  await command("Input.dispatchKeyEvent",{type:"keyUp",key:"Escape",code:"Escape",windowsVirtualKeyCode:27});
  await run("(()=>{const d=document.getElementById('logout');d.click();})()");
  await is("document.getElementById('confirm').open","explicit logout confirmation");
  await run("document.querySelector('#confirm button[value=ok]').click()");
  await is("!document.getElementById('gate').hidden && !document.querySelector('#avatar-box iframe')","logout clears avatar");
  assert.equal(await status(),404);
  await type("device-name","Revoked avatar 67");await type("password",password);await run(el("login-form")+".requestSubmit()");
  await is("!document.getElementById('workspace').hidden && !document.getElementById('avatar-toggle').hidden","second trial login");
  if(await run("location.pathname!=='/studio'")){await click("studio-open");await is("location.pathname==='/studio' && !!document.getElementById('avatar-toggle') && !document.getElementById('avatar-toggle').hidden","Studio reopened");}
  await click("avatar-toggle");await is("document.querySelector('#avatar-box iframe')?.dataset.ready==='true'","second Core ready");
  const a=await adminReq("login",{password,device_name:"Synthetic admin 67"});
  assert.equal(a.status,200);const h={Cookie:a.headers["set-cookie"][0].split(";")[0],"X-CSRF-Token":JSON.parse(a.raw).csrf};
  const devices=JSON.parse((await adminReq("devices",null,h)).raw);const b=devices.devices.find(d=>d.name==="Revoked avatar 67");
  assert(b);assert.equal((await adminReq("revoke",{id:b.id},h)).status,200);
  assert.equal(await status(),404);await is("!document.getElementById('gate').hidden && !document.querySelector('#avatar-box iframe')","revoked account clears canvas");
  assert.equal(outside,0);assert.equal(exceptions,0);
  console.log(JSON.stringify({ok:true,studio:"/studio",realCore:true,https:"ephemeral CA + browser leaf pin",rootBeforeLoginDenied:true,privateTexture:true,shyHeldMs:1400,
    measuredCoreMouth:peak,escZero:true,logoutDenied:true,revocationClearedCanvas:true,external:outside,exceptions,fixtureAudio:"muted"}));
} finally {
  if(socket)socket.close();
  for(const child of [...owned].reverse()) if(child.exitCode===null&&child.signalCode===null) child.kill();
  for(const child of owned)if(child.exitCode===null&&child.signalCode===null)await Promise.race([new Promise(r=>child.once("exit",r)),delay(1200)]);
  const ownedDir=await realpath(tmp);if(path.dirname(ownedDir)!==temp||!path.basename(ownedDir).startsWith("amadeus-studio67-"))throw Error("unexpected fixture root");
  await rm(ownedDir,{recursive:true,force:true,maxRetries:8,retryDelay:250});
}
