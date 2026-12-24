// Disposable real Edge test; same isolated loopback harness as #111.
import assert from "node:assert/strict";
import { spawn, spawnSync } from "node:child_process";
import { createHash, randomUUID, X509Certificate } from "node:crypto";
import { access, mkdtemp, readFile, realpath, rm } from "node:fs/promises";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";

const cwd = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../..");
const temp = await realpath(os.tmpdir());
const tmp = await mkdtemp(path.join(temp, "amadeus-live-ui-"));
const owned = [];
const delay = ms => new Promise(r => setTimeout(r, ms));
async function until(fn, desc, ms = 15000) {
  const end = Date.now() + ms;
  while (Date.now() < end) {
    if (await fn()) return;
    await delay(80);
  }
  throw Error("Timeout: " + desc);
}
function start(file, args, opt = {}) {
  const p = spawn(file, args, { cwd, windowsHide: true, stdio: ["pipe", "pipe", "pipe"], ...opt });
  p.on("error", () => {});
  p.stderr.resume();
  owned.push(p);
  return p;
}

let socket, id = 0, outside = 0, exceptions = 0, anonymousReady = false;
const pending = new Map();
let wavs=0, stops=0;const failures = [];const anonOrigins=new Set();
function command(method, params = {}, sid) {
  const n = ++id;
  return new Promise((ok, fail) => {
    const timer = setTimeout(() => { pending.delete(n); fail(Error("CDP timeout " + method)); }, 20000);
    pending.set(n, m => { clearTimeout(timer); if (m.error) fail(Error("CDP " + method + ": " + m.error.message)); else ok(m.result); });
    socket.send(JSON.stringify({ id: n, method, params, ...(sid ? { sessionId: sid } : {}) }));
  });
}
async function run(expr, sid) {
  const x = await command("Runtime.evaluate", { expression: expr, returnByValue: true, awaitPromise: true, userGesture: true }, sid);
  if (x.exceptionDetails) {
    throw Error("Page script error: " + (x.exceptionDetails.exception?.description || x.exceptionDetails.text));
  }
  return x.result.value;
}
const el = domId => `document.getElementById(${JSON.stringify(domId)})`;
const is = (expr, label, ms) => until(() => run(expr), label, ms);
async function type(domId, text) {
  await run(`${el(domId)}.value=${JSON.stringify(text)};${el(domId)}.dispatchEvent(new Event('input',{bubbles:true}))`);
}
async function trustedClick(domId) {
  const box = await run(`(() => {const e=${el(domId)};e.scrollIntoView({block:'center'});const r=e.getBoundingClientRect();return {x:r.x+r.width/2,y:r.y+r.height/2};})()`);
  await command("Input.dispatchMouseEvent", {type:"mousePressed",button:"left",clickCount:1,...box});
  await command("Input.dispatchMouseEvent", {type:"mouseReleased",button:"left",clickCount:1,...box});
}

let frameSid = null;
let phase = "startup";
try {

  let edge;
  for (const root of [process.env["ProgramFiles(x86)"], process.env.ProgramFiles].filter(Boolean)) {
    const exe = path.join(root, "Microsoft", "Edge", "Application", "msedge.exe");
    try { await access(exe); edge = exe; break; } catch {}
  }
  if (!edge) throw Error("Microsoft Edge missing");

  const password = "pw-" + randomUUID();
  const env = Object.fromEntries(Object.entries(process.env).filter(([k]) =>
    /^(PATH|PATHEXT|SystemRoot|WINDIR|TEMP|TMP|COMSPEC|LOCALAPPDATA|ProgramFiles\(x86\)|ProgramFiles|NUMBER_OF_PROCESSORS|PROCESSOR_ARCHITECTURE)$/i.test(k)));
  env.PYTHONNOUSERSITE = "1";
  env.PYTHONDONTWRITEBYTECODE = "1";
  const server = start("python", ["-B", "-X", "utf8", "-m", "research.clients.web_daily_perception246", "--harness"], { env });
  server.stdin.write(password + "\n");
  let banner = "";
  server.stdout.on("data", c => { if (banner.length < 30000) banner += c; });
  await until(() => {
    if (server.exitCode !== null) throw Error("preview exited: " + server.exitCode);
    return banner.includes("\n");
  }, "live preview HTTPS startup", 30000);
  const info = JSON.parse(banner.trim().split(/\r?\n/)[0]);
  const origin = new URL(info.origin).origin;
  assert.equal(info.synthetic, true);

  const leaf = new X509Certificate(info.leafPem);
  assert(leaf.checkIP("127.0.0.1"));
  assert(leaf.verify(new X509Certificate(info.caPem).publicKey));
  const spki = createHash("sha256").update(leaf.publicKey.export({ type: "spki", format: "der" })).digest("base64");

  const profile = path.join(tmp, "edge");
  const edgeProc = start(edge, [
    "--user-data-dir=" + profile, "--remote-debugging-port=0", "--headless=new",
    "--no-first-run", "--no-default-browser-check", "--disable-sync", "--mute-audio",
    "--disable-extensions", "--disable-background-networking", "--disable-component-update",
    "--use-fake-device-for-media-stream","--use-fake-ui-for-media-stream","--use-file-for-fake-audio-capture="+info.silentCapture,
    "--no-proxy-server", "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1",
    "--ignore-certificate-errors-spki-list=" + spki,
    "--use-angle=swiftshader", "--enable-unsafe-swiftshader",
    "--window-size=1280,820", "about:blank",
  ], { env });
  edgeProc.stdout.resume();

  let wsUrl;
  await until(async () => {
    try {
      const p = (await readFile(path.join(profile, "DevToolsActivePort"), "utf8")).split(/\r?\n/)[0];
      assert(/^\d+$/.test(p));
      const list = await (await fetch(`http://127.0.0.1:${p}/json/list`, { signal: AbortSignal.timeout(1000) })).json();
      const tab = list.find(x => x.url === "about:blank" && x.type === "page");
      wsUrl = tab.webSocketDebuggerUrl;
      return true;
    } catch { return false; }
  }, "isolated Edge DevTools", 18000);

  socket = new WebSocket(wsUrl);
  await new Promise((r, j) => { socket.onopen = r; socket.onerror = j; });
  socket.onmessage = e => {
    const m = JSON.parse(e.data);
    if (m.id && pending.has(m.id)) { const cb = pending.get(m.id); pending.delete(m.id); cb(m); return; }
    if (m.method === "Target.attachedToTarget" && m.params.targetInfo.type === "iframe") {
      frameSid = m.params.sessionId;
      for (const d of ["Runtime", "Network"]) command(d + ".enable", {}, frameSid).catch(() => {});
    }
    if (m.method === "Runtime.exceptionThrown") exceptions++;
    if (m.method === "Network.responseReceived") {
      const r = m.params.response, u = new URL(r.url);
      if (u.pathname === "/api/session" && r.status === 401) {anonymousReady=true;anonOrigins.add(u.origin);}
      if(u.pathname==="/api/current76/speak" && r.status===200)wavs++; if(u.pathname==="/api/current76/stop"&&r.status===200)stops++;
      if (r.status >= 400 && !(u.pathname === "/api/session" && r.status === 401) && !(u.pathname === "/favicon.ico" && r.status === 404)) {
        failures.push([u.pathname, r.status]);
      }
    }
    if (m.method === "Network.requestWillBeSent") {
      const u = new URL(m.params.request.url);
      if (!/^https?:$/.test(u.protocol)) return;
      if (u.origin !== origin && u.origin !== info.peerOrigin) { outside++; return; }
    }
  };

  for (const k of ["Page", "Runtime", "Network"]) await command(k + ".enable");
  await command("Target.setAutoAttach", { autoAttach: true, flatten: true, waitForDebuggerOnStart: false });
  await command("Page.navigate", { url: origin + "/" });
  await is(`!!${el("gate")} && !${el("gate")}.hidden && !!${el("login-form")}`, "login gate visible");
  await until(() => anonymousReady, "anonymous 401 check");

  phase="login"; await type("device-name","Perception fixture");await type("password",password);
  const click=async id=>run(el(id)+".click()");
  const form=async id=>run(el(id)+".requestSubmit()");
  await form("login-form");await is("!"+el("stage-app")+".hidden","actual stage");
  await is(el("meta-node")+".textContent.includes('fixture-vision-246')","local model");
  await is("!"+el("btn-mic")+".disabled && !"+el("btn-file141")+".disabled && !"+el("btn-video147")+".disabled","opt-in capabilities");
  assert(await run(el("btn-video")+".disabled&&"+el("btn-screen")+".disabled"));
  phase="silent virtual microphone";
  await click("btn-mic");await is(el("btn-mic")+".getAttribute('aria-pressed')==='true'","fake mic recording");
  await delay(850);await click("btn-mic");
  await is(el("chat-input")+".value.includes('合成可编辑草稿')","draft returned to actual input");
  assert.deepEqual(await run("fetch('/api/state').then(r=>r.json()).then(s=>s.messages)"),[]);
  await type("chat-input","本人编辑后才发送");await form("chat-form");
  await is(el("caption-zh")+".textContent.includes('蓝色')","ordinary reply");
  await is("fetch('/api/state').then(r=>r.json()).then(s=>s.messages.some(m=>m.role==='user'&&m.text==='本人编辑后才发送'))","confirmed ordinary text persisted");
  phase="synthetic still and silent video selection";
  const video=path.join(tmp,"fixture-only.mp4");
  const ff=spawnSync("ffmpeg",["-hide_banner","-v","error","-nostdin","-f","lavfi","-i","color=c=red:s=160x90:r=12:d=1","-f","lavfi","-i","color=c=blue:s=160x90:r=12:d=1","-filter_complex","[0:v][1:v]concat=n=2:v=1:a=0[out]","-map","[out]","-an","-c:v","libx264","-g","6","-pix_fmt","yuv420p","-threads","1","-metadata","comment=synthetic-246-original-marker","-movflags","+faststart",video],{encoding:"utf8",timeout:15000,windowsHide:true});
  assert.equal(ff.status,0,ff.stderr);
  const movie=(await readFile(video)).toString("base64");
  await run(`(()=>{
    const img=new File([Uint8Array.from(atob(${JSON.stringify(info.jpeg)}),x=>x.charCodeAt(0))],"fixture-filename-private.jpg",{type:"image/jpeg"});
    const mp4=new File([Uint8Array.from(atob(${JSON.stringify(movie)}),x=>x.charCodeAt(0))],"fixture-filename-private.mp4",{type:"video/mp4"});
    const data=window.__p246={frames:[],turns:[],videoPlays:0};
    const inputClick=HTMLInputElement.prototype.click;HTMLInputElement.prototype.click=function(){
      if(!["file141-selection","video147-selection"].includes(this.id))return inputClick.call(this);
      const dt=new DataTransfer();dt.items.add(this.id==="file141-selection"?img:mp4);
      this.files=dt.files;this.dispatchEvent(new Event("change"));
    };
    const play=HTMLMediaElement.prototype.play;HTMLMediaElement.prototype.play=function(){if(this.closest("#video147-picker"))data.videoPlays++;return play.call(this);};
    const f=window.fetch.bind(window);window.fetch=async(url,o={})=>{
      const p=new URL(url,location.href).pathname;
      if(o.body===mp4||o.body===img||o.body instanceof Blob&&o.body.type==="video/mp4")throw Error("original media uploaded");
      if(p==="/api/live/vision/frame"){
        const h=new Headers(o.headers),arr=new Uint8Array(await o.body.arrayBuffer()),markers=[];
        for(let i=2;i<arr.length-4;){if(arr[i++]!==255)break;while(arr[i]===255)i++;const m=arr[i++],n=arr[i]*256+arr[i+1];markers.push([m,n]);if(m===218)break;if(m>=224&&m<=239){const d=await crypto.subtle.digest("SHA-256",arr.slice(i+2,i+n));markers.at(-1).push(Array.from(new Uint8Array(d),x=>x.toString(16).padStart(2,"0")).join(""));}if(n<2)break;i+=n;}
        const entry={op:h.get("X-Amadeus-Op"),mime:o.body.type,consent:h.get("X-Amadeus-Perception-Consent"),marker:new TextDecoder("windows-1252").decode(arr).includes("synthetic-246-original-marker"),jpeg:arr[0]===255&&arr[1]===216,markers};data.frames.push(entry);
        const resp=await f(url,o);entry.status=resp.status;if(!resp.ok)entry.error=await resp.clone().text();return resp;
      }
      if(p==="/api/current76/new"||p==="/api/live/private/new")data.turns.push(JSON.parse(o.body));
      return f(url,o);
    };return true;
  })()`);
  const count=()=>run("[__p246.frames.length,__p246.turns.length]");
  const review=async text=>{await type("chat-input",text);await form("chat-form");await is("!!document.querySelector('#visual128-review[open] canvas')","explicit JPEG confirmation");assert(await run("document.querySelector('#visual128-review').textContent.includes('不保存、不读取旧记忆、不同步')"));};
  const choose=k=>run("document.querySelector('#visual128-review button[data-choice="+k+"]').click()");
  await click("btn-file141");await is("!"+el("file141-thumb")+".hidden&&"+el("file141-thumb")+".naturalWidth>0","local image preview");
  assert.deepEqual(await count(),[0,0]);
  await review("仅临时图片问答");assert.deepEqual(await count(),[0,0]);await choose("attach");
  await is(el("context-pill")+".textContent.includes('临时无记忆')&&!"+el("chat-send")+".disabled","image answer explicitly nonpersistent");
  assert.deepEqual(await count(),[1,1]);const still=await run("__p246.frames[0]");assert(still.jpeg&&!still.marker&&still.mime==="image/jpeg");
  assert(await run("__p246.turns[0].component_media_only===true && __p246.turns[0].op_id===__p246.frames[0].op"));
  assert(!(await run("fetch('/api/state').then(r=>r.text())")).includes("仅临时图片问答"));
  phase="paused video";
  await click("btn-video147");await is("!!document.querySelector('#video147-picker[open] video')&&!"+el("video147-time")+".disabled","local paused silent video");
  await run(el("video147-time")+".value=1.5;"+el("video147-time")+".dispatchEvent(new Event('input'))");
  await is("!"+el("video147-freeze")+".disabled&&!document.querySelector('#video147-picker video').seeking","paused seek complete");
  assert(await run("document.querySelector('#video147-picker video').paused"));
  await click("video147-freeze");await is("!"+el("file141-thumb")+".hidden&&"+el("file141-thumb")+".naturalWidth>0","chosen frame ready");
  assert.deepEqual(await count(),[1,1]);await review("仅临时视频单帧问答");
  assert(await run("(()=>{const c=document.querySelector('#visual128-review canvas'),a=c.getContext('2d').getImageData(80,45,1,1).data;return a[2]>170&&a[0]<60;})()"));
  await choose("attach");await is("__p246.frames.length===2&&__p246.turns.length===2&&!"+el("chat-send")+".disabled","a second actual single frame");
  assert(await run("__p246.frames.every(x=>x.jpeg&&!x.marker&&x.consent==='confirmed-current-attachment-only-no-memory') && __p246.turns.every(x=>x.component_media_only) && __p246.videoPlays===0"));
  const state=await run("fetch('/api/state').then(r=>r.json())");assert.deepEqual(state.messages.filter(m=>m.role==="user").map(m=>m.text),["本人编辑后才发送"]);
  phase="cancel confirmation";
  await click("btn-file141");await is("!"+el("file141-thumb")+".hidden","second preview");
  await review("取消仍保留文字");await choose("cancel");await is(el("chat-input")+".value==='取消仍保留文字'&&!"+el("chat-send")+".disabled","cancel leaves draft");
  assert.deepEqual(await count(),[2,2]);
  phase="logout";await click("btn-logout");await is("!"+el("gate")+".hidden","logged out");
  assert.equal(await run("fetch('/api/state').then(r=>r.status)"),401);
  assert.equal(outside,0);assert.equal(exceptions,0);
  console.log(JSON.stringify({ok:true,sameDailyUi:true,virtualSilentMicDraftFirst:true,ownerEditedTextOnly:true,confirmedImage:true,pausedSilentVideoFrame:true,exactSingleJpegUploads:2,originalMediaNeverUploaded:true,mediaNoHistory:true,cancelKeepsDraft:true,cameraScreenDisabled:true,logout:true,external:outside,exceptions,paid:0,realModels:0,realMicrophone:0}));
} catch (error) {
  console.error("failed phase: " + phase,failures);try{console.error("fixture frame metadata",await run("window.__p246?.frames || []"));}catch{}throw error;
} finally {
  if (socket) socket.close();
  for (const child of owned) {
    if (child.exitCode === null && child.spawnargs?.includes("--harness")) {
      if (!child.stdin.writableEnded) child.stdin.end("STOP\n");
      await Promise.race([new Promise(r => child.once("exit", r)), delay(4000)]);
    }
  }
  for (const child of [...owned].reverse()) {
    if (child.exitCode === null && child.signalCode === null) child.kill();
  }
  for (const child of owned) {
    if (child.exitCode === null && child.signalCode === null) {
      await Promise.race([new Promise(r => child.once("exit", r)), delay(1200)]);
    }
  }
  const ownedDir = await realpath(tmp);
  if (path.dirname(ownedDir) === temp && path.basename(ownedDir).startsWith("amadeus-live-ui-")) {
    await rm(ownedDir, { recursive: true, force: true, maxRetries: 8, retryDelay: 250 });
  }
}
