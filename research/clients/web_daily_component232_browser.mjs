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
const failures = [];const anonOrigins=new Set();
function command(method, params = {}, sid) {
  const n = ++id;
  return new Promise((ok, fail) => {
    const timer = setTimeout(() => { pending.delete(n); fail(Error("CDP timeout " + method)); }, 20000);
    pending.set(n, m => { clearTimeout(timer); if (m.error) fail(Error("CDP " + method + ": " + m.error.message)); else ok(m.result); });
    socket.send(JSON.stringify({ id: n, method, params, ...(sid ? { sessionId: sid } : {}) }));
  });
}
async function run(expr, sid) {
  const x = await command("Runtime.evaluate", { expression: expr, returnByValue: true, awaitPromise: true }, sid);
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
  const server = start("python", ["-B", "-X", "utf8", "-m", "research.clients.web_daily_component232", "--harness"], { env });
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

  phase="login"; await type("device-name","Daily s5 test");await type("password",password);
  const click=async id=>run(el(id)+".click()");
  const form=async id=>run(el(id)+".requestSubmit()");
  await form("login-form");await is("!"+el("stage-app")+".hidden","shared stage");
  await is(el("meta-node")+".textContent.includes('synthetic-daily232')","model status");
  assert(await run("!!document.querySelector('.stars-sm')"));
  phase="chat";await type("chat-input","日用界面测试");await form("chat-form");
  await is(el("caption-zh")+".textContent.includes('本机合成')","normal subtitle");
  await click("btn-history");await is(el("history-list")+".textContent.includes('日用界面测试')","native history");
  await run(el("modal-history")+".close()");
  phase="agenda";await click("btn-agenda");await type("agenda-title","合成日程");await type("agenda-date","2027-01-02");
  await form("agenda-form");await is(el("agenda-list")+".textContent.includes('2027-01-02')","agenda created");
  await run(el("agenda-list")+".querySelector('button').click()");
  await type("agenda-date","2027-01-05");await form("agenda-form");
  await is(el("agenda-list")+".textContent.includes('2027-01-05')","agenda updated");
  await run(el("agenda-list")+".querySelectorAll('button')[1].click()");
  await is(el("versions-list")+".textContent.includes('2027-01-02') && "+el("versions-list")+".textContent.includes('2027-01-05')","both dates");
  await run(el("modal-agenda")+".close()");
  phase="dated recall";await type("chat-input","回忆：合成日程");await form("chat-form");
  await is(el("caption-zh")+".textContent.includes('2027-01-05')","actual retrieved current date");
  phase="private";await click("btn-private");await is("!"+el("private-pill")+".hidden","private lane");
  await type("chat-input","私密隔离检查");await form("chat-form");await is(el("caption-zh")+".textContent.includes('私密合成')","private reply");
  assert.deepEqual(await run("fetch('/api/state').then(r=>r.json()).then(x=>x.messages)"),[]);
  await command("Page.reload");await is("!!"+el("private-pill")+" && !"+el("private-pill")+".hidden && !"+el("stage-app")+".hidden","private mode survives reload");
  await click("btn-private");await is(el("private-pill")+".hidden","exit private");
  assert(!(await run("fetch('/api/state').then(r=>r.text())")).includes("私密隔离检查"));
  phase="real mTLS paired daily pages";
  const sync=async n=>{server.stdin.write("SYNC\n");await until(()=>banner.includes("synced:"+n),"pinned peer mTLS "+n);};
  await sync(1);
  const target=(await command("Target.createTarget",{url:"about:blank"})).targetId;
  const ps=(await command("Target.attachToTarget",{targetId:target,flatten:true})).sessionId;
  for(const d of ["Page","Runtime","Network"])await command(d+".enable",{},ps);
  const pr=x=>run(x,ps);
  const waitp=(expr,desc)=>until(()=>pr(expr),desc);
  const put=(id,value)=>pr(el(id)+".value="+JSON.stringify(value));
  const enter=id=>pr(el(id)+".requestSubmit()");
  await command("Page.navigate",{url:info.peerOrigin+"/"},ps);
  await waitp("!!"+el("login-form")+" && !!window.AmadeusReflection127 && document.readyState==='complete'","independent cloud daily loaded");
  await until(()=>anonOrigins.has(info.peerOrigin),"cloud anonymous completed");
  await command("Target.activateTarget",{targetId:target});
  await put("device-name","Cloud synthetic");await put("password",password);await enter("login-form");
  try{await waitp("!"+el("stage-app")+".hidden","cloud stage");}
  catch(err){console.error("peer login status:",await pr("JSON.stringify([location.pathname,document.getElementById('login-status')?.textContent])"),failures);throw err;}
  await pr(el("btn-history")+".click()");
  await waitp(el("history-list")+".textContent.includes('日用界面测试')","peer sees original chat");
  assert(!(await pr(el("history-list")+".textContent")).includes("私密隔离检查"));await pr(el("modal-history")+".close()");
  await put("chat-input","回忆：合成日程");await enter("chat-form");await waitp(el("caption-zh")+".textContent.includes('2027-01-05')","peer indexed date");
  await pr(el("btn-agenda")+".click()");
  await waitp(el("agenda-list")+".textContent.includes('2027-01-05')","peer sees original");
  await pr(el("agenda-list")+".querySelector('button').click()");await put("agenda-date","2027-01-08");await enter("agenda-form");
  await waitp(el("agenda-list")+".textContent.includes('2027-01-08')","peer edit");await sync(2);
  assert((await run("fetch('/api/state').then(r=>r.json()).then(x=>x.agenda[0].date)"))==="2027-01-08");
  await pr(el("agenda-list")+".querySelectorAll('button')[2].click()");
  await waitp(el("agenda-list")+".textContent.includes('暂无日程')","peer withdrawal");await sync(3);
  const finalState=await run("fetch('/api/state').then(r=>r.json())");
  assert(!finalState.agenda.length);assert(finalState.messages.some(x=>x.text==="回忆：合成日程"));
  assert(!finalState.messages.some(x=>x.role==="assistant" && x.text.includes("2027-01-05")));
  assert(!finalState.messages.some(x=>x.text.includes("私密隔离检查")));
  await command("Target.closeTarget",{targetId:target});
  phase="logout";await click("btn-logout");await is("!"+el("gate")+".hidden","logged out");
  assert.equal(await run("fetch('/api/state').then(r=>r.status)"),401);
  assert.equal(outside,0);assert.equal(exceptions,0);
  console.log(JSON.stringify({ok:true,sameDailyUi:true,chat:true,history:true,agendaOriginalAndCurrent:true,privateNoWrite:true,privateReload:true,datedRecall:true,pinnedMtls:true,independentDailyPages:2,crossNodeWithdrawal:true,logout:true,external:outside,exceptions,paid:0}));
} catch (error) {
  console.error("failed phase: " + phase); throw error;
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
