// Inspect only the fresh headless avatar renderer owned by the smoke test.
import fs from "node:fs/promises";
const [profile, root] = process.argv.slice(2);
const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));
const deadline = Date.now() + 25000;
let page;
while (Date.now() < deadline && !page) {
  try {
    const port = (await fs.readFile(profile + "/DevToolsActivePort", "utf8")).split("\n")[0];
    if (!/^\d{1,5}$/.test(port)) throw Error("Invalid debug port");
    const pages = await (await fetch("http://127.0.0.1:" + port + "/json/list")).json();
    page = pages.find(d => d.type === "page" && d.url === root);
  } catch (_) {}
  if (!page) await sleep(80);
}
if (!page) throw Error("No dedicated avatar target");
const endpoint = new URL(page.webSocketDebuggerUrl);
if (endpoint.hostname !== "127.0.0.1" || endpoint.protocol !== "ws:") throw Error("Not loopback");

const ws = new WebSocket(endpoint);
const pending = new Map();
let id = 0;
ws.addEventListener("message", e => {
  const res = JSON.parse(e.data);
  const callbacks = pending.get(res.id);
  if (!callbacks) return;
  pending.delete(res.id);
  const [resolve, reject] = callbacks;
  if (res.error) reject(Error(res.error.message));
  else resolve(res.result);
});
await new Promise((resolve, reject) => {
  ws.addEventListener("open", resolve, {once: true});
  ws.addEventListener("error", reject, {once: true});
});
function call(method, params = {}) {
  return new Promise((resolve, reject) => {
    const next = ++id;
    pending.set(next, [resolve, reject]);
    ws.send(JSON.stringify({id:next, method, params}));
  });
}
let screenshot = false;
while (ws.readyState === WebSocket.OPEN) {
  const result = await call("Runtime.evaluate", {
    expression:"({sampled:Number(document.body?.dataset.motionAt||0), ready:document.body?.dataset.ready==='true', mouth:Number(document.body?.dataset.mouth||0), params:document.body?.dataset.params||'', error:document.body?.dataset.error||''})",
    returnByValue:true,
  });
  const row = result.result.value;
  if (row?.ready && !screenshot) {
    const png = await call("Page.captureScreenshot", {format:"png",fromSurface:true});
    row.image = png.data;
    screenshot = true;
  }
  if (row) console.log(JSON.stringify(row));
  await sleep(38);
}
