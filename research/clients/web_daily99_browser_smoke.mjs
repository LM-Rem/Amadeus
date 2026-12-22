/** #102 end-to-end: source harness or unzipped #99 package, single real Edge page. Explicit synthetic only. */
import assert from "node:assert/strict";
import {spawn} from "node:child_process";
import {createHash,randomUUID,X509Certificate} from "node:crypto";

import {access,mkdtemp,readFile,realpath,rm} from "node:fs/promises";
import os from "node:os";
import path from "node:path";
import {fileURLToPath} from "node:url";

const cwd=path.resolve(path.dirname(fileURLToPath(import.meta.url)),"../..");
const temp=await realpath(os.tmpdir()), tmp=await mkdtemp(path.join(temp,"amadeus-daily102-")), owned=[];
const delay=ms=>new Promise(r=>setTimeout(r,ms));
async function until(fn, desc, ms=12000){const end=Date.now()+ms;while(Date.now()<end){
  if(await fn())return; await delay(70);} throw Error("Timeout: "+desc);}
function start(file,args,opt={}){let p=spawn(file,args,{cwd,windowsHide:true,stdio:["pipe","pipe","pipe"],...opt});
  p.on("error",()=>{}); p.stderr.resume(); owned.push(p); return p;}
let speakPosts=0,frameSid=null,anonymousReady=false,nextWavs=0; const frameNet=[],posts=[],next=[],texts=[],failures=[];let socket,id=0;const pending=new Map();let outside=0,exceptions=0;const touched=new Set();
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
  const password=randomUUID(), suppliedRoot=process.argv[2];
  const packageRoot=suppliedRoot?await realpath(suppliedRoot):cwd;
  await access(path.join(packageRoot,"amadeus","daily99.py"));
  // Fixed private location, not read by the Node script or passed into the server subprocess.
  const privatePack=await realpath(path.join(cwd,"assets","live2d","私人角色.av86"));
  const env=Object.fromEntries(Object.entries(process.env).filter(([k])=>
    /^(PATH|PATHEXT|SystemRoot|WINDIR|TEMP|TMP|COMSPEC|LOCALAPPDATA|ProgramFiles\(x86\)|ProgramFiles|NUMBER_OF_PROCESSORS|PROCESSOR_ARCHITECTURE)$/i.test(k)));
  env.PYTHONNOUSERSITE="1";env.PYTHONDONTWRITEBYTECODE="1";
  const server=start("python",["-B","-X","utf8","-m","amadeus.daily99","--harness"],{env,cwd:packageRoot});
  server.stdin.write(password+"\n");let banner="";server.stdout.on("data",c=>{if(banner.length<30000)banner+=c;});
  await until(()=>{if(server.exitCode!==null)throw Error("harness exited: "+server.exitCode);return banner.includes("\n");},"#99 direct HTTPS startup",45000);
  const info=JSON.parse(banner.trim().split(/\r?\n/)[0]), origin=new URL(info.origin).origin;
  assert.equal(info.synthetic,true);assert(/^https:\/\/127\.0\.0\.1:\d+$/.test(origin));
  const leaf=new X509Certificate(info.leafPem);assert(leaf.checkIP("127.0.0.1"));assert(leaf.verify(new X509Certificate(info.caPem).publicKey));
  const spki=createHash("sha256").update(leaf.publicKey.export({type:"spki",format:"der"})).digest("base64");
  const profile=path.join(tmp,"edge");
  const edgeProc=start(edge,["--user-data-dir="+profile,"--remote-debugging-port=0","--headless=new","--no-first-run","--no-default-browser-check",
    "--disable-sync","--mute-audio","--disable-extensions","--disable-background-networking","--disable-component-update",
    "--no-proxy-server","--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1",
    "--ignore-certificate-errors-spki-list="+spki,"--use-angle=swiftshader","--enable-unsafe-swiftshader","--window-size=400,860","about:blank"],{env});
  edgeProc.stdout.resume();
  let url;
  await until(async()=>{try{const p=(await readFile(path.join(profile,"DevToolsActivePort"),"utf8")).split(/\r?\n/)[0];
    assert(/^\d+$/.test(p));const list=await(await fetch("http://127.0.0.1:"+p+"/json/list",{signal:AbortSignal.timeout(1000)})).json();
    const tab=list.find(x=>x.url==="about:blank"&&x.type==="page");
    const u=new URL(tab.webSocketDebuggerUrl);assert.equal(u.hostname,"127.0.0.1");assert.equal(u.port,p);url=u.href;return true;}catch{return false;}},"isolated Edge",18000);
  socket=new WebSocket(url);await new Promise((r,j)=>{socket.onopen=r;socket.onerror=j;});
  socket.onmessage=e=>{const m=JSON.parse(e.data);if(m.id&&pending.has(m.id)){const cb=pending.get(m.id);pending.delete(m.id);cb(m);return;}
    if(m.method==="Target.attachedToTarget"&&m.params.targetInfo.type==="iframe"){frameSid=m.params.sessionId;
      for(const d of ["Network","Runtime"])command(d+".enable",{},frameSid).catch(()=>{});}
    if(m.method==="Runtime.exceptionThrown")exceptions++;
    if(m.method==="Network.responseReceived"){const r=m.params.response,u=new URL(r.url);
      if(u.pathname==="/api/session"&&r.status===401)anonymousReady=true;
      if(u.pathname==="/api/turn95/next"&&r.status===200&&r.mimeType==="audio/wav")nextWavs++;
      if(r.status>=400 && !(u.pathname==="/api/session"&&r.status===401) && !(u.pathname==="/favicon.ico"&&r.status===404))failures.push([u.pathname,r.status]);}
    if(m.method!=="Network.requestWillBeSent")return;
    const q=m.params.request,u=new URL(q.url);
    if(m.sessionId&&/^https?:$/.test(u.protocol))frameNet.push(u.href);
    if(!/^https?:$/.test(u.protocol))return;
    if(u.origin!==origin){outside++;return;} touched.add(u.pathname);
    if(!["GET","HEAD","POST"].includes(q.method))failures.push(["unexpected write",0]);
    if(q.method==="POST"){
      const body=q.postData||"";if((q.headers["Content-Type"]??q.headers["content-type"])!=="application/json"||body.length>=8192||
        /\.moc3|\.png|data:|multipart|webkitRelativePath|FileReferences|pixi\.min|\.av86/i.test(body)){failures.push(["unexpected POST shape",0]);return;}
      posts.push(u.pathname);const data=JSON.parse(body);
      if(u.pathname==="/api/current76/new")texts.push("successor_text_consent" in data);
      if(u.pathname==="/api/current76/speak"){speakPosts++;if(data.index!==1||data.consent!=="review-this-ja-segment-qwen-audio31-token-fixture")failures.push(["single consent/index",0]);}
      if(u.pathname==="/api/turn95/approve"&&data.consent!=="review-this-ordered-turn-qwen-audio31-token-fixture")failures.push(["whole consent",0]);
      if(u.pathname==="/api/turn95/next")next.push(data.index);
    }
  };
  for(const k of ["Page","Runtime","Network"])await command(k+".enable");
  await command("Target.setAutoAttach",{autoAttach:true,flatten:true,waitForDebuggerOnStart:false});
  await command("Emulation.setDeviceMetricsOverride",{width:400,height:860,deviceScaleFactor:1,mobile:true});
  await command("Page.navigate",{url:origin+"/"});
  await is("!!document.querySelector('#login-form') && !document.getElementById('login-btn').disabled","login form");
  await until(async()=>anonymousReady&&await run(el("login-status")+".textContent===''&&!"+el("login-btn")+".disabled"),"initial anonymous session settled");await type("device-name","Synthetic daily 102");await type("password",password);await run(el("login-form")+".requestSubmit()");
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
  await chooseFile("pack",privatePack);await fReady("document.querySelector('#pack').files.length===1","one explicit local choice");
  await fReady("document.body.dataset.ready==='true'","real verified Core");
  await is("!document.getElementById('a86-label').hidden","current answer role ready");
  // Observe native media events and numeric order only, without wrapping the page's provider implementation.
  await run(`(()=>{const a=document.getElementById('audio');window.trace102=[];
    for(const k of ['playing','ended'])a.addEventListener(k,()=>trace102.push({k}),true);
    const f=window.fetch;window.fetch=function(u,opts){if(u==='/api/turn95/next')
      trace102.push({k:'next',i:JSON.parse(opts.body).index,paused:a.paused});return f.apply(this,arguments);};
  })()`);
  const clear=async()=>{for(const t of ["keyDown","keyUp"])await command("Input.dispatchKeyEvent",{type:t,key:"Escape",code:"Escape",windowsVirtualKeyCode:27});
    await is("document.getElementById('review').hidden&&document.getElementById('audio').paused&&!document.getElementById('audio').hasAttribute('src')","Esc old player disposed");
    await fReady("Number(document.body.dataset.mouth)===0&&Number(document.body.dataset.face)===0","Esc neutral face and mouth");};
  async function answer(i){const n=texts.length;await type("words","第"+i+"次本机合成的纸船演练。");
    assert.equal(await run(el("ask-ok")+".checked"),false);assert.equal(texts.length,n);await trusted("ask-ok");await trusted("ask");
    await is("document.getElementById('review').hidden===false&&document.getElementById('segment').options.length===3","three bilingual segments");
    assert.equal(texts.length,n+1);assert.equal(texts.at(-1),true);
    assert(await run('document.body.innerText.includes("qwen3.8-flash")'));
    assert(await run(el("route")+'.textContent.includes("qwen-audio-3.1-tts-flash")'),"successor voice named on actual page");
  }
  async function plan(){const n=next.length;
    await is(el("quote95")+".disabled===false","turn review available");await trusted("quote95");
    await is(el("plan95")+".hidden===false","review displayed");
    assert.equal(await run(el("lines95")+".children.length"),3);
    assert(await run(el("summary95")+'.textContent.includes("最多 3 次")&&'+el("summary95")+'.textContent.includes("token")'));
    assert(await run(el("start95")+".disabled"));assert.equal(next.length,n);await trusted("agree95");await trusted("start95");
    await until(async()=>{if(await run("!"+el("play95")+".hidden"))await trusted("play95");return await run("!"+el("audio")+".paused");},"explicit playback or native autoplay");}
  const viewRole=()=>run('document.querySelector("#a86-view iframe").scrollIntoView({block:"center"})');
  async function sample(){await viewRole();let peak=0;await until(async()=>{peak=Math.max(peak,Number(await fr("document.body.dataset.mouth"))||0);return peak>.015;},"Core mouth follows current native audio");return peak;}
  await answer(1);assert.equal(speakPosts,0);assert.deepEqual(next,[]);await viewRole();await delay(150);
  await run(el("a86-face")+".value='shy';"+el("a86-face")+".dispatchEvent(new Event('change'))");await fReady("Number(document.body.dataset.face)>.95","shy real Core");
  // Deliberately choose the second segment, not the default. Inspect bilingual source before consent.
  await run(el("segment")+".value='1';"+el("segment")+".dispatchEvent(new Event('change'))");
  assert(await run(el("ja")+'.textContent.includes("紙")'));assert(await run(el("zh")+".textContent.length>0"));
  assert(await run(el("say")+".disabled"));await trusted("say-ok");await trusted("say");
  await is(el("audio")+".src.startsWith('blob:')","only selected segment synthesized");
  await run(el("audio")+".play()");const singlePeak=await sample();await clear();
  assert.equal(speakPosts,1);assert.deepEqual(next,[]);console.log("Single explicit segment, original Core and Esc verified");
  await answer(2);await run("trace102.length=0");await plan();const wholePeak=await sample();
  await is(el("status95")+'.textContent.includes("已播完")',"three complete segments");
  assert.deepEqual(next,[0,1,2]);const traces=await run("trace102.slice()");
  assert.equal(traces.filter(x=>x.k==="playing").length,3);assert.equal(traces.filter(x=>x.k==="ended").length,3);
  for(const i of [1,2]){const at=traces.findIndex(x=>x.k==="next"&&x.i===i);assert(at>0);
    assert.equal(traces.slice(0,at).filter(x=>x.k==="playing").length,i);assert.equal(traces.slice(0,at).filter(x=>x.k==="ended").length,i-1);assert.equal(traces[at].paused,false);}
  await fReady("Number(document.body.dataset.mouth)===0","end of turn clears Core");console.log("Three native WAV tracks in order, prefetch only while playing");
  await answer(3);await plan();await until(()=>nextWavs>=5,"second segment returned as single allowed prefetch");await clear();await delay(1100);
  assert.deepEqual(next,[0,1,2,0,1]);assert.equal(await run(el("audio")+".hasAttribute('src')"),false);
  assert.equal(Number(await fr("document.body.dataset.mouth")),0);assert.equal(speakPosts,1);assert.equal(texts.length,3);
  assert.equal(await run("document.querySelectorAll('#audio').length"),1);
  assert.equal(await run(`(async()=>{const x=await(await fetch('/api/session')).json();return(await fetch('/api/revoke',{method:'POST',headers:{'Content-Type':'application/json','X-CSRF-Token':x.csrf},body:JSON.stringify({id:x.device_id})})).status;})()`),200);
  await is("!document.querySelector('#a86-view iframe')","revocation disposes file handles and Core");
  assert.equal(outside,0);assert.equal(exceptions,0);
  assert(frameNet.every(u=>u===origin+"/avatar86-frame"));
  assert(![...touched].some(s=>/\.moc3|\.png|\.av86|\/vendor\/|\.model3\.json|\.exp3\.json/i.test(s)));
  server.stdin.end("STOP\n");await until(()=>server.exitCode!==null,"#99 clean CLI shutdown",18000);
  assert.equal(server.exitCode,0);const summary=JSON.parse(banner.trim().split(/\r?\n/).at(-1));
  assert.equal(summary.acceptedText,3);assert.equal(summary.acceptedTts,6);assert.equal(summary.unresolved,0);assert(!summary.held);assert.equal(summary.providerRequests,0);
  assert.deepEqual(failures,[]);
  console.log(JSON.stringify({ok:true,settledSyntheticText:summary.acceptedText,settledSyntheticTts:summary.acceptedTts,entry:suppliedRoot?"extracted #99":"source #99",freshLogin:true,sameAuthenticatedPage:true,textConfirmed:3,threeBilingualSegments:true,
    singleIndex:1,singlePeak,wholePeak,allInOrder:[0,1,2],escSuppressedLast:[0,1],oneNativeAudio:true,realLocalCore:true,roleSelections:1,
    assetRequests:0,external:outside,exceptions,realProviderCalls:0,physicalAudio:false}));
} finally {
  if(socket)socket.close();
  // This CLI reads until EOF and cleans up its server, authorities, fixture DBs and worker threads.
  for(const child of owned)if(child.spawnargs.includes("--harness")&&child.exitCode===null){if(!child.stdin.writableEnded)child.stdin.end("STOP\n");await Promise.race([new Promise(r=>child.once("exit",r)),delay(5000)]);}
  for(const child of [...owned].reverse()) if(child.exitCode===null&&child.signalCode===null) child.kill();
  for(const child of owned)if(child.exitCode===null&&child.signalCode===null)await Promise.race([new Promise(r=>child.once("exit",r)),delay(1200)]);
  const ownedDir=await realpath(tmp);if(path.dirname(ownedDir)!==temp||!path.basename(ownedDir).startsWith("amadeus-daily102-"))throw Error("unexpected fixture root");
  await rm(ownedDir,{recursive:true,force:true,maxRetries:8,retryDelay:250});
}

