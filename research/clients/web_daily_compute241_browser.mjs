// Disposable real Edge test; same isolated loopback harness as #111.
import assert from "node:assert/strict";
import { spawn } from "node:child_process";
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
  const server = start("python", ["-B", "-X", "utf8", "-m", "research.clients.web_daily_compute241", "--harness"], { env });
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

  phase="login"; await type("device-name","Compute s5 test");await type("password",password);
  const click=async id=>run(el(id)+".click()");
  const form=async id=>run(el(id)+".requestSubmit()");
  await form("login-form");await is("!"+el("stage-app")+".hidden","actual stage");
  await is(el("meta-node")+".textContent.includes('fixture-local-241')","verified local model status");
  await click("btn-settings");await is(el("set-model")+".value==='fixture-local-241'","actual model selector");
  await run(el("modal-settings")+".close()");
  phase="voice";
  await is(el("btn-voice-toggle")+".getAttribute('aria-pressed')==='false'","initial voice policy");
  await click("btn-voice-toggle");
  try{await is("fetch('/api/live/status').then(r=>r.json()).then(x=>x.auto_speak===true)","explicit voice enable");}
  catch(err){console.error("voice status",await run(el("btn-voice-toggle")+".outerHTML"),failures,await run("fetch('/api/live/status').then(r=>r.text())"));throw err;}
  await type("chat-input","日用真实算力协议");await form("chat-form");
  await is(el("caption-zh")+".textContent.includes('继续吧')","real model response");
  await until(()=>wavs>=1,"silent WAV response");
  await is("!"+el("btn-stop")+".hidden","playing control");
  await command("Input.dispatchKeyEvent",{type:"keyDown",key:"Escape",code:"Escape",windowsVirtualKeyCode:27,nativeVirtualKeyCode:27});
  await command("Input.dispatchKeyEvent",{type:"keyUp",key:"Escape",code:"Escape",windowsVirtualKeyCode:27,nativeVirtualKeyCode:27});
  await until(()=>stops>=1,"Esc reached actual source controller");
  await is(el("btn-stop")+".hidden","Esc stopped playback");
  const history=await run("fetch('/api/state').then(r=>r.json())");
  assert(history.messages.some(m=>m.role==="user"&&m.text==="日用真实算力协议"));
  assert(history.messages.some(m=>m.role==="assistant"&&m.text.includes("继续吧")));
  phase="offline";
  server.stdin.write("OFFLINE\n");await until(()=>banner.includes("offline"),"fixture worker offline");
  await type("chat-input","不应外发的原话");await form("chat-form");
  await until(()=>failures.some(([p,s])=>p==="/api/current76/new"&&s===409),"explicit no model failure");
  assert(!(await run("fetch('/api/state').then(r=>r.text())")).includes("不应外发的原话"));
  phase="logout";
  await click("btn-logout");await is("!"+el("gate")+".hidden","logged out");
  assert.equal(await run("fetch('/api/state').then(r=>r.status)"),401);
  assert.equal(outside,0);assert.equal(exceptions,0);
  console.log(JSON.stringify({ok:true,sameDailyUi:true,localModelSelector:true,actualProtocol:true,sourceBoundSilentWav:wavs,escServerStop:stops,offlineNoFallback:true,logout:true,external:outside,exceptions,paid:0,realModels:0}));
} catch (error) {
  console.error("failed phase: " + phase,failures); throw error;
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
