/**
 * Windows-only local browser acceptance. Run: node clients/web/verify-ui.mjs [--replicas] [--captures]
 * Node 22+, Microsoft Edge and project Python. Owned temporary database and browser
 * profile, loopback only. Captures (optional) contain only generated fixture data.
 */
import assert from "node:assert/strict";
import {spawn} from "node:child_process";
import {randomUUID} from "node:crypto";
import {access,mkdtemp,readFile,realpath,rm,mkdir,writeFile} from "node:fs/promises";
import os from "node:os";
import path from "node:path";
import {fileURLToPath} from "node:url";
const cwd=path.resolve(path.dirname(fileURLToPath(import.meta.url)),"../..");
const sleep=ms=>new Promise(r=>setTimeout(r,ms));
async function until(fn,label,ms=10000){const t=Date.now()+ms;while(Date.now()<t){const r=await fn();if(r)return r;await sleep(65);}throw Error("Timeout: "+label);}
const tmpRoot=await realpath(os.tmpdir()), tmp=await mkdtemp(path.join(tmpRoot,"amadeus-w1-ui-"));
const pass=randomUUID(),token=randomUUID()+randomUUID(), replicas=process.argv.includes("--replicas"), child=[], timer=setTimeout(()=>{for(const p of child)if(p.exitCode===null&&p.signalCode===null)p.kill();},340000);
let page,origin,cloud,pc,serial=0,errCount=0,failedReceipt=false,external=0,captures,historyTie;
const allowedOrigins=new Set();
const viewportEvidence=[],ids=new Map();
function start(bin,args,opt={}){const p=spawn(bin,args,{cwd,windowsHide:true,stdio:["ignore","pipe","pipe"],...opt});p.on("error",()=>{});child.push(p);p.stderr?.resume();return p;}
// Verify the fixed port with the production exclusivity rule, without listening.
// On Windows recently closed accepted sockets can outlive the server process.
async function awaitExclusivePort(port){
  const probeSource=`
import socket, sys, time
port = int(sys.argv[1])
deadline = time.monotonic() + 130
while True:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        try:
            probe.bind(("127.0.0.1", port))
            break
        except OSError as error:
            if getattr(error, "winerror", error.errno) not in (10013, 10048):
                raise
            if time.monotonic() >= deadline:
                print("exclusive port not yet available:", error.winerror, flush=True)
                sys.exit(3)
    time.sleep(0.25)
`;
  const started=Date.now(),probe=start("python",["-I","-B","-X","utf8","-c",probeSource,String(port)]);
  let note="";probe.stdout.on("data",x=>{note=(note+x).slice(-180);});
  const code=await new Promise((resolve,reject)=>{
    probe.once("error",reject);probe.once("exit",resolve);
  });
  assert.equal(code,0,"Owned fixed test port cannot safely reopen: "+note.trim());
  return Date.now()-started;
}
async function serve(node="local",port=0,peer,syncToken=token,extraProbe=true) {
  const rebindMs=port===0?null:await awaitExclusivePort(port);
  const args=["-B","-X","utf8","-m","amadeus.web","--db",path.join(tmp,node+".sqlite3"),"--port",String(port)];
  if(node!=="local")args.push("--node",node);
  if(peer)args.push("--peer",peer);
  const proc=start("python",args,{env:{...process.env,AMADEUS_WEB_PASSWORD:pass,PYTHONUTF8:"1",AMADEUS_SYNC_TOKEN:syncToken}});
  let banner="",diagnostic="";proc.stdout.on("data",x=>{banner=(banner+x).slice(-1000);});
  proc.stderr.on("data",x=>{diagnostic=(diagnostic+x).slice(-600);});
  let url;
  try{
    url=await until(()=>{if(proc.exitCode!==null)throw Error(node+" CLI exited: "+proc.exitCode);return banner.match(/http:\/\/127\.0\.0\.1:\d+(?=\/)/)?.[0];},node+" CLI loopback origin",10000);
  }catch(err){
    if(port!==0&&extraProbe&&diagnostic.includes("无法绑定指定回环端口"))return serve(node,port,peer,syncToken,false);
    throw new Error(err.message+(diagnostic.trim()?" · "+diagnostic.trim():""),{cause:err});
  }
  allowedOrigins.add(url);return {proc,url,port:Number(new URL(url).port),rebindMs};
}
async function stop({proc}){
  if(proc.exitCode===null&&proc.signalCode===null){
    const done=new Promise(resolve=>proc.once("exit",resolve));
    proc.kill();await Promise.race([done,sleep(3000)]);
    assert(proc.exitCode!==null||proc.signalCode!==null,"Owned process not stopped");
  }
}
function cdp(method,params={}){const id=++serial;return new Promise((resolve,reject)=>{const t=setTimeout(()=>{ids.delete(id);reject(Error("CDP "+method));},9000);ids.set(id,m=>{clearTimeout(t);m.error?reject(Error(m.error.message)):resolve(m.result);});page.send(JSON.stringify({id,method,params}));});}
async function js(expression){const r=await cdp("Runtime.evaluate",{expression,awaitPromise:true,returnByValue:true});if(r.exceptionDetails)throw Error(r.exceptionDetails.text+" "+(r.exceptionDetails.exception?.description||""));return r.result.value;}
const is=expr=>until(()=>js(expr),expr);
async function click(id){await js("document.getElementById("+JSON.stringify(id)+").click()");}
async function value(id,v){await js("document.getElementById("+JSON.stringify(id)+").value="+JSON.stringify(v));}
async function submit(id){await js("document.getElementById("+JSON.stringify(id)+").requestSubmit()");}
async function nav(v){await js("document.querySelector('[data-view="+v+"]').click()");}
async function confirm(){await is("document.querySelector('dialog').open");await js("document.querySelector('dialog button[value=ok]').click()");}
async function shot(name){if(!captures)return;const x=await cdp("Page.captureScreenshot",{format:"png"});await writeFile(path.join(captures,name+".png"),Buffer.from(x.data,"base64"));}
async function size(w,h){await cdp("Emulation.setDeviceMetricsOverride",{width:w,height:h,deviceScaleFactor:1,mobile:w<700});await sleep(150);
  const geom=await js("({page:document.documentElement.scrollWidth,viewport:document.documentElement.clientWidth})");
  assert(geom.page<=geom.viewport+1&&geom.viewport<=w+1&&geom.viewport>=w-18,"Horizontal overflow at "+w+": "+JSON.stringify(geom));viewportEvidence.push([w,h,geom.page]);}
let cookie,csrf;
function client(url){
  let cookie,csrf;
  async function call(action,method="GET",data){
    const headers={};if(cookie)headers.Cookie=cookie;
    if(data){headers["Content-Type"]="application/json";headers.Origin=url;if(csrf)headers["X-CSRF-Token"]=csrf;}
    const r=await fetch(url+"/api/"+action,{method,headers,body:data?JSON.stringify(data):undefined,signal:AbortSignal.timeout(5000)});
    const payload=await r.json();
    if(action==="login"&&r.ok){cookie=r.headers.get("set-cookie").split(";")[0];csrf=payload.csrf;}
    return [r.status,payload];
  }
  return {call,login:async name=>assert.equal((await call("login","POST",{password:pass,device_name:name}))[0],200)};
}
async function second(action,method="GET",data){const headers={};if(cookie)headers.Cookie=cookie;if(data){headers["Content-Type"]="application/json";headers.Origin=origin;if(csrf)headers["X-CSRF-Token"]=csrf;}
  const r=await fetch(origin+"/api/"+action,{method,headers,body:data?JSON.stringify(data):undefined,signal:AbortSignal.timeout(5000)});if(action==="login"&&r.ok)cookie=r.headers.get("set-cookie").split(";")[0];
  return [r.status,await r.json()];}
const content=(id,copy)=>"document.getElementById("+JSON.stringify(id)+").textContent.includes("+JSON.stringify(copy)+")";
async function browserLogin(url,name){
  await cdp("Page.navigate",{url:url+"/"});
  await is("location.origin==="+JSON.stringify(url)+" && document.readyState==='complete' && !document.querySelector('#login-btn').disabled && !document.getElementById('gate').hidden");
  await value("device-name",name);await value("password",pass);await submit("login-form");
  await is("!document.getElementById('workspace').hidden && "+content("sync-text","已连接"));
}
async function addAgenda(title,date){
  await click("agenda-new");await value("agenda-title",title);await value("agenda-date",date);await submit("agenda-form");
  await is(content("agenda-list",title)+" && document.getElementById('agenda-form').hidden");
}
async function editAgenda(title,date){
  await js("document.querySelector('#agenda-list [data-key^=edit]').click()");
  await value("agenda-title",title);await value("agenda-date",date);await submit("agenda-form");
  await is(content("agenda-list",title)+" && document.getElementById('agenda-form').hidden");
}
async function showVersions(title){
  await js("document.querySelector('#agenda-list [data-key^=history]').click()");
  await is("document.getElementById('version-dialog').open && "+content("version-list",title));
}
async function verifyReplicas(){
  const pcBrowserName="电脑浏览器合成设备";
  await size(1280,840);await browserLogin(pc.url,pcBrowserName);
  await is(content("replica-status","两端已同步")+" && !document.getElementById('replica-controls').hidden");
  assert(await js(content("sync-text","电脑")+" && "+content("replica-node","电脑")));
  const cloudAdmin=client(cloud.url);
  await cloudAdmin.login("云端验收合成设备");
  await nav("agenda");await addAgenda("原始合成日程","2027-02-11");await click("replica-now");
  const seed=await until(async()=>{const [code,state]=await cloudAdmin.call("state");return code===200&&state.agenda.find(a=>a.title==="原始合成日程");},"initial W5 replication");
  await click("replica-toggle");await is(content("replica-status","暂停")+" && "+content("replica-toggle","继续"));
  const pausedLast=await js("document.getElementById('replica-last').title");
  assert(pausedLast,"Initial successful exchange timestamp required");
  await editAgenda("电脑合成改期","2027-02-12");
  await is("Number(document.getElementById('replica-pending').textContent)>0");
  assert.equal(await js("document.getElementById('replica-last').title"),pausedLast);
  assert.equal((await cloudAdmin.call("state"))[1].agenda[0].date,"2027-02-11");
  await sleep(100);
  assert.equal((await cloudAdmin.call("agenda","POST",{op_id:randomUUID(),id:seed.id,title:"云端合成改期",date:"2027-02-13"}))[0],200);
  await size(360,820);await js("document.getElementById('replica-card').scrollIntoView({block:'end'})");await shot("01-phone-paused-local-edit");
  await click("replica-toggle");
  await is(content("replica-status","两端已同步")+" && Number(document.getElementById('replica-pending').textContent)===0 && "+content("agenda-list","云端合成改期"));
  assert.equal((await cloudAdmin.call("state"))[1].agenda[0].date,"2027-02-13");
  await showVersions("云端合成改期");await is(content("version-list","电脑合成改期")+" && "+content("version-current","云端"));
  assert.equal(await js("document.querySelectorAll('#version-list .version-winner').length"),1);
  const [historyStatus,historyAnswer]=await cloudAdmin.call("history","POST",{id:seed.id});assert.equal(historyStatus,200);
  const actualTimes=await js("[...document.querySelectorAll('#version-list time')].map(t=>[t.dateTime,t.textContent])");
  assert.deepEqual(actualTimes.map(t=>t[0]),historyAnswer.history.map(v=>new Date(v.modified_ms).toISOString()));
  for(const [iso,shown] of actualTimes)assert(shown.endsWith("."+iso.slice(20,23)),"History should show local time with exactly three fractional digits");
  await shot("02-phone-conflict-versions");await click("version-close");
  // Verify the exact-same-millisecond display edge without altering any store clocks.
  // Only the browser receipt is replaced, preserving the real service's version order and winner.
  const lastStamp=historyAnswer.history.at(-1).modified_ms;
  historyTie={history:historyAnswer.history.map((v,i,a)=>i>=a.length-2?{...v,modified_ms:lastStamp}:v)};
  await cdp("Fetch.enable",{patterns:[{urlPattern:pc.url+"/api/history",requestStage:"Response"}]});
  await showVersions("云端合成改期");await is(content("version-notice","同一毫秒")+" && "+content("version-current","云端"));
  const tieRows=await js("[...document.querySelectorAll('#version-list li')].slice(-2).map(li=>[li.querySelector('small').textContent,li.querySelector('time').dateTime])");
  assert.equal(tieRows[0][1],tieRows[1][1]);assert.match(tieRows[0][0],/版本 2/);assert.match(tieRows[1][0],/版本 3.*当前采用/);
  await click("version-close");await cdp("Fetch.disable");await click("replica-now");
  await is(content("replica-status","两端已同步"));
  await stop(cloud);
  await is(content("replica-status","离线")+" && "+content("sync-text","已连接"));
  await size(1280,1040);await js("window.scrollTo(0,0)");await editAgenda("通信断开时的本地改期","2027-02-14");
  await is("Number(document.getElementById('replica-pending').textContent)>0 && "+content("replica-status","离线"));
  assert(await js("Boolean(document.getElementById('replica-last').title)"));await shot("03-desktop-peer-unreachable");
  const oldCloudOrigin=cloud.url;cloud=await serve("cloud",cloud.port);assert.equal(cloud.url,oldCloudOrigin);
  const cloudAfter=client(cloud.url);await cloudAfter.login("云端重启后合成设备");
  await click("replica-now");await is(content("replica-status","两端已同步")+" && Number(document.getElementById('replica-pending').textContent)===0");
  const cloudAfterAgenda=(await cloudAfter.call("state"))[1].agenda[0];assert.equal(cloudAfterAgenda.id,seed.id);assert.equal(cloudAfterAgenda.date,"2027-02-14");
  await js("document.querySelector('#agenda-list [data-key^=edit]').click()");await value("agenda-title","撤回前未提交的临时详情");
  await showVersions("通信断开时的本地改期");
  assert.equal((await cloudAfter.call("delete","POST",{op_id:randomUUID(),id:seed.id}))[0],200);
  await is("!document.getElementById('version-dialog').open && !document.getElementById('version-list').childElementCount && !document.getElementById('version-current').textContent && !document.querySelector('#agenda-list time') && document.getElementById('agenda-form').hidden && !document.getElementById('agenda-title').value");
  assert.deepEqual((await cloudAfter.call("history","POST",{id:seed.id}))[1].history,[]);
  await addAgenda("供撤权时打开的合成日程","2027-02-15");await showVersions("供撤权时打开的合成日程");
  const pcAdmin=client(pc.url);await pcAdmin.login("电脑验收合成设备");
  const main=(await pcAdmin.call("devices"))[1].devices.find(d=>d.name===pcBrowserName);assert(main);
  assert.equal((await pcAdmin.call("revoke","POST",{id:main.id}))[0],200);
  await is("document.getElementById('workspace').hidden && !document.getElementById('version-dialog').open && !document.getElementById('version-list').childElementCount && !document.getElementById('version-current').textContent && !document.getElementById('agenda-list').childElementCount");
  await browserLogin(cloud.url,"云端浏览器合成设备");
  assert(await js(content("replica-node","云端")+" && document.getElementById('replica-controls').hidden"));
  await size(800,1024);await shot("04-tablet-cloud");
  await stop(pc);pc=await serve("pc",pc.port,cloud.url,"invalid"+token);
  await browserLogin(pc.url,"对端授权失败合成设备");
  await is(content("replica-status","对端授权异常")+" && "+content("sync-text","已连接"));
  await size(1280,1040);await shot("05-desktop-peer-authorization");
  assert.equal(errCount,0);assert.equal(external,0);
  console.log(JSON.stringify({ok:true,mode:"replicas",viewportEvidence,external,pageExceptions:errCount,fixedPortProbeMs:{cloud:cloud.rebindMs,pc:pc.rebindMs},
    checked:["sync-controls","real-peer-outage","offline-edit","converged-conflict","visible-history-and-winner","milliseconds-and-version-order","deletion-scrub","revocation-scrub","peer-auth-vs-browser","cloud-no-sync-controls"],
    screens:captures?path.relative(cwd,captures):false}));
}
try{
  assert(process.platform==="win32","Windows Edge acceptance only");
  if(process.argv.includes("--captures")){const base=path.join(cwd,"build",replicas?"w5-web-ui":"w1-web-ui");await mkdir(base,{recursive:true});captures=await mkdtemp(path.join(base,"run-"));}
  if(replicas){cloud=await serve("cloud");pc=await serve("pc",0,cloud.url);origin=pc.url;}else origin=(await serve()).url;

  const edge=await (async()=>{for(const root of [process.env["ProgramFiles(x86)"],process.env.ProgramFiles].filter(Boolean)){const exe=path.join(root,"Microsoft","Edge","Application","msedge.exe");try{await access(exe);return exe;}catch{}}throw Error("Microsoft Edge not found");})();
  const profile=path.join(tmp,"browser");const browser=start(edge,["--user-data-dir="+profile,"--remote-debugging-port=0","--headless=new","--no-first-run","--no-default-browser-check","--disable-sync","--disable-extensions","--disable-default-apps","--disable-component-update","--disable-background-networking","--no-proxy-server","--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1","--window-size=1280,840","about:blank"]);browser.stdout.resume();
  const tab=await until(async()=>{try{const port=(await readFile(path.join(profile,"DevToolsActivePort"),"utf8")).split(/\r?\n/)[0];if(!/^\d+$/.test(port))return null;
    const list=await(await fetch("http://127.0.0.1:"+port+"/json/list",{signal:AbortSignal.timeout(1000)})).json();const target=list.find(x=>x.url==="about:blank"&&x.type==="page");if(!target)return null;
    const ws=new URL(target.webSocketDebuggerUrl);assert(ws.hostname==="127.0.0.1"&&ws.port===port);return ws.href;
  }catch{return null;}},"owned Edge profile",17000);
  page=new WebSocket(tab);await new Promise((res,rej)=>{page.addEventListener("open",res,{once:true});page.addEventListener("error",rej,{once:true});});
  page.addEventListener("message",async evt=>{const m=JSON.parse(evt.data);
    if(m.id&&ids.has(m.id)){const cb=ids.get(m.id);ids.delete(m.id);cb(m);return;}
    if(m.method==="Runtime.exceptionThrown")errCount++;
    if(m.method==="Network.requestWillBeSent"&&/^https?:/.test(m.params.request.url)&&!allowedOrigins.has(new URL(m.params.request.url).origin))external++;
    if(m.method==="Fetch.requestPaused"){const id=m.params.requestId;try{if(!failedReceipt&&m.params.responseStatusCode===200&&m.params.request.url===origin+"/api/chat"){failedReceipt=true;await cdp("Fetch.failRequest",{requestId:id,errorReason:"Failed"});}
      else if(historyTie&&m.params.responseStatusCode===200&&m.params.request.url===pc?.url+"/api/history"){
        const body=Buffer.from(JSON.stringify(historyTie)).toString("base64");historyTie=null;
        await cdp("Fetch.fulfillRequest",{requestId:id,responseCode:200,responseHeaders:[{name:"Content-Type",value:"application/json; charset=utf-8"},{name:"Cache-Control",value:"no-store"}],body});
      }else await cdp("Fetch.continueRequest",{requestId:id});}catch{errCount++;}}
  });
  await cdp("Runtime.enable");await cdp("Page.enable");await cdp("Network.enable");
  if(replicas)await verifyReplicas();else{
  await cdp("Page.navigate",{url:origin+"/"});await is("document.querySelector('#login-btn') && !document.querySelector('#login-btn').disabled && document.readyState==='complete'");
  await size(1280,840);await shot("01-desktop-login");await size(800,1024);await size(360,800);await shot("02-phone-login");
  await value("device-name","浏览器试验 A");await value("password",pass);await submit("login-form");
  await is("!document.getElementById('workspace').hidden && document.getElementById('sync-text').textContent.includes('已连接')");
  assert.equal(await js("document.getElementById('replica-card').hidden"),true);
  await nav("agenda");await click("agenda-new");await value("agenda-title","合成灯光试验");await value("agenda-date","2027-01-08");await submit("agenda-form");
  await is("document.getElementById('agenda-list').textContent.includes('合成灯光试验')");await shot("03-phone-agenda");
  const [code,peer]=await second("login","POST",{password:pass,device_name:"浏览器试验 B"});assert.equal(code,200);csrf=peer.csrf;
  let [sc,state]=await second("state");assert.equal(sc,200);assert.equal(state.agenda.length,1);
  const agenda=state.agenda[0];await js("document.querySelector('#agenda-list button').click()");await value("agenda-date","2027-01-09");await submit("agenda-form");
  await is("document.querySelector('#agenda-list time').dateTime==='2027-01-09'");
  assert.equal((await second("state"))[1].agenda[0].date,"2027-01-09");
  await js("document.querySelector('#agenda-list button').click()");await value("agenda-title","尚未提交的本机编辑");
  assert.equal((await second("agenda","POST",{op_id:randomUUID(),id:agenda.id,title:"合成灯光试验乙",date:"2027-01-10"}))[0],200);
  await is("document.querySelector('#agenda-list time').dateTime==='2027-01-10'"); // automatic poll (not a forced refresh)
  await submit("agenda-form");await is("document.getElementById('feedback').textContent.includes('原日程已改变')");assert.equal((await second("state"))[1].agenda[0].title,"合成灯光试验乙");await click("agenda-cancel");
  await nav("chat");await value("chat-text","我有哪些日程？");await submit("chat-form");
  await is("document.querySelectorAll('#messages .message').length===2");
  assert((await second("state"))[1].messages.some(m=>m.text.includes("合成灯光试验乙")));
  await size(800,1024);await shot("04-tablet-chat");await size(1280,840);await shot("05-desktop-chat");
  // Lose only a synthetic success receipt after the service committed. The
  // UI must keep its UUID and not blindly resubmit on poll/reconnect.
  await cdp("Fetch.enable",{patterns:[{urlPattern:origin+"/api/chat",requestStage:"Response"}]});
  await value("chat-text","试验回执核对");await submit("chat-form");await is("!document.getElementById('pending-box').hidden");assert(failedReceipt);
  assert.equal((await second("state"))[1].messages.filter(m=>m.text==="试验回执核对").length,1);await cdp("Fetch.disable");
  await click("retry-write");await is("document.getElementById('pending-box').hidden && !document.querySelector('#chat-text').disabled");
  assert.equal((await second("state"))[1].messages.filter(m=>m.text==="试验回执核对").length,1);
  await cdp("Network.emulateNetworkConditions",{offline:true,latency:0,downloadThroughput:0,uploadThroughput:0});await click("sync-now");
  await is("!document.getElementById('workspace').hidden && document.getElementById('sync-badge').dataset.off==='true'");
  await cdp("Network.emulateNetworkConditions",{offline:false,latency:0,downloadThroughput:-1,uploadThroughput:-1});await click("sync-now");await is("document.getElementById('sync-badge').dataset.off==='false'");
  await nav("agenda");await js("document.querySelector('#agenda-list button.remove').click()");await confirm();
  await is("!document.querySelector('#agenda-list time')");assert.equal((await second("state"))[1].agenda.length,0);
  await nav("devices");await is("document.getElementById('device-list').textContent.includes('浏览器试验 B')");await size(360,800);await shot("06-phone-devices");
  await js("[...document.querySelectorAll('#device-list .item')].find(x=>x.textContent.includes('浏览器试验 B')).querySelector('button').click()");await confirm();
  await is("!document.getElementById('device-list').textContent.includes('浏览器试验 B')");assert.equal((await second("state"))[0],401);
  cookie=csrf=null;const [newCode,newPeer]=await second("login","POST",{password:pass,device_name:"试验撤销端"});assert.equal(newCode,200);csrf=newPeer.csrf;
  const main=(await second("devices"))[1].devices.find(x=>x.name==="浏览器试验 A");assert(main);
  await nav("chat");await value("chat-text","未提交合成草稿");assert.equal((await second("revoke","POST",{id:main.id}))[0],200);await click("sync-now");
  await is("document.getElementById('workspace').hidden && document.getElementById('messages').childElementCount===0 && document.getElementById('chat-text').value===''");
  await value("device-name","试验退出端");await value("password",pass);await submit("login-form");await is("!document.getElementById('workspace').hidden");
  await click("logout");await confirm();await is("document.getElementById('workspace').hidden && document.getElementById('login-status').textContent.includes('退出')");
  assert.equal(errCount,0);assert.equal(external,0);console.log(JSON.stringify({ok:true,viewportEvidence,external,pageExceptions:errCount,lostReceiptRecoveredOnce:failedReceipt,screens:captures?path.relative(cwd,captures):false}));
  }
}finally{
  clearTimeout(timer);if(page?.readyState===WebSocket.OPEN){await Promise.race([cdp("Browser.close").catch(()=>{}),sleep(700)]);page.close();}
  for(const p of child)if(p.exitCode===null&&p.signalCode===null)p.kill();await sleep(700);
  const real=await realpath(tmp);if(path.dirname(real)===tmpRoot&&/^amadeus-w1-ui-[a-z0-9]+$/i.test(path.basename(real)))await rm(real,{recursive:true,force:true,maxRetries:8,retryDelay:300});
}

