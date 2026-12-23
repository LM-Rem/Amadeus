"use strict";
const el = id => document.getElementById(id);
let csrf = "", linked = false, paused = false, editing = null, pending = null, epoch = 0, refreshSeq = 0, revision = -1, polling = false;
let switching=false, dialogue=false, mode="ordinary", generation=0, active=null, lastPrivate=0, modelSeq=0;
let pcOwner="",pcASR=false,pcASRModule=null,pcASRLoading=null;
const pcScope=()=>csrf&&dialogue&&!switching&&pcOwner?{owner:pcOwner,csrf,mode}:null;
async function pcWav(packet,signal){
  const s=pcScope(), gen=epoch;
  if(!s||s.mode!==packet.mode)throw Error("过期响应");
  const r=await fetch("/api/pc-dialogue/speak",{method:"POST",credentials:"same-origin",cache:"no-store",redirect:"error",
    headers:{"Content-Type":"application/json","X-CSRF-Token":s.csrf},body:JSON.stringify(packet),signal:AbortSignal.any([signal,AbortSignal.timeout(95000)])});
  if(epoch!==gen)throw Error("过期响应");
  if(r.status===401){clear();throw Error("请登录本机");}
  if(!r.ok||r.headers.get("Content-Type")?.split(";")[0]!=="audio/wav")throw Error("本机语音不可用");
  const b=await r.blob(); if(b.size<44||b.size>20*1024*1024||epoch!==gen||signal.aborted)throw Error("本轮音频不可用");return b;
}
const pcStage=window.AmadeusPCStage133?.mount({scope:pcScope,api,wav:pcWav});
const pcWork=window.AmadeusPCWork148?.mount({api,scope:()=>csrf&&pcOwner&&!switching&&mode==="ordinary"&&!document.hidden?pcOwner:null});
function asrStopSpeech(){pcStage?.cancel("录音前已停止朗读。");}
function asrDraft(text){
  if(!pcASR||!pcScope()||typeof text!=="string"||!text.trim())return;
  const p=el("prompt"),v=[p.value.trimEnd(),text.trim()].filter(Boolean).join(" ");
  if(v.length>p.maxLength){say("合并草稿超过当前输入长度，请先缩短输入。");return false;}
  p.value=v;p.dispatchEvent(new Event("input",{bubbles:true}));p.focus();return true;
}
async function showASR(){
  if(!pcScope()||!pcASR){pcASRModule?.clear();el("pc-asr134").hidden=true;return;}
  if(!window.AmadeusPCASR134&&!pcASRLoading) {
    pcASRLoading=new Promise((ok,bad)=>{const s=document.createElement("script");s.src="/asr134.js";
      s.onload=ok;s.onerror=()=>{s.remove();bad(Error("语音输入组件未就绪"));};document.head.append(s);});
  }
  try{if(pcASRLoading)await pcASRLoading;}catch{pcASRLoading=null;return;}
  if(!pcScope()||!pcASR||!window.AmadeusPCASR134)return;
  if(!pcASRModule)pcASRModule=window.AmadeusPCASR134.mount({container:el("pc-asr134"),
    getScope:()=>pcASR?pcScope():null,onRecordStart:asrStopSpeech,getPlaybackReference:()=>pcStage?.playbackReference()||{playing:false},putDraft:asrDraft});
  pcASRModule.refresh();
}
const labels = {offline:"离线", paused:"已暂停", syncing:"正在合并", connecting:"正在连接", synced:"已同步", error:"需检查配对或水位"};
function resetEditor() {
  editing = null; pending = null;
  el("editor").reset(); el("save").textContent = "新增日程";
}
function clear() {
  pcWork?.reset();
  pcStage?.reset();pcASRModule?.clear();pcASR=false;pcOwner="";el("pc-asr134").hidden=true;
  wipeChat(); dialogue=false; mode="ordinary"; el("dialogue").hidden=true; el("model").replaceChildren();
  epoch++; refreshSeq++; revision = -1; csrf = ""; linked = false; paused = false;
  resetEditor(); el("password").value = ""; el("notice").textContent = "";
  ["agendas","chats","history","syncstat"].forEach(id => el(id).replaceChildren());
  el("workspace").hidden = true; el("login").hidden = false;
}
async function api(route, body) {
  const gen = epoch, opts = {cache:"no-store", credentials:"same-origin"};
  if (body !== undefined) Object.assign(opts,{method:"POST",headers:{"Content-Type":"application/json","X-CSRF-Token":csrf},body:JSON.stringify(body)});
  if(body===undefined||route==="pc-dialogue/show"||route==="pc-followup")opts.signal=AbortSignal.timeout(6000);
  const resp = await fetch("/api/"+route,opts);
  if (gen !== epoch) throw Error("过期响应");
  if (resp.status === 401) { clear(); throw Error("请登录本机"); }
  if (!resp.ok) {
    const code=(await resp.json().catch(()=>({}))).error;
    const msg={local_model_busy:"上一轮尚未释放本机模型，请稍后手动再发。", mode_changed:"另一页面已切换模式，请刷新。",
      private_mode:"另一页面已进入私密模式。",previous_turn:"同一轮已收到，请勿重复发送。"};
    const err=Error(msg[code]||("请求未完成（"+resp.status+"）")); err.code=code; throw err;
  }
  const obj = await resp.json();
  if (gen !== epoch) throw Error("过期响应"); return obj;
}
function say(s) { el("notice").textContent = s; }
function run(f) { return async ev => { ev?.preventDefault(); try { await f(); } catch(e) { if(e.message!=="过期响应") say(e.message); } }; }
function button(label, f) { const btn=document.createElement("button"); btn.type="button"; btn.textContent=label; btn.addEventListener("click",run(f)); return btn; }
function li(text) { const n=document.createElement("li"); n.textContent=text; return n; }
function session(s) {
  csrf=s.csrf; linked=s.replica_link; el("login").hidden=true; el("workspace").hidden=false;
  el("pause").hidden=!linked; el("password").value=""; say("");
  pcOwner=s.device_id||"";pcASR=s.pc_asr===true;pcStage?.configure(s);dialogue=!!s.pc_dialogue; el("dialogue").hidden=!dialogue; adoptMode(s.pc_mode||"ordinary");
}
function renderSync(sync) {
  paused=sync.status==="paused";
  el("syncstat").textContent=(linked?(labels[sync.status]||"状态未知"):"仅本机，未配置配对")+" · 本机待确认 "+sync.pending+" 条";
  el("pause").textContent=paused?"恢复同步":"暂停同步";
}
async function refresh() {
  if(mode==="private") return;
  const n=++refreshSeq, data=await api("state");
  if(n!==refreshSeq) return;
  if(revision!==data.revision)pcWork?.changed();
  revision=data.revision; renderSync(data.sync);
  if(editing && !data.agenda.some(item=>item.id===editing)) resetEditor();
  el("history").replaceChildren();
  el("agendas").replaceChildren(...data.agenda.map(a=>{
    const n=li(a.date+" · "+a.title+" ");
    n.append(button("编辑",()=>{editing=a.id; pending=null; el("title").value=a.title; el("day").value=a.date; el("save").textContent="保存修改";}),
      button("查看修改",async()=>{const generation=refreshSeq; const h=await api("history",{id:a.id}); if(refreshSeq!==generation) return; el("history").replaceChildren(...h.history.map(v=>li((v.current?"当前":"历史")+" · "+v.date+" · "+v.title+" · "+v.node)));}),
      button("删除",async()=>{if(!confirm("删除日程，重新连接后也会撤回对端的这项日程？")) return; await api("delete",{id:a.id,op_id:crypto.randomUUID()}); if(editing===a.id) resetEditor(); await refresh();}));
    return n;
  }));
  el("chats").replaceChildren(...data.messages.map(m=>li((m.role==="user"?"你":"Amadeus")+"："+m.text)));
}
el("login").onsubmit=run(async()=>{session(await api("login",{password:el("password").value,device_name:"电脑副本"})); await refresh(); if(dialogue) await models();});
el("logout").onclick=run(async()=>{pcWork?.reset();pcStage?.reset("",true);pcASRModule?.clear();await api("logout",{}); clear();});
el("refresh").onclick=run(refresh);
el("cancel").onclick=resetEditor;
el("pause").onclick=run(async()=>{await api("sync",{action:paused?"resume":"pause"}); await refresh();});
el("editor").onsubmit=run(async()=>{
  const title=el("title").value.trim(), date=el("day").value, sig=JSON.stringify([editing,title,date]);
  if(!pending || pending.sig!==sig) pending={sig,op_id:crypto.randomUUID()};
  await api("agenda",{...(editing?{id:editing}:{}),title,date,op_id:pending.op_id});
  resetEditor(); await refresh(); say("已保存在本机。");
});
async function poll() {
  if(!csrf || document.hidden || polling) return;
  polling=true;
  try {
    if(dialogue){
      const seq=generation, who=await api("session");
      if(seq!==generation) return;
      if(who.pc_mode!==mode){adoptMode(who.pc_mode); if(mode==="ordinary") await refresh();}
      await pcStage?.watch();
      if(mode==="private"){
        if(lastPrivate && Date.now()-lastPrivate>=180000){wipeChat(); lastPrivate=0;}
        return;
      }
    }
    const snapshot=await api("replica/status");
    if(snapshot.revision!==revision) await refresh(); else renderSync(snapshot.sync);
    void pcWork?.tick();
  } catch(e) {
    if(csrf && e.message!=="过期响应") {
      pcWork?.suspend();pcStage?.reset();pcASRModule?.clear();revision=-1;
      ["agendas","history","chats"].forEach(id=>el(id).replaceChildren());
      resetEditor(); el("syncstat").textContent="无法核对本机状态，已收起旧记录"; say("请检查本机服务。");
    }
  } finally { polling=false; }
}
setInterval(poll,3000);
document.addEventListener("visibilitychange",()=>{if(document.hidden)pcWork?.suspend();else poll();});
window.addEventListener("pagehide",clear);
window.addEventListener("pageshow",run(async()=>{session(await api("session")); await refresh(); if(dialogue) await models();}));

function controls(){
  el("send").disabled=switching || !el("model").value || !!active; el("prompt").disabled=switching;
  el("interrupt").disabled=!active; el("model").disabled=!!active;
}
function wipeChat(){
  pcStage?.reset();pcASRModule?.clear();
  ++generation; ++modelSeq; active=null; lastPrivate=0;
  el("prompt").value=""; el("privateLog").replaceChildren(); el("chatNotice").textContent=""; controls();
}
function adoptMode(next){
  pcWork?.reset();wipeChat(); ++refreshSeq; mode=next;
  const priv=mode==="private"; el("ordinary").hidden=priv; el("refresh").hidden=priv;
  el("syncstat").hidden=priv; el("pause").hidden=priv||!linked;
  el("switchMode").textContent=priv?"退出并清除私密会话":"进入私密模式";
  el("modeInfo").textContent=priv?"私密：只使用本机模型，不读普通记忆，不保存或同步；退出时清除。":"普通：本机生成，保存到电脑；已配对时会同步普通对话。";
  void showASR();
  if(priv){revision=-1; resetEditor(); ["agendas","chats","history","syncstat"].forEach(id=>el(id).replaceChildren());}
}
async function models(){
  if(!dialogue) return;
  const seq=++modelSeq, old=el("model").value, data=await api("pc-dialogue/models");
  if(seq!==modelSeq) return;
  el("model").replaceChildren(...data.models.map(name=>new Option(name,name)));
  if(data.models.includes(old)) el("model").value=old;
  if(!data.models.length) el("chatNotice").textContent="未发现已加载的获准模型。可先在本机启动该模型，再刷新。不会自动下载或改用云端。";
  controls();
}
el("reloadModels").onclick=run(models);
el("switchMode").onclick=run(async()=>{
  const next=mode==="ordinary"?"private":"ordinary", seq=++generation;
  pcStage?.reset("",true);pcASRModule?.clear();
  pcWork?.reset();switching=true; el("switchMode").disabled=true; el("prompt").value=""; controls();
  try{
    const out=await api("pc-dialogue/mode",{mode:next});
    if(seq!==generation)return;
    adoptMode(out.mode); if(mode==="ordinary") await refresh();
    await models();
  }finally{switching=false; el("switchMode").disabled=false; controls();void showASR();}
});
el("chatForm").onsubmit=run(async()=>{
  const model=el("model").value, text=el("prompt").value.trim(); if(switching||active||!model||!text) return;
  const op=crypto.randomUUID(), m=mode, seq=generation, packet={op_id:op,mode:m};
  pcStage?.cancel("",true);pcASRModule?.prepareTurn();const presentation=pcStage?.token;void showASR();
  active=op; controls(); el("chatNotice").textContent="正在使用本机模型…";
  try{
    let out=await api("pc-dialogue/start",{...packet,model,text});
    while(out.status==="running" && seq===generation && active===op){
      await new Promise(r=>setTimeout(r,350));
      if(seq!==generation||active!==op) return;
      out=await api("pc-dialogue/show",packet);
    }
    if(seq!==generation||active!==op) return;
    if(out.status==="done"){
      if(el("prompt").value.trim()===text) el("prompt").value="";
      if(m==="private"){lastPrivate=Date.now(); el("privateLog").append(li("你："+text),li("Amadeus："+out.answer));
        while(el("privateLog").children.length>8) el("privateLog").firstChild.remove();
      }else{await refresh();}
      if(seq!==generation||active!==op)return;
      void pcStage?.offered(op,m,presentation);
      el("chatNotice").textContent=m==="private"?"私密本轮已完成。":"已保存本机答复。";
    }else{
      el("chatNotice").textContent=out.error==="stale_input_sources"?"作答期间依据发生变化，本次答复未保存。请核对后再发。":
        out.error==="model_offline"?"模型已离线，未切换云端。":out.status==="cancelled"?"已停止。":"本机模型未生成有效答复，本轮未保存。";
    }
  }finally{if(active===op){active=null; controls();}}
});
el("interrupt").onclick=run(async()=>{
  if(!active)return;pcStage?.cancel("已停止。"); const op=active, seq=generation, out=await api("pc-dialogue/stop",{op_id:op,mode});
  if(seq!==generation||active!==op)return;
  if(out.status==="cancelled"){active=null; controls(); el("chatNotice").textContent="已停止，本轮未保存。";}
});
window.addEventListener("keydown",e=>{if(e.key==="Escape"&&active){e.preventDefault();el("interrupt").click();}});
