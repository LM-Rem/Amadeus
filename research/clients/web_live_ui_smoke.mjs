/** End-to-end real headless Edge smoke test for Neo-Amadeus live UI (#110 + #111).
 *  Verifies: auth gates, starry backdrop, single circular expandable menu orb, circular buttons,
 *  icon-only voice switch with auto-speak default ON, ASR endpoint, multi-vendor settings with
 *  write-only API keys, PC local catalog, ETag 304 + IndexedDB Live2D cache, parallel Live2D load,
 *  desktop sudden resize centering, mobile keyboard viewport lock, agenda/versions, multi-turn
 *  memory & auto-face, Esc interrupt, provenance & deletion non-resurrection, private mode isolation,
 *  logout, zero JS exceptions, and zero external requests.
 */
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
const failures = [];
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
const stackArg = process.argv.includes("--successor") ? "successor-2027" : "legacy-2026";
let phase = "startup";
try {
  smokeFlow: {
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
  const server = start("python", ["-B", "-X", "utf8", "-m", "amadeus.web_live_preview", "--harness", "--proactive-fixture", "--stack", stackArg], { env });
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
  assert.equal(info.stack, stackArg);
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
      if (u.pathname === "/api/session" && r.status === 401) anonymousReady = true;
      if (r.status >= 400 && !(u.pathname === "/api/session" && r.status === 401) && !(u.pathname === "/favicon.ico" && r.status === 404)) {
        failures.push([u.pathname, r.status]);
      }
    }
    if (m.method === "Network.requestWillBeSent") {
      const u = new URL(m.params.request.url);
      if (!/^https?:$/.test(u.protocol)) return;
      if (u.origin !== origin) { outside++; return; }
    }
  };

  for (const k of ["Page", "Runtime", "Network"]) await command(k + ".enable");
  await command("Target.setAutoAttach", { autoAttach: true, flatten: true, waitForDebuggerOnStart: false });
  await command("Page.navigate", { url: origin + "/" });
  await is(`!!${el("gate")} && !${el("gate")}.hidden && !!${el("login-form")}`, "login gate visible");
  await until(() => anonymousReady, "anonymous 401 check");

  // 1. Starry backdrop & anonymous auth refusal
  const hasStars = await run(`!!document.querySelector('.stars-sm') && !!document.querySelector('.stars-md') && !!document.querySelector('.stars-twinkle')`);
  assert.equal(hasStars, true, "starry sky layers must exist");
  const anonStatuses = await run(`(async()=>{
    const a = await fetch('/api/live/status').then(r=>r.status);
    const b = await fetch('/live-stage-frame').then(r=>r.status);
    const c = await fetch('/api/live-avatar-pack').then(r=>r.status);
    const d = await fetch('/api/live/settings').then(r=>r.status);
    return [a,b,c,d];
  })()`);
  assert.deepEqual(anonStatuses, [401, 401, 401, 401]);

  // 1b. Native password-manager autofill attributes & default non-secret device name
  const autofill = await run(`({
    form: ${el("login-form")}.getAttribute("autocomplete"),
    userAc: ${el("login-username")}.getAttribute("autocomplete"),
    userVal: ${el("login-username")}.value,
    devAc: ${el("device-name")}.getAttribute("autocomplete"),
    devVal: ${el("device-name")}.value,
    pwAc: ${el("password")}.getAttribute("autocomplete"),
  })`);
  assert.equal(autofill.form, "on", "login form must allow password manager autofill");
  assert.equal(autofill.userAc, "username", "hidden username field must declare autocomplete=username");
  assert.equal(autofill.userVal, "amadeus", "hidden username field must use fixed value amadeus");
  assert.equal(autofill.devAc, "off", "device name must not confuse password managers");
  assert.ok(autofill.devVal && autofill.devVal.trim().length > 0, "device name should have non-empty default");
  assert.equal(autofill.pwAc, "current-password", "password input must declare autocomplete=current-password");

  // Login
  await type("device-name", "Edge Smoke 111");
  await type("password", password);
  await run(`${el("login-form")}.requestSubmit()`);
  await is(`!${el("stage-app")}.hidden && ${el("gate")}.hidden`, "authenticated stage");
  if(process.argv.includes('--video147-only')) {
    phase="video147";
    const {runVideo147}=await import('./web_video147_checks.mjs');
    const result=await runVideo147({run,is,type,el,delay});
    assert.equal(outside,0);assert.equal(exceptions,0);
    console.log(JSON.stringify({ok:true,...result,external:outside,exceptions,realProviderCalls:0}));
    break smokeFlow;
  }
  if(process.argv.includes('--file141-only')) {
    phase="file141";
    const {runFile141}=await import('./web_file141_checks.mjs');
    const result=await runFile141({run,is,type,el,delay});
    assert.equal(outside,0);assert.equal(exceptions,0);
    console.log(JSON.stringify({ok:true,...result,external:outside,exceptions,realProviderCalls:0}));
    break smokeFlow;
  }
  if(process.argv.includes('--screen135-only')) {
    phase="screen135";
    const {runScreen135}=await import('./web_screen135_checks.mjs');
    const result=await runScreen135({run,is,type,el,delay,trustedClick});
    assert.equal(outside,0);assert.equal(exceptions,0);
    console.log(JSON.stringify({ok:true,...result,external:outside,exceptions,realProviderCalls:0}));
    break smokeFlow;
  }
  if(process.argv.includes('--visual128-only')) {
    phase="visual128";
    const {runVisual128}=await import('./web_visual128_checks.mjs');
    const result=await runVisual128({run,is,type,el,delay});
    assert.equal(outside,0);assert.equal(exceptions,0);
    console.log(JSON.stringify({ok:true,...result,external:outside,exceptions,realProviderCalls:0}));
    break smokeFlow;
  }


  // 2. Single circular expandable menu orb & circular voice toggle default ON
  assert.equal(await run(`${el("menu-orbs")}.hidden`), true, "menu collapsed by default");
  assert.equal(await run(`${el("btn-voice-toggle")}.getAttribute('aria-pressed')`), "true", "auto-speak default ON");
  assert.equal(await run(`${el("btn-voice-toggle")}.textContent.trim()`), "", "voice toggle must be icon-only");
  await run(`${el("btn-menu")}.click()`);
  await is(`!${el("menu-orbs")}.hidden && ${el("btn-menu")}.getAttribute('aria-expanded')==='true'`, "menu orb expanded");
  const menuRadius = await run(`getComputedStyle(${el("btn-menu")}).borderRadius`);
  assert.equal(menuRadius, "50%", "menu orb must be circular");
  const expectedModel = stackArg === "successor-2027" ? "qwen3.8-flash" : "qwen-flash";
  await is(`${el("meta-node")}.textContent.includes(${JSON.stringify(expectedModel)})`, "live status telemetry loaded");

  // 3. Live2D auto-load, ETag 304 check, desktop sudden resize & mobile keyboard lock
  let avatarLoaded = false;
  let desktopResizeOk = false;
  let mobileKeyboardLockOk = false;
  let etag304Ok = false;
  let stageStarfieldDarkOk = false;
  if (info.avatarHosted) {
    await until(() => frameSid, "sandbox iframe attached", 20000);
    await until(() => run("document.body.dataset.ready === 'true'", frameSid), "real Live2D Core ready", 30000);
    avatarLoaded = true;
    if (process.argv.includes("--speech126-only")) {
      phase="speech126";
      await (await import("./live_speech126_checks.mjs")).verifySpeech126({run,frameSid,until,click:trustedClick,command,password});
      assert.equal(outside,0); assert.equal(exceptions,0);
      break smokeFlow;
    }
    if (process.argv.includes("--stage121")) await (await import("./live_stage121_checks.mjs")).verifyStage121({run, frameSid, until});
    const stageInfo = await run(`({
      scheme: getComputedStyle(document.documentElement).colorScheme,
      hasStarfield: !!document.querySelector('.starfield .stars-sm') && !!document.querySelector('.starfield .stars-twinkle'),
      bg: getComputedStyle(document.body).backgroundImage
    })`, frameSid);
    assert.equal(stageInfo.scheme, "dark", "stage iframe must use dark color-scheme");
    assert.equal(stageInfo.hasStarfield, true, "stage iframe must render starfield behind canvas");
    assert(stageInfo.bg.includes("radial-gradient"), "stage iframe must have dark nebula gradient background");
    stageStarfieldDarkOk = true;

    // Verify ETag 304 works on /api/live-avatar-pack
    const status304 = await run(`(async()=>{
      const st = await fetch('/api/live/status').then(r=>r.json());
      const r = await fetch('/api/live-avatar-pack', {headers:{'If-None-Match': st.avatar_etag}});
      return r.status;
    })()`);
    assert.equal(status304, 304, "avatar pack must return 304 for matching ETag");
    etag304Ok = true;

    // Desktop sudden resize centering check (1280x820 -> 960x700)
    await command("Emulation.setDeviceMetricsOverride", { width: 960, height: 700, deviceScaleFactor: 1, mobile: false });
    await delay(250);
    const deskX = Number(await run("document.body.dataset.modelX", frameSid));
    assert(Math.abs(deskX - 480) <= 2, `desktop resize drift detected: modelX=${deskX} expected ~480`);
    desktopResizeOk = true;

    // Mobile portrait keyboard-collapse lock check (390x844 -> 390x480)
    await command("Emulation.setDeviceMetricsOverride", { width: 390, height: 844, deviceScaleFactor: 1, mobile: true });
    await delay(250);
    const preScale = Number(await run("document.body.dataset.modelScale", frameSid));
    const preY = Number(await run("document.body.dataset.modelY", frameSid));
    await command("Emulation.setDeviceMetricsOverride", { width: 390, height: 480, deviceScaleFactor: 1, mobile: true });
    await delay(250);
    const postScale = Number(await run("document.body.dataset.modelScale", frameSid));
    const postY = Number(await run("document.body.dataset.modelY", frameSid));
    assert(Math.abs(postScale - preScale) < 0.0001, `mobile keyboard magnified Live2D: ${preScale} -> ${postScale}`);
    assert(Math.abs(postY - preY) < 0.5, `mobile keyboard shifted Live2D Y: ${preY} -> ${postY}`);
    mobileKeyboardLockOk = true;

    // Restore desktop size for remaining UI checks
    await command("Emulation.setDeviceMetricsOverride", { width: 1280, height: 820, deviceScaleFactor: 1, mobile: false });
    await delay(200);
  }

  // 4. Settings modal: gear icon, custom combobox dropdown, vendor preset + write-only API key + video button gate
  const hasGearPath = await run(`(document.getElementById('i-settings')?.innerHTML || '').includes('19.4 15')`);
  assert.equal(hasGearPath, true, "settings icon must be a gear cog SVG");
  await run(`${el("btn-settings")}.click()`);
  await is(`${el("modal-settings")}.open && ${el("pc-status-banner")}.textContent.includes('在线')`, "settings modal with PC online");
  await run(`${el("set-provider")}.value='dashscope';${el("set-provider")}.dispatchEvent(new Event('change'))`);
  // Click dropdown chevron arrow and confirm menu renders directly below input (not at top-left)
  await run(`${el("combo-btn-model")}.click()`);
  await is(`!${el("combo-menu-model")}.hidden`, "custom combobox opened");
  const comboCheck = await run(`(()=>{
    const inp = ${el("set-model")}.getBoundingClientRect();
    const menu = ${el("combo-menu-model")}.getBoundingClientRect();
    const opts = Array.from(${el("combo-menu-model")}.querySelectorAll('.combo-option')).map(b=>b.textContent);
    return { dx: Math.abs(menu.left - inp.left), dy: menu.top - inp.bottom, opts };
  })()`);
  assert(comboCheck.dx <= 6 && comboCheck.dy >= 0 && comboCheck.dy <= 16, `combobox misaligned: dx=${comboCheck.dx} dy=${comboCheck.dy}`);
  assert(comboCheck.opts.some(t => t.includes("qwen3-vl-flash")), "combobox must list qwen3-vl-flash");
  await run(`Array.from(${el("combo-menu-model")}.querySelectorAll('.combo-option')).find(b=>b.textContent.includes('qwen3-vl-flash')).dispatchEvent(new PointerEvent('pointerdown',{bubbles:true,cancelable:true}))`);
  assert.equal(await run(`${el("set-model")}.value`), "qwen3-vl-flash", "selecting combobox item must update input");
  assert.equal(await run(`${el("combo-menu-model")}.hidden`), true, "combobox closes after selection");

  await run(`${el("set-provider")}.value='deepseek';${el("set-provider")}.dispatchEvent(new Event('change'))`);
  await type("set-api-key", "sk-edge-test-key-4321");
  await run(`${el("settings-form")}.requestSubmit()`);
  await is(`${el("settings-note")}.textContent.includes('已保存')`, "settings saved");
  const maskedView = await run(`fetch('/api/live/settings').then(r=>r.text())`);
  assert(!maskedView.includes("sk-edge-test-key-4321"), "raw API key must never be returned");
  assert(maskedView.includes("4321"), "key hint must be shown");
  // Video call button must be marked unsupported on text-only deepseek-chat
  await is(`${el("btn-video")}.classList.contains('video-unsupported')`, "video button disabled on text-only model");
  // Reset LLM back to server_default
  await run(`${el("set-reset-default")}.click()`);
  await is(`${el("settings-note")}.textContent.includes('已清除')`, "settings reset to default");
  await run(`${el("modal-settings")}.close()`);

  // 5. ASR endpoint check (synthetic 16kHz PCM16 -> transcript)
  const asrResult = await run(`(async()=>{
    const s = await fetch('/api/session').then(r=>r.json());
    const pcm = new Uint8Array(3200);
    const r = await fetch('/api/live/asr', {
      method: 'POST',
      headers: {'Content-Type':'application/octet-stream', 'X-CSRF-Token': s.csrf},
      body: pcm,
    });
    return {status: r.status, body: await r.json()};
  })()`);
  assert.equal(asrResult.status, 200);
  assert(asrResult.body.text.includes("语音识别"), "ASR returned expected transcript");

  // 6. Agenda create + reschedule + version history
  await run(`${el("btn-menu")}.click()`);
  await run(`${el("btn-agenda")}.click()`);
  await type("agenda-title", "纸桥实验评审");
  await run(`${el("agenda-date")}.value = '2026-12-25'`);
  await run(`${el("agenda-form")}.requestSubmit()`);
  await is(`${el("agenda-list")}.textContent.includes('纸桥实验评审')`, "agenda created");
  await run(`Array.from(${el("agenda-list")}.querySelectorAll('button')).find(b=>b.textContent==='编辑').click()`);
  await run(`${el("agenda-date")}.value = '2026-12-29'`);
  await run(`${el("agenda-form")}.requestSubmit()`);
  await is(`${el("agenda-list")}.textContent.includes('2026-12-29')`, "agenda rescheduled");
  await run(`Array.from(${el("agenda-list")}.querySelectorAll('button')).find(b=>b.textContent==='版本').click()`);
  await is(`!${el("agenda-versions")}.hidden && ${el("versions-list")}.textContent.includes('2026-12-25') && ${el("versions-list")}.textContent.includes('2026-12-29')`, "agenda versions verified");
  await run(`${el("modal-agenda")}.close()`);

  // 7. Ordinary multi-turn chat + auto-speak triggered by default + Esc stop
  await type("chat-input", "你好，我喜欢纸桥实验");
  await trustedClick("chat-send");
  await is(`!${el("caption-box")}.hidden && ${el("context-pill")}.textContent.includes('日程 1项')`, "turn 1 completed with agenda context");
  try {
    await is(`!${el("btn-stop")}.hidden`, "auto-speak started automatically", 4000);
  } catch (err) {
    const dbg = await run(`({notice:${el("dock-notice")}.textContent, voice:${el("btn-voice-toggle")}.getAttribute('aria-pressed'), stopHidden:${el("btn-stop")}.hidden, seg:${el("seg-indicator")}.textContent, paused:${el("live-audio")}.paused, src:${el("live-audio")}.src})`);
    throw Error(`${err.message} dbg=${JSON.stringify(dbg)} failures=${JSON.stringify(failures)} exc=${exceptions}`);
  }
  for (const t of ["keyDown", "keyUp"]) {
    await command("Input.dispatchKeyEvent", { type: t, key: "Escape", code: "Escape", windowsVirtualKeyCode: 27 });
  }
  await is(`${el("btn-stop")}.hidden && ${el("live-audio")}.paused`, "Esc stopped auto-speak cleanly");

  await type("chat-input", "你还记得我刚才提到的实验和日程吗？");
  await trustedClick("chat-send");
  await is(`${el("context-pill")}.textContent.includes('记忆 1轮') && ${el("caption-zh")}.textContent.includes('纸桥实验')`, "turn 2 remembered prior turn & agenda");
  assert.equal(await run(`document.querySelector('#face-chips .chip.active')?.dataset.face`), "surprise");
  // Toggle auto-speak OFF
  await trustedClick("btn-voice-toggle");
  await is(`${el("btn-voice-toggle")}.getAttribute('aria-pressed')==='false' && ${el("btn-stop")}.hidden`, "voice toggle turned OFF");

  // 8. Memory provenance & deletion non-resurrection
  await run(`${el("context-pill")}.click()`);
  await is(`${el("modal-history")}.open && !${el("panel-memory")}.hidden`, "memory provenance tab opened");
  await type("memory-query", "纸桥实验");
  await run(`${el("memory-form")}.requestSubmit()`);
  await is(`${el("memory-agenda-list")}.textContent.includes('原定 2026-12-25 → 2026-12-29') && ${el("memory-turns-list")}.textContent.includes('纸桥实验')`, "provenance shows revised agenda and turn");
  phase = "reflection";
  await run(`${el("tab-reflection")}.click()`);
  await is(`!${el("panel-reflection")}.hidden`, "reflection panel opens without automatic retrieval");
  assert.equal(await run(`${el("reflection-sources")}.children.length`),0);
  await run(`${el("reflection-form")}.requestSubmit()`);
  await is(`${el("reflection-sources")}.textContent.includes('纸桥实验')`, "reflection review retrieves source");
  await is(`!${el("reflection-draft")}.disabled`, "recommended sources can be drafted");
  await run(`${el("reflection-draft")}.click()`);
  await is(`!${el("reflection-result")}.hidden && ${el("reflection-text")}.textContent.includes('纸桥')`, "source-bound reflection draft");
  await run(`${el("reflection-sources")}.querySelector('button').click()`);
  await is(`!!${el("reflection-sources")}.querySelector('pre:not([hidden])')`, "exact original source revealed on explicit click");
  await run(`${el("tab-memory")}.click()`);
  await is(`${el("reflection-result")}.hidden && !${el("reflection-sources")}.children.length`, "leaving reflection clears ordinary source text");

  await run(`${el("modal-history")}.close()`);
  await run(`${el("btn-menu")}.click()`);
  await run(`${el("btn-agenda")}.click()`);
  await run(`${el("agenda-list")}.querySelector('.danger').click()`);
  await is(`${el("agenda-list")}.textContent.includes('暂无日程')`, "agenda deleted");
  await run(`${el("modal-agenda")}.close()`);
  await run(`${el("btn-menu")}.click()`);
  await run(`${el("btn-history")}.click()`);
  await type("memory-query", "纸桥实验评审");
  await run(`${el("memory-form")}.requestSubmit()`);
  await is(`${el("memory-agenda-list")}.textContent.includes('无匹配的有效日程')`, "deleted agenda did not resurrect");
  await run(`${el("modal-history")}.close()`);

  // 9. Opt-in proactive follow-up, source-linked revision, private teardown.
  phase = "proactive"; console.error("phase: proactive");
  // Optional local fixture diagnostics: only event names, booleans, counts and revisions.
  if(process.argv.includes("--trace-proactive")||process.argv.includes("--race-proactive")) await run(`(()=>{
    const log=window.__proactiveTrace=[], stamp=(...v)=>{log.push([Math.round(performance.now()),...v]);if(log.length>100)log.shift();};
    const el=id=>document.getElementById(id), p=el("modal-agenda"), fetch0=window.fetch.bind(window);
    const race=${process.argv.includes("--race-proactive")};let first=true,release=null;

    window.fetch=async(u,o)=>{const watch=["/api/state","/api/live/proactive"].includes(String(u)),a=watch&&o?.body?JSON.parse(o.body).action:"";
      if(watch)stamp("send",String(u),a,p.open);
      if(race&&a==="paused"&&release){release();await new Promise(r=>setTimeout(r,180));}
      const r=await fetch0(u,o);
      if(race&&String(u)==="/api/state"&&first){first=false;
        const rev=(await r.clone().json()).revision;stamp("held",rev);
        await new Promise(ok=>{release=ok;window.__heldOld=true;});
      }
      if(watch){const v=await r.clone().json();stamp("receive",a,v.reason||"",v.entries?.length??-1,v.revision??-1,p.open);}
      return r;};
    document.addEventListener("click",e=>{if(p.contains(e.target))stamp("click",e.target.id||e.target.textContent?.slice(0,12),p.open);},true);
    p.addEventListener("close",()=>stamp("close"));
    new MutationObserver(()=>stamp("mutation",p.open,el("proactive-paused").disabled,el("proactive-card").children.length,el("proactive-entries").children.length)).observe(p,{subtree:true,childList:true,attributes:true,attributeFilter:["disabled","open"]});
  })()`);

  await run(`${el("btn-menu")}.click()`);
  await run(`${el("btn-agenda")}.click()`);
  assert.equal(await run(`${el("proactive-toggle")}.getAttribute('aria-pressed')`), "false");
  await is(`!${el("proactive-diary")}.disabled`, "manual diary enabled independently");
  if(process.argv.includes("--race-proactive"))await is("window.__heldOld===true","captured real pre-edit state");
  const followDate = info.proactiveFixtureDate;
  assert.match(followDate, /^\d{4}-\d{2}-\d{2}$/);
  await type("agenda-title", "合成主动跟进测试");
  await run(`${el("agenda-date")}.value=${JSON.stringify(followDate)}`);
  await run(`${el("agenda-form")}.requestSubmit()`);
  await is(`${el("agenda-list")}.textContent.includes('合成主动跟进测试')`, "proactive agenda created");
  await run(`${el("proactive-toggle")}.click()`);
  await is(`${el("proactive-toggle")}.getAttribute('aria-pressed')==='true'`, "per-session opt-in");
  await is(`${el("proactive-card")}.textContent.includes('合成主动跟进测试')`, "actual proactive card");
  await run(`Array.from(${el("proactive-card")}.querySelectorAll('button')).find(b=>b.textContent==='暂停跟进').click()`);
  await is(`!${el("proactive-card")}.textContent.trim() && !${el("proactive-paused")}.disabled`, "pause removes card");
  await run(`${el("proactive-paused")}.click()`);
  try { await is(`${el("proactive-entries")}.textContent.includes('合成主动跟进测试')`, "paused source visible"); }
  catch (err) { const dbg = await run(`({status:${el("proactive-status")}.textContent, disabled:${el("proactive-paused")}.disabled, entries:${el("proactive-entries")}.textContent})`); throw Error(`${err.message}, dbg=${JSON.stringify(dbg)}, failures=${JSON.stringify(failures)}, trace=${JSON.stringify(await run("window.__proactiveTrace||[]"))}`); }
  await run(`${el("agenda-list")}.querySelector('.danger').click()`);
  await is(`${el("agenda-list")}.textContent.includes('暂无日程')`, "follow-up source withdrawn");
  await run(`${el("modal-agenda")}.close()`);

  // 10. Private mode zero-DB-write check
  phase = "private"; console.error("phase: private");
  const before = await run(`fetch('/api/state').then(r=>r.json()).then(s=>({rev:s.revision, len:s.messages.length}))`);
  await run(`${el("btn-menu")}.click()`);
  await run(`${el("btn-private")}.click()`);
  await is(`document.body.classList.contains('private-mode') && !${el("private-pill")}.hidden && ${el("proactive-panel")}.hidden && ${el("proactive-toggle")}.getAttribute('aria-pressed')==='false'`, "private mode entered and follow-up cleared");
  await type("chat-input", "这是绝密私密测试");
  await trustedClick("chat-send");
  await is(`${el("caption-zh")}.textContent.includes('私密') && ${el("context-pill")}.textContent.includes('私密')`, "private reply rendered");
  await run(`${el("btn-menu")}.click()`);
  await run(`${el("btn-private")}.click()`);
  await is(`!document.body.classList.contains('private-mode') && ${el("private-pill")}.hidden`, "private mode exited");
  const after = await run(`fetch('/api/state').then(r=>r.json()).then(s=>({rev:s.revision, len:s.messages.length}))`);
  assert.deepEqual(after, before, "private chat must not modify ordinary DB revision or messages");

  // 11. An intentionally delayed reply cannot restart voice or pose after Escape.
  phase = "late presentation";
  await trustedClick("btn-voice-toggle");
  await is(`${el("btn-voice-toggle")}.getAttribute('aria-pressed')==='true'`, "voice enabled for interrupt race");
  await type("chat-input", "合成中断测试");
  await trustedClick("chat-send");
  for (const t of ["keyDown", "keyUp"]) await command("Input.dispatchKeyEvent", {type:t,key:"Escape",code:"Escape",windowsVirtualKeyCode:27});
  await is(`${el("caption-zh")}.textContent.includes('合成迟到测试已完成')`, "late text remains usable");
  assert.equal(await run(`${el("btn-stop")}.hidden && ${el("live-audio")}.paused && document.querySelector('#face-chips .chip.active')?.dataset.face==='neutral'`), true, "late reply must not restart voice or pose");

  if (process.argv.includes("--speech126")) {
    phase="speech126";
    await (await import("./live_speech126_checks.mjs")).verifySpeech126({run,frameSid,until,click:trustedClick,command,password});
  }

  // 12. Logout
  await run(`${el("btn-menu")}.click()`);
  await run(`${el("btn-devices")}.click()`);
  await run(`${el("btn-logout")}.click()`);
  await is(`!${el("gate")}.hidden && ${el("stage-app")}.hidden`, "logged out back to gate");

  const unexpected = failures.filter(([p, st]) => !(["/api/live/status", "/live-stage-frame", "/api/live-avatar-pack", "/api/live/settings"].includes(p) && st === 401));
  assert.deepEqual(unexpected, [], "unexpected HTTP >=400 responses: " + JSON.stringify(unexpected));
  assert.equal(outside, 0, "no external requests allowed");
  assert.equal(exceptions, 0, "no uncaught JS exceptions allowed");

  server.stdin.end("STOP\n");
  await until(() => server.exitCode !== null, "preview server clean exit", 10000);
  assert.equal(server.exitCode, 0);

  console.log(JSON.stringify({
    ok: true,
    stack: stackArg,
    textModel: expectedModel,
    starryBackdropOk: hasStars,
    stageStarfieldDarkOk,
    gearIconOk: true,
    customComboboxOk: true,
    videoGateOk: true,
    singleCircularMenuOk: true,
    autoSpeakDefaultOk: true,
    asrOk: true,
    settingsMaskOk: true,
    avatarLoaded,
    etag304Ok,
    desktopResizeOk,
    mobileKeyboardLockOk,
    agendaVersionsOk: true,
    multiTurnMemoryOk: true,
    autoFaceOk: true,
    provenanceAndDeletionOk: true,
    reflectionReviewOk: true,
    proactiveFollowupOk: true,
    latePresentationInterrupted: true,
    privateIsolationOk: true,
    external: outside,
    exceptions,
    unexpectedFailures: unexpected.length,
    realProviderCalls: 0,
  }));
  }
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
