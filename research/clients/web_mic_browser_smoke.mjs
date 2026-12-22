/** Disposable Windows Edge/HTTPS acceptance, synthetic content only; no OS trust changes. */
import assert from "node:assert/strict";
import {spawn} from "node:child_process";
import {createHash, randomUUID, X509Certificate} from "node:crypto";
import {access,mkdtemp,readFile,realpath,rm} from "node:fs/promises";
import os from "node:os";
import path from "node:path";
import {fileURLToPath} from "node:url";
const cwd=path.resolve(path.dirname(fileURLToPath(import.meta.url)),"../..");
const studio=process.argv.includes("--studio"), view=studio?"/studio":"/mic";
const withAvatar=process.argv.includes("--with-avatar");
if(withAvatar&&!studio)throw Error("--with-avatar requires --studio");
let mouthPeak=0;
const temp=await realpath(os.tmpdir()), tmp=await mkdtemp(path.join(temp,"amadeus-mic62-")), owned=[];
const delay=ms=>new Promise(r=>setTimeout(r,ms));
async function until(fn, desc, ms=12000){const end=Date.now()+ms;while(Date.now()<end){
  if(await fn())return; await delay(70);} throw Error("Timeout: "+desc);}
function start(file,args,opt={}){let p=spawn(file,args,{cwd,windowsHide:true,stdio:["pipe","pipe","pipe"],...opt});
  p.on("error",()=>{}); p.stderr.resume(); owned.push(p); return p;}
let socket,id=0;const pending=new Map();let outside=0,exceptions=0, uploads=0, chats=0;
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
  // Generate the only available input from local F1. No microphone device or recording is opened.
  const code=[
    "from pathlib import Path","import os,sys,wave","import numpy as np",
    "from research.clients.web_host_smoke import make_certificate","from tests.test_web_lan import _OPENSSL",
    "from amadeus.speech import JapaneseVoice,Transcriber","from amadeus.web_mic_draft import MicPair,make_browser",
    "p=Path(sys.argv[1]);cert,key=make_certificate(_OPENSSL,p)",
    "v=JapaneseVoice(); a=v.generate('こんにちは。明日は晴れです。'); sr=v.rate",
    "b=np.interp(np.arange(round(len(a)*44100/sr))*sr/44100,np.arange(len(a)),a); b=np.concatenate([np.zeros(4000),b,np.zeros(250000)]); del v,a",
    "with wave.open(str(p/'virtual.wav'),'wb') as w: w.setnchannels(1); w.setsampwidth(2); w.setframerate(44100); w.writeframes((np.clip(b,-1,1)*30000).astype('<i2').tobytes())",
    ...(studio?[
    "from amadeus.web_studio import main as studio_main",
    "params=['--db',str(p/'new-studio.db'),'--cert',str(cert),'--key',str(key),'--port','0','--local-asr']",
    ...(withAvatar?["assets=(Path.cwd()/'assets'/'live2d').absolute();params.extend(['--model-dir',str(assets/'kurisu-new'),'--runtime-dir',str(assets/'runtime')])"]:[]),
    "studio_main(params)"
    ]:[
    "asr=Transcriber(); pair=MicPair(p/'temporary.db','pc'); s=make_browser(pair,os.environ['AMADEUS_MIC_FIXTURE_PASSWORD'],cert,key,transcriber=asr.decode)",
    "print('MIC62 '+str(s.server_port),flush=True)","s.serve_forever()"])].join("\n");
  const server=start(path.join(cwd,".venv","Scripts","python.exe"),["-B","-X","utf8","-c",code,tmp],{env:{...process.env,AMADEUS_MIC_FIXTURE_PASSWORD:password,AMADEUS_STUDIO_PASSWORD:password}});
  let banner="",errors="";server.stdout.on("data",buf=>{banner=(banner+buf).slice(-1000);});server.stderr.on("data",buf=>{errors=(errors+buf).slice(-900);});
  const servicePort=()=>studio?banner.match(/https:\/\/127\.0\.0\.1:(\d+)/)?.[1]:banner.match(/MIC62 (\d+)/)?.[1];
  await until(()=>{if(server.exitCode!==null)throw Error("Fixture initialization failed: "+errors);return !!servicePort();},"local F1/ASR and TLS fixture",90000);
  const port=servicePort(), origin="https://127.0.0.1:"+port;
  const cert=new X509Certificate(await readFile(path.join(tmp,"test.cert.pem")));
  const spki=createHash("sha256").update(cert.publicKey.export({type:"spki",format:"der"})).digest("base64");
  const profile=path.join(tmp,"edge");
  const edgeProc=start(edge,["--user-data-dir="+profile,"--remote-debugging-port=0","--headless=new","--no-first-run","--no-default-browser-check",
    "--use-fake-device-for-media-stream","--use-fake-ui-for-media-stream","--use-file-for-fake-audio-capture="+path.join(tmp,"virtual.wav"),"--disable-sync","--mute-audio","--disable-extensions","--disable-background-networking","--disable-component-update",
    "--no-proxy-server","--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1",
    "--ignore-certificate-errors-spki-list="+spki,...(withAvatar?["--use-angle=swiftshader","--enable-unsafe-swiftshader"]:[]),"--window-size=360,800","about:blank"]);
  edgeProc.stdout.resume();
  let url;
  await until(async()=>{try{const p=(await readFile(path.join(profile,"DevToolsActivePort"),"utf8")).split(/\r?\n/)[0];
    assert(/^\d+$/.test(p));const list=await(await fetch("http://127.0.0.1:"+p+"/json/list",{signal:AbortSignal.timeout(1000)})).json();
    const tab=list.find(x=>x.url==="about:blank"&&x.type==="page");
    const u=new URL(tab.webSocketDebuggerUrl);assert.equal(u.hostname,"127.0.0.1");assert.equal(u.port,p);url=u.href;return true;}catch{return false;}},"isolated Edge",18000);
  socket=new WebSocket(url);await new Promise((r,j)=>{socket.onopen=r;socket.onerror=j;});
  socket.onmessage=e=>{const m=JSON.parse(e.data);if(m.id&&pending.has(m.id)){const cb=pending.get(m.id);pending.delete(m.id);cb(m);return;}
    if(m.method==="Runtime.exceptionThrown")exceptions++;
    if(m.method==="Network.requestWillBeSent"){const u=new URL(m.params.request.url);if(m.params.request.method==="POST"&&u.pathname==="/api/mic/transcribe")uploads++;
      if(m.params.request.method==="POST"&&["/api/chat","/api/compute/start"].includes(u.pathname))chats++;
      if(["https:","http:"].includes(u.protocol)&&u.origin!==origin)outside++;}};
  for(const k of ["Page","Runtime","Network"])await command(k+".enable");
  await command("Emulation.setDeviceMetricsOverride",{width:360,height:800,deviceScaleFactor:1,mobile:true});
  await command("Page.addScriptToEvaluateOnNewDocument",{source:`
    window.micCalls=0;window.fakeTracks=[];window.micHold=0;window.previewBytes=0;const makeURL=URL.createObjectURL.bind(URL);URL.createObjectURL=b=>{previewBytes=b.size;return makeURL(b);};
    const gum=navigator.mediaDevices.getUserMedia.bind(navigator.mediaDevices);
    navigator.mediaDevices.getUserMedia=async conf=>{micCalls++;if(window.micTestDenied)throw new DOMException('Synthetic permission refusal','NotAllowedError');const s=await gum(conf);fakeTracks.push(...s.getTracks());
      if(micHold)await new Promise(r=>setTimeout(r,micHold));return s;};`});
  const physicalClick=async id=>{const pos=await run("(()=>{const b="+el(id)+";b.scrollIntoView({block:'center'});const r=b.getBoundingClientRect();return {x:r.left+r.width/2,y:r.top+r.height/2}})()");
    for(const type of ["mousePressed","mouseReleased"])await command("Input.dispatchMouseEvent",{type,...pos,button:"left",clickCount:1});};
  await command("Page.navigate",{url:origin+"/"});
  await is("document.readyState==='complete' && !!document.querySelector('#login-form') && !document.getElementById('login-btn').disabled","login form");
  await type("device-name","Synthetic mic 62");await type("password",password);await run(el("login-form")+".requestSubmit()");
  await is("!document.getElementById('workspace').hidden && !!document.querySelector('a[href=\""+view+"\"]')","microphone entry");
  await run("document.querySelector('a[href=\""+view+"\"]').click()");
  await is("location.pathname==="+JSON.stringify(view)+" && !!document.getElementById('mic-start') && !document.getElementById('mic-start').disabled","authenticated microphone pane");
  assert.equal(await run("micCalls"),0);assert.equal(uploads,0);
  await run("window.micTestDenied=true");
  await physicalClick("mic-start");await is(el("mic-status")+".textContent.includes('未获得麦克风权限')","permission denial leaves keyboard available");
  await run("window.micTestDenied=false");
  await physicalClick("mic-start");await is("!document.getElementById('mic-stop').hidden","fake-only recording");await delay(5600);
  await physicalClick("mic-stop");await is("!document.getElementById('mic-audio').hidden&&!document.getElementById('mic-asr').hidden","local playback preview");
  const nbytes=await run("previewBytes");
  await run(el("mic-audio")+".play()");await is(el("mic-audio")+".currentTime>.15","actual preview playback");await run(el("mic-audio")+".pause()");
  assert(nbytes>2000&&nbytes<=1048576);assert.equal(await run("fakeTracks.every(x=>x.readyState==='ended')"),true);assert.equal(uploads,0);
  await physicalClick("mic-asr");await is("!document.getElementById('mic-review').hidden","real local recognition");
  const text=await run(el("mic-draft")+".value");assert(/こんにちは|明日|晴れ/.test(text),"expected synthetic sentence, got "+text);
  assert.equal(uploads,1);assert.equal(chats,0);assert.equal(await run(el("chat-text")+".value"),"");
  await type("chat-text","预置草稿");await type("mic-draft","核对后的合成文字");await physicalClick("mic-insert");
  await is(el("chat-text")+".value==='预置草稿\\n核对后的合成文字' && "+el("mic-audio")+".hidden","manual insert preserves prior input");assert.equal(chats,0);
  await physicalClick("mic-start");await is("!"+el("mic-stop")+".hidden","Esc while recording");
  console.log("Passed real local ASR + manual draft: "+text);
  await command("Input.dispatchKeyEvent",{type:"keyDown",key:"Escape",code:"Escape",windowsVirtualKeyCode:27});
  await command("Input.dispatchKeyEvent",{type:"keyUp",key:"Escape",code:"Escape",windowsVirtualKeyCode:27});
  await is(el("mic-audio")+".hidden && !"+el("mic-start")+".disabled && fakeTracks.every(x=>x.readyState==='ended')","Esc releases all tracks");
  await run("micHold=900");await physicalClick("mic-start");await is("fakeTracks.some(x=>x.readyState==='live')","delayed fake-only permission result");
  await physicalClick("mic-clear");await is("fakeTracks.every(x=>x.readyState==='ended')","late resolution stopped");
  await run("micHold=0");await physicalClick("mic-start");await is("!"+el("mic-stop")+".hidden","record before offline");
  await command("Network.emulateNetworkConditions",{offline:true,latency:0,downloadThroughput:0,uploadThroughput:0});
  await is("fakeTracks.every(x=>x.readyState==='ended') && "+el("mic-audio")+".hidden","offline clears mic");
  await command("Network.emulateNetworkConditions",{offline:false,latency:0,downloadThroughput:-1,uploadThroughput:-1});
  await is("!"+el("mic-start")+".disabled","reconnected without re-recording");const count=await run("micCalls");await delay(300);assert.equal(await run("micCalls"),count);
  // Studio ends with a separate, deliberate Send followed by a real server session revocation
  // during another fake recording (without touching OS permissions or the user's microphone).
  if(studio){
    assert.equal(chats,0);
    const frame="document.querySelector('#avatar-box iframe')",body=frame+"?.contentDocument?.body",
      mouth="Number("+body+"?.dataset?.mouth)",face="Number("+body+"?.dataset?.faceLevel)";
    if(withAvatar){
      assert.equal(await run(frame+"===null"),true);
      await is("!"+el("avatar-toggle")+".hidden","avatar is manually available");
      await physicalClick("avatar-toggle");
      await is(frame+"?.dataset.ready==='true' && "+mouth+"===0","private Core rendered with closed mouth");
      await is("!!document.querySelector('#compute-route option[value=fixture-b]')","available synthetic dialogue model");
      await run("(()=>{const r=document.getElementById('compute-route');r.value='fixture-b';r.dispatchEvent(new Event('change'));})()");
    }
    await run("document.querySelector('#chat-form button[type=submit]').id='fixture-manual-send'");
    await physicalClick("fixture-manual-send");
    await is(el("messages")+".textContent.includes('核对后的合成文字')","only separate Send writes confirmed text");assert.equal(chats,1);
    if(withAvatar){
      await is("!!document.querySelector('[data-voice-id]:not([hidden])')","spoke-ready answer to explicitly sent draft");
      await run("document.querySelector('[data-voice-id]:not([hidden])').id='fixture-read-answer'");
      await physicalClick("fixture-read-answer");
      await until(async()=>{const v=await run(mouth);if(Number.isFinite(v))mouthPeak=Math.max(mouthPeak,v);return mouthPeak>.015;},"real Core mouth follows answer PCM");
      await command("Input.dispatchKeyEvent",{type:"keyDown",key:"Escape",code:"Escape",windowsVirtualKeyCode:27});
      await is(mouth+"===0 && "+face+"===0 && "+el("voice-captions")+".hidden && "+el("voice-stop")+".hidden","Esc closes Core mouth and stops reply");
      await command("Input.dispatchKeyEvent",{type:"keyUp",key:"Escape",code:"Escape",windowsVirtualKeyCode:27});
    }
    await physicalClick("mic-start");await is("!"+el("mic-stop")+".hidden","recording before real session revocation");
    assert.equal(await run(`(async()=>{const s=await (await fetch('/api/session')).json();
      return (await fetch('/api/revoke',{method:'POST',headers:{'Content-Type':'application/json','X-CSRF-Token':s.csrf},body:JSON.stringify({id:s.device_id})})).status;})()`),200);
    await is(el("workspace")+".hidden && fakeTracks.every(x=>x.readyState==='ended') && "+el("mic-audio")+".hidden","actual session revoked releases microphone");
    if(withAvatar)await is(frame+"===null","revocation removes private model iframe");
  }
  assert.equal(uploads,1);assert.equal(chats,studio?1:0);assert.equal(outside,0);assert.equal(exceptions,0);
  console.log(JSON.stringify({ok:true,viewport:"360x800",fakeInputOnly:true,realOfflineASR:true,syntheticTranscript:text,previewBytes:nbytes,uploadsAfterConfirmation:uploads,chats,external:outside,pageExceptions:exceptions,
    studio,withAvatar,measuredCoreMouth:withAvatar?mouthPeak:null,autoChatPosts:0,checkpoints:[...(withAvatar?["same-page-ASR-chat-PCM-Core","Esc-clears-voice-face-mouth","revocation-removes-avatar"]:[]),...(studio?["separate-manual-send","session-revocation-stops-recording"]:[]),"no-auto-permission","real-recorder-local-blob","stopped-tracks","explicit-local-transcribe","manual-draft-no-send","Esc","stale-permission","offline","denied"]}));
} finally {
  if(socket)socket.close();
  for(const child of [...owned].reverse()) if(child.exitCode===null&&child.signalCode===null) child.kill();
  for(const child of owned)if(child.exitCode===null&&child.signalCode===null)await Promise.race([new Promise(r=>child.once("exit",r)),delay(1200)]);
  const ownedDir=await realpath(tmp);if(path.dirname(ownedDir)!==temp||!path.basename(ownedDir).startsWith("amadeus-mic62-"))throw Error("unexpected fixture root");
  await rm(ownedDir,{recursive:true,force:true,maxRetries:8,retryDelay:250});
}
