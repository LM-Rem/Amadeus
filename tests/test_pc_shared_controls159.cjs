"use strict";
// Deterministic PC control tests; no socket, models, runtime data, browser storage or media.
const test=require("node:test"),assert=require("node:assert/strict"),fs=require("node:fs"),path=require("node:path"),vm=require("node:vm");
const ui=path.join(__dirname,"../clients/live_ui"),source=fs.readFileSync(path.join(ui,"pc_shared157.js"),"utf8");
class El {
  constructor(tag="div",id=""){Object.assign(this,{tag,id,children:[],events:{},attrs:{},hidden:false,disabled:false,open:false,value:"",maxLength:2000,dataset:{},_text:"",className:""});
    this.classList={toggle:()=>{},add:()=>{}};}
  get textContent(){return this._text+this.children.map(x=>x.textContent||"").join("");}
  set textContent(v){this.children=[];this._text=String(v);}
  setAttribute(k,v){this.attrs[k]=v;} getAttribute(k){return this.attrs[k]??null;}
  addEventListener(type,cb){(this.events[type]??=[]).push(cb);}
  dispatchEvent(e){if(!e.target)Object.assign(e,{target:this});for(const cb of this.events[e.type]||[])cb(e);return true;}
  fire(type,data={}){this.dispatchEvent({type,preventDefault(){},...data});}
  append(...rows){this.children.push(...rows);} replaceChildren(...rows){this.children=rows;this._text="";}
  showModal(){this.open=true;} close(){this.open=false;this.fire("close");}
  focus(){} contains(x){return x===this || this.children.some(c=>c.contains?.(x));} reset(){} closest(){return null;}
}
const wait=async(pred,msg="等待条件超时")=>{for(let i=0;i<80;++i){if(pred())return;await new Promise(r=>setTimeout(r,3));}assert.ok(pred(),msg);};
const defer=()=>{let done;const p=new Promise(ok=>{done=ok});return {p,done};};
function fixture(){
  const els=new Map(),text=fs.readFileSync(path.join(ui,"index.html"),"utf8");
  for(const m of text.matchAll(/<(\w+)[^>]*\sid="([\w-]+)"[^>]*>/g)){
    const el=new El(m[1],m[2]);el.hidden=/\shidden(?:\s|>)/.test(m[0]);els.set(el.id,el);
  }
  for(const id of ["pc-sync-status","pc-sync-now","pc-sync-toggle","pc-model-refresh"])els.set(id,new El("button",id));
  const $=id=>{assert.ok(els.has(id),"missing DOM ID "+id);return els.get(id);};
  const document=new El("document");document.body=new El("body");document.body.dataset.pcMode="shared";document.hidden=false;
  document.createElement=tag=>new El(tag);document.getElementById=$; document.querySelectorAll=q=>[...els.values()].filter(e=>e.tag==="dialog"&&(q!=="dialog[open]"||e.open));
  const win=new El("window"),service={ordinary:true,modelNames:["gemma-local","second-local"],linked:true,paused:false,revision:1,agenda:[],messages:[],signed:true};
  const calls=[],media=[],hooks={},intervals=[];let mediaOpts,uid=0;
  win.setInterval=f=>{intervals.push(f);return 1;};win.confirm=()=>true;
  win.AmadeusPCMedia157={mount:opts=>{mediaOpts=opts;return Object.fromEntries(["reset","setMode","cancel","refresh","onSession","onReply"].map(k=>[k,(arg)=>media.push([k,arg])]))}};
  const auth=()=>({device_id:"fixture-owner",device_name:"fixture",csrf:"test-token",replica_link:service.linked,pc_dialogue:true,pc_voices:["F1","kurisu"],pc_asr:false,pc_mode:service.ordinary?"ordinary":"private"});
  const sync=()=>({pending:0,status:service.paused?"paused":"synced"});
  function answer(route,body){
    switch(route){
      case "login":service.signed=true;return auth();
      case "session":return auth();
      case "logout":service.signed=false;return {};
      case "replica/status":return {revision:service.revision,sync:sync()};
      case "state":return {revision:service.revision,agenda:service.agenda,messages:service.messages,sync:sync()};
      case "sync":service.paused=body.action==="pause";return {sync:sync()};
      case "pc-dialogue/models":return {models:service.modelNames};
      case "pc-dialogue/mode":service.ordinary=body.mode==="ordinary";return {mode:body.mode};
      case "pc-dialogue/stop":return {status:"cancelled"};
      case "pc-dialogue/start":return {status:"done",mode:body.mode};
      case "pc-dialogue/show":return {status:"done",mode:body.mode,face:"smile1",motion:"none",parts:[{zh:"合成回答",ja:"テスト"}],answer:"テスト｜合成回答"};
      case "pc-followup":return {enabled:false,reason:"off",entries:[]};
      default:throw Error("unexpected fixture route "+route);
    }
  }
  const fetch=async(url,opts)=>{
    assert.ok(url.startsWith("/api/"));assert.equal(opts.credentials,"same-origin");assert.equal(opts.redirect,"error");
    const route=url.slice(5),body=opts.body?JSON.parse(opts.body):undefined;calls.push({route,body,opts});
    if(!service.signed && route!=="login")return {status:401,ok:false,json:async()=>({error:"unauthenticated"})};
    const res=hooks[route]?await hooks[route](body):answer(route,body);
    return {status:200,ok:true,json:async()=>res};
  };
  vm.runInNewContext(source,{window:win,document,fetch,crypto:{randomUUID:()=>"uuid-"+(++uid)},AbortSignal,Option:class extends El{constructor(s,v){super("option");this.value=v;this.textContent=s}},setTimeout,
    Event:class{constructor(type){this.type=type;}},console},{filename:"pc_shared157.js"});
  const login=async()=>{win.fire("pageshow");await wait(()=>!$("stage-app").hidden && $("set-model").value==="gemma-local");};
  return {$,win,service,calls,hooks,media,login,intervals,opts:()=>mediaOpts};
}
test("shared settings, foreground sync buttons and ordinary history use PC routes only",async()=>{
  const f=fixture();f.service.messages=[{role:"assistant",text:"テスト｜已同步的正文"}];await f.login();
  assert.equal(f.intervals.length,1);assert.match(f.$("history-list").textContent,/已同步的正文/);
  f.$("btn-settings").fire("click");await wait(()=>f.$("modal-settings").open);
  f.$("combo-btn-model").fire("click");await wait(()=>f.$("combo-menu-model").children.length===2);
  f.$("combo-menu-model").children[1].fire("click");await wait(()=>f.$("set-model").value==="second-local");
  f.$("settings-form").fire("submit");await wait(()=>f.$("meta-node").textContent==="second-local");
  f.$("stab-tts").fire("click");await wait(()=>!f.$("set-voice-row").hidden);
  f.$("combo-btn-voice").fire("click");await wait(()=>f.$("combo-menu-voice").children.length===2);
  f.$("combo-menu-voice").children[1].fire("click");await wait(()=>f.$("set-voice").value==="kurisu");
  f.$("settings-form").fire("submit");await wait(()=>f.opts().getVoice()==="kurisu");
  f.$("pc-sync-toggle").fire("click");await wait(()=>f.$("pc-sync-toggle").textContent==="恢复同步");
  assert.equal(f.$("pc-sync-now").disabled,true);
  f.$("pc-sync-toggle").fire("click");await wait(()=>f.$("pc-sync-toggle").textContent==="暂停同步");
  f.$("pc-sync-now").fire("click");await wait(()=>f.calls.filter(c=>c.route==="sync").length===3);
  assert.deepEqual(f.calls.filter(c=>c.route==="sync").map(c=>c.body.action),["pause","resume","now"]);
  for(const c of f.calls.filter(c=>c.body))assert.equal(c.opts.headers["X-CSRF-Token"],"test-token");
});
test("slow ordinary response cannot reinsert records after entering private mode; private history clears on exit",async()=>{
  const f=fixture();f.service.messages=[{role:"user",text:"普通历史"}];await f.login();
  const delayed=defer();f.hooks.state=()=>delayed.p;f.$("btn-agenda").fire("click");
  await wait(()=>f.calls.filter(c=>c.route==="state").length===2);f.$("btn-private").fire("click");
  await wait(()=>!f.$("private-pill").hidden);delayed.done({revision:20,messages:[{role:"user",text:"迟到的普通记录"}],agenda:[],sync:{}});
  await Promise.resolve();assert.doesNotMatch(f.$("history-list").textContent,/普通历史|迟到的普通记录/);
  f.$("chat-input").value="一次私密输入";f.$("chat-input").fire("input");f.$("chat-form").fire("submit");
  await wait(()=>f.media.some(c=>c[0]==="onReply"));assert.match(f.$("history-list").textContent,/一次私密输入/);
  delete f.hooks.state;f.$("btn-private").fire("click");await wait(()=>f.$("history-list").textContent.includes("普通历史"));
  assert.doesNotMatch(f.$("history-list").textContent,/合成回答|私密输入/);
});
test("Esc wins against late successful generation; no stale reply or automatic retry",async()=>{
  const f=fixture();await f.login();const d=defer();f.hooks["pc-dialogue/start"]=()=>d.p;
  f.$("chat-input").value="fixture";f.$("chat-input").fire("input");f.$("chat-form").fire("submit");await wait(()=>f.calls.some(c=>c.route==="pc-dialogue/start"));
  f.win.fire("keydown",{key:"Escape"});await wait(()=>f.calls.some(c=>c.route==="pc-dialogue/stop"));
  const start=f.calls.find(c=>c.route==="pc-dialogue/start");assert.deepEqual(f.calls.find(c=>c.route==="pc-dialogue/stop").body,{mode:"ordinary",op_id:start.body.op_id});
  d.done({status:"done",mode:"ordinary",parts:[{ja:"旧",zh:"旧"}]});await new Promise(r=>setTimeout(r,15));
  assert.equal(f.media.filter(([k])=>k==="onReply").length,0);assert.equal(f.calls.filter(c=>c.route==="pc-dialogue/start").length,1);
});
test("expired session clears ordinary history, selectors and media on foreground poll",async()=>{
  const f=fixture();f.service.messages=[{role:"user",text:"ordinary fixture"}];await f.login();
  f.service.signed=false;await f.intervals[0]();assert.equal(f.$("stage-app").hidden,true);
  assert.equal(f.$("set-model").value,"");assert.equal(f.$("history-list").textContent,"");assert.equal(f.opts().scope(),null);
});


test("delayed revisions do not reopen after a newer list and stale sync progress never replaces it",async()=>{
  const f=fixture();f.service.agenda=[{id:"item",title:"原安排",date:"2026-12-25"}];await f.login();
  const h=defer();f.hooks.history=()=>h.p;
  f.$("agenda-list").children[0].children[1].children[1].fire("click");await wait(()=>f.calls.some(c=>c.route==="history"));
  f.service.revision=2;f.service.agenda=[];await f.intervals[0]();h.done({history:[{current:true,title:"已撤回",date:"2026-12-25"}]});
  await new Promise(r=>setTimeout(r,15));assert.equal(f.$("agenda-versions").hidden,true);assert.doesNotMatch(f.$("agenda-list").textContent,/原安排/);
  f.hooks["replica/status"]=async()=>({revision:1,sync:{status:"paused",pending:36}});await f.intervals[0]();
  assert.doesNotMatch(f.$("pc-sync-status").textContent,/已暂停|36/);
});
test("user retry of an uncertain agenda save reuses its operation; no automatic retry",async()=>{
  const f=fixture();await f.login();let n=0;
  f.hooks.agenda=async body=>{if(++n===1)throw Error("offline fixture");f.service.agenda=[{id:body.op_id,title:body.title,date:body.date}];++f.service.revision;return {};};
  f.$("agenda-title").value="合成安排";f.$("agenda-date").value="2026-12-26";f.$("agenda-form").fire("submit");
  await wait(()=>f.$("dock-notice").textContent.includes("offline fixture"));assert.equal(n,1);
  f.$("agenda-form").fire("submit");await wait(()=>f.$("agenda-list").textContent.includes("合成安排"));
  const [a,b]=f.calls.filter(c=>c.route==="agenda");assert.deepEqual(a.body,b.body);assert.deepEqual(Object.keys(a.body).sort(),["date","op_id","title"]);
});
test("work diary uses only the local normal lane; late diary is cleared on hiding or switching to private",async()=>{
  const f=fixture();await f.login();const d=defer();f.hooks["pc-followup"]=body=>body.action==="diary"?d.p:{enabled:false,reason:"off",entries:[]};
  f.$("btn-agenda").fire("click");await wait(()=>f.calls.some(c=>c.route==="pc-followup"));
  f.$("proactive-diary").fire("click");await wait(()=>f.calls.some(c=>c.body?.action==="diary"));
  f.$("btn-private").fire("click");await wait(()=>!f.$("private-pill").hidden);
  d.done({entries:[{title:"不应显示的日程",current_date:"2026-12-26",original_date:"2026-12-25"}]});
  await new Promise(r=>setTimeout(r,15));assert.equal(f.$("proactive-entries").textContent,"");assert.equal(f.$("modal-agenda").open,false);
  for(const c of f.calls.filter(c=>c.route==="pc-followup"))assert.equal(c.body.mode,"normal");
});

