"use strict";
const {test}=require("node:test"), assert=require("node:assert/strict"), fs=require("node:fs"), path=require("node:path"), vm=require("node:vm");
const tick=()=>new Promise(r=>setImmediate(r));
function fixture(opts={}) {
 const nodes=new Map(), msgs=[], calls=[], synth=[], notices=[],frames=[],timers=new Map();let id=0,rid=0;
 const named=(k,v)=>{nodes.set(k,v);return v;};
 const hub=o=>Object.assign(o,{ev:{},addEventListener(k,fn){(this.ev[k]??=new Set()).add(fn);},removeEventListener(k,fn){this.ev[k]?.delete(fn);},emit(k,data){for(const f of this.ev[k]||[])f(data||{target:this});}});
 function elem(tag="div"){
   const cls=new Set(),a={},n=hub({tag,dataset:{},value:"",textContent:"",checked:false,paused:true,duration:2,hidden:false,files:[],children:[],
    classList:{add:k=>cls.add(k),toggle(k,on){if(on)cls.add(k);else cls.delete(k);}},setAttribute(k,v){a[k]=v;},getAttribute:k=>a[k],
    removeAttribute(k){delete this[k];},contains(x){return x===this||this.children.some(c=>c.contains?.(x));},
    append(...cs){for(const c of cs){c.parentElement=this;this.children.push(c);}},replaceChildren(...cs){this.children=[];this.append(...cs);},
    insertBefore(c){this.append(c);},querySelectorAll(){return [];},querySelector(){return null;},
    click(){if(!this.disabled){this.onclick?.({target:this});this.emit("click");}},remove(){this.removed=true;},load(){},
    pause(){this.paused=true;this.emit("pause");},play(){this.currentSrc=this.src;this.paused=false;return Promise.resolve();},
    showModal(){this.open=true;},close(){this.open=false;this.emit("close");}});
   Object.defineProperty(n,"id",{set(k){this.name=k;named(k,this);},get(){return this.name;}});
   if(tag==="iframe"){n.contentWindow={postMessage:(packet,origin)=>msgs.push([packet,origin])};frames.push(n);}
   n.ownerDocument=doc;return n;
 }
 const el=k=>nodes.get(k)||named(k,elem());
 const doc=hub({hidden:false,getElementById:el,createElement:elem});doc.body=elem("body");
 const win=hub({innerWidth:1440,innerHeight:900,crypto:require("node:crypto").webcrypto});el("btn-voice-toggle").parentElement=elem();el("a-clear-cache").parentElement=elem();el("a-clear-cache").disabled=true;el("a-clear-cache").setAttribute("aria-label","unavailable");if(opts.db)win.indexedDB=opts.db;
 el("voice-toggle-icon").querySelector=()=>elem("use");el("zoom-range").value="100";el("auto-face").checked=true;
 const ctx=hub({document:doc, window:win, ArrayBuffer,TextEncoder,AbortController,Event,Option:class{constructor(v){this.value=v;}},
  setTimeout(fn,ms){const idx=++id;timers.set(idx,{fn,ms});return idx;},clearTimeout(idx){timers.delete(idx);},
  requestAnimationFrame(){return ++rid;},cancelAnimationFrame(){},URL:{createObjectURL(){return "blob:syn";},revokeObjectURL(){}},
  isSecureContext:true,navigator:{mediaDevices:{getUserMedia(){throw Error("physical microphone forbidden");}}},
  fetch(){throw Error("unsolicited HTTP forbidden");}});
 vm.createContext(ctx);
 for(const src of ["clients/replica116/pc_stage133.js","clients/replica116/asr134.js","clients/live_ui/pc_shared_media157.js"]){
   vm.runInContext(fs.readFileSync(path.join(__dirname,"..",src),"utf8"),ctx);
   if(ctx.AmadeusPCASR134)win.AmadeusPCASR134=ctx.AmadeusPCASR134;
 }
 const scope={csrf:"synthetic",owner:"fixture",mode:"ordinary"}, info={device_id:"fixture",device_name:"test-browser",pc_voices:["F1","kurisu"],pc_asr:true};
 let data={op_id:"o",mode:"ordinary",status:"done",parts:[{ja:"一。",zh:"一。"},{ja:"二。",zh:"二。"}],face:"shy2",motion:"random5"};
 let blocked=null;
 const app=win.AmadeusPCMedia157.mount({scope:()=>scope,api:async(name,args)=>{calls.push([name,args]);if(blocked)await blocked;return data;},
   wav:async(p,signal)=>{synth.push([p,signal]);return {};},putDraft(){throw Error("unsolicited draft insertion");},
   getVoice:()=>"kurisu",notify:s=>notices.push(s)});
 app.onSession(info);
 return {el,app,doc,win,scope,info,data,msgs,calls,synth,notices,frames,timers,hold:p=>blocked=p};
}
test("shared caption/voice: no automatic start, selected PC voice; prefetch only when actually playing; source revocation stops audio",async()=>{
 const f=fixture();assert.equal(f.el("btn-voice-toggle").getAttribute("aria-pressed"),"false");
 await f.app.onReply(f.data);assert.equal(f.el("caption-zh").textContent,"一。二。");assert.equal(f.el("caption-ja").hidden,true);
 f.el("btn-lang").click();assert.equal(f.el("caption-ja").hidden,false);assert.equal(f.synth.length,0);
 const ahead=f.el("speech-prefetch-optin");ahead.checked=true;ahead.onchange({target:ahead});
 f.el("pc-read-turn").click();await tick();assert.deepEqual(f.synth.map(([p])=>[p.index,p.voice]),[[0,"kurisu"]]);
 const a=f.el("live-audio");a.emit("playing");await tick();assert.deepEqual(f.synth.map(([p])=>p.index),[0,1]);
 assert.equal(f.el("caption-zh").textContent,"一。");
 f.data.voice_stopped=true;await f.app.watch();assert(a.paused);assert(f.el("caption-box").hidden);assert(f.synth[1][1].aborted);
 assert(f.calls.every(([r])=>r==="pc-dialogue/show"||r==="pc-dialogue/stop"));
});
test("explicit automatic voice starts next turn; Esc aborts and clears bilingual caption and buffered audio",async()=>{
 const f=fixture();f.el("btn-voice-toggle").click();assert.equal(f.el("btn-voice-toggle").getAttribute("aria-pressed"),"true");
 await f.app.onReply(f.data);await tick();assert.equal(f.synth.length,1);f.win.emit("keydown",{key:"Escape",preventDefault(){}});
 assert(f.el("live-audio").paused);assert(f.synth[0][1].aborted);assert.equal(f.el("caption-zh").textContent,"");
 f.app.reset();assert.equal(f.el("btn-voice-toggle").getAttribute("aria-pressed"),"false");
});
test("role chooser uses PC sandbox, only its null-origin ready may enable controls; no role upload; private switch tears down frame",async()=>{
 const f=fixture();f.el("stage-prompt").click();const frame=f.frames[0];assert(frame);
 assert.equal(frame.src,"/pc-stage-frame");assert.equal(frame.getAttribute("sandbox"),"allow-scripts");
 const ready=(origin,source)=>f.win.emit("message",{origin,source,data:{type:"avatar86-state",state:"ready"}});
 ready("https://wrong.invalid",frame.contentWindow);ready("null",{});assert.equal(f.el("a-controls").hidden,true);
 ready("null",frame.contentWindow);assert.equal(f.el("a-controls").hidden,false);
 await f.app.onReply(f.data);
 assert(f.msgs.some(([p])=>p.action==="face"&&p.value==="shy2"));assert(f.msgs.some(([p])=>p.action==="motion"&&p.value.name==="random5"));
 f.scope.mode="private";f.app.setMode("private");assert(frame.removed);assert(f.el("caption-box").hidden);
 assert.equal(f.el("stage-prompt").hidden,false);assert(f.calls.every(([r])=>r==="pc-dialogue/show"));
});
test("local speech review dialog opens without fetching or recording; revoked capability closes it; stale turn cannot refill captions",async()=>{
 const f=fixture();f.el("btn-mic").click();assert(f.el("pc-asr-dialog").open);assert(!f.el("pc-asr-host").hidden);
 assert.equal(f.calls.length,0);f.app.onSession({...f.info,pc_asr:false});assert(f.el("btn-mic").disabled);
 assert(!f.el("pc-asr-dialog").open);let release;f.hold(new Promise(r=>release=r));const p=f.app.onReply(f.data);
 f.app.cancel();release();await p;assert(f.el("caption-box").hidden);assert(!f.synth.length);
});

function memoryIDB(){
 const values=new Map(),calls=[],name="amadeus-private-pc-role-v1";let exists=false;
 return {values,calls,async databases(){return exists?[{name}]:[];},open(){
   const req={};setImmediate(()=>{req.result={createObjectStore(){exists=true;},close(){},transaction(){
     const tx={};let stop=false;tx.abort=()=>{stop=true;tx.onabort?.();};
     tx.objectStore=()=>({get(key){const r={};setImmediate(()=>{if(!stop){r.result=values.get(key);r.onsuccess?.();tx.oncomplete?.();}});return r;},
       put(value,key){setImmediate(()=>{if(!stop){values.set(key,value);calls.push("put");tx.oncomplete?.();}});},
       delete(key){setImmediate(()=>{if(!stop){values.delete(key);calls.push("delete");tx.oncomplete?.();}});}});
     return tx;}};
     if(!exists)req.onupgradeneeded?.();req.onsuccess?.();});return req;
 }};
}
test("role caching is opt-in, waits for this frame to verify, restores only for ordinary login and supports explicit erasure",async()=>{
 const db=memoryIDB(),f=fixture({db});await tick();assert(!db.values.size);assert.equal(f.frames.length,0);
 const choose=async()=>{
   f.el("pc-remember-role").click();const picker=f.el("pc-remember-file");picker.files=[{name:"model.av86",size:171,arrayBuffer:async()=>new ArrayBuffer(171)}];
   await picker.onchange();return f.frames.at(-1);
 };
 const state=(frame,state)=>f.win.emit("message",{origin:"null",source:frame.contentWindow,data:{type:"avatar86-state",state}});
 let frame=await choose();state(frame,"selection");state(frame,"ready");await tick();assert.equal(db.values.size,0);
 frame=await choose();assert.equal(db.values.size,0);state(frame,"ready");await tick();await tick();
 for(let i=0;i<50&&!db.values.size;i++)await new Promise(r=>setTimeout(r,4));
 assert.equal([...db.values.values()][0].byteLength,171);assert(!db.values.has("fixture"));assert.deepEqual(db.calls,["put"]);
 f.app.reset();f.info.device_id=f.scope.owner="new-login";f.scope.csrf="new-credential";const count=f.frames.length;f.scope.mode="private";f.app.onSession(f.info);await tick();
 assert.equal(f.frames.length,count);assert(f.el("pc-remember-role").hidden);assert(f.el("a-clear-cache").disabled);
 f.scope.mode="ordinary";f.app.setMode("ordinary");await tick();await tick();await tick();
 for(let i=0;i<50&&f.frames.length===count;i++)await new Promise(r=>setTimeout(r,4));
 assert.equal(f.frames.length,count+1);state(f.frames.at(-1),"boot");assert(f.msgs.some(([p])=>p.type==="avatar86-pack"));
 const clear=f.el("a-clear-cache");assert.equal(clear.disabled,false);assert.equal(clear.getAttribute("aria-disabled"),"false");
 assert.notEqual(clear.getAttribute("aria-label"),"unavailable");clear.click();
 for(let i=0;i<50&&db.values.size;i++)await new Promise(r=>setTimeout(r,4));assert.equal(db.values.size,0);assert.deepEqual(db.calls,["put","delete"]);
});
