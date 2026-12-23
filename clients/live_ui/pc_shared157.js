/* Independent PC controller. Same shell and style sheet as the daily Web entry.
 * The origin is the PC. No browser storage, provider APIs, remote assets or automatic retries. */
(() => {
  "use strict";
  if (document.body.dataset.pcMode !== "shared") return;
  const $ = id => document.getElementById(id);
  const node = (tag, cls, text) => {
    const n = document.createElement(tag); if (cls) n.className = cls;
    if (text !== undefined) n.textContent = text; return n;
  };
  const show = (id, visible) => { $(id).hidden = !visible; };
  const on = (id, event, fn) => $(id).addEventListener(event, e => {
    if (event === "submit") e.preventDefault();
    Promise.resolve().then(() => fn(e)).catch(report);
  });
  const button = (text, fn, cls = "mini-btn") => {
    const b = node("button", cls, text); b.type = "button"; b.addEventListener("click", () => Promise.resolve().then(fn).catch(report)); return b;
  };
  const empty = text => node("div", "empty-hint", text);
  const ids = (...names) => names.map($);
  const ordinary = () => !!session && mode === "ordinary" && !switching;
  const scope = () => session?.pc_dialogue && !switching ? {owner:session.device_id, csrf:session.csrf, mode} : null;
  let session = null, mode = "ordinary", switching = false, epoch = 0, lane = 0, seen = -1;
  let seq = 0, catalogSeq = 0, versionSeq = 0, syncSeq = 0, active = null, app = null, privateLog = [], privateAt = 0;
  let model = "", voice = "", catalog = [], voices = [], settingsTab = "llm";
  let editing = "", pending = null, paused = false, syncBusy = false, busyPoll = false, media;
  const stale = () => Object.assign(new Error("已忽略过期响应"), {stale:true});
  const notify = (text = "") => {
    const target = $(session ? "dock-notice" : "login-status"); target.textContent = text; target.hidden = !!session && !text;
  };
  const messages = {invalid_login:"口令不正确，请重新输入。", invalid_password:"口令不正确，请重新输入。",
    invalid_csrf:"会话已变化，请重新登录。", local_model_busy:"上一轮还没有释放本机模型，请稍后手动重试。",
    model_offline:"模型已离线；没有改用云端。", private_mode:"此会话已切换为私密模式。",
    mode_changed:"另一页面已切换会话模式。", previous_turn:"同一轮已收到，请勿重复发送。",
    stale_card:"这条建议的来源已变化，请重新查看。", stale_local_context:"依据已变化，请重新查看。"};
  function report(error) { if (!error?.stale) notify(error?.message || "本机请求未完成。"); }
  function checkedRoute(route) {
    if (!/^(?:session|state|login|logout|agenda|delete|history|sync|replica\/status|pc-followup|pc-dialogue\/(?:mode|clear|models|show|start|stop))$/.test(route))
      throw Error("当前电脑副本不支持此操作。");
    return "/api/" + route;
  }
  async function api(route, body) {
    const e=epoch, url=checkedRoute(route), opts={cache:"no-store",credentials:"same-origin",redirect:"error",
      signal:AbortSignal.timeout(body===undefined || route==="pc-dialogue/show" ? 10000 : 30000)};
    if(body!==undefined) Object.assign(opts,{method:"POST",headers:{"Content-Type":"application/json","X-CSRF-Token":session?.csrf || ""},body:JSON.stringify(body)});
    const r=await fetch(url,opts); if(e!==epoch) throw stale();
    const obj=await r.json().catch(()=>({})); if(e!==epoch) throw stale();
    if(r.status===401 || (r.status===403 && obj.error==="invalid_csrf")) {
      clear(); if(route==="session") throw stale();
      throw Error(route==="login" ? "口令或终端名称不正确，请重新输入。" : "会话已失效，请重新登录。");
    }
    if(!r.ok) {
      if((obj.error==="private_mode" || obj.error==="mode_changed") && session && !switching) {
        scrubLane(); void reconcileSession().catch(report);
      }
      throw Error(messages[obj.error] || ("本机请求未完成（"+r.status+"）。"));
    }
    return obj;
  }
  async function wav(packet, signal) {
    const e=epoch, l=lane, sc=scope();
    if(!sc || packet.mode!==sc.mode || signal?.aborted) throw stale();
    const r=await fetch("/api/pc-dialogue/speak",{method:"POST",cache:"no-store",credentials:"same-origin",redirect:"error",
      headers:{"Content-Type":"application/json","X-CSRF-Token":sc.csrf},body:JSON.stringify(packet),
      signal:AbortSignal.any([...(signal?[signal]:[]),AbortSignal.timeout(95000)])});
    if(e!==epoch || l!==lane || signal?.aborted) throw stale();
    if(r.status===401){clear();throw stale();}
    if(!r.ok || (r.headers.get("Content-Type")||"").split(";")[0]!=="audio/wav") throw Error("本机未返回可播放的语音。");
    const b=await r.blob(); if(e!==epoch || l!==lane || signal?.aborted || b.size<44 || b.size>20*1024*1024) throw stale();
    return b;
  }
  function putDraft(text) {
    if(!scope() || !session.pc_asr || typeof text!=="string" || !text.trim()) return false;
    const box=$("chat-input"), value=[box.value.trimEnd(),text.trim()].filter(Boolean).join(" ");
    if(value.length>box.maxLength){notify("合并后的草稿太长，请先缩短输入。");return false;}
    box.value=value;box.dispatchEvent(new Event("input",{bubbles:true}));box.focus();return true;
  }
  media=window.AmadeusPCMedia157?.mount({api,scope,wav,notify,putDraft,getVoice:()=>voice,getAutoSpeak:()=>$("btn-voice-toggle").getAttribute("aria-pressed")==="true"});
  function menu(open) {$("btn-menu").setAttribute("aria-expanded",String(open));show("menu-orbs",open);}
  function dialog(name) {menu(false); const d=$("modal-"+name); if(!d.open) d.showModal();}
  function controls() {
    const chat=!!scope(); $("chat-input").disabled=!chat;
    $("chat-send").disabled=!chat || !model || !!active || !$("chat-input").value.trim();
    $("btn-private").disabled=!session?.pc_dialogue || switching;
    $("btn-private").setAttribute("aria-pressed",String(mode==="private"));
    $("btn-private").classList.toggle("active",mode==="private");show("private-pill",mode==="private");
    $("btn-agenda").disabled=!ordinary();$("status-dot").classList.toggle("busy",!!active);
    $("pc-sync-toggle").disabled=syncBusy || !session?.replica_link || !ordinary();
    $("pc-sync-now").disabled=syncBusy || !session?.replica_link || !ordinary() || paused;
    $("pc-model-refresh").disabled=!session?.pc_dialogue || switching || !!active;
  }
  function resetEditor() {
    editing=""; pending=null; $("agenda-form").reset(); show("agenda-cancel-edit",false);
    $("agenda-save").title="保存日程";
  }
  function clearVersions() {++versionSeq;$("versions-list").replaceChildren();show("agenda-versions",false);}
  function scrubLane() {
    ++lane;++seq;++catalogSeq;++syncSeq;seen=-1;active=null;app=null;privateLog=[];privateAt=0;
    syncBusy=false;paused=false;workReset();clearVersions();resetEditor();$("chat-input").value="";$("history-filter").value="";
    for(const id of ["history-list","agenda-list","pc-sync-status"]) $(id).replaceChildren();
    media?.cancel();notify("");
  }
  function clear() {
    ++epoch;session=null;switching=false;mode="ordinary";scrubLane();media?.reset();
    model=voice="";catalog=[];voices=[];settingsTab="llm";$("set-model").value=$("set-voice").value="";
    for(const id of ["device-list","combo-menu-model","combo-menu-voice","caption-zh","caption-ja","settings-note","pc-status-banner",
      "meta-node","meta-voice","meta-asr","meta-context","dock-notice","login-status"]) $(id).replaceChildren();
    $("password").value="";for(const d of document.querySelectorAll("dialog[open]"))d.close();
    menu(false);show("stage-app",false);show("gate",true);controls();
  }
  function adoptMode(next) {
    scrubLane();mode=next==="private"?"private":"ordinary";
    if(mode==="private" && $("modal-agenda").open) $("modal-agenda").close();
    media?.setMode(mode);controls();renderHistory();settingsMeta();
    if(mode==="private") {$("pc-sync-status").textContent="私密会话不保存、不读取普通记录，也不参与同步。";}
  }
  function begin(s) {
    if(typeof s.device_id!=="string" || !s.device_id || typeof s.csrf!=="string" || !s.csrf) throw Error("本机未返回有效会话。");
    ++epoch;session=s;voices=Array.isArray(s.pc_voices)?s.pc_voices.filter(v=>typeof v==="string"):[];
    voice=voices[0] || "";adoptMode(s.pc_mode);media?.onSession(s);$("password").value="";
    show("gate",false);show("stage-app",true);menu(false);settingsMeta();controls();
  }
  async function reconcileSession() {
    const e=epoch,l=lane,s=await api("session");if(e!==epoch || l!==lane || !session || switching) return;
    if(s.device_id!==session.device_id || s.csrf!==session.csrf) {clear();notify("会话已变化，请重新进入。");return;}
    if((s.pc_mode || "ordinary")!==mode){adoptMode(s.pc_mode); if(ordinary()) await refresh(); await models();}
  }
  const syncLabels={offline:"离线",paused:"已暂停",syncing:"正在合并",connecting:"正在连接",synced:"已同步",error:"需检查配对或同步水位"};
  function renderSync(s) {
    if(!ordinary() || !s) return; paused=s.status==="paused";
    $("pc-sync-status").textContent=(session.replica_link ? syncLabels[s.status] || "状态未知" : "仅本机，未配置配对")+" · 本机待确认 "+(Number.isSafeInteger(s.pending)?s.pending:"—")+" 条";
    $("pc-sync-toggle").textContent=paused?"恢复同步":"暂停同步";controls();
  }
  async function refresh() {
    if(!ordinary())return;const n=++seq,l=lane,order=++syncSeq, data=await api("state");
    if(n!==seq || l!==lane || !ordinary() || !Number.isSafeInteger(data.revision) || data.revision<seen) return;
    const changed=data.revision!==seen;seen=data.revision;app=data;
    if(order===syncSeq)renderSync(data.sync);
    if(changed) {clearVersions();workChanged();}
    if(editing && !data.agenda.some(a=>a.id===editing))resetEditor();
    renderAgenda();renderHistory();
  }
  async function changeSync(action) {
    if(!ordinary() || !session.replica_link || syncBusy) return;
    const l=lane;syncBusy=true;controls();
    try{const s=await api("sync",{action});if(l!==lane)return; ++syncSeq;renderSync(s.sync);await refresh();}
    finally{if(l===lane){syncBusy=false;controls();}}
  }
  function renderHistory() {
    const q=$("history-filter").value.trim().toLowerCase(), all=mode==="private"?privateLog:(app?.messages || []);
    const list=$("history-list"),msgs=all.filter(m=>typeof m.text==="string" && m.text.toLowerCase().includes(q));
    list.replaceChildren(...(msgs.length?msgs.map(m=>{
      const assistant=m.role==="assistant",row=node("div","msg-bubble "+(assistant?"assistant":"user"));
      const [first,...rest]=m.text.split("｜");
      row.append(node("small","",assistant?"AMADEUS":"YOU"),node("p","",assistant && rest.length?rest.join("｜"):m.text));
      if(assistant && rest.length){const ja=node("p","ja-line",first);ja.lang="ja";row.append(ja);}return row;
    }):[empty(mode==="private"?"本次私密会话暂无匹配记录，退出后清除。":"暂无匹配的普通对话记录。")]));
  }
  function listItem(title,meta,actions=[]) {
    const row=node("div","list-item"),main=node("div","list-item-main");main.append(node("strong","",title),node("small","",meta));row.append(main);
    if(actions.length){const box=node("div","list-item-actions");box.append(...actions);row.append(box);} return row;
  }
  function renderAgenda() {
    if(!ordinary())return;const list=$("agenda-list"), rows=[...(app?.agenda || [])].sort((a,b)=>a.date.localeCompare(b.date));
    list.replaceChildren(...(rows.length?rows.map(a=>listItem(a.title,a.date,[
      button("编辑",()=>{if(!ordinary())return;editing=a.id;pending=null;$("agenda-title").value=a.title;$("agenda-date").value=a.date;show("agenda-cancel-edit",true);$("agenda-title").focus();}),
      button("修订历史",()=>history(a.id)),button("删除",async()=>{
        if(!ordinary()||!window.confirm("删除这项日程？重新连接后，对端的这项日程也将撤回。"))return;
        const l=lane;await api("delete",{id:a.id,op_id:crypto.randomUUID()});if(l===lane){await refresh();notify("日程已删除。");}
      },"mini-btn danger")
    ])):[empty("暂无日程，上方可直接添加。")]));
  }
  async function history(id) {
    if(!ordinary())return; const n=++versionSeq,l=lane,h=await api("history",{id});
    if(n!==versionSeq || l!==lane || !ordinary() || !app?.agenda.some(a=>a.id===id))return;
    $("versions-list").replaceChildren(...h.history.map(v=>node("li","",(v.current?"当前":"历史")+" · "+v.date+" · "+v.title+" · "+v.node)));
    show("agenda-versions",true);
  }


  const reasons={off:"跟进已关闭。",ready:"本次会话已开启日程跟进。",quiet:"静默时段，不显示建议。",none:"今天、明天没有可提示的日程。",
    daily_limit:"今天的提示已结束。",card:"一项当前日程建议。",paused_list:"已暂停的日程",diary:"今日有效日程变更"};
  let workSeq=0, workEnabled=false, workView="", workPending=false, workBusy=false;
  function workControls() {
    $("proactive-toggle").disabled=workBusy || !ordinary();
    $("proactive-toggle").setAttribute("aria-pressed",String(workEnabled));
    $("proactive-toggle").textContent=workEnabled?"关闭本次跟进":"开启本次跟进";
    $("proactive-check").disabled=$("proactive-paused").disabled=workBusy || !workEnabled;
    $("proactive-diary").disabled=workBusy || !ordinary();
  }
  function eraseWork() {ids("proactive-card","proactive-entries").forEach(n=>n.replaceChildren());}
  function workReset() {
    ++workSeq;workBusy=workPending=workEnabled=false;workView="";eraseWork();$("proactive-status").textContent=reasons.off;workControls();
  }
  function workChanged() {
    // Invalidate both lists before yielding. A write in flight will refresh again on completion.
    eraseWork();if(workBusy)return; ++workSeq;workPending=false;
    if($("modal-agenda").open && !document.hidden)void workTick();
  }
  const workRequest=(action, extra={})=>api("pc-followup",{action,mode:"normal",...extra});
  function workFailure(){eraseWork();$("proactive-status").textContent="无法核对最新日程，已清除旧结果。";}
  async function workTick() {
    if(!ordinary() || document.hidden || !$("modal-agenda").open || workBusy || workPending)return;
    const w=++workSeq,l=lane;workPending=true;
    const valid=()=>w===workSeq && l===lane && ordinary() && !document.hidden && $("modal-agenda").open;
    try{
      const s=await workRequest("status");if(!valid())return;
      workEnabled=s.enabled===true;if(!workEnabled && workView==="paused")workView="";
      const view=workView;
      const [r,entries]=await Promise.all([workEnabled?workRequest("next"):s,view?workRequest(view):null]);
      if(!valid() || view!==workView)return;
      workEnabled=r.enabled===true;workControls();$("proactive-status").textContent=reasons[r.reason]||"已核对本机来源。";
      const c=r.card, meta=i=>"当前 "+i.current_date+" · 原定 "+i.original_date;
      $("proactive-card").replaceChildren(...(c?[listItem(c.title,meta(c),[
        button("忽略此修订",()=>workMutate("dismiss",{card:c.token})),button("暂停此项",()=>workMutate("pause",{card:c.token}))])]:[]));
      const items=entries?.entries||[];
      $("proactive-entries").replaceChildren(...(!view?[]:items.length?items.map(i=>listItem(i.title,meta(i),
        view==="paused"?[button("恢复跟进",()=>workMutate("resume",{id:i.id,op_id:i.op_id}))]:[])):[empty(view==="paused"?"没有已暂停的日程。":"今天没有仍有效的日程变更。")]));
    }catch{if(valid())workFailure();}
    finally{if(w===workSeq){workPending=false;workControls();}}
  }
  function workChoose(view) {if(workBusy || !ordinary())return;workView=view;workChanged();}
  async function workMutate(action,extra) {
    if(workBusy || !ordinary())return;
    const w=++workSeq,l=lane;workBusy=true;workPending=false;eraseWork();workControls();
    try{
      const result=await workRequest(action,extra);if(w!==workSeq||l!==lane)return;
      workEnabled=result.enabled===true;if(!workEnabled && workView==="paused")workView="";
    }catch{if(w===workSeq)workFailure();}
    finally{if(w===workSeq){workBusy=false;workControls();await workTick();}}
  }
  // Only the names returned by the same-origin, allowlisted local catalog may be sent.
  async function models() {
    if(!session?.pc_dialogue)return;const n=++catalogSeq,l=lane;
    try{
      const r=await api("pc-dialogue/models");if(n!==catalogSeq || l!==lane)return;
      catalog=Array.isArray(r.models)?r.models.filter(v=>typeof v==="string" && v):[];
      if(!catalog.includes(model))model=catalog[0]||"";
    }catch(error){if(n!==catalogSeq || l!==lane)return;catalog=[];model="";throw error;}
    finally{if(n===catalogSeq && l===lane){paintSettings();settingsMeta();controls();}}
  }
  function settingsMeta() {
    if(!session)return;
    $("pc-status-banner").textContent="独立电脑副本 · 本机生成，无需云端在线";
    $("meta-node").textContent=model || "没有可用本机模型";$("meta-voice").textContent=voice||"未启用";
    $("meta-asr").textContent=session.pc_asr?"本机 SenseVoice":"未启用";$("meta-context").textContent=mode==="private"?"私密 · 不保存或同步":"普通 · 本机保存";
    $("device-list").replaceChildren(listItem(session.device_name||"此电脑","当前登录 · 独立电脑副本"));
  }
  function closeCombos(){for(const kind of ["model","voice"]){show("combo-menu-"+kind,false);
    $("combo-btn-"+kind).setAttribute("aria-expanded","false");$("set-"+kind).setAttribute("aria-expanded","false");}}
  function openCombo(kind) {
    const input=$("set-"+kind),list=$("combo-menu-"+kind),open=list.hidden;closeCombos();if(!open)return;
    const values=kind==="model"?catalog:voices;
    list.replaceChildren(...(values.length?values.map(v=>{
      const b=button(v,()=>{input.value=v;closeCombos();input.focus();},"combo-option"+(input.value===v?" selected":""));
      b.setAttribute("role","option");b.setAttribute("aria-selected",String(v===input.value));return b;
    }):[node("div","combo-empty","未发现可用选项。")]));
    show("combo-menu-"+kind,true);input.setAttribute("aria-expanded","true");$("combo-btn-"+kind).setAttribute("aria-expanded","true");
  }
  function paintSettings() {
    closeCombos();const t=settingsTab, local={llm:"本机 Ollama",tts:"本机语音",asr:"本机 SenseVoice"}[t];
    for(const kind of ["llm","tts","asr"]){const btn=$("stab-"+kind);btn.classList.toggle("active",kind===t);btn.setAttribute("aria-selected",String(kind===t));}
    $("set-provider").replaceChildren(new Option(local,"local"));$("set-provider").disabled=true;
    show("set-model-row",t==="llm");show("set-voice-row",t==="tts");
    $("set-model").readOnly=$("set-voice").readOnly=true;$("set-model").value=model;$("set-voice").value=voice;
    for(const id of ["set-url-row","set-key-row","set-vision-row","set-lang-row"])show(id,false);
    show("speech-prefetch-row",t==="tts" && !!voices.length);
    const prefetchHint=$("speech-prefetch-row").querySelector?.("small");
    if(prefetchHint)prefetchHint.textContent="仅在本机合成；开启后最多提前一段。Esc 会停止播放和后续请求。";
    $("set-save").disabled=t==="asr" || (t==="llm" ? !catalog.length : !voices.length);
    $("set-reset-default").disabled=$("set-save").disabled;
    $("settings-note").textContent=t==="llm" ? (catalog.length?"仅显示本机已加载且获准的模型；保存后供本次登录使用。":"未发现已加载的获准模型。请在本机加载后刷新，不会自动下载或切到云端。") :
      t==="tts" ? (voices.length?"仅列出本机入口启用的音色；不会调用云端。":"本机未启用语音合成。") :
      (session?.pc_asr?"本机语音识别已启用；录音与转写均需手动确认。":"此入口未启用本机语音识别。");
  }
  function saveSetting(reset=false) {
    if(!session || active || switching)return;
    if(settingsTab==="llm"){const value=reset?catalog[0]:$("set-model").value;if(!catalog.includes(value))return;model=value;}
    else if(settingsTab==="tts"){const value=reset?voices[0]:$("set-voice").value;if(!voices.includes(value))return;voice=value;}
    else return;
    settingsMeta();paintSettings();controls();media?.refresh?.();$("settings-note").textContent="本次登录的本机设置已更新。";
  }
  async function switchMode() {
    if(!session?.pc_dialogue || switching)return;
    const next=mode==="ordinary"?"private":"ordinary",e=epoch;
    switching=true; scrubLane();controls();
    try {
      const r=await api("pc-dialogue/mode",{mode:next});if(e!==epoch)return;
      switching=false;adoptMode(r.mode);if(ordinary())await refresh();await models();
      if(e===epoch)notify(mode==="private"?"私密会话：只使用本机模型，不读取或同步普通记录。":"已退出私密会话，本页的私密记录已清除。");
    }catch(error){
      if(e===epoch){switching=false;try{await reconcileSession();if(ordinary())await refresh();}catch{}}
      throw error;
    }finally{if(e===epoch){switching=false;controls();}}
  }
  async function sendChat() {
    const text=$("chat-input").value.trim(), m=mode, selected=model;
    if(!scope()||active||!text||!catalog.includes(selected))return;
    const op=crypto.randomUUID(),l=lane,packet={op_id:op,mode:m};
    media?.cancel();active=op;controls();notify("正在使用本机模型…");
    const valid=()=>active===op && l===lane && !!scope() && mode===m;
    try {
      let out=await api("pc-dialogue/start",{...packet,model:selected,text});
      while(valid() && out.status==="running"){await new Promise(resolve=>setTimeout(resolve,300));if(!valid())return;out=await api("pc-dialogue/show",packet);}
      if(!valid())return;
      if(out.status!=="done"){notify(out.error==="stale_input_sources"?"作答期间依据已变化，本轮未保存，请核对后再发。":
        messages[out.error] || (out.status==="cancelled"?"本轮已停止。":"本机模型未生成有效答复。"));return;}
      // Only 'show' supplies canonical bipartite subtitles, face and motion. A receipt is not a new reply.
      if(!Array.isArray(out.parts)){out=await api("pc-dialogue/show",packet);if(!valid()||out.status!=="done")return;}
      if($("chat-input").value.trim()===text)$("chat-input").value="";
      if(m==="private"){
        privateAt=Date.now();privateLog.push({role:"user",text},{role:"assistant",text:typeof out.answer==="string"?out.answer:
          (out.parts||[]).map(p=>p.zh).join("")});privateLog=privateLog.slice(-8);renderHistory();
      } else {await refresh();if(!valid())return;}
      notify(m==="private"?"本轮已完成；私密记录仅在本页临时显示。":"已保存在本机。");
      if(media)await media.onReply({...out,...packet});
      else if(valid() && Array.isArray(out.parts)){
        $("caption-zh").textContent=out.parts.map(p=>p.zh).join("");$("caption-ja").textContent=out.parts.map(p=>p.ja).join("");show("caption-box",true);
      }
    }finally{if(active===op){active=null;controls();}}
  }
  async function stop() {
    const op=active,m=mode,l=lane;media?.cancel();if(!op)return;
    active=null;controls();const r=await api("pc-dialogue/stop",{op_id:op,mode:m});
    if(l===lane && !active)notify(r.status==="done"?"朗读已停止。":"本轮已停止。");
  }
  async function poll() {
    if(!session || switching || document.hidden || busyPoll)return;busyPoll=true;const e=epoch,l=lane;
    try{
      await reconcileSession();if(e!==epoch || l!==lane || switching)return;
      if(!ordinary()){
        if(privateAt && Date.now()-privateAt>=180000) {privateAt=0;privateLog=[];renderHistory();media?.cancel();notify("过期私密内容已从本页清除。");}
        return;
      }
      const order=++syncSeq,n=seq,s=await api("replica/status");
      if(e!==epoch || l!==lane || n!==seq || order!==syncSeq || !ordinary() || !Number.isSafeInteger(s.revision) || s.revision<seen)return;
      if(s.revision!==seen)await refresh();else renderSync(s.sync);void workTick();
    }catch(error){
      if(e===epoch && l===lane && !error?.stale){
        // Unverified originals cannot stay on screen while another window changes/deletes them.
        app=null;privateLog=[];privateAt=0;seen=-1;++seq;++syncSeq;media?.cancel();workChanged();clearVersions();renderAgenda();renderHistory();
        $("pc-sync-status").textContent="本机状态无法核对，旧记录已收起。";notify("未能核对独立电脑服务，请检查本机连接。");
      }
    }finally{busyPoll=false;}
  }
  on("login-form","submit",async()=>{
    if(session || $("login-btn").disabled)return;$("login-btn").disabled=true;
    try{begin(await api("login",{password:$("password").value,device_name:$("device-name").value.trim()||"电脑副本"}));
      if(ordinary())await refresh();await models();}
    finally{$("login-btn").disabled=false;}
  });
  on("btn-logout","click",async()=>{if(!session)return;
    switching=true;scrubLane();media?.reset();try{await api("logout",{});clear();}
    catch(e){switching=false;controls();throw e;}
  });
  on("btn-menu","click",()=>menu($("menu-orbs").hidden));
  on("btn-private","click",()=>{menu(false);return switchMode();});
  on("btn-history","click",()=>{dialog("history");renderHistory();});
  on("btn-agenda","click",async()=>{if(!ordinary())return;dialog("agenda");await refresh();await workTick();});
  on("btn-devices","click",()=>{settingsMeta();dialog("devices");});
  on("btn-settings","click",()=>{paintSettings();settingsMeta();dialog("settings");});
  on("tab-log","click",renderHistory);on("history-filter","input",renderHistory);
  on("pc-sync-toggle","click",()=>changeSync(paused?"resume":"pause"));on("pc-sync-now","click",()=>changeSync("now"));
  on("agenda-cancel-edit","click",resetEditor);on("versions-close","click",clearVersions);
  on("agenda-form","submit",async()=>{
    if(!ordinary() || $("agenda-save").disabled)return;
    const title=$("agenda-title").value.trim(),date=$("agenda-date").value,l=lane;
    if(!title || !date)return;const sig=JSON.stringify([editing,title,date]);
    if(pending?.sig!==sig)pending={sig,op:crypto.randomUUID()};$("agenda-save").disabled=true;
    try{await api("agenda",{...(editing?{id:editing}:{}),title,date,op_id:pending.op});if(l!==lane)return;resetEditor();await refresh();if(l===lane)notify("日程已保存在本机。");}
    finally{$("agenda-save").disabled=false;}
  });
  on("proactive-toggle","click",()=>workMutate(workEnabled?"disable":"enable"));
  on("proactive-check","click",()=>workChoose(""));on("proactive-diary","click",()=>workChoose("diary"));on("proactive-paused","click",()=>workChoose("paused"));
  on("pc-model-refresh","click",models);
  for(const t of ["llm","tts","asr"])on("stab-"+t,"click",()=>{settingsTab=t;paintSettings();});
  for(const k of ["model","voice"]){on("combo-btn-"+k,"click",()=>openCombo(k));on("set-"+k,"click",()=>openCombo(k));
    on("set-"+k,"keydown",e=>{if(e.key==="ArrowDown"){e.preventDefault();if($("combo-menu-"+k).hidden)openCombo(k);$("combo-menu-"+k).querySelector("button")?.focus();}});
  }
  on("settings-form","submit",()=>saveSetting());on("set-reset-default","click",()=>saveSetting(true));
  on("chat-form","submit",sendChat);$("chat-input").addEventListener("input",controls);
  $("chat-input").addEventListener("keydown",e=>{if(e.key==="Enter" && !e.shiftKey && !e.isComposing && e.keyCode!==229){
    e.preventDefault();if(!$("chat-send").disabled)$("chat-form").requestSubmit();}});
  document.addEventListener("click",e=>{
    const closer=e.target.closest?.("[data-close]");if(closer) $(closer.dataset.close)?.close();
    if(!$("hud-menu-wrap").contains(e.target))menu(false);
    if(!e.target.closest?.(".combo-wrap"))closeCombos();
  });
  for(const d of document.querySelectorAll("dialog")){
    d.addEventListener("click",e=>{if(e.target===d)d.close();});
    d.addEventListener("close",()=>{if(d.id==="modal-agenda"){workView="";if(!workBusy){++workSeq;workPending=false;}eraseWork();}closeCombos();});
  }
  window.addEventListener("keydown",e=>{if(e.key==="Escape"){closeCombos();menu(false);if(active){e.preventDefault();void stop().catch(report);}}});
  document.addEventListener("visibilitychange",()=>{
    if(document.hidden){
      if(!workBusy){++workSeq;workPending=false;}eraseWork();
      if(mode==="private"){privateLog=[];privateAt=0;$("chat-input").value="";renderHistory();media?.cancel();if(active)void stop().catch(report);}
    }else void poll();
  });
  window.setInterval(poll,3000);
  window.addEventListener("pagehide",clear);
  window.addEventListener("pageshow",async()=>{if(session)return;try{begin(await api("session"));if(ordinary())await refresh();await models();}catch(e){report(e);}});
  if(!$("device-name").value)$("device-name").value="电脑副本";
  clear();
})();
