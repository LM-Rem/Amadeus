"use strict";
const {test}=require('node:test'),assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm'),path=require('node:path');
const src=fs.readFileSync(path.resolve(__dirname,'../clients/replica116/pc_stage133.js'),'utf8');
const tick=()=>new Promise(r=>setImmediate(r));
function make(){
 const nodes=new Map(),events={}, timers=new Map(),apiLog=[],wavLog=[],pending={};
 function el(id){if(nodes.has(id))return nodes.get(id);
  const n={id,value:'',files:[],disabled:false,textContent:'',paused:true,duration:2,handlers:{},setAttribute(){},replaceChildren(...a){if(a[0]?.value)this.value=a[0].value},
   removeAttribute(){this.src='';},load(){},pause(){this.paused=true;this.emit('pause')},play(){this.paused=false;this.currentSrc=this.src;return Promise.resolve()},
   addEventListener(k,f){(this.handlers[k]??=new Set()).add(f)},removeEventListener(k,f){this.handlers[k]?.delete(f)},emit(k){for(const f of this.handlers[k]||[])f();}};nodes.set(id,n);return n;}
 const doc={hidden:false,getElementById:el,addEventListener(k,f){events['doc:'+k]=f;},createElement(n){return el(n)}};
 const win={addEventListener(k,f){events['win:'+k]=f;}};
 let active={owner:'fixture',csrf:'synthetic',mode:'ordinary'},data={status:'done',mode:'ordinary',parts:[{ja:'一つ。',zh:'第一段。'},{ja:'二つ。',zh:'第二段。'}],motion:'none',face:'shy'},td=0;
 const context={window:win,document:doc,Option:class{constructor(v){this.value=v;}},requestAnimationFrame:()=>1,cancelAnimationFrame(){},AbortController,URL:{createObjectURL(){return 'blob:synthetic'},revokeObjectURL(){}},setTimeout(fn,ms){const id=++td;timers.set(id,{fn,ms});return id},clearTimeout(id){timers.delete(id)}};
 vm.runInNewContext(src,context);
 const stage=win.AmadeusPCStage133.mount({scope:()=>active,api:async(r,p)=>{apiLog.push(r);if(r.endsWith('show')&&pending.show)await pending.show;return data;},wav:async p=>{wavLog.push(p.index);if(pending.wav)await pending.wav;return{};}});
 stage.configure({device_id:'fixture',pc_voices:['F1']});const offer=()=>stage.offered('op1','ordinary',stage.token);
 return {stage,offer,el,apiLog,wavLog,pending,timers,data,doc,events};
}
test('Esc cancels late metadata, and cannot re-enable an old answer',async()=>{
 const f=make();let release;f.pending.show=new Promise(r=>release=r);const work=f.offer();
 f.stage.cancel();release();await work;assert.equal(f.el('pc-read133').disabled,true);assert.deepEqual(f.wavLog,[]);
});
test('while synthesis is pending, cleanup does not start stale sound',async()=>{
 const f=make();await f.offer();let release;f.pending.wav=new Promise(r=>release=r);
 f.el('pc-read133').onclick();await tick();assert.deepEqual(f.wavLog,[0]);f.stage.reset('',true);release();await tick();
 assert(f.el('pc-audio133').paused);assert.equal(f.el('pc-sub-ja133').textContent,'');assert.equal(f.el('pc-auto133').checked,false);
});
test('watch suppresses same-owner stopped turn, preserving saved answer outside the player',async()=>{
 const f=make();await f.offer();f.el('pc-read133').onclick();await tick();f.el('pc-audio133').emit('playing');assert.equal(f.el('pc-sub-ja133').textContent,'一つ。');
 f.data.voice_stopped=true;await f.stage.watch();await tick();assert(f.el('pc-audio133').paused);assert.deepEqual(f.wavLog,[0]);assert.equal(f.el('pc-sub-ja133').textContent,'');await f.offer();assert(f.el('pc-read133').disabled);
});
test('stalled browser play and missing ended each expire without submitting next sentence',async()=>{
 for(const started of [false,true]){
  const f=make();await f.offer();f.el('pc-read133').onclick();await tick();if(started)f.el('pc-audio133').emit('playing');
  const watchdog=[...f.timers.values()].find(t=>t.ms===(started?6500:6000));assert.ok(watchdog);watchdog.fn();await tick();
  assert(f.el('pc-audio133').paused);assert.deepEqual(f.wavLog,[0]);assert(f.apiLog.includes('pc-dialogue/stop'));
 }
});

function ahead139(f,on){const v=f.el('pc-ahead139');v.checked=on;v.onchange({target:v});}
test('#139: load first, prefetch only on actual playing; repeated playing never duplicates a request',async()=>{
 const f=make();ahead139(f,true);await f.offer();f.el('pc-read133').onclick();await tick();
 const a=f.el('pc-audio133');assert.deepEqual(f.wavLog,[0]);a.emit('playing');a.emit('playing');await tick();
 assert.deepEqual(f.wavLog,[0,1]);assert.equal(f.el('pc-sub-ja133').textContent,'一つ。');
 a.emit('ended');await tick();a.emit('playing');assert.equal(f.el('pc-sub-ja133').textContent,'二つ。');assert.deepEqual(f.wavLog,[0,1]);f.stage.cancel();
});
test('#139: turning lookahead off while checking permission delays the second request until actual handoff',async()=>{
 const f=make();ahead139(f,true);await f.offer();f.el('pc-read133').onclick();await tick();const a=f.el('pc-audio133');
 let unlock;f.pending.show=new Promise(r=>unlock=r);a.emit('playing');await tick();ahead139(f,false);unlock();await tick();assert.deepEqual(f.wavLog,[0]);
 a.emit('ended');await tick();a.emit('playing');assert.deepEqual(f.wavLog,[0,1]);f.stage.cancel();
});
test('#139: no retry/old audio if a prefetched response arrives after recording or Esc',async()=>{
 const f=make();ahead139(f,true);await f.offer();f.el('pc-read133').onclick();await tick();const a=f.el('pc-audio133');
 let release;f.pending.wav=new Promise(r=>release=r);a.emit('playing');await tick();assert.deepEqual(f.wavLog,[0,1]);
 f.stage.cancel('new gesture');release();await tick();a.emit('ended');await tick();assert(a.paused);assert.deepEqual(f.wavLog,[0,1]);assert.equal(f.el('pc-sub-ja133').textContent,'');
});
test('#139: a downloaded buffer still needs live permission at promotion',async()=>{
 const f=make();ahead139(f,true);await f.offer();f.el('pc-read133').onclick();await tick();const a=f.el('pc-audio133');a.emit('playing');await tick();
 assert.deepEqual(f.wavLog,[0,1]);f.data.voice_stopped=true;a.emit('ended');await tick();assert(a.paused);assert.equal(f.el('pc-sub-ja133').textContent,'');assert(f.el('pc-read133').disabled);
});
