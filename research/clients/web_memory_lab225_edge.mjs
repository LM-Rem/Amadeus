/** Real isolated Edge UI acceptance for #225. No production endpoint/profile. */
import assert from "node:assert/strict";
import {spawn} from "node:child_process";
import {mkdtemp,readFile,realpath,rm,access,writeFile} from "node:fs/promises";
import os from "node:os";
import path from "node:path";
import {fileURLToPath} from "node:url";
const cwd=path.resolve(path.dirname(fileURLToPath(import.meta.url)),"../..");
const root=await mkdtemp(path.join(await realpath(os.tmpdir()),"amadeus-lab225-edge-"));
const evidence=process.argv.includes("--keep-screens")?await mkdtemp(path.join(await realpath(os.tmpdir()),"amadeus-lab225-evidence-")):null;
const delay=ms=>new Promise(resolve=>setTimeout(resolve,ms));
const env=Object.fromEntries(Object.entries(process.env).filter(([k])=>/^(PATH|PATHEXT|SystemRoot|WINDIR|TEMP|TMP|COMSPEC|LOCALAPPDATA|ProgramFiles\(x86\)|ProgramFiles|NUMBER_OF_PROCESSORS|PROCESSOR_ARCHITECTURE)$/i.test(k)));
function start(file,args) {return spawn(file,args,{cwd,env,windowsHide:true,stdio:["pipe","pipe","pipe"]});}
let fixture,edge,ws,step="fixture",seq=0;
let errors=[],external=[],pending=new Map(),checks={},screens={};
async function until(fn,label,ms=22000){let end=Date.now()+ms;while(Date.now()<end){let v=await fn();if(v)return v;await delay(80);}throw Error("timeout: "+label);}
function cmd(method,params={}){return new Promise((ok,no)=>{const id=++seq,timer=setTimeout(()=>{pending.delete(id);no(Error(method+" timeout"));},15000);pending.set(id,{ok,no,timer});ws.send(JSON.stringify({id,method,params}));});}
async function run(expression){const r=await cmd("Runtime.evaluate",{expression,awaitPromise:true,returnByValue:true});if(r.exceptionDetails)throw Error("JS evaluation failed: "+r.exceptionDetails.text);return r.result.value;}
async function wait(expression,label){return until(()=>run(expression),label);}
async function click(selector){await run("document.querySelector("+JSON.stringify(selector)+").click()");}
async function val(id,v){await run("document.getElementById("+JSON.stringify(id)+").value="+JSON.stringify(v));}
async function idle(){await wait("!document.querySelector('#app button:disabled')","UI completion");}
async function page(name){await click('button[data-page="'+name+'"]');await wait('!document.querySelector(\'[data-panel="'+name+'"]\').hidden',name);}
async function capture(name,w,h){
 await cmd("Emulation.setDeviceMetricsOverride",{width:w,height:h,deviceScaleFactor:1,mobile:w<700});
 await delay(180);const p=Buffer.from((await cmd("Page.captureScreenshot",{format:"png",captureBeyondViewport:false})).data,"base64");
 assert.equal(p.subarray(1,4).toString(),"PNG");assert(p.length>4000);assert.deepEqual([p.readUInt32BE(16),p.readUInt32BE(20)],[w,h]);
 screens[name]={bytes:p.length,width:w,height:h};if(evidence)await writeFile(path.join(evidence,name+".png"),p,{flag:"wx"});
 return await run("({viewport:innerWidth,doc:document.documentElement.scrollWidth,sidebar:document.getElementById('sidebar').getBoundingClientRect().width,bg:getComputedStyle(document.querySelector('.lab-card')).backgroundColor})");
}
async function stopped(p,ms=5000){if(!p||p.exitCode!==null)return;await Promise.race([new Promise(r=>p.once("exit",r)),delay(ms)]);}
try{
 let banner="",err="";
 fixture=start("python",["-B","-X","utf8","-m","research.clients.web_memory_lab225","--fixture"]);
 fixture.stdout.on("data",b=>banner+=b);fixture.stderr.on("data",b=>err+=b);
 const cfg=JSON.parse(await until(()=>{if(fixture.exitCode!==null)throw Error(err);return banner.includes("\n")&&banner.split("\n")[0];},step));
 const url=new URL(cfg.url);assert.equal(url.protocol,"https:");assert.equal(url.hostname,"127.0.0.1");
 let exe;for(const d of [process.env["ProgramFiles(x86)"],process.env.ProgramFiles,process.env.LOCALAPPDATA].filter(Boolean)){
  const p=path.join(d,"Microsoft","Edge","Application","msedge.exe");try{await access(p);exe=p;break;}catch{}
 }
 assert(exe,"Edge unavailable");step="Edge";
 const profile=path.join(root,"profile");edge=start(exe,["--headless=new","--remote-debugging-port=0","--remote-debugging-address=127.0.0.1",
 "--user-data-dir="+profile,"--no-first-run","--no-default-browser-check","--disable-background-networking",
 "--disable-gpu","--ignore-certificate-errors-spki-list="+cfg.spki,"about:blank"]);
 const active=await until(async()=>{try{return await readFile(path.join(profile,"DevToolsActivePort"),"utf8");}catch{return null;}},step);
 const port=Number(active.split("\n")[0]);assert(port>0);const tabs=await (await fetch("http://127.0.0.1:"+port+"/json/list")).json();
 const tab=tabs.find(t=>t.type==="page");assert(tab);ws=new WebSocket(tab.webSocketDebuggerUrl);
 await new Promise((resolve,reject)=>{ws.addEventListener("open",resolve,{once:true});ws.addEventListener("error",reject,{once:true});});
 ws.addEventListener("message",e=>{const m=JSON.parse(e.data);if(m.id&&pending.has(m.id)){const p=pending.get(m.id);pending.delete(m.id);clearTimeout(p.timer);m.error?p.no(Error(m.error.message)):p.ok(m.result);}
 if(m.method==="Runtime.exceptionThrown")errors.push(m.params.exceptionDetails.text);
 if(m.method==="Network.requestWillBeSent"){const u=m.params.request.url;if(!u.startsWith(url.origin+"/")&&!u.startsWith("about:")&&!u.startsWith("data:"))external.push(u);}
 });
 await cmd("Runtime.enable");await cmd("Page.enable");await cmd("Network.enable");await cmd("Page.navigate",{url:cfg.url+"/"});
 step="login";await wait("!!document.getElementById('login-form')","login ready");await val("password",cfg.password);await click("#login-form button");
 await wait("!document.getElementById('app').hidden","logged in");await wait("document.getElementById('revision').textContent.includes('修订')","state");
 let desktop=await capture("overview.desktop",1280,820);assert(desktop.sidebar>200&&desktop.doc<=desktop.viewport+1);checks.layout=desktop.bg!=="rgba(0, 0, 0, 0)";
 step="raw input";await click("#ask-form button[type=submit]");await idle();await wait("document.getElementById('answer-state').textContent==='有效'","reply");await page("context");
 await wait("document.getElementById('messages').textContent.includes('第四格')","real source");checks.raw=true;await capture("context.desktop",1280,820);
 step="withdrawal";await page("sources");await click('button[data-action="withdraw"][data-label="raw"]');await idle();await wait("document.getElementById('answer-state').textContent==='已失效'","revoked");assert(!(await run("document.getElementById('messages').textContent.includes('第四格')")));checks.withdrawal=true;
 step="work";await page("window");await click('button[data-action="evict"]');await idle();await wait("document.getElementById('summary').textContent.includes('校准卡片')","work");checks.work=true;
 step="recall";await page("recall");await click('button[data-action="age"]');await idle();await click('#recall-form button[type=submit]');await idle();await wait("document.getElementById('explicit-result').textContent.includes('观测灯')","old recall");assert(await run("document.getElementById('proactive-result').textContent.includes('无符合资格')"));checks.recall=true;
 step="review";await page("review");await click('button[data-action="approve"][data-label="preference"]');await idle();await wait("!!document.querySelector('button[data-action=\"revoke\"][data-label=\"preference\"]')","approval");checks.review=true;
 step="agenda";await page("agenda");await click('button[data-action="reschedule"]');await idle();await wait("document.getElementById('agenda-list').textContent.includes('2031-04-15')","agenda update");checks.agenda=true;
 step="responsive";const mobile=await capture("agenda.mobile",390,844);assert(mobile.doc<=mobile.viewport+1);await click("#drawer-toggle");await wait("document.getElementById('app').classList.contains('drawer')","mobile drawer");await page("overview");await capture("overview.mobile",390,844);checks.mobile=true;
 assert.equal(errors.length,0);assert.equal(external.length,0);
 console.log(JSON.stringify({ok:true,checks,screens,evidence,jsExceptions:errors.length,externalRequests:external.length}));
}catch(e){console.error(step+": "+String(e));process.exitCode=1;}
finally{
 if(ws)ws.close();
 if(edge&&edge.exitCode===null){edge.kill();await stopped(edge);}
 if(fixture&&fixture.exitCode===null){fixture.stdin.end("stop\n");await stopped(fixture,8500);if(fixture.exitCode===null){fixture.kill();await stopped(fixture);}}
 // Only the exact dedicated mkdtemp path created by this script.
 const verified=await realpath(root).catch(()=>null);if(verified===root&&path.basename(root).startsWith("amadeus-lab225-edge-"))await rm(root,{recursive:true,force:true,maxRetries:8,retryDelay:200});
}
