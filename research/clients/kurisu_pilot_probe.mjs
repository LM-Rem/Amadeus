// Check only the local, temporary Edge instance created for the audition.
import fs from "node:fs/promises";
const [profile, expected] = process.argv.slice(2);
if (!expected.startsWith("file:///") || !expected.endsWith("/kurisu-pilot/listen/index.html")) {
  throw Error("Expected only the local audition page");
}
const sleep = ms => new Promise(ok => setTimeout(ok, ms));
let tab;
const deadline = Date.now() + 18000;
while (Date.now() < deadline && !tab) {
  try {
    const port = (await fs.readFile(profile + "/DevToolsActivePort", "utf8")).split("\n")[0].trim();
    if (!/^[0-9]{1,5}$/.test(port)) throw Error("Bad probe port");
    tab = (await (await fetch("http://127.0.0.1:" + port + "/json/list")).json())
      .find(d => d.type === "page" && d.url === expected);
  } catch (_) {}
  if (!tab) await sleep(120);
}
if (!tab) throw Error("No test page");
const url = new URL(tab.webSocketDebuggerUrl);
if (url.hostname !== "127.0.0.1" || url.protocol !== "ws:") throw Error("Only test loopback");
const ws = new WebSocket(url);
await new Promise((ok, no) => {
  ws.addEventListener("open", ok, {once: true});
  ws.addEventListener("error", no, {once: true});
});
try {
  const response = await new Promise((ok, no) => {
    const timer = setTimeout(() => no(Error("Media probe timed out")), 12000);
    ws.addEventListener("message", ev => {
      const data = JSON.parse(ev.data);
      if (data.id === 1) {
        clearTimeout(timer);
        if (data.error || data.result.exceptionDetails) no(Error("Media probe failed: " + (data.error?.message ?? data.result.exceptionDetails.exception?.description ?? data.result.exceptionDetails.text)));
        else ok(data.result.result.value);
      }
    });
    ws.send(JSON.stringify({id:1, method:"Runtime.evaluate", params:{
      returnByValue:true, awaitPromise:true,
      expression:"(async()=>{const a=[...document.querySelectorAll('audio')];const got=await Promise.all(a.map(el=>new Promise((ok,no)=>{el.onerror=no;el.onloadedmetadata=()=>ok(el.duration);el.load()})));a[0].muted=true; await a[0].play(); const deadline=performance.now()+4000; while(a[0].currentTime<.14 && performance.now()<deadline) await new Promise(ok=>setTimeout(ok,65)); const advanced=a[0].currentTime; a[0].pause(); return {count:got.length, minimumSec:Math.min(...got), advanced, blind:!document.querySelector('details').open}})()",
    }}));
  });
  if (response.count !== 12 || response.minimumSec <= 0.2 || response.advanced <= 0.03 || !response.blind) {
    throw Error("Unexpected audition page " + JSON.stringify(response));
  }
  console.log(JSON.stringify(response));
} finally {
  ws.send(JSON.stringify({id:2, method:"Browser.close", params:{}}));
  await sleep(150);
  ws.close();
}

