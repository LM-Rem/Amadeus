"use strict";
// Actual PC component, controlled out-of-order async server replies; no browser or external dependency.
const test=require("node:test"),assert=require("node:assert/strict"),fs=require("node:fs"),vm=require("node:vm"),path=require("node:path");
const src=fs.readFileSync(path.resolve(__dirname,"../clients/replica116/pc_followup148.js"),"utf8"),turn=()=>new Promise(r=>setImmediate(r));
function fixture(){
 class Node{constructor(){this.children=[];this.text="";}set textContent(v){this.text=v;this.children=[];}get textContent(){return this.text+this.children.map(x=>x.textContent).join("");}append(...a){this.children.push(...a);}replaceChildren(...a){this.text="";this.children=[...a];}}
 const nodes=new Map(),el=k=>{if(!nodes.has(k))nodes.set(k,new Node());return nodes.get(k);},
 requests=[],doc={getElementById:el,createElement:()=>new Node()},ctx={window:{},document:doc};let owner="session-one";
 vm.runInNewContext(src,ctx);
 const ui=ctx.window.AmadeusPCWork148.mount({scope:()=>owner,api:(path,data)=>new Promise(ok=>{assert.equal(path,"pc-followup");requests.push({data,ok});})});
 function reply(action,value){const i=requests.findIndex(x=>x.data.action===action);assert.notEqual(i,-1,action);requests.splice(i,1)[0].ok(value);}
 const row=t=>({title:t,current_date:"2031-01-02",original_date:"2031-01-01",id:"test",op_id:"test"});
 return {ui,el,requests,reply,row,owner:v=>{owner=v;}};
}
test("manual diary: hide old revision before replacement; late old result never resurrects it",async()=>{
 const f=fixture(),list=f.el("work-list148");f.el("work-diary148").onclick();f.reply("status",{enabled:false,reason:"off"});await turn();
 const obsolete=f.requests.splice(0)[0];assert.equal(obsolete.data.action,"diary");
 f.ui.changed();assert.equal(list.textContent,"");f.reply("status",{enabled:false,reason:"off"});await turn();
 f.reply("diary",{entries:[f.row("current")]});await turn();assert.match(list.textContent,/current/);
 obsolete.ok({entries:[f.row("withdrawn")]});await turn();assert.doesNotMatch(list.textContent,/withdrawn/);assert.match(list.textContent,/current/);
});
test("a hidden/expired/private session cannot repaint its previous claim",async()=>{
 for(const kind of ["hidden","new-owner","private"]){
  const f=fixture(),card=f.el("work-card148");f.ui.tick();f.reply("status",{enabled:true});await turn();
  if(kind==="hidden"){f.owner(null);f.ui.suspend();}else if(kind==="new-owner"){f.ui.reset();f.owner("session-two");}else{f.ui.reset();f.owner(null);}
  f.reply("next",{enabled:true,reason:"card",card:{...f.row("ordinary secret"),token:"old-claim"}});await turn();
  assert.equal(card.textContent,"");
 }
});
test("closing a manual list before slow response does not restore its titles",async()=>{
 const f=fixture();f.el("work-diary148").onclick();f.reply("status",{enabled:false,reason:"off"});await turn();
 const old=f.requests.splice(0)[0];f.el("work-close148").onclick();f.reply("status",{enabled:false,reason:"off"});
 old.ok({entries:[f.row("old-title")]});await turn();assert.equal(f.el("work-list148").textContent,"");
});
