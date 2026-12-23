/** Real independent-PC TLS, actual native media & Cubism, local deterministic inference fixture. */
import assert from 'node:assert/strict';
import {spawn} from 'node:child_process';
import {X509Certificate,createHash,randomUUID} from 'node:crypto';
import {readFile,mkdtemp,realpath,rm,access} from 'node:fs/promises';
import os from 'node:os';import path from 'node:path';import {fileURLToPath} from 'node:url';
const cwd=path.resolve(path.dirname(fileURLToPath(import.meta.url)),'../..'),temp=await realpath(os.tmpdir());
const dir=await mkdtemp(path.join(temp,'amadeus-pc133-edge-')),profile=path.join(dir,'edge'),delay=ms=>new Promise(r=>setTimeout(r,ms));
const env=Object.fromEntries(Object.entries(process.env).filter(([k])=>/^(PATH|PATHEXT|SystemRoot|WINDIR|TEMP|TMP|COMSPEC|LOCALAPPDATA|ProgramFiles\(x86\)|ProgramFiles|NUMBER_OF_PROCESSORS|PROCESSOR_ARCHITECTURE)$/i.test(k)));
const kids=[];function start(exe,args){const c=spawn(exe,args,{cwd,env:{...env,PYTHONNOUSERSITE:'1',PYTHONDONTWRITEBYTECODE:'1'},windowsHide:true,stdio:['pipe','pipe','pipe']});kids.push(c);return c;}
async function until(fn,what,ms=18000){const end=Date.now()+ms;while(Date.now()<end){if(await fn())return;await delay(55);}throw Error(what);}
let ws,id=0,pending=new Map(),sid=null,external=0,exceptions=0,requests=[],step='start',ex=[],errors=[];
function cmd(method,params={},sessionId){return new Promise((ok,bad)=>{const n=++id,t=setTimeout(()=>{pending.delete(n);bad(Error(method))},12000);
 pending.set(n,m=>{clearTimeout(t);m.error?bad(Error(m.error.message)):ok(m.result);});ws.send(JSON.stringify({id:n,method,params,sessionId}));});}
async function run(expression,s){const r=await cmd('Runtime.evaluate',{expression,awaitPromise:true,returnByValue:true},s);
 if(r.exceptionDetails)throw Error(r.exceptionDetails.exception?.description||r.exceptionDetails.text);return r.result.value;}
const $=id=>'document.getElementById('+JSON.stringify(id)+')';
async function click(id){const q=await run('(()=>{let e='+$(id)+';e.scrollIntoView({block:"center"});let r=e.getBoundingClientRect();return{x:r.x+r.width/2,y:r.y+r.height/2}})()');
 for(const type of ['mousePressed','mouseReleased'])await cmd('Input.dispatchMouseEvent',{type,button:'left',clickCount:1,...q});}
const wait=(f,n)=>until(()=>run(f),n);
let server,stderr='';
try{
 const password='pc133-'+randomUUID();let banner='';server=start('python',['-B','-X','utf8','-m','research.clients.pc133_fixture',...process.argv.slice(2).filter(k=>['--speech139','--call146'].includes(k))]);
 server.stdout.on('data',b=>banner+=b);server.stderr.on('data',b=>stderr+=b);server.stdin.write(password+'\n');
 await until(()=>{if(server.exitCode!==null)throw Error(stderr);return banner.includes('\n')},'server');
 const info=JSON.parse(banner.trim()),origin=new URL(info.origin).origin,cert=new X509Certificate(info.leaf);
 assert.equal(info.synthetic,true);assert(cert.checkIP('127.0.0.1'));
 const spki=createHash('sha256').update(cert.publicKey.export({type:'spki',format:'der'})).digest('base64');
 let edge;for(const p of [process.env['ProgramFiles(x86)'],process.env.ProgramFiles].filter(Boolean)){const f=path.join(p,'Microsoft/Edge/Application/msedge.exe');try{await access(f);edge=f;break;}catch{}}
 assert(edge);const browser=start(edge,['--user-data-dir='+profile,'--remote-debugging-port=0','--headless=new','--no-first-run','--no-default-browser-check','--disable-sync','--mute-audio','--disable-extensions','--disable-background-networking','--disable-component-update','--no-proxy-server','--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1','--ignore-certificate-errors-spki-list='+spki,'--use-fake-device-for-media-stream','--use-fake-ui-for-media-stream','--use-angle=swiftshader','--enable-unsafe-swiftshader','--window-size=1280,820','about:blank']);browser.stderr.resume();browser.stdout.resume();
 let url;await until(async()=>{try{const port=(await readFile(path.join(profile,'DevToolsActivePort'),'utf8')).split(/\r?\n/)[0];url=(await (await fetch('http://127.0.0.1:'+port+'/json/list')).json()).find(t=>t.url==='about:blank').webSocketDebuggerUrl;return !!url;}catch{return false}},'tab');
 ws=new WebSocket(url);await new Promise((ok,bad)=>{ws.onopen=ok;ws.onerror=bad;});
 ws.onmessage=e=>{const m=JSON.parse(e.data);if(m.id){const cb=pending.get(m.id);if(cb){pending.delete(m.id);cb(m);}return;}
 if(m.method==='Target.attachedToTarget'&&m.params.targetInfo.type==='iframe'){sid=m.params.sessionId;for(const d of ['Runtime','Network'])cmd(d+'.enable',{},sid).catch(()=>{});}
 if(m.method==='Runtime.exceptionThrown'){exceptions++;ex.push(m.params.exceptionDetails.exception?.description||m.params.exceptionDetails.text);}
 if(m.method==='Network.responseReceived'&&m.params.response.status>=400)errors.push([new URL(m.params.response.url).pathname,m.params.response.status]);
 if(m.method==='Network.requestWillBeSent'){const r=m.params.request,u=new URL(r.url);if(/^https?:$/.test(u.protocol)&&u.origin!==origin)external++;if(u.pathname==='/api/pc-dialogue/speak'&&r.method==='POST')requests.push(JSON.parse(r.postData));}};
 for(const k of ['Page','Runtime','Network','DOM'])await cmd(k+'.enable');
 await cmd('Target.setAutoAttach',{autoAttach:true,flatten:true,waitForDebuggerOnStart:false});await cmd('Page.navigate',{url:origin+'/'});
 step='login';await wait('!!'+$('password')+'&&'+$('notice')+'.textContent.includes("请登录")',step);
 assert.equal(await run("fetch('/pc-stage-frame').then(r=>r.status)"),401);
 await run($('password')+'.value='+JSON.stringify(password)+';'+$('login')+'.requestSubmit()');
 await wait($('model')+'.value==="synthetic-pc:133"',step);
 assert.equal(await run($('pc-auto133')+'.checked'),false);
 if(process.argv.includes('--call146')){
   // This test measures the audio path, not pixels. Render the same private Core in a
   // smaller real canvas to keep headless software GL from starving the audio callback.
   await run("new MutationObserver(()=>{const f=document.querySelector('#pc-stage133 iframe');if(f){f.width='272';f.height='288';}}).observe(document.getElementById('pc-stage133'),{childList:true})");
 }
 step='explicit local role';const role=path.join(cwd,'assets','live2d','私人角色.av86');await access(role);
 const root=(await cmd('DOM.getDocument')).root;
 const {nodeId}=await cmd('DOM.querySelector',{nodeId:root.nodeId,selector:'#pc-pack133'});
 await cmd('DOM.setFileInputFiles',{nodeId,files:[role]});await click('pc-open133');
 await until(()=>sid&&run("document.body?.dataset.ready==='true'",sid),step,30000);
 await wait($('pc-stage-note133')+'.textContent.includes("已就绪")',step);
 await run("document.querySelector('#pc-stage133 iframe').contentWindow.postMessage({type:'avatar86-control',action:'diagnostics',value:true},'*')");
 const diag=()=>run("JSON.parse(document.body.dataset.performance121||'null')",sid);
 const ask=async text=>{await run($('prompt')+'.value='+JSON.stringify(text)+';'+$('chatForm')+'.requestSubmit()');};
 if(process.argv.includes('--call146')){
 step='pc146';await (await import('./pc146_checks.mjs')).verify146({run,click,wait,until,delay,cmd,diag,ask,el:$,requests,phase:s=>{step="pc146 "+s;console.error(step);}});assert.equal(external,0);assert.equal(exceptions,0);
 }else if(process.argv.includes('--speech139')){
 step='pc139';await (await import('./pc139_checks.mjs')).check139({run,click,wait,until,delay,cmd,diag,ask,el:$,requests});
 assert.equal(external,0);assert.equal(exceptions,0);
 }else{
 step='model pose';await ask('合成第一个回答');let peak=0,delta=0;
 await until(async()=>{const d=await diag();if(!d)return false;delta=Math.max(delta,d.motionDelta||0);return d.face==='shy'&&d.faceReadback>.85&&d.motion==='random1'&&delta>.005;},step);
 assert.equal(requests.length,0);await click('pc-read133');step='play both';
 await wait($('pc-sub-ja133')+'.textContent==="一つ目よ。"&&'+$('pc-sub-zh133')+'.textContent.includes("第一段")',step);
 await until(async()=>{const d=await diag();peak=Math.max(peak,d?.jaw||0);return peak>.15&&d.face==='shy';},'PCM jaw');
 await wait($('pc-sub-ja133')+'.textContent==="二つ目よ。"',step);
 await wait($('pc-speech-note133')+'.textContent.includes("朗读完成")',step);assert.deepEqual(requests.map(r=>r.index),[0,1]);
 await until(async()=>{const d=await diag();return d?.face==='neutral'&&d.jaw===0;},'natural rest');
 step='interrupt';await click('pc-auto133');await ask('合成自动语音');
 await wait($('pc-sub-ja133')+'.textContent==="一つ目よ。"',step);
 await cmd('Input.dispatchKeyEvent',{type:'keyDown',key:'Escape',code:'Escape',windowsVirtualKeyCode:27});await cmd('Input.dispatchKeyEvent',{type:'keyUp',key:'Escape',code:'Escape',windowsVirtualKeyCode:27});
 await wait($('pc-audio133')+'.paused&&!'+$('pc-sub-ja133')+'.textContent',step);
 await until(async()=>{const d=await diag();return d?.face==='neutral'&&d.jaw===0;},step);await delay(2250);assert.deepEqual(requests.map(r=>r.index),[0,1,0]);
 step='private';await ask('合成模式切换');await wait('!'+$('pc-audio133')+'.paused',step);
 await run($('switchMode')+'.click()');await wait($('ordinary')+'.hidden&&!document.querySelector("#pc-stage133 iframe")&&'+$('pc-audio133')+'.paused&&!'+$('pc-auto133')+'.checked',step);await delay(2200);
 assert.deepEqual(requests.map(r=>r.index),[0,1,0,0]);
 step='session revoked';await ask('合成私密答复');await wait('!'+$('pc-read133')+'.disabled&&'+$('privateLog')+'.textContent.includes("合成私密答复")',step);
 await click('pc-read133');await wait('!'+$('pc-audio133')+'.paused',step);
 await run('api("logout",{})');await run('poll()');await wait($('workspace')+'.hidden&&'+$('pc-audio133')+'.paused&&!'+$('privateLog')+'.textContent&&!'+$('pc-sub-ja133')+'.textContent',step);
 assert.equal(await run("fetch('/pc-stage-frame').then(r=>r.status)"),401);await delay(2200);assert.deepEqual(requests.map(r=>r.index),[0,1,0,0,0]);
 assert.equal(exceptions,0);assert.equal(external,0);console.log(JSON.stringify({pc133:true,actualIndependentHttps:true,localPinnedCore:true,ordered:[0,1],face:'shy',motion:'random1',motionDelta:delta,pcmJawPeak:peak,esc:true,privateReset:true,revocation:true,external,exceptions,realInference:false}));
}
} catch(e){console.error('phase',step,'errors',errors,'exceptions',ex,'server',stderr.slice(-450));
 if(ws)try{console.error('status',await run("['notice','chatNotice','pc-stage-note133','pc-speech-note133'].map(id=>document.getElementById(id)?.textContent)"));}catch{}
 throw e;
} finally {
 if(ws){try{await cmd('Browser.close')}catch{}ws.close();}
 if(server&&server.exitCode===null){server.stdin.end('STOP\n');await Promise.race([new Promise(r=>server.once('exit',r)),delay(2500)]);}
 for(const c of kids)if(c.exitCode===null)c.kill();
 const owned=await realpath(dir);if(path.dirname(owned)===temp&&path.basename(owned).startsWith('amadeus-pc133-edge-'))await rm(owned,{recursive:true,force:true,maxRetries:16,retryDelay:250});
}
