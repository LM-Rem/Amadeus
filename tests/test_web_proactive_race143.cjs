"use strict";
// Deterministic source/visibility race checks around the actual daily UI action.
const {test}=require("node:test"), assert=require("node:assert/strict"), fs=require("node:fs"),vm=require("node:vm"),path=require("node:path");
const raw=fs.readFileSync(path.join(__dirname,"../clients/live_ui/live.js"),"utf8");
const body=raw.slice(raw.indexOf("  async function proactiveAction("),raw.indexOf("  function tickProactive()"));
const tick=()=>new Promise(r=>setImmediate(r));
function make(){
 const rows=[],calls=[],answers=[],nodes=new Map(),state={session:{},privateMode:false,app:{revision:5},proactiveEnabled:true,proactiveBusy:false,proactiveEpoch:0,proactiveViewEpoch:0};
 function $(id){if(!nodes.has(id))nodes.set(id,{open:true,textContent:"",replaceChildren(){this.textContent="";}});return nodes.get(id);}
 const ctx={$,state,renderProactiveCard(){},renderProactiveControls(){},renderProactiveEntries(a,items){rows.push(items);},showGate(){},
 apiJson:async(_,d)=>{calls.push(d.action);return await new Promise(r=>answers.push(r));}};
 vm.runInNewContext(body+";this.go=proactiveAction;",ctx);
 return {state,rows,calls,answers,$,go:ctx.go};
}
for(const action of ["paused","diary"])test(action+" receives a newer revision: retry that manual list exactly once; never show old rows",async()=>{
 const f=make();if(action==="diary")f.state.proactiveEnabled=false;
 const p=f.go(action);f.state.app={revision:6};f.answers.shift()({enabled:action==="paused",entries:["stale"]});await tick();
 assert.deepEqual(f.rows,[]);assert.deepEqual(f.calls,[action,action]);f.answers.shift()({enabled:action==="paused",entries:["fresh"]});
 await p;assert.deepEqual(f.rows,[["fresh"]]);
});
test("when data changes twice stop; no recursive or background follow-up",async()=>{
 const f=make(),p=f.go("paused");f.state.app.revision++;f.answers.shift()({enabled:true,entries:["stale"]});await tick();
 f.state.app.revision++;f.answers.shift()({enabled:true,entries:["obsolete too"]});await p;
 assert.deepEqual(f.rows,[]);assert.deepEqual(f.calls,["paused","paused"]);assert.match(f.$("proactive-status").textContent,/重新点击/);assert.equal(f.state.proactiveBusy,false);
});
test("ordinary paused results never survive dialog close/reopen, private mode, or owner change",async()=>{
 for(const block of ["view","private","owner"]){
   const f=make(),p=f.go("paused");f.state.app.revision++;
   if(block==="view")f.state.proactiveViewEpoch++;
   if(block==="private"){f.state.privateMode=true;f.state.proactiveEpoch++;}
   if(block==="owner"){f.state.session={};f.state.proactiveEpoch++;}
   f.answers.shift()({enabled:true,entries:["hidden"]});await p;assert.deepEqual(f.rows,[]);assert.equal(f.calls.filter(x=>x==="paused").length,1);
 }
});
