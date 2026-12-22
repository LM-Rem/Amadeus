import test from "node:test";
import assert from "node:assert/strict";
import {TurnQueue} from "./current_turn_queue91.mjs";

const flush=()=>new Promise(resolve=>setImmediate(resolve));
function fixture(){
  const asked=[],staged=[],discarded=[],states=[],cleared=[];
  const q=new TurnQueue({
    take({ticket,index,signal}){return new Promise((resolve,reject)=>asked.push({ticket,index,signal,resolve,reject}));},
    stage(clip,id){staged.push([id,clip.index]);},discard(clip){discarded.push(clip.audio);},
    clear(reason){cleared.push(reason);},status(name){states.push(name);}
  });
  const begin=(mode="soft",total=3)=>q.begin({ticket:"synthetic-ephemeral-token",mode,total,confirmed:true});
  const deliver=(i,usage="settled",extra={})=>asked[i].resolve({index:asked[i].index,audio:"synthetic-clip-"+i,usage,...extra});
  return {q,asked,staged,discarded,states,cleared,begin,deliver};
}

test("offer is inert; unconfirmed or out-of-bounds plan cannot spend",async()=>{
  const f=fixture();await flush();assert.equal(f.asked.length,0);
  for(const args of [{confirmed:false,total:1},{confirmed:true,total:0},{confirmed:true,total:9}]){
    assert.throws(()=>f.q.begin({ticket:"t",mode:"mock",...args}),/turn_confirmation/);
  }
  await flush();assert.equal(f.asked.length,0);
});
test("first clip is staged before the rest; blocked playback incurs zero prefetch",async()=>{
  const f=fixture();const id=f.begin();await flush();assert.deepEqual(f.asked.map(r=>r.index),[0]);
  f.deliver(0);await flush();assert.deepEqual(f.staged,[[id,0]]);
  f.q.onEnded(id,0);f.q.onPlaying(id+1,0);f.q.onPlaying(id,1);await flush();
  assert.equal(f.asked.length,1);assert.equal(f.discarded.length,0);
  f.q.onPlaying(id,0);await flush();assert.equal(f.asked.length,2);
});
test("at most one clip ahead; duplicate play/ended never replay or fetch twice",async()=>{
  const f=fixture();const id=f.begin();await flush();f.deliver(0);await flush();
  f.q.onPlaying(id,0);f.q.onPlaying(id,0);await flush();f.deliver(1);await flush();
  f.q.onPlaying(id,0);await flush();assert.deepEqual(f.asked.map(r=>r.index),[0,1]);
  assert.deepEqual(f.staged,[[id,0]]);f.q.onEnded(id,0);f.q.onEnded(id,0);
  assert.deepEqual(f.staged,[[id,0],[id,1]]);f.q.onPlaying(id,1);await flush();
  f.q.onEnded(id,1);await flush();assert.equal(f.staged.length,2); // next is slow, no re-fetch
  f.deliver(2);await flush();f.q.onPlaying(id,2);f.q.onEnded(id,2);await flush();
  assert.deepEqual(f.asked.map(r=>r.index),[0,1,2]);
  assert.deepEqual(f.staged.map(s=>s[1]),[0,1,2]);assert.deepEqual(f.states,["finished"]);
});
test("Esc discards the already-playing clip; uncooperative late result never stages",async()=>{
  const f=fixture();const id=f.begin();await flush();f.deliver(0);await flush();
  f.q.onPlaying(id,0);await flush();f.q.stop("escape");assert(f.asked[1].signal.aborted);
  f.deliver(1);await flush();assert.deepEqual(f.staged,[[id,0]]);
  assert.deepEqual(f.discarded,["synthetic-clip-0","synthetic-clip-1"]);
  assert.deepEqual(f.asked.map(r=>r.index),[0,1]);assert.deepEqual(f.states,["escape"]);
});
test("uncertain soft response is neither played nor followed by another request",async()=>{
  for(const usage of ["disputed",null,"unknown"]){
    const f=fixture();const id=f.begin();await flush();f.deliver(0,usage);await flush();
    f.q.onPlaying(id,0);await flush();assert.deepEqual(f.staged,[]);assert.equal(f.asked.length,1);
    assert.deepEqual(f.states,["unconfirmed_segment"]);
  }
});
test("replace session drops buffered next; stale events cannot trigger new grant",async()=>{
  const f=fixture();const first=f.begin("mock");await flush();f.deliver(0);await flush();f.q.onPlaying(first,0);
  await flush();f.deliver(1);await flush();
  const next=f.begin("mock",1);await flush();f.q.onEnded(first,0);f.q.onPlaying(first,1);await flush();
  assert.deepEqual(f.discarded,["synthetic-clip-0","synthetic-clip-1"]);
  f.deliver(2);await flush();assert.deepEqual(f.staged,[[first,0],[next,0]]);
  assert.deepEqual(f.asked.map(r=>r.index),[0,1,0]);f.q.stop("logout");
});
test("network failure stops rather than retrying; revoked before first microtask sends nothing",async()=>{
  const f=fixture();f.begin();f.q.stop("revoked");await flush();assert.equal(f.asked.length,0);
  f.begin();await flush();f.asked[0].reject(Error("unavailable"));await flush();
  assert.deepEqual(f.states,["revoked","request_failed_no_retry"]);assert.equal(f.asked.length,1);
});
