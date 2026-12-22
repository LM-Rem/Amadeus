/**
 * Windows-only local browser acceptance. Run: node clients/web/verify-ui.mjs [--find | --unified-labels | --replicas | --compute | --voice [--avatar] | --handoff [--avatar]] [--captures]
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
const findRun=process.argv.includes("--find"),labelsRun=process.argv.includes("--unified-labels");
let displayFixture;
let findProbes=0;
const pass=randomUUID(),token=randomUUID()+randomUUID(), replicas=process.argv.includes("--replicas"),computeRun=process.argv.includes("--compute"),handoffRun=process.argv.includes("--handoff"),voiceRun=process.argv.includes("--voice")||handoffRun,avatarRun=voiceRun&&process.argv.includes("--avatar"), child=[], timer=setTimeout(()=>{for(const p of child)if(p.exitCode===null&&p.signalCode===null)p.kill();},340000);
let voiceHold=false,voiceHeld=null,computeStarts=0,page,origin,cloud,pc,serial=0,errCount=0,failedReceipt=false,external=0,captures,historyTie;
const allowedOrigins=new Set(),browserPages=[];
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
async function serve(node="local",port=0,peer,syncToken=token,extraProbe=true,dbName=node,model=null) {
  const rebindMs=port===0?null:await awaitExclusivePort(port);
  const args=["-B","-X","utf8","-m","amadeus.web","--db",path.join(tmp,dbName+".sqlite3"),"--port",String(port)];
  if(node!=="local")args.push("--node",node);
  if(peer)args.push("--peer",peer);
  if(computeRun||voiceRun)args.push("--compute","mock");
  if(voiceRun){if(node==="cloud"){args.push("--voice","mock");if(avatarRun)args.push("--voice-avatar");}else args.push("--compute-bilingual");}if(model)args.push("--compute-model",model);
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
function cdp(method,params={},socket=page){const id=++serial;return new Promise((resolve,reject)=>{const t=setTimeout(()=>{ids.delete(id);reject(Error("CDP "+method));},9000);ids.set(id,m=>{clearTimeout(t);m.error?reject(Error(m.error.message)):resolve(m.result);});socket.send(JSON.stringify({id,method,params}));});}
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
async function verifyCompute(){
  const choose=async model=>{await js("(()=>{const sel=document.getElementById('compute-route');sel.value="+JSON.stringify(model)+";sel.dispatchEvent(new Event('change'));})()");
  };
  const available=id=>"Array.from(document.getElementById('compute-route').options).some(o=>o.value==="+JSON.stringify(id)+"&&!o.disabled)";
  const text=(label)=>"合成验收："+label;
  await size(1280,840);await browserLogin(cloud.url,"云浏览器合成算力试验");const account=client(cloud.url);await account.login("云核对端");
  await is(available("fixture-a")+" && "+available("fixture-b"));await choose("fixture-b");
  await is(content("compute-hint","保存在云端节点")+" && "+content("chat-route-badge","电脑 · 模拟"));
  await value("chat-text",text("指定电脑模型"));await submit("chat-form");await is(content("messages","电脑合成预览：fixture-b"));
  let state=(await account.call("state"))[1];assert.equal(state.messages.filter(m=>m.text===text("指定电脑模型")).length,1);
  await size(360,820);await js("window.scrollTo(0,0)");
  const phoneLayout=await js("Object.fromEntries(['#view-chat .panel-head','#messages','#compute-panel','#chat-form button[type=submit]'].map(s=>{const r=document.querySelector(s).getBoundingClientRect();return [s,[r.top,r.bottom]]}).concat([['viewport',innerHeight]]))");assert(phoneLayout["#chat-form button[type=submit]"][1]<=phoneLayout.viewport,"Phone: send should be reachable in first viewport "+JSON.stringify(phoneLayout));await shot("01-cloud-pc-result");
  await choose("fixture-a");await value("chat-text",text("用户取消"));await submit("chat-form");
  await is("!document.getElementById('compute-cancel').hidden&&!document.getElementById('compute-cancel').disabled");await click("compute-cancel");await is(content("compute-notice","已取消"));
  assert.equal(await js("document.getElementById('chat-text').value"),text("用户取消"));
  assert.equal((await account.call("state"))[1].messages.some(m=>m.text===text("用户取消")),false);
  // Drop only the response after the server accepted a synthetic start. Polling must never submit a second generation.
  await cdp("Fetch.enable",{patterns:[{urlPattern:cloud.url+"/api/compute/start",requestStage:"Response"}]});await value("chat-text",text("失落回执"));await submit("chat-form");
  await is("!document.getElementById('compute-check').hidden");assert(failedReceipt);await cdp("Fetch.disable");
  const startCount=computeStarts;await sleep(2300);assert.equal(computeStarts,startCount);await click("compute-check");await is(content("messages",text("失落回执")));
  assert.equal((await account.call("state"))[1].messages.filter(m=>m.text===text("失落回执")).length,1);
  await stop(pc);await is("!"+available("fixture-a")+" && "+content("compute-hint","不会自动切换"));
  assert.equal(await js("document.getElementById('compute-route').value"),"fixture-a");
  assert(await js("document.querySelector('#chat-form button[type=submit]').disabled"));await shot("02-cloud-worker-offline");
  await choose("");await value("chat-text",text("用户明确改用模拟"));await submit("chat-form");await is(content("messages",text("用户明确改用模拟")));
  pc=await serve("pc",0,cloud.url,token,true,"pc","fixture-b");
  await is(available("fixture-b")+" && !"+available("fixture-a"));await choose("fixture-b");await value("chat-text",text("电脑恢复单模型"));await submit("chat-form");await is(content("messages",text("电脑恢复单模型")));
  assert.equal((await account.call("state"))[1].messages.filter(m=>m.text===text("电脑恢复单模型")).length,1);await stop(pc);
  await stop(cloud);const local=await serve("pc",0,null,token,true,"standalone");
  await browserLogin(local.url,"电脑独立浏览器");await is(available("fixture-a")+" && document.getElementById('replica-card').hidden");
  await choose("fixture-a");await is(content("compute-hint","保存在电脑节点"));await value("chat-text",text("断云冷启动"));await submit("chat-form");
  await is(content("messages","电脑合成预览：fixture-a"));await nav("agenda");await addAgenda("独立电脑纸桥试验","2027-03-12");
  await size(1280,840);await nav("chat");await js("window.scrollTo(0,0)");assert(await js("document.querySelector('#chat-form button[type=submit]').getBoundingClientRect().bottom<=innerHeight"),"Desktop: send should be reachable in first viewport");await shot("03-standalone-pc-chat");
  const localAccount=client(local.url);await localAccount.login("独立电脑核对端");
  const devices=(await localAccount.call("devices"))[1].devices;const browser=devices.find(d=>d.name==="电脑独立浏览器");assert(browser);
  assert.equal((await localAccount.call("revoke","POST",{id:browser.id}))[0],200);await click("sync-now");
  await is("document.getElementById('workspace').hidden && document.getElementById('compute-panel').hidden && !document.getElementById('compute-notice').textContent && !document.getElementById('messages').children.length");
  assert.equal(external,0);assert.equal(errCount,0);
  console.log(JSON.stringify({ok:true,viewportEvidence,external,pageExceptions:errCount,checks:["explicit-model","storage-node","cancel-without-save","lost-receipt-no-resubmit","offline-no-fallback","rejoined-reduced-model-list","standalone-cold-start-chat-and-schedule","revocation-clears"],screens:captures?path.relative(cwd,captures):false}));
}
// Display contract replay only. Does not modify trust, contact an HTTPS host, or prove deployment.
async function verifyUnifiedLabels(){
  for(const [node,backend,control,memory] of [["cloud","mock",false,true],["pc","mock",false,false],["pc","mock",true,true],["cloud","api",false,false]]){
    displayFixture={node,backend,control,memory,logged:false};
    await browserLogin(origin,"界面合成核对");await size(360,820);
    await is(content("mast-version","统一回环预览")+" && !document.getElementById('compute-panel').hidden");
    assert.equal(await js("document.getElementById('replica-controls').hidden"),!control);
    assert.equal(await js("document.getElementById('memory-jump').hidden"),!memory);
    assert.equal(await js("document.querySelector('#memory-jump a').getAttribute('href')"),"/memory");
    const place=backend==="api"?"云端 API":(node==="pc"?"电脑":"云端")+"节点";
    await js("document.getElementById('compute-route').value='fixture-b';document.getElementById('compute-route').dispatchEvent(new Event('change'))");
    await is(content("current-route",place+" · fixture-b"));await value("chat-text","合成文字");await submit("chat-form");
    await is(content("compute-notice",place+"正在生成"));await js("dispatchEvent(new Event('offline'))");
    assert.equal(await js("document.getElementById('memory-jump').hidden"),true);
    await cdp("Page.navigate",{url:"about:blank"});await is("location.href==='about:blank'");
  }
  assert.equal(external,0);assert.equal(errCount,0);
  console.log(JSON.stringify({ok:true,mode:"unified-ui-contract-replay",cases:4,external,pageExceptions:errCount,viewportEvidence,backendNetwork:false}));
}
async function displayResponse(req){
  const {node,backend,control,memory}=displayFixture,route=new URL(req.url).pathname;
  const files={"/":["index.html","text/html; charset=utf-8"],"/app.js":["app.js","text/javascript; charset=utf-8"],"/style.css":["style.css","text/css; charset=utf-8"]};
  const file=Object.hasOwn(files,route)?files[route]:null;
  if(file)return [200,file[1],await readFile(path.join(cwd,"clients","web",file[0]))];
  let code=200,data=null;
  if(route==="/api/login")displayFixture.logged=true;
  if(!displayFixture.logged){code=401;data={error:"unauthorized"};}
  else if(route==="/api/login"||route==="/api/session")data={node,csrf:"disposable",device_id:"fixture-1",device_name:"界面合成核对",unified_preview:true,sync_controls:control,memory_sources:memory};
  else if(route==="/api/state")data={revision:1,messages:[],agenda:[],sync:{node,status:"offline",pending:0,last_sync:null,error:null}};
  else if(route==="/api/devices")data={devices:[{id:"fixture-1",name:"界面合成核对",current:true}]};
  else if(route==="/api/compute")data={node,backend,models:["fixture-b"],standalone:false};
  else if(route==="/api/voice")data={node,backend:"mock",avatar:false,handoff:true};
  else if(route==="/api/compute/start"||route==="/api/compute/status")data={node,model:"fixture-b",op_id:JSON.parse(req.postData).op_id,status:"running"};
  else{code=404;data={error:"not_found"};}
  return [code,"application/json; charset=utf-8",Buffer.from(JSON.stringify(data))];
}
async function verifyFind(){
  const peer=client(origin);await peer.login("查找验收另一端");
  const write=(action,data)=>peer.call(action,"POST",{...data,op_id:randomUUID()});
  const agenda=(await write("agenda",{title:"独立关键词 · 海盐工坊",date:"2027-03-14"}))[1].agenda[0];
  const texts=["SEARCH_UI · 合成一","我有哪些日程？","SEARCH_UI · 合成二"];
  for(const text of texts)assert.equal((await write("chat",{text}))[0],200);
  const all=(await peer.call("state"))[1].messages;
  const expect=all.filter(m=>m.text.toLowerCase().includes("search_ui"));
  assert(expect.length>=2);
  const box="document.getElementById('chat-finder')",q="document.getElementById('find-text')",
    hit="document.querySelector('#messages .find-hit .bubble')",stat="document.getElementById('find-status')";
  const type=async text=>{await value("find-text",text);await js(q+".dispatchEvent(new Event('input',{bubbles:true}))");};
  const clean="("+box+".hidden && !"+q+".value && !"+stat+".textContent && !"+hit+")";
  await browserLogin(origin,"查找验收本机");await size(360,800);await click("find-toggle");
  assert.equal(await js("document.activeElement.id"),"find-text");
  await type("ＳＥＡＲＣＨ＿ＵＩ");await is(hit+"?.textContent==="+JSON.stringify(expect.at(-1).text));
  await click("find-prev");await is(hit+"?.textContent==="+JSON.stringify(expect.at(-2).text));
  await click("find-next");await click("find-next");await is(hit+"?.textContent==="+JSON.stringify(expect[0].text));
  await js(q+".dispatchEvent(new KeyboardEvent('keydown',{key:'Enter',shiftKey:true,bubbles:true}))");
  await is(hit+"?.textContent==="+JSON.stringify(expect.at(-1).text));
  assert(await js("document.querySelectorAll('#messages .find-hit').length===1 && !document.getElementById('find-prev').disabled"));
  assert.equal(await js("localStorage.length+sessionStorage.length"),0);
  await type("海盐工坊");await is(hit+"?.textContent.includes('2027-03-14')");
  assert.equal(await js("document.getElementById('find-next').disabled"),true);
  assert.equal((await write("delete",{id:agenda.id}))[0],200);await click("sync-now");
  await is(stat+".textContent==='当前对话没有匹配。' && !"+hit);
  assert(!(await js("document.getElementById('messages').textContent")).includes("海盐工坊"));
  await type("ＳＥＡＲＣＨ＿ＵＩ");await nav("agenda");assert(await js(clean));
  await nav("chat");await click("find-toggle");await type("ＳＥＡＲＣＨ＿ＵＩ");await is(hit+"!==null");
  await cdp("Network.emulateNetworkConditions",{offline:true,latency:0,downloadThroughput:0,uploadThroughput:0});await click("sync-now");
  await is(clean+" && document.getElementById('find-toggle').disabled");
  await cdp("Network.emulateNetworkConditions",{offline:false,latency:0,downloadThroughput:-1,uploadThroughput:-1});await click("sync-now");
  await is(clean+" && !document.getElementById('find-toggle').disabled");
  await size(1280,840);await click("find-toggle");await type("ＳＥＡＲＣＨ＿ＵＩ");await is(hit+"!==null");
  const active=(await peer.call("devices"))[1].devices.find(d=>d.name==="查找验收本机");assert(active);
  assert.equal((await peer.call("revoke","POST",{id:active.id}))[0],200);await click("sync-now");
  await is(clean+" && document.getElementById('workspace').hidden && !document.querySelector('#messages article')");
  assert.equal(findProbes,0);assert.equal(errCount,0);assert.equal(external,0);
  console.log(JSON.stringify({ok:true,mode:"conversation-find",keywordInRequests:findProbes,external,pageExceptions:errCount,viewportEvidence,checks:["normalized-keyword","original-message-navigation","change-source-removes-hit","hide-and-offline-clear","no-browser-storage","revocation-clears"]}));
}
async function verifyVoice(){
  const btn="document.querySelector('[data-voice-id]')";
  const safe="window.audioProof.every(x=>x.kind!=='sink'||x.value==='none')";
  const signIn=client(origin);await signIn.login("合成朗读核对端");
  const cap=(await signIn.call("voice"))[1];assert.equal(cap.backend,"mock");
  if(avatarRun)assert.equal(cap.avatar,true,"Pinned local avatar set is not available");
  const message=await (async()=>{
    const op_id=randomUUID();await until(async()=>((await signIn.call("compute"))[1].models??[]).includes("fixture-b"),"PC catalog");
    assert.equal((await signIn.call("compute/start","POST",{op_id,model:"fixture-b",text:"合成朗读实验：如何折纸船？"}))[0],200);
    await until(async()=>{const [status,r]=await signIn.call("compute/status","POST",{op_id});return status===200&&r.status==="done";},"computed bilingual fixture");
    return (await signIn.call("state"))[1].messages.find(m=>m.role==="assistant");
  })();assert(message?.text.includes("紙の舟"));
  await size(1280,840);await browserLogin(origin,"合成浏览器朗读");
  await is(btn+" && !"+btn+".hidden");assert.equal(await js("audioProof.length"),0,"Must never play from page load");
  if(avatarRun){
    await click("avatar-toggle");
    await is("document.querySelector('#avatar-box iframe')?.contentDocument?.body?.dataset?.mouth==='0.000'");
    await shot("01-live2d-ready");
  }else assert(await js("document.getElementById('avatar-toggle').hidden"));
  const play=async()=>{
    const {x,y}=await js("(()=>{const b=document.querySelector('[data-voice-id]');b.scrollIntoView({block:'center'});const r=b.getBoundingClientRect();audioProof.length=0;voiceClick=performance.now();return {x:r.left+r.width/2,y:r.top+r.height/2};})()");
    for(const type of ["mousePressed","mouseReleased"])await cdp("Input.dispatchMouseEvent",{type,x,y,button:"left",clickCount:1});
  };
  await play();
  try{await is(content("voice-ja","合成デモ")+" && "+content("voice-zh","合成演示"));}
  catch(err){throw Error(err.message+"; "+JSON.stringify(await js("({state:document.getElementById('voice-state').textContent,audio:audioProof})")));}
  await is("audioProof.some(x=>x.kind==='signal')");
  const first=await js("audioProof.find(x=>x.kind==='signal').at-voiceClick");
  assert(first>0&&first<3500,"Synthetic first signal: "+first);assert(await js(safe));
  let peak=null;
  if(avatarRun){
    peak=await until(()=>js("Number(document.querySelector('#avatar-box iframe')?.contentDocument?.body?.dataset?.mouth)>.015 && Number(document.querySelector('#avatar-box iframe').contentDocument.body.dataset.mouth)"),"Core actual mouth opens");
    await shot("02-live2d-speaking");
  }
  assert.equal((await signIn.call("voice/start","POST",{message_id:message.id}))[1].error,"voice_busy","Another browser must not take over");
  await is(content("voice-state","朗读完成"));
  const records=await js("audioProof");
  const next=records.filter(e=>e.kind==="next");
  const starts=records.filter(e=>e.kind==="start");const ends=records.filter(e=>e.kind==="end");const acks=records.filter(e=>e.kind==="ack");
  assert.equal(starts.length,3);assert.equal(ends.length,3);assert.deepEqual(acks.map(x=>x.index),[0,1,2]);
  for(let i=0;i<3;i++){
    assert(ends[i].audioTime>=starts[i].audioTime+.50,"Scheduled audio did not drain");
    assert(acks[i].at>=ends[i].at,"Ack must follow the rendered buffer end");
    if(i<2)assert(next.find(x=>x.index===i+1).at>=acks[i].at,"No next index until prior ack");
  }
  await size(360,820);await play();await is("audioProof.some(x=>x.kind==='signal')");
  await cdp("Input.dispatchKeyEvent",{type:"keyDown",key:"Escape",code:"Escape",windowsVirtualKeyCode:27});
  await is(content("voice-state","已停止")+" && document.getElementById('voice-captions').hidden");
  if(avatarRun)await is("document.querySelector('#avatar-box iframe').contentDocument.body.dataset.mouth==='0.000'");
  await sleep(650);assert.equal(await js("audioProof.filter(x=>x.kind==='start').length"),1);
  await cdp("Input.dispatchKeyEvent",{type:"keyUp",key:"Escape",code:"Escape",windowsVirtualKeyCode:27});
  await shot("03-phone-stopped");
  // Let a successful start arrive after a user cancellation. Its ticket must
  // be released without rendering any of its audio or subtitles.
  voiceHold=true;
  await cdp("Fetch.enable",{patterns:[{urlPattern:origin+"/api/voice/start",requestStage:"Response"}]});
  await play();await until(()=>voiceHeld,"owned held voice response");
  await click("voice-stop");await cdp("Fetch.continueRequest",{requestId:voiceHeld});voiceHeld=null;await cdp("Fetch.disable");
  await sleep(700);assert.equal(await js("audioProof.filter(x=>x.kind==='start').length"),0);
  assert(await js("document.getElementById('voice-captions').hidden"));
  await play();await is("audioProof.some(x=>x.kind==='signal')");await nav("agenda");
  await is("document.getElementById('voice-captions').hidden");await nav("chat");assert(await js(content("voice-state","选择一条回复")));
  await play();await is("audioProof.some(x=>x.kind==='signal')");
  await cdp("Network.emulateNetworkConditions",{offline:true,latency:0,downloadThroughput:0,uploadThroughput:0});await click("sync-now");
  await is(content("voice-state","连接中断")+" && document.getElementById('voice-captions').hidden");
  await cdp("Network.emulateNetworkConditions",{offline:false,latency:0,downloadThroughput:-1,uploadThroughput:-1});await click("sync-now");await is(content("sync-text","已连接"));await sleep(700);
  assert.equal(await js("audioProof.filter(x=>x.kind==='start').length"),1,"No replay on reconnect");
  // A stale offline ticket remains owned; the same owner can explicitly start again.
  await play();await is("audioProof.some(x=>x.kind==='signal')");
  const active=(await signIn.call("devices"))[1].devices.find(d=>d.name==="合成浏览器朗读");assert(active);
  assert.equal((await signIn.call("revoke","POST",{id:active.id}))[0],200);
  await is("document.getElementById('workspace').hidden && document.getElementById('voice-captions').hidden && !document.querySelector('#avatar-box iframe')");
  assert.equal(errCount,0);assert.equal(external,0);
  console.log(JSON.stringify({ok:true,mode:avatarRun?"voice-avatar":"voice",firstSyntheticSignalMs:Math.round(first),realCoreMouthReadback:peak,drainBeforeAck:acks.length,sink:"none",external,pageExceptions:errCount,viewportEvidence,screens:captures?path.relative(cwd,captures):false}));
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
const voiceInstrument="globalThis.audioProof=[];\nglobalThis.voiceClick=0;\nglobalThis.w7SlowIndices=[];globalThis.w7HoldLease=false;globalThis.w7HoldProof=false;globalThis.w7HoldClaim=false;\nlet voicePart=-1;\nconst note=(kind,fields)=>audioProof.push({kind,at:performance.now(),absolute:performance.timeOrigin+performance.now(),...fields});\nconst hold=signal=>new Promise((_,rej)=>{\n  const abort=()=>rej(new DOMException(\"Aborted\",\"AbortError\"));\n  if(signal?.aborted)abort();else signal?.addEventListener(\"abort\",abort,{once:true});\n});\nconst actualFetch=globalThis.fetch;\nglobalThis.fetch=function(url,options){\n  const match=typeof url===\"string\"&&/^\\/api\\/voice\\/(ack|next)$/.exec(url);\n  if(match){\n    const index=JSON.parse(options.body).index;if(match[1]===\"next\")voicePart=index;note(match[1],{index});\n  }\n  if(url===\"/api/voice/lease\"&&w7HoldLease)return hold(options.signal);\n  if(url===\"/api/voice/stop\"&&JSON.parse(options.body).handoff===true){\n    if(w7HoldProof){note(\"blocked-proof\",{});return hold(options.signal);}\n    note(\"stopped-proof\",{captionClear:document.getElementById(\"voice-captions\").hidden,mouth:document.querySelector(\"#avatar-box iframe\")?.contentDocument?.body?.dataset?.mouth??null});\n  }\n  const reply=actualFetch.call(this,url,options);\n  if(url===\"/api/voice/claim\"&&w7HoldClaim)return reply.then(async r=>{\n    if(r.ok&&(await r.clone().json()).status===\"ready\"){\n      note(\"blocked-claim\",{});await new Promise(resolve=>{globalThis.w7ReleaseClaim=resolve;});\n    }\n    return r;\n  });\n  return reply;\n};\nconst ActualAudioContext=globalThis.AudioContext;\nglobalThis.AudioContext=class extends ActualAudioContext{\n  constructor(){super({sinkId:{type:\"none\"}});note(\"sink\",{value:this.sinkId?.type??String(this.sinkId)});}\n  async close(){await super.close();note(\"closed\",{});}\n  createBufferSource(){\n    const source=super.createBufferSource(),start=source.start,ctx=this;\n    source.start=function(...args){\n      if(w7SlowIndices.includes(voicePart))source.playbackRate.value=.22;\n      note(\"start\",{audioTime:ctx.currentTime,index:voicePart});return start.apply(this,args);\n    };\n    source.addEventListener(\"ended\",()=>note(\"end\",{audioTime:ctx.currentTime}));return source;\n  }\n  createAnalyser(){\n    const meter=super.createAnalyser(),read=meter.getFloatTimeDomainData;\n    let signalled=false;\n    meter.getFloatTimeDomainData=function(out){read.call(this,out);if(!signalled&&out.some(v=>Math.abs(v)>.008)){\n      signalled=true;note(\"signal\",{index:voicePart});}};\n    return meter;\n  }\n};";
async function verifyHandoff(a,b){
  const auth=client(origin);await auth.login("接续验证管理页");
  assert.equal((await auth.call("voice"))[1].handoff,true);
  await until(async()=>((await auth.call("compute"))[1].models??[]).includes("fixture-b"),"same-node fixture catalog");
  const op_id=randomUUID();
  assert.equal((await auth.call("compute/start","POST",{op_id,model:"fixture-b",text:"合成接续试验：纸船。"}))[0],200);
  await until(async()=>{const [code,r]=await auth.call("compute/status","POST",{op_id});return code===200&&r.status==="done";},"fixture message");
  const before=(await auth.call("state"))[1].messages;
  const startButton="[data-voice-id]",handoffButton="[data-handoff-id]";
  const clickActual=async selector=>{
    const {x,y}=await js("(()=>{const button=document.querySelector("+JSON.stringify(selector)+");button.scrollIntoView({block:'center'});const r=button.getBoundingClientRect();return {x:r.left+r.width/2,y:r.top+r.height/2};})()");
    for(const type of ["mousePressed","mouseReleased"])await cdp("Input.dispatchMouseEvent",{type,x,y,button:"left",clickCount:1});
  };
  const esc=async()=>{
    for(const type of ["keyDown","keyUp"])await cdp("Input.dispatchKeyEvent",{type,key:"Escape",code:"Escape",windowsVirtualKeyCode:27});
  };
  const evidence=async who=>{page=who;return js("audioProof.slice()");};
  const clear=async who=>{page=who;await js("audioProof.length=0");};
  page=a;await size(1280,840);await browserLogin(origin,"合成接续原浏览器");await is("!document.querySelector('[data-voice-id]').hidden");
  if(avatarRun){await click("avatar-toggle");await is("document.querySelector('#avatar-box iframe')?.contentDocument?.body?.dataset?.mouth==='0.000'");}
  page=b;await browserLogin(origin,"合成接续新浏览器");await size(360,820);await is("!document.querySelector('[data-handoff-id]').hidden");
  const devices=(await auth.call("devices"))[1].devices;
  assert(devices.some(d=>d.name==="合成接续原浏览器")&&devices.some(d=>d.name==="合成接续新浏览器"));
  assert.deepEqual(await evidence(a),[]);assert.deepEqual(await evidence(b),[]);
  page=a;await js("w7SlowIndices=[1]");await clickActual(startButton);
  await is("audioProof.some(x=>x.kind==='ack'&&x.index===0)&&audioProof.some(x=>x.kind==='signal'&&x.index===1)");
  page=b;await clickActual(handoffButton);
  await is("audioProof.some(x=>x.kind==='signal'&&x.index===1)");
  await is(content("voice-state","朗读完成"));await shot("01-phone-resumed");
  const old=await evidence(a), next=await evidence(b);
  assert.deepEqual(old.filter(x=>x.kind==="ack").map(x=>x.index),[0]);
  assert.deepEqual(next.filter(x=>x.kind==="start").map(x=>x.index),[1,2]);
  assert.deepEqual(next.filter(x=>x.kind==="ack").map(x=>x.index),[1,2]);
  const cut=old.find(x=>x.kind==="closed"), receipt=old.find(x=>x.kind==="stopped-proof");
  assert(cut&&receipt&&receipt.captionClear&&cut.absolute<=receipt.absolute);
  if(avatarRun)assert.equal(receipt.mouth,"0.000","Acknowledge only after the live Core mouth has cleared");
  const firstNew=next.find(x=>x.kind==="start");
  assert(firstNew&&firstNew.absolute>=receipt.absolute&&receipt.absolute>=old.filter(x=>x.kind==="end").at(-1).absolute);
  const gap=firstNew.absolute-cut.absolute;
  assert([...old,...next].filter(x=>x.kind==="sink").every(x=>x.value==="none"));
  assert(await js("document.getElementById('voice-captions').hidden"));
  // Suppress the original browser lease BEFORE the server receives it.
  // User cancellation must not authorise any audio in the waiting browser.
  await clear(a);await clear(b);page=a;await js("w7SlowIndices=[0];w7HoldLease=true");await clickActual(startButton);
  await is("audioProof.some(x=>x.kind==='signal')");
  page=b;await clickActual(handoffButton);await is(content("voice-state","等待原浏览器确认停播"));
  await sleep(440);assert(!(await evidence(b)).some(x=>x.kind==="start"));
  await esc();await is(content("voice-state","已取消接续"));
  await sleep(380);assert(!(await evidence(b)).some(x=>x.kind==="start"));
  page=a;await esc();await js("w7HoldLease=false");await sleep(180);
  // A successful claim can arrive after Escape. Its old generation must not
  // revive the resumed player even when the server really approved the grant.
  await clear(a);await clear(b);page=a;await clickActual(startButton);await is("audioProof.some(x=>x.kind==='signal')");
  page=b;await js("w7HoldClaim=true");await clickActual(handoffButton);
  await is("audioProof.some(x=>x.kind==='blocked-claim')");await esc();
  await js("w7HoldClaim=false;w7ReleaseClaim()");
  await sleep(400);assert(!(await evidence(b)).some(x=>x.kind==="start"));
  assert(await js(content("voice-state","已取消接续")));
  // The original browser really stops, but its explicit proof is withheld.
  // The other browser waits silently even though local audio is already closed.
  await clear(a);await clear(b);page=a;await js("w7HoldProof=true;w7SlowIndices=[0]");await clickActual(startButton);
  await is("audioProof.some(x=>x.kind==='signal')");
  page=b;await clickActual(handoffButton);
  await is(content("voice-state","等待原浏览器确认停播"));page=a;
  await is("audioProof.some(x=>x.kind==='closed')&&audioProof.some(x=>x.kind==='blocked-proof')");
  await sleep(350);page=b;assert(!(await evidence(b)).some(x=>x.kind==="start"));
  assert(await js(content("voice-state","等待原浏览器确认停播")));await shot("02-phone-waiting-for-proof");
  await cdp("Network.emulateNetworkConditions",{offline:true,latency:0,downloadThroughput:0,uploadThroughput:0});
  await click("sync-now");await is(content("voice-state","连接中断"));
  assert(!(await evidence(b)).some(x=>x.kind==="start"));
  await cdp("Network.emulateNetworkConditions",{offline:false,latency:0,downloadThroughput:-1,uploadThroughput:-1});
  await click("sync-now");await is(content("sync-text","已连接"));await sleep(700);
  assert(!(await evidence(b)).some(x=>x.kind==="start"));
  assert.deepEqual((await auth.call("state"))[1].messages,before);
  assert.equal(errCount,0);assert.equal(external,0);
  console.log(JSON.stringify({ok:true,mode:"handoff",independentEdgeProfiles:2,oldAck:[0],newAck:[1,2],firstNewAfterOldCloseMs:Math.round(gap),
    oldStopBeforeProof:true,mouthAtProof:receipt.mouth,proofBeforeNewPlayback:true,explicitCancelNoAudio:true,staleReadyNoAudio:true,missingProofNoAudio:true,offlineNoResume:true,
    sink:"none",pageExceptions:errCount,external,viewportEvidence,screens:captures?path.relative(cwd,captures):false}));
}
try{
  assert(process.platform==="win32","Windows Edge acceptance only");
  if(process.argv.includes("--captures")){const base=path.join(cwd,"build",handoffRun?"w7-web-ui":voiceRun?"w3-web-ui":computeRun?"w2-web-ui":replicas?"w5-web-ui":"w1-web-ui");await mkdir(base,{recursive:true});captures=await mkdtemp(path.join(base,"run-"));}
  if(labelsRun){origin="https://127.0.0.1:49153";allowedOrigins.add(origin);}
  else if(replicas||computeRun||voiceRun){cloud=await serve("cloud");pc=await serve("pc",0,cloud.url);origin=voiceRun?cloud.url:pc.url;}else origin=(await serve()).url;

  const edge=await (async()=>{for(const root of [process.env["ProgramFiles(x86)"],process.env.ProgramFiles].filter(Boolean)){const exe=path.join(root,"Microsoft","Edge","Application","msedge.exe");try{await access(exe);return exe;}catch{}}throw Error("Microsoft Edge not found");})();
  async function openEdge(profileName){
  const profile=path.join(tmp,profileName);const browser=start(edge,["--user-data-dir="+profile,"--remote-debugging-port=0","--headless=new","--no-first-run","--no-default-browser-check","--mute-audio","--disable-sync","--disable-extensions","--disable-default-apps","--disable-component-update","--disable-background-networking","--no-proxy-server","--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1","--window-size=1280,840","about:blank"]);browser.stdout.resume();
  const tab=await until(async()=>{try{const port=(await readFile(path.join(profile,"DevToolsActivePort"),"utf8")).split(/\r?\n/)[0];if(!/^\d+$/.test(port))return null;
    const list=await(await fetch("http://127.0.0.1:"+port+"/json/list",{signal:AbortSignal.timeout(1000)})).json();const target=list.find(x=>x.url==="about:blank"&&x.type==="page");if(!target)return null;
    const ws=new URL(target.webSocketDebuggerUrl);assert(ws.hostname==="127.0.0.1"&&ws.port===port);return ws.href;
  }catch{return null;}},"owned Edge profile",17000);
  const socket=new WebSocket(tab);await new Promise((res,rej)=>{socket.addEventListener("open",res,{once:true});socket.addEventListener("error",rej,{once:true});});
  socket.addEventListener("message",async evt=>{const m=JSON.parse(evt.data);
    if(m.id&&ids.has(m.id)){const cb=ids.get(m.id);ids.delete(m.id);cb(m);return;}
    if(m.method==="Runtime.exceptionThrown")errCount++;
    if(findRun&&m.method==="Network.requestWillBeSent"){
      const req=m.params.request, probe="ＳＥＡＲＣＨ＿ＵＩ";
      if(decodeURI(req.url).includes(probe)||(req.postData||"").includes(probe))findProbes++;
    }
    if(m.method==="Network.requestWillBeSent"&&/^https?:/.test(m.params.request.url)&&!allowedOrigins.has(new URL(m.params.request.url).origin))external++;
    if(computeRun&&m.method==="Network.requestWillBeSent"&&m.params.request.url===cloud?.url+"/api/compute/start")computeStarts++;
    if(m.method==="Fetch.requestPaused"){const id=m.params.requestId;try{
      if(labelsRun){
        const [responseCode,type,body]=await displayResponse(m.params.request);
        await cdp("Fetch.fulfillRequest",{requestId:id,responseCode,responseHeaders:[{name:"Content-Type",value:type},{name:"Cache-Control",value:"no-store"}],body:body.toString("base64")},socket);return;
      }
      if(voiceHold&&m.params.request.url===origin+"/api/voice/start"&&m.params.responseStatusCode===200){voiceHold=false;voiceHeld=id;}
      else if(!failedReceipt&&m.params.responseStatusCode===200&&(m.params.request.url===origin+"/api/chat"||computeRun&&m.params.request.url===cloud.url+"/api/compute/start")){failedReceipt=true;await cdp("Fetch.failRequest",{requestId:id,errorReason:"Failed"},socket);}
      else if(historyTie&&m.params.responseStatusCode===200&&m.params.request.url===pc?.url+"/api/history"){
        const body=Buffer.from(JSON.stringify(historyTie)).toString("base64");historyTie=null;
        await cdp("Fetch.fulfillRequest",{requestId:id,responseCode:200,responseHeaders:[{name:"Content-Type",value:"application/json; charset=utf-8"},{name:"Cache-Control",value:"no-store"}],body});
      }else await cdp("Fetch.continueRequest",{requestId:id},socket);}catch{errCount++;}}
  });
  await cdp("Runtime.enable",{},socket);await cdp("Page.enable",{},socket);await cdp("Network.enable",{},socket);return socket;
  }
  page=await openEdge("browser");browserPages.push(page);
  if(labelsRun){await cdp("Fetch.enable",{patterns:[{urlPattern:origin+"/*",requestStage:"Request"}]});await verifyUnifiedLabels();}
  else if(findRun){await verifyFind();}
  else if(handoffRun){
    const a=page,b=await openEdge("browser-2");browserPages.push(b);
    for(const socket of [a,b])await cdp("Page.addScriptToEvaluateOnNewDocument",{source:voiceInstrument},socket);
    await verifyHandoff(a,b);
  }else if(voiceRun){await cdp("Page.addScriptToEvaluateOnNewDocument",{source:voiceInstrument});await verifyVoice();}else if(computeRun)await verifyCompute();else if(replicas)await verifyReplicas();else{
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
  clearTimeout(timer);for(const socket of browserPages)if(socket.readyState===WebSocket.OPEN){await Promise.race([cdp("Browser.close",{},socket).catch(()=>{}),sleep(700)]);socket.close();}
  for(const p of child)if(p.exitCode===null&&p.signalCode===null)p.kill();await sleep(700);
  const real=await realpath(tmp);if(path.dirname(real)===tmpRoot&&/^amadeus-w1-ui-[a-z0-9]+$/i.test(path.basename(real)))await rm(real,{recursive:true,force:true,maxRetries:8,retryDelay:300});
}

