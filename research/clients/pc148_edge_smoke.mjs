/** Real PC HTTPS and clean pinned Edge profile. Synthetic calendars, no real network/model. */
import assert from "node:assert/strict";
import {spawn} from "node:child_process";
import {createHash,randomUUID,X509Certificate} from "node:crypto";
import {access,mkdtemp,readFile,realpath,rm} from "node:fs/promises";
import os from "node:os";import path from "node:path";import {fileURLToPath} from "node:url";
const cwd=path.resolve(path.dirname(fileURLToPath(import.meta.url)),"../.."),temp=await realpath(os.tmpdir()),
  dir=await mkdtemp(path.join(temp,"amadeus-work148-")),kids=[],delay=ms=>new Promise(r=>setTimeout(r,ms));
const env=Object.fromEntries(Object.entries(process.env).filter(([k])=>/^(PATH|PATHEXT|SystemRoot|WINDIR|TEMP|TMP|COMSPEC|LOCALAPPDATA|ProgramFiles\(x86\)|ProgramFiles|NUMBER_OF_PROCESSORS|PROCESSOR_ARCHITECTURE)$/i.test(k)));
function start(file,args){const p=spawn(file,args,{cwd,env,windowsHide:true,stdio:["pipe","pipe","pipe"]});kids.push(p);return p;}
async function until(fn,label){const end=Date.now()+22000;while(Date.now()<end){if(await fn())return;await delay(65);}throw Error(label);}
let ws,seq=0,external=0,exceptions=0,server,step="start";const pending=new Map();
function cmd(method,params={}){return new Promise((ok,bad)=>{const id=++seq,t=setTimeout(()=>{pending.delete(id);bad(Error(method));},9000);
 pending.set(id,m=>{clearTimeout(t);m.error?bad(Error(method)):ok(m.result);});ws.send(JSON.stringify({method,params,id}));});}
async function run(expression){const r=await cmd("Runtime.evaluate",{expression,awaitPromise:true,returnByValue:true});if(r.exceptionDetails)throw Error(r.exceptionDetails.exception?.description||r.exceptionDetails.text);return r.result.value;}
const el=id=>"document.getElementById("+JSON.stringify(id)+")",click=id=>run(el(id)+".click()"),
 wait=(f,label)=>until(()=>run(f),label),textIs=(id,fragment)=>el(id)+".textContent.includes("+JSON.stringify(fragment)+")";
try{
 const password="pc148-"+randomUUID();let banner="",stderr="";
 server=start("python",["-B","-X","utf8","-m","research.clients.pc148_fixture"]);server.stdout.on("data",b=>banner+=b);server.stderr.on("data",b=>stderr+=b);server.stdin.write(password+"\n");
 await until(()=>{if(server.exitCode!==null)throw Error(stderr);return banner.includes("\n");},"fixture");
 const data=JSON.parse(banner.trim()),origin=new URL(data.origin);assert.equal(origin.hostname,"127.0.0.1");
 const cert=new X509Certificate(data.leaf);assert(cert.checkIP("127.0.0.1"));const pin=createHash("sha256").update(cert.publicKey.export({type:"spki",format:"der"})).digest("base64");
 let edge;for(const d of [process.env["ProgramFiles(x86)"],process.env.ProgramFiles].filter(Boolean)){const f=path.join(d,"Microsoft","Edge","Application","msedge.exe");try{await access(f);edge=f;break;}catch{}}
 assert(edge);const profile=path.join(dir,"edge"),b=start(edge,["--user-data-dir="+profile,"--remote-debugging-port=0","--headless=new","--no-first-run","--no-default-browser-check","--disable-sync","--disable-extensions","--disable-background-networking","--disable-component-update","--no-proxy-server","--mute-audio","--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1","--ignore-certificate-errors-spki-list="+pin,"about:blank"]);b.stderr.resume();b.stdout.resume();
 let url;await until(async()=>{try{const p=(await readFile(path.join(profile,"DevToolsActivePort"),"utf8")).split(/\r?\n/)[0];assert(/^\d+$/.test(p));
 const a=await(await fetch("http://127.0.0.1:"+p+"/json/list",{signal:AbortSignal.timeout(1200)})).json();
 const u=new URL(a.find(t=>t.type==="page"&&t.url==="about:blank").webSocketDebuggerUrl);assert.equal(u.hostname,"127.0.0.1");assert.equal(u.port,p);url=u.href;return true;}catch{return false;}},"edge");
 ws=new WebSocket(url);await new Promise((ok,bad)=>{ws.onopen=ok;ws.onerror=bad;});ws.onmessage=e=>{const m=JSON.parse(e.data);if(m.id){const cb=pending.get(m.id);if(cb){pending.delete(m.id);cb(m);}return;}
 if(m.method==="Runtime.exceptionThrown")++exceptions;
 if(m.method==="Network.requestWillBeSent"){const u=new URL(m.params.request.url);if(["http:","https:"].includes(u.protocol)&&u.origin!==origin.origin)++external;}};
 for(const k of ["Page","Runtime","Network"])await cmd(k+".enable");await cmd("Page.navigate",{url:origin.href});
 step="login";await wait("!!document.getElementById('notice')&&"+textIs("notice","请登录"),step);
 await run(el("password")+".value="+JSON.stringify(password)+";"+el("login")+".requestSubmit()");await wait("!"+el("workspace")+".hidden&&"+textIs("work-status148","已关闭"),step);
 step="manual diary while off";await run(el("title")+".value='议题 <b>fixture</b>';"+el("day")+".value="+JSON.stringify(data.day)+";"+el("editor")+".requestSubmit()");
 await wait(textIs("agendas","议题"),step);await click("work-diary148");await wait(textIs("work-list148","<b>fixture</b>"),step);
 assert.equal(await run("!!document.querySelector('#work-list148 b')"),false);await click("work-close148");
 step="enable and pause";await click("work-enable148");await wait(textIs("work-card148","议题"),step);
 await run("document.querySelectorAll('#work-card148 button')[1].click()");await wait("!"+el("work-paused148")+".disabled&&!"+el("work-card148")+".textContent",step);
 await click("work-paused148");await wait(textIs("work-list148","议题"),step);
 step="edit and view";await run("document.querySelector('#agendas button').click();"+el("title")+".value='改期后的项目';"+el("day")+".value='2034-04-11';"+el("editor")+".requestSubmit()");
 await wait(textIs("work-list148","当前 2034-04-11 · 原定 2034-04-10"),step);assert.equal(await run(textIs("work-list148","fixture")),false);
 step="private lane";await click("switchMode");await wait(el("ordinary")+".hidden&&!"+el("work-list148")+".textContent&&!"+el("switchMode")+".disabled",step);
 assert.equal(await run("fetch('/api/pc-followup',{method:'POST',headers:{'Content-Type':'application/json','X-CSRF-Token':csrf},body:JSON.stringify({action:'diary',mode:'normal'})}).then(r=>r.status)"),409);
 await click("switchMode");await wait("!"+el("ordinary")+".hidden&&!"+el("switchMode")+".disabled&&"+textIs("work-status148","已关闭"),step);
 await click("work-enable148");await wait("!"+el("work-paused148")+".disabled",step);await click("work-paused148");await wait(textIs("work-list148","改期后的项目"),step);
 step="source withdrawal";await run("window.confirm=()=>true;document.querySelectorAll('#agendas button')[2].click()");await wait(textIs("work-list148","没有已暂停") +"&&!"+textIs("agendas","改期后的项目"),step);
 step="logout";await click("logout");await wait(el("workspace")+".hidden&&!"+el("work-list148")+".textContent",step);assert.equal(external,0);assert.equal(exceptions,0);
 console.log(JSON.stringify({pc148:"pass",realPcHttps:true,pinnedEdge:true,manualDiary:true,pause:true,reschedule:true,sourceWithdrawal:true,privateDenied:true,logout:true,external,exceptions,realInference:false}));
}catch(e){console.error("phase",step);throw e;}
finally{
 if(ws){try{await cmd("Browser.close");}catch{}ws.close();}
 if(server&&server.exitCode===null){server.stdin.end("STOP\n");await Promise.race([new Promise(r=>server.once("exit",r)),delay(2200)]);}
 for(const p of kids)if(p.exitCode===null&&p.signalCode===null)p.kill();
 const abs=await realpath(dir);if(path.dirname(abs)!==temp||!path.basename(abs).startsWith("amadeus-work148-"))throw Error("unexpected fixture path");
 await rm(abs,{recursive:true,force:true,maxRetries:15,retryDelay:200});
}
