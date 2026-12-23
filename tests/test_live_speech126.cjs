// Compiles the actual daily UI controller with a deterministic native-audio/fetch test harness.
const {test}=require("node:test"), assert=require("node:assert/strict"), vm=require("node:vm");
const {readFileSync}=require("node:fs"), {join}=require("node:path");
const source=readFileSync(join(__dirname,"../clients/live_ui/live.js"),"utf8");
function section(a,b){const start=source.indexOf(a),end=source.indexOf(b,start);assert(start>=0&&end>start);return source.slice(start,end);}
const block=section("  function stopPlayback(","  function renderSegments(")+section("  function resetSpeechPrefetch(","  function revokeTurnBlobs(");
const flush=()=>new Promise(r=>setImmediate(r));
function harness(){
 const listeners=new Map(), events=[], nodes={}, $=id=>nodes[id]||=( {textContent:"",hidden:false,addEventListener(){},querySelectorAll:()=>[]});
 const audio={currentSrc:"",paused:true,src:"",addEventListener(k,f){if(!listeners.has(k))listeners.set(k,new Set);listeners.get(k).add(f)},
  removeEventListener(k,f){listeners.get(k)?.delete(f)},emit(k){for(const f of [...(listeners.get(k)||[])])f()},
  play(){this.paused=false;this.currentSrc=this.src;events.push(["load",this.src]);return this.blocked?Promise.reject(Object.assign(new Error("blocked"),{name:"NotAllowedError"})):Promise.resolve()}};
 const parts=[0,1,2].map(n=>({ja:"文"+n,zh:"段"+n,used:false,blobUrl:null}));
 const state={parts,session:{},turn:"turn-a",playRun:0,recState:"idle",speechPrefetch:false,privateMode:false,autoFace:false};
 const calls=[],checks=[],pending=[],notices=[];let seq=0,allow=true;
 const api=(path,body,{signal})=>new Promise((res,rej)=>{calls.push({path,index:body.index,signal});
  pending.push({i:body.index,submit:()=>res({blob:async()=>({type:"audio/wav",size:64})}),fail:rej});
  signal.addEventListener("abort",()=>rej(new DOMException("aborted","AbortError")),{once:true});});
 const context={state,audio,$,CONSENT:"send-reviewed-japanese-segment-once",api,
  apiJson:async(path)=>{checks.push(path);return {status:"done",parts:allow?parts.map(x=>({...x,used:true})):[]}},
  AbortController,DOMException,URL:{createObjectURL:()=>"blob:test"+(++seq)}, ensureAudioGraph(){},setStatus(){},
  clearAudio(){if(state.audioDone)state.audioDone();audio.src="";audio.paused=true}, renderSegments(){},releasePerformanceAfter(){},
  clearPerformance(){},showGate(){},notify:x=>notices.push(x),document:{hidden:false}};
 vm.createContext(context);vm.runInContext(block,context);
 return {state,audio,calls,checks,pending,notices,play:xs=>context.playRange(xs),stop:context.stopPlayback,
  disable:context.resetSpeechPrefetch,deny(){allow=false},async good(){pending.shift().submit();await flush()},async end(){audio.emit("ended");await flush()},
  async start(){audio.emit("playing");await flush()}};
}
test("new lookahead needs real playing event; at most one network request and one native voice",async()=>{
 const x=harness();x.state.speechPrefetch=true;const done=x.play([0,1,2]);
 await x.good();assert.deepEqual(x.calls.map(v=>v.index),[0]);await x.start();assert.deepEqual(x.calls.map(v=>v.index),[0,1]);
 await x.good();assert.deepEqual(x.calls.map(v=>v.index),[0,1]);await x.end();assert.equal(x.checks.length,1);
 await x.start();assert.deepEqual(x.calls.map(v=>v.index),[0,1,2]);await x.good();await x.end();await x.start();await x.end();await done;
 assert.equal(x.checks.length,2);assert(!x.state.playing);
});
test("blocked first playback must not take next paid slot",async()=>{
 const x=harness();x.state.speechPrefetch=true;x.audio.blocked=true;const p=x.play([0,1]);await x.good();await p;
 assert.equal(x.calls.length,1);assert(!x.state.playing);assert(x.notices[0].includes("浏览器"));
});
test("abort while ahead in flight: no late playback, implicit retry, or duplicate manual submission",async()=>{
 const x=harness();x.state.speechPrefetch=true;const p=x.play([0,1,2]);await x.good();await x.start();x.stop();await p;
 assert(x.calls[1].signal.aborted);await x.play([1]);assert.equal(x.calls.length,2);assert(x.audio.paused);
 const local=x.play([0]);await flush();await x.start();await x.end();await local;assert.equal(x.calls.length,2);assert.equal(x.checks.length,1);
});
test("paid outcome unknown stays consumed; explicitly refused voice_busy can be manually retried",async()=>{
 for(const [err,safe] of [[new Error("network"),false],[Object.assign(new Error("voice_busy"),{status:429}),true]]){
  const x=harness(),p=x.play([0]);x.pending.shift().fail(err);await p;
  const retry=x.play([0]);await flush();assert.equal(x.calls.length,safe?2:1);x.stop();await retry;
 }
});
test("suppression between ready and promotion; no extra synthetic call",async()=>{
 const x=harness();x.state.speechPrefetch=true;const p=x.play([0,1,2]);await x.good();await x.start();await x.good();
 x.deny();await x.end();await p;assert.equal(x.checks.length,1);assert.equal(x.calls.length,2);assert(x.audio.paused);
});
test("disabling prefetch preserves submitted next but blocks any following until previous ended",async()=>{
 const x=harness();x.state.speechPrefetch=true;const p=x.play([0,1,2]);await x.good();await x.start();x.disable();await x.good();await x.end();
 await x.start();assert.equal(x.calls.length,2);await x.end();assert.equal(x.calls.length,3);await x.good();await x.start();await x.end();await p;
});
