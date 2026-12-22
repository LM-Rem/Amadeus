/** Windows Edge; isolated profiles, loopback-only HTTP; no inference or media device use. */
import assert from "node:assert/strict";
import {spawn} from "node:child_process";
import {randomUUID} from "node:crypto";
import {access,mkdtemp,readFile,realpath,rm} from "node:fs/promises";
import os from "node:os";
import path from "node:path";
import {fileURLToPath} from "node:url";
const cwd=path.resolve(path.dirname(fileURLToPath(import.meta.url)),"../..");
const root=await realpath(os.tmpdir()),tmp=await mkdtemp(path.join(root,"amadeus-nav77-"));
const delay=ms=>new Promise(r=>setTimeout(r,ms));
async function until(fn,label,ms=12000){const end=Date.now()+ms;while(Date.now()<end){if(await fn())return;await delay(70);}throw Error("timeout "+label);}
const children=[],pending=new Map();let socket,id=0,post=0,outside=0,errors=0,assetFetches=0;
function start(binary,args,opt={}){const child=spawn(binary,args,{cwd,windowsHide:true,stdio:["ignore","pipe","pipe"],...opt});child.on("error",()=>{});child.stderr.resume();children.push(child);return child;}
function cmd(method,params={}){const n=++id;return new Promise((ok,fail)=>{const timer=setTimeout(()=>{pending.delete(n);fail(Error("timeout "+method));},9000);
  pending.set(n,m=>{clearTimeout(timer);m.error?fail(Error(method)):ok(m.result);});socket.send(JSON.stringify({id:n,method,params}));});}
async function run(expression){const r=await cmd("Runtime.evaluate",{expression,returnByValue:true,awaitPromise:true});
  if(r.exceptionDetails)throw Error(r.exceptionDetails.exception?.description||r.exceptionDetails.text);return r.result.value;}
const ready=(expr,label)=>until(()=>run(expr),label);
const key=k=>documentKey(k);
function documentKey(k){assert(["reply","compose","voice","mic"].includes(k));return '#studio-quick button[data-jump='+k+']';}
const op=async(selector,scroll=true)=>{const s=JSON.stringify(selector);const point=await run(`(()=>{const e=document.querySelector(${s});if(!e)return null;
  if(${scroll})e.scrollIntoView({block:"center",behavior:"instant"});const r=e.getBoundingClientRect(),x=r.left+r.width/2,y=r.top+r.height/2;
  return e.contains(document.elementFromPoint(x,y))?{x,y}:null;})()`);
  assert(point,"control must be visible and clickable: "+selector);for(const type of ["mousePressed","mouseReleased"])await cmd("Input.dispatchMouseEvent",{type,...point,button:"left",clickCount:1});};
const type=(k,value)=>run(`document.getElementById(${JSON.stringify(k)}).value=${JSON.stringify(value)}`);
const dims=(w,h)=>cmd("Emulation.setDeviceMetricsOverride",{width:w,height:h,deviceScaleFactor:1,mobile:w<700});
try{
  let edge;for(const home of [process.env["ProgramFiles(x86)"],process.env.ProgramFiles].filter(Boolean)){
    const candidate=path.join(home,"Microsoft","Edge","Application","msedge.exe");try{await access(candidate);edge=candidate;break;}catch{}}
  if(!edge)throw Error("Edge missing");
  const password=randomUUID(),env=Object.fromEntries(Object.entries(process.env).filter(([k])=>!k.startsWith("AMADEUS_")));
  const server=start("python",["-B","-X","utf8","-m","amadeus.web_studio","--db",path.join(tmp,"ephemeral.sqlite3"),"--port","0"],{env:{...env,AMADEUS_STUDIO_PASSWORD:password}});
  let stdout="";server.stdout.on("data",b=>{stdout=(stdout+b).slice(-2000);});
  await until(()=>{if(server.exitCode!==null)throw Error("Studio stopped");return /http:\/\/127\.0\.0\.1:\d+\//.test(stdout);},"fixture");
  const origin=new URL(stdout.match(/http:\/\/127\.0\.0\.1:\d+\//)[0]).origin;
  for(const asset of ["/studio-nav.css","/studio-nav.js"])assert.equal((await fetch(origin+asset)).status,401);
  const profile=path.join(tmp,"edge");const browser=start(edge,["--user-data-dir="+profile,"--remote-debugging-port=0","--headless=new","--no-first-run","--no-default-browser-check","--mute-audio","--disable-extensions","--disable-sync","--disable-background-networking","--disable-component-update","--no-proxy-server","--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1","about:blank"]);browser.stdout.resume();
  let ws;await until(async()=>{try{const port=(await readFile(path.join(profile,"DevToolsActivePort"),"utf8")).split(/\r?\n/)[0];assert(/^\d+$/.test(port));
  const tab=(await(await fetch("http://127.0.0.1:"+port+"/json/list")).json()).find(t=>t.type==="page"&&t.url==="about:blank");
  const u=new URL(tab.webSocketDebuggerUrl);assert.equal(u.hostname,"127.0.0.1");assert.equal(u.port,port);ws=u.href;return true;}catch{return false;}},"test profile");
  socket=new WebSocket(ws);await new Promise((r,j)=>{socket.onopen=r;socket.onerror=j;});
  socket.onmessage=e=>{const m=JSON.parse(e.data);if(m.id&&pending.has(m.id)){pending.get(m.id)(m);pending.delete(m.id);return;}
    if(m.method==="Runtime.exceptionThrown")errors++;
    if(m.method==="Network.requestWillBeSent"){const u=new URL(m.params.request.url);
      if(["http:","https:"].includes(u.protocol)&&u.origin!==origin)outside++;
      if(m.params.request.method==="POST")post++;if(u.pathname.startsWith("/studio-nav."))assetFetches++;}};
  for(const name of ["Page","Runtime","Network"])await cmd(name+".enable");
  await cmd("Page.addScriptToEvaluateOnNewDocument",{source:"window.fixtureMics=0;if(navigator.mediaDevices){navigator.mediaDevices.getUserMedia=()=>{fixtureMics++;return Promise.reject(Error('Only synthetic UI testing.'));};}"});
  await dims(360,640);await cmd("Page.navigate",{url:origin+"/"});
  await ready("document.readyState==='complete'&&!document.getElementById('login-btn')?.disabled","login");
  await type("device-name","Synthetic nav");await type("password",password);await op("#login-btn");
  await ready("!document.getElementById('workspace')?.hidden && !!document.getElementById('studio-open')","workspace");
  assert.equal(assetFetches,0);await op("#studio-open");
  await ready("location.pathname==='/studio' && document.getElementById('studio-quick')?.hidden===false","small nav");
  await ready("document.getElementById('compute-panel')?.hidden===false && !document.getElementById('voice-panel').hidden","true layout");
  const initial=await run("document.getElementById('chat-text').getBoundingClientRect().top");
  const originalPosts=post;
  await op(key("compose"));await ready("document.activeElement.id==='chat-text'","compose focus");
  assert(await run("document.getElementById('chat-text').getBoundingClientRect().top<innerHeight-50"));
  await op(key("mic"),false);await ready("document.activeElement.id==='mic-title'","recording pane heading only");
  await op(key("voice"),false);await ready("document.activeElement.id==='voice-state'","voice heading only");
  await op(key("reply"),false);await ready("document.activeElement.id==='messages'","empty history fallback");assert.equal(post,originalPosts);
  for(const v of ["合成导航消息一","合成导航消息二","合成导航消息三","合成导航消息四"]){await op(key("compose"));await type("chat-text",v);await op("#chat-form button[type=submit]");
    await ready("document.getElementById('chat-text').value==='' && document.getElementById('messages').textContent.includes("+JSON.stringify(v)+")","stored sample chat");}
  const postsAfterSend=post;await op(key("compose"));await type("chat-text","保留的未发草稿");
  await run("document.getElementById('messages').scrollTop=0;");await op(key("reply"),false);
  assert(await run("(()=>{const a=[...document.querySelectorAll('#messages .assistant')].at(-1);const rect=a.getBoundingClientRect(),log=document.getElementById('messages').getBoundingClientRect(),n=document.getElementById('studio-quick').getBoundingClientRect();return document.activeElement===a&&rect.top<innerHeight&&rect.top>=Math.max(n.bottom,log.top)-2;})()"),"latest assistant intersects unobscured viewport");
  await dims(320,568);await op(key("compose"));
  const layout=await run("(()=>{const n=document.getElementById('studio-quick');const r=[...n.querySelectorAll('button:not([hidden])')].map(b=>b.getBoundingClientRect());const f=document.getElementById('chat-text').getBoundingClientRect();return {targets:r.length,minWidth:Math.min(...r.map(x=>x.width)),minHeight:Math.min(...r.map(x=>x.height)),composerTop:f.top,navBottom:n.getBoundingClientRect().bottom,wide:document.documentElement.scrollWidth>innerWidth};})()");
  assert(layout.targets>=3&&layout.minWidth>=44&&layout.minHeight>=44&&!layout.wide&&layout.composerTop>layout.navBottom);
  await dims(1010,760);await ready("document.getElementById('studio-quick').hidden","desktop stays unchanged");await dims(360,640);
  await op("button[data-view=agenda]");await ready("document.getElementById('studio-quick').hidden","agenda no nav");await op("button[data-view=chat]");
  await ready("!document.getElementById('studio-quick').hidden","back to chat");assert.equal(await run("document.getElementById('chat-text').value"),"保留的未发草稿");
  await cmd("Network.emulateNetworkConditions",{offline:true,latency:0,downloadThroughput:0,uploadThroughput:0});await ready("document.getElementById('studio-quick').hidden","offline");
  await cmd("Network.emulateNetworkConditions",{offline:false,latency:0,downloadThroughput:-1,uploadThroughput:-1});await ready("!document.getElementById('studio-quick').hidden","confirmed reconnect");
  assert.equal(post,postsAfterSend);assert.equal(await run("fixtureMics"),0);
  await op("#logout");await op("#confirm button[value=ok]");await ready("document.getElementById('workspace').hidden && document.getElementById('studio-quick').hidden","logged out");
  assert.equal(await run("document.getElementById('chat-text').value"),"");assert.equal(outside,0);assert.equal(errors,0);
  console.log(JSON.stringify({ok:true,startingComposerY:initial,mobile320:layout,smallView:"360x640",latestVisibleAndFocused:true,draftSurvivesNavigation:true,navigationWrites:0,microphoneRequests:0,outside,errors}));
}finally{socket?.close();for(const child of [...children].reverse())if(child.exitCode===null&&child.signalCode===null)child.kill();
  for(const child of children)if(child.exitCode===null&&child.signalCode===null)await Promise.race([new Promise(r=>child.once("exit",r)),delay(1400)]);
  const p=await realpath(tmp);if(path.dirname(p)!==root||!path.basename(p).startsWith("amadeus-nav77-"))throw Error("unexpected cleanup target");await rm(p,{recursive:true,force:true,maxRetries:8,retryDelay:200});}
