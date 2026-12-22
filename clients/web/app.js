/* W1: the server owns session, revision and receipts. Nothing is stored in the browser. */
(() => {
  "use strict";
  const $ = id => document.getElementById(id);
  const ui = {session:null, epoch:0, revision:-1, state:null, view:"chat", edit:null,
    pending:null, writing:false, connected:false, refresh:null, deviceRead:0, devicesKey:null,
    syncError:"", signing:false, deviceAction:false, confirmResolver:null, replica:null, replicaBusy:false, versionId:null, historyRead:0};
  const errors = {
    invalid_credentials:"密码不正确，请重试。", unauthorized:"请重新登录。", login_failed:"密码不正确，请重试。",
    invalid_device_name:"设备名称不能为空，最多 64 个字符。", rate_limited:"登录尝试过于频繁，请稍后重试。",
    invalid_text:"消息需为 1 至 2,000 个字符。", invalid_title:"日程名称需为 1 至 120 个字符且不换行。",
    invalid_date:"请输入有效日期。",invalid_id:"记录编号无效，请同步后重试。",
    not_found:"记录已不存在，请同步查看。",op_conflict:"操作号已用于不同内容，请核对最新记录。",
    invalid_op_id:"操作号无效，请重新发起。",invalid_payload:"输入格式不正确，请重新检查。",
    csrf:"会话校验失败，请刷新页面重新连接。",forbidden:"本次操作未获允许，请重新连接。",
    invalid_password:"密码格式不正确。",invalid_session:"会话已失效，请重新登录。"
  };
  const pendingConflict = "上次写入尚未核对，请先重试或放弃重试。";
  class Failure extends Error {constructor(status,code){super(code);this.status=status;this.code=code;}}
  async function api(action, method="GET", data, session, signal, deadline=9000) {
    const ctl=new AbortController(), timer=setTimeout(()=>ctl.abort(),deadline);
    const headers={Accept:"application/json"};const cancel=()=>ctl.abort();
    if(signal?.aborted)cancel();else signal?.addEventListener("abort",cancel,{once:true});
    if(method==="POST"){headers["Content-Type"]="application/json"; if(session) headers["X-CSRF-Token"]=session.csrf;}
    try {
      const response=await fetch("/api/"+action,{method,headers,body:method==="POST"?JSON.stringify(data):undefined,
        credentials:"same-origin",cache:"no-store",redirect:"error",signal:ctl.signal});
      let result;try{result=await response.json();}catch{throw new Failure(response.ok?0:response.status,"bad_response");}
      if(!response.ok) throw new Failure(response.status,typeof result?.error==="string"?result.error:"http_error");
      return result;
    } catch(err){if(err instanceof Failure)throw err;throw new Failure(0,"network");}
    finally{clearTimeout(timer);signal?.removeEventListener("abort",cancel);}
  }
  function describe(err,login=false) {
    if(err?.status===401) return login?"密码不正确或登录已失效。":"会话已失效，请重新登录。";
    if(err?.status===409)return "操作号已用于不同内容，请先同步并核对记录。";
    if(err?.status===429)return "尝试过于频繁，请稍后再试。";
    if(err?.code==="bad_response")return "服务返回了无法识别的内容，请检查服务版本。";
    if(!err?.status)return "暂时联系不到当前节点。确认网络和服务后重试。";
    if(err.status===403)return "当前请求未通过会话校验，请刷新页面后重试。";
    return errors[err.code] || (err.status>=500?"服务暂时无法完成操作。":"操作未成功，请同步后核对。");
  }
  const el=(tag,text,cls)=>{const node=document.createElement(tag);if(text!==undefined)node.textContent=text;if(cls)node.className=cls;return node;};
  function empty(target,mark,title,copy){const box=el("div",undefined,"empty");box.append(el("span",mark,"empty-mark"),el("strong",title),el("p",copy));target.replaceChildren(box);}
  const feedback=text=>{$("feedback").textContent=text;};
  const isCurrent=e=>e===ui.epoch;
  function sessionOk(s){return ["local","pc","cloud"].includes(s?.node)&&typeof s.csrf==="string"&&s.csrf.length>0&&typeof s.device_id==="string"&&typeof s.device_name==="string";}
  // Search only the visible projection of this session. Keep an id for navigation, never a second transcript.
  const findKey=text=>text.normalize("NFKC").toLowerCase().trim();
  let activeFindId=null;
  function clearFind(){
    activeFindId=null;$("find-text").value="";$("find-status").textContent="";
    $("find-prev").disabled=$("find-next").disabled=true;
    $("messages").querySelector(".find-hit")?.classList.remove("find-hit");
    $("chat-finder").hidden=true;$("find-toggle").setAttribute("aria-expanded","false");
  }
  function paintFind(step=0,jump=false){
    if($("chat-finder").hidden||!ui.session)return;
    const log=$("messages"), key=findKey($("find-text").value), hits=[];
    if(key)for(const [index,msg] of (ui.state?.messages??[]).entries()){
      if(findKey(msg.text).includes(key))hits.push(index);
    }
    const prev=log.querySelector(".find-hit");if(prev)prev.classList.remove("find-hit");
    const rows=ui.state?.messages??[];
    let pos=hits.findIndex(i=>rows[i].id===activeFindId);
    // Start at the most recent mention; subsequent buttons follow the order of the transcript.
    if(pos<0)pos=hits.length-1;
    else if(step)pos=(pos+step+hits.length)%hits.length;
    const i=hits[pos],selected=rows[i],article=log.children[i];
    activeFindId=selected?.id??null;
    $("find-prev").disabled=$("find-next").disabled=hits.length<2;
    $("find-status").textContent=!key?"":!selected?"当前对话没有匹配。":
      "第 "+(pos+1)+" / "+hits.length+" 条 · "+(selected.role==="user"?"你":"Amadeus");
    if(article){article.classList.add("find-hit");
      if(jump){const row=article.getBoundingClientRect(),box=log.getBoundingClientRect();
        if(row.top<box.top||row.bottom>box.bottom)log.scrollTop+=row.top-box.top-6;}
    }
  }
  $("find-toggle").addEventListener("click",()=>{
    if(!$("chat-finder").hidden){clearFind();return;}
    if(!ui.session||!ui.connected)return;
    $("chat-finder").hidden=false;$("find-toggle").setAttribute("aria-expanded","true");$("find-text").focus();
  });
  $("find-text").addEventListener("input",()=>{activeFindId=null;paintFind(0,true);});
  $("find-text").addEventListener("keydown",ev=>{if(ev.key==="Enter"&&!ev.isComposing){
    ev.preventDefault();paintFind(ev.shiftKey?-1:1,true);}
  });
  $("find-prev").addEventListener("click",()=>paintFind(-1,true));
  $("find-next").addEventListener("click",()=>paintFind(1,true));
  function setSync(text,connected){
    $("memory-jump").hidden=!connected||location.protocol!=="https:"||location.hostname!=="127.0.0.1"||ui.session?.unified_preview!==true||ui.session.memory_sources!==true;
    $("find-toggle").disabled=!connected;if(!connected&&!$("chat-finder").hidden)clearFind();
    ui.connected=connected;$("sync-badge").dataset.off=String(!connected);
    if($("sync-text").textContent!==text)$("sync-text").textContent=text;
    lockReplica();
  }
  function checkTime(){$("last-sync").textContent=new Intl.DateTimeFormat("zh-CN",{hour:"2-digit",minute:"2-digit",second:"2-digit",hour12:false}).format(new Date());}
  function lockControls(){
    const held=Boolean(ui.pending)||ui.writing, uncertain=Boolean(ui.pending)&&!ui.writing;
    $("pending-box").hidden=!uncertain;$("pending-count").textContent=String(Number(Boolean(ui.pending))+Number(Boolean(compute.task)));
    for(const f of [$("chat-form"),$("agenda-form")])for(const c of f.elements)c.disabled=held;
    $("agenda-new").disabled=held;
    for(const b of $("agenda-list").querySelectorAll("button"))b.disabled=held&&!b.dataset.key.startsWith("history:");
    lockCompute();
    for(const b of $("device-list").querySelectorAll("button"))b.disabled=ui.deviceAction;
    $("logout").disabled=ui.deviceAction;$("sync-now").disabled=!ui.session;
    $("chat-text").setAttribute("aria-busy",String(ui.writing));
  }
  function finishConfirm(answer){const resolve=ui.confirmResolver;ui.confirmResolver=null;if(resolve)resolve(answer);}
  function confirmAction(title,detail){
    if(ui.confirmResolver)return Promise.resolve(false);
    $("confirm-title").textContent=title;$("confirm-detail").textContent=detail;$("confirm").returnValue="cancel";
    return new Promise(resolve=>{ui.confirmResolver=resolve;try{$("confirm").showModal();}catch{finishConfirm(false);}});
  }
  $("confirm").setAttribute("aria-labelledby","confirm-title");
  $("confirm").setAttribute("aria-describedby","confirm-detail");
  $("confirm").addEventListener("close",()=>finishConfirm($("confirm").returnValue==="ok"));
  function gate(text="",retry=false,focus=false) {
    ui.epoch++;resetVoice();resetCompute();ui.session=null;ui.state=null;ui.revision=-1;ui.devicesKey=null;ui.deviceRead++;ui.refresh=null;
    ui.pending=null;ui.writing=false;ui.deviceAction=false;ui.signing=false;ui.edit=null;ui.connected=false;ui.syncError="";clearReplica();resetVersions(true);
    if($("confirm").open)$("confirm").close("cancel");finishConfirm(false);
    $("confirm-detail").textContent="";$("confirm-title").textContent="确认操作";$("workspace").hidden=true;$("gate").hidden=false;
    $("logout").hidden=true;$("chat-form").reset();$("agenda-form").reset();$("login-form").reset();$("agenda-form").hidden=true;
    for(const id of ["messages","agenda-list","device-list"])$(id).replaceChildren();
    $("current-device").textContent="—";$("last-sync").textContent="—";setSync("未连接",false);
    $("gate-retry").hidden=!retry;$("login-btn").disabled=false;$("login-status").textContent=text;feedback("");lockControls();
    if(focus)$("device-name").focus();
  }
  function showView(name,focus=false){
    if(!["agenda","devices","chat"].includes(name))return;
    if(name!=="chat"){clearFind();stopVoice();sendMouth(0);}
    ui.view=name;
    for(const b of document.querySelectorAll("[data-view]")){
      const active=b.dataset.view===name;
      if(active)b.setAttribute("aria-current","page");else b.removeAttribute("aria-current");
      $("view-"+b.dataset.view).hidden=!active;
    }
    if(focus)$(name+"-heading").focus({preventScroll:true});
  }
  function activate(s) {
    if(!sessionOk(s))throw new Failure(0,"bad_response");
    gate();ui.session=s;$("gate").hidden=true;$("workspace").hidden=false;$("logout").hidden=false;
    $("current-device").textContent=s.device_name;setupReplica(s.node);if(isHost()){$("mast-node").textContent=s.api_preview===true?"独立主机 API 候选":"独立主机候选";$("mast-version").textContent="回环";}if(s.standalone_pc===true){compute.standalone=true;$("replica-card").hidden=true;$("replica-controls").hidden=true;}loadCompute();$("today").textContent=new Intl.DateTimeFormat("zh-CN",{month:"long",day:"numeric",weekday:"long"}).format(new Date());
    empty($("messages"),"···","正在载入记录","正在向当前节点核对。");
    showView("chat");setSync("正在同步",false);lockControls();$("chat-heading").focus({preventScroll:true});
    loadVoice();return refresh();
  }
  function failSession(err,epoch){if(!isCurrent(epoch))return true;if(err.status===401){gate("此浏览器的会话已失效。工作区已清屏，请重新登录。",false,true);return true;}return false;}
  const validId=id=>(typeof id==="string"&&id.length>0)||Number.isSafeInteger(id);
  function validateState(s){
    if(!s||!Number.isSafeInteger(s.revision)||s.revision<0||!Array.isArray(s.messages)||!Array.isArray(s.agenda)||
      s.messages.some(m=>!m||!validId(m.id)||!["user","assistant"].includes(m.role)||typeof m.text!=="string")||
      s.agenda.some(a=>!a||!validId(a.id)||typeof a.title!=="string"||typeof a.date!=="string"))throw new Failure(0,"bad_response");
  }
  function paintState(s){
    validateState(s);if(s.revision<=ui.revision)return;
    const previous=ui.state;ui.state=s;ui.revision=s.revision;
    const log=$("messages"), stick=!previous||log.scrollHeight-log.scrollTop-log.clientHeight<60, scroll=log.scrollTop;
    if(voice.play&&!s.messages.some(m=>m.role==="assistant"&&m.id===voice.play.id))stopVoice("原回复已不可见。");
    if(!s.messages.length)empty(log,"◇","从一句话开始","试着问「我有哪些日程？」。发送前可核对当前回复方式。");
    else{
      const fragment=document.createDocumentFragment();
      for(const m of s.messages){const item=el("article",undefined,"message "+m.role);item.append(el("small",m.role==="user"?"你":"AMADEUS"),el("p",m.text,"bubble"));if(m.role==="assistant")item.append(voiceButton(m));fragment.append(item);}
      log.replaceChildren(fragment);log.scrollTop=stick?log.scrollHeight:scroll;
    }
    paintFind(0,!$("chat-finder").hidden);
    const list=$("agenda-list"), focusKey=list.contains(document.activeElement)?document.activeElement.dataset.key:null;
    if(!s.agenda.length)empty(list,"◷","还没有日程","新建一项安排，之后就能在对话中询问它。");
    else{
      const fragment=document.createDocumentFragment();
      for(const a of [...s.agenda].sort((a,b)=>a.date.localeCompare(b.date))){
        const row=el("article",undefined,"item"),body=el("div",undefined,"item-body"),buttons=el("div",undefined,"button-row");
        const date=el("time",a.date);date.dateTime=a.date;const small=el("small");small.append(date);body.append(small,el("strong",a.title));
        buttons.append(actionBtn("编辑",a.title,"edit:"+a.id,()=>editAgenda(a)));if(ui.session?.node!=="local")buttons.append(actionBtn("版本",a.title,"history:"+a.id,()=>openVersions(a.id)));buttons.append(actionBtn("删除",a.title,"delete:"+a.id,()=>deleteAgenda(a),true));row.append(body,buttons);fragment.append(row);
      }
      list.replaceChildren(fragment);if(focusKey)for(const b of list.querySelectorAll("button"))if(b.dataset.key===focusKey)b.focus({preventScroll:true});
    }
    if(ui.versionId!==null){if(!s.agenda.some(a=>a.id===ui.versionId))resetVersions(true);else loadVersions();}
    if(ui.edit&&ui.edit.id!=null){const updated=s.agenda.find(a=>a.id===ui.edit.id);
      if(!updated){cancelEdit();feedback("原日程已删除，相关详情已清除。");}
      else if(updated.title!==ui.edit.title||updated.date!==ui.edit.date){
        ui.edit.stale=true;$("agenda-form-heading").textContent="原日程已变更，请取消后重新核对";
      }}
    lockControls();
  }
  function actionBtn(label,what,key,fn,danger=false){
    const b=el("button",label,"quiet"+(danger?" remove":""));b.type="button";b.dataset.key=key;b.setAttribute("aria-label",label+"："+what);b.addEventListener("click",fn);return b;
  }
  function paintDevices(raw) {
    const ds=raw?.devices;if(!Array.isArray(ds)||ds.some(d=>!d||!validId(d.id)||typeof d.name!=="string"||typeof d.current!=="boolean"))throw new Failure(0,"bad_response");
    const key=JSON.stringify(ds);if(ui.devicesKey===key)return;ui.devicesKey=key;
    const list=$("device-list"),focusKey=list.contains(document.activeElement)?document.activeElement.dataset.key:null;
    if(!ds.length)empty(list,"◇","没有活动设备","重新同步以确认会话状态。");
    else{const fragment=document.createDocumentFragment();for(const d of ds){
      const row=el("article",undefined,"item"),body=el("div",undefined,"item-body");
      body.append(el("strong",d.name),el("small",d.current?"当前浏览器":"已登录的其他浏览器"));
      row.append(body,actionBtn("撤销",d.name,"revoke:"+d.id,()=>revoke(d),true));fragment.append(row);}
      list.replaceChildren(fragment);if(focusKey)for(const b of list.querySelectorAll("button"))if(b.dataset.key===focusKey)b.focus({preventScroll:true});
    }lockControls();
  }
  const nodeNames={local:"本机单库",pc:"电脑",cloud:"云端"};
  const isHost=()=>ui.session?.host_candidate===true;
  const nodeName=()=>isHost()?(ui.session?.api_preview===true?"独立主机 API 候选":"独立主机候选"):nodeNames[ui.session?.node];
  const isUnified=()=>ui.session?.unified_preview===true;
  const computePlace=()=>isUnified()?(compute.backend==="api"?"云端 API":nodeNames[ui.session.node]+"节点"):isHost()?"本主机":"电脑";
  const syncLabels={offline:"对端离线",connecting:"正在检查对端",syncing:"正在交换变更",synced:"两端已同步",paused:"两端同步已暂停",error:"两端同步异常"};
  const deniedErrors=new Set(["peer_denied","wrong_replica","authentication_failed","invalid_token"]);
  const syncErrors={
    peer_unreachable:"暂时联系不到对端。你仍可在当前节点读写。",
    transport_unavailable:"同步通道暂不可用。当前节点的读写不受影响。",
    peer_invalid:"对端返回了无法识别的同步信息。",
    snapshot_rollback:"检测到对端数据可能回退，已暂停交换。请先核对两端。",
    clock_quarantine:"检测到对端时间异常，暂未采纳其变更。请核对两端时钟。"
  };
  const timeFormat=new Intl.DateTimeFormat("zh-CN",{year:"numeric",month:"2-digit",day:"2-digit",hour:"2-digit",minute:"2-digit",second:"2-digit",hour12:false});
  const versionTimeFormat=new Intl.DateTimeFormat("zh-CN",{year:"numeric",month:"2-digit",day:"2-digit",hour:"2-digit",minute:"2-digit",second:"2-digit",fractionalSecondDigits:3,hour12:false});
  function dateLabel(value,precise=false){const d=new Date(value);return Number.isFinite(d.getTime())?(precise?versionTimeFormat:timeFormat).format(d):"时间未知";}
  function setupReplica(node){
    const local=node==="local";
    $("mast-node").textContent=local?"本机节点":nodeNames[node]+"节点";$("mast-version").textContent=local?"W1":"模拟";
    if(isUnified())$("mast-version").textContent="统一回环预览";
    $("replica-card").hidden=local;$("replica-controls").hidden=node!=="pc"||(isUnified()&&ui.session.sync_controls!==true);
    $("replica-node").textContent=local?"—":nodeNames[node]+" · 回环模拟";
    $("sync-now-label").textContent=local?"立即同步":"刷新此节点";
    $("browser-connection-heading").textContent=local?"连接状态":"浏览器连接";$("last-sync-label").textContent=local?"最近同步":"最近刷新";
  }
  function clearReplica(){
    ui.replica=null;ui.replicaBusy=false;setupReplica("local");
    $("replica-status").textContent="正在读取两端状态";$("replica-status").dataset.kind="";
    $("replica-detail").textContent="";$("replica-notice").textContent="";
    $("replica-pending").textContent="—";$("replica-last").textContent="—";$("replica-last").removeAttribute("title");
    $("replica-toggle").textContent="暂停两端同步";
  }
  function lockReplica(){
    $("replica-cached").hidden=ui.connected||!ui.replica;
    for(const id of ["replica-toggle","replica-now"])$(id).disabled=ui.replicaBusy||!ui.connected||!ui.replica;
    $("replica-now").disabled||=ui.replica?.status==="paused";
  }
  function paintReplica(sync){
    if(!ui.session||ui.session.node==="local"||compute.standalone)return;
    if(!sync||sync.node!==ui.session.node||!Object.hasOwn(syncLabels,sync.status)||!Number.isSafeInteger(sync.pending)||sync.pending<0||
      !(sync.last_sync===null||typeof sync.last_sync==="string")||!(sync.error===null||typeof sync.error==="string")){
      ui.replica=null;$("replica-status").textContent="两端状态暂不可用";$("replica-status").dataset.kind="error";
      $("replica-pending").textContent="—";$("replica-last").textContent="—";$("replica-last").removeAttribute("title");
      $("replica-detail").textContent="可继续在本节点操作。请刷新后核对同步状态。";lockReplica();return;
    }
    ui.replica=sync;
    const denied=deniedErrors.has(sync.error), last=sync.last_sync, control=$("replica-toggle");
    $("replica-status").textContent=denied?"对端授权异常":syncLabels[sync.status];
    $("replica-status").dataset.kind=denied?"error":sync.status;
    $("replica-pending").textContent=String(sync.pending);
    $("replica-last").textContent=last?dateLabel(last):"尚未完成两端同步";if(last)$("replica-last").title=last;else $("replica-last").removeAttribute("title");
    $("replica-detail").textContent=denied?"两端尚未通过授权。请核对部署配置；当前登录仍有效。":
      syncErrors[sync.error]||(sync.status==="paused"?"仍可在电脑编辑。继续同步后才会交换本地改动。":
      sync.status==="synced"?"最近一轮已经确认，与浏览器的刷新时间分开记录。":
      sync.status==="error"?"浏览器仍可操作当前节点。请核对两端服务后再试。":"此处仅显示两端传输；浏览器仍可操作当前节点。");
    control.textContent=sync.status==="paused"?"继续两端同步":"暂停两端同步";
    lockReplica();
  }
  async function requestSync(action){
    if(ui.session?.node!=="pc"||(isUnified()&&ui.session.sync_controls!==true)||ui.replicaBusy||!ui.replica)return;
    const s=ui.session,e=ui.epoch;ui.replicaBusy=true;lockReplica();$("replica-notice").textContent="正在提交同步操作……";
    try{
      const result=await api("sync","POST",{action},s);if(!isCurrent(e))return;
      paintReplica(result?.sync);$("replica-notice").textContent=action==="pause"?"已请求暂停。仅暂停两端交换。":action==="resume"?"已请求继续，等待两端确认。":"已请求同步，等待两端确认。";
    }catch(err){if(!failSession(err,e))$("replica-notice").textContent=describe(err);}
    finally{
      if(isCurrent(e)){ui.replicaBusy=false;lockReplica();if(ui.refresh)await ui.refresh;if(isCurrent(e))refresh();}
    }
  }
  function resetVersions(close=false){
    ui.versionId=null;ui.historyRead++;$("version-list").replaceChildren();$("version-current").textContent="";$("version-notice").textContent="";
    if(close&&$("version-dialog").open)$("version-dialog").close();
  }
  function openVersions(id){
    if(ui.session?.node==="local"||!ui.state?.agenda.some(a=>a.id===id))return;
    resetVersions();ui.versionId=id;
    try{$("version-dialog").showModal();}catch{resetVersions();return;}
    $("version-close").focus();loadVersions();
  }
  async function loadVersions(){
    if(!ui.session||!$("version-dialog").open||ui.versionId===null)return;
    const e=ui.epoch,id=ui.versionId,s=ui.session,read=++ui.historyRead;
    $("version-list").replaceChildren();$("version-current").textContent="";$("version-notice").textContent="正在向当前节点核对日程版本……";
    const live=()=>isCurrent(e)&&ui.historyRead===read&&ui.versionId===id&&$("version-dialog").open&&ui.state?.agenda.some(a=>a.id===id);
    try{
      const result=await api("history","POST",{id},s);if(!live())return;
      const versions=result?.history;
      if(!Array.isArray(versions)||versions.some(v=>!v||typeof v.title!=="string"||typeof v.date!=="string"||
        !["pc","cloud"].includes(v.node)||!Number.isSafeInteger(v.modified_ms)||typeof v.current!=="boolean"))throw new Failure(0,"bad_response");
      if(!versions.length){$("version-notice").textContent="当前节点没有可查看的版本。";return;}
      const winner=versions.find(v=>v.current);
      $("version-current").textContent=winner?"当前版本来自"+nodeNames[winner.node]+" · 修改于 "+dateLabel(winner.modified_ms,true):"暂无已确认的当前版本。";
      const list=$("version-list"),fragment=document.createDocumentFragment();
      for(const [index,v] of versions.entries()){
        const li=el("li",undefined,v.current?"version-winner":"");
        const flag=el("small","版本 "+(index+1)+" · "+nodeNames[v.node]+(v.current?" · 当前采用":" · 历史版本"));
        const stamp=el("time",dateLabel(v.modified_ms,true)),when=el("small","本地修改时间 ");
        const modified=new Date(v.modified_ms);if(Number.isFinite(modified.getTime()))stamp.dateTime=modified.toISOString();
        when.append(stamp);li.append(flag,el("strong",v.title),el("p","安排日期 "+v.date),when);fragment.append(li);
      }
      list.replaceChildren(fragment);
      $("version-notice").textContent=new Set(versions.map(v=>v.modified_ms)).size<versions.length?"有版本在同一毫秒修改，按两端同步确定的版本顺序展示。":"按两端同步确定的版本顺序展示。";
    }catch(err){if(!failSession(err,e)&&live())$("version-notice").textContent=describe(err);}
  }
  $("replica-now").addEventListener("click",()=>requestSync("now"));
  $("replica-toggle").addEventListener("click",()=>requestSync(ui.replica?.status==="paused"?"resume":"pause"));
  $("version-dialog").addEventListener("close",()=>{if(!$("version-dialog").open)resetVersions();});
  // The browser owns only its current generation and output graph. No autoplay or background resume.
  const voice={backend:"off",handoff:false,avatar:false,frame:null,play:null,read:null,release:null,mouthSerial:0,mouthAck:null};
  const voiceLabels={local:"本机",cloud:"云端",pc:"电脑"};
  const liveVoice=p=>voice.play===p&&isCurrent(p.epoch);
  const voiceState=message=>{$("voice-state").textContent=message;};
  const idleVoice=()=>(isHost()?"本主机":voiceLabels[ui.session?.node])+(voice.backend==="mock"?" · 合成演示音（非真人） · 选择一条回复朗读":voice.backend==="api"?" · TTS API · 选择一条回复朗读":" F1 · 选择一条回复朗读");
  const voiceDelay=(ms,signal)=>new Promise(resolve=>{
    const timer=setTimeout(finish,ms);
    function finish(){clearTimeout(timer);signal.removeEventListener("abort",finish);resolve();}
    if(signal.aborted)finish();else signal.addEventListener("abort",finish,{once:true});
  });
  function sendMouth(level){
    voice.frame?.contentWindow?.postMessage({type:"amadeus-mouth",level},location.origin);
  }
  function clearHandoffMouth(){
    const frame=voice.frame;if(!frame||frame.dataset.ready!=="true")return Promise.resolve();
    return new Promise(resolve=>{
      const request=++voice.mouthSerial;
      const waiting={frame,request,complete:()=>{clearTimeout(timer);if(voice.mouthAck===waiting)voice.mouthAck=null;resolve();}};
      const timer=setTimeout(()=>{
        // A stalled renderer is removed instead of holding a stale visible pose.
        if(voice.frame===frame)closeAvatar();
        waiting.complete();
      },220);
      voice.mouthAck=waiting;
      frame.contentWindow.postMessage({type:"amadeus-mouth",level:0,stopRequest:request},location.origin);
    });
  }
  function caption(ja="",zh=""){
    $("voice-ja").textContent=ja;$("voice-zh").textContent=zh;$("voice-captions").hidden=!ja&&!zh;
  }
  const isVoiceTicket=ticket=>typeof ticket==="string"&&/^[a-zA-Z0-9_-]{43}$/.test(ticket);
  const isVoiceRequest=request=>typeof request==="string"&&/^[a-zA-Z0-9_-]{16,100}$/.test(request);
  function voiceSignal(p,action,body){
    return fetch("/api/voice/"+action,{method:"POST",mode:"same-origin",credentials:"same-origin",
      cache:"no-store",redirect:"error",keepalive:true,headers:{"Content-Type":"application/json","X-CSRF-Token":p.session.csrf},
      body:JSON.stringify(body),signal:AbortSignal.timeout(1800)})
      .then(r=>r.ok).catch(()=>false);
  }
  function releaseVoice(p,handoff=false){
    if(!isVoiceTicket(p?.ticket))return Promise.resolve(false);
    return voiceSignal(p,"stop",handoff?{ticket:p.ticket,handoff:true}:{ticket:p.ticket});
  }
  function cancelVoiceClaim(p){
    return isVoiceRequest(p.resume)?voiceSignal(p,"handoff/cancel",{request:p.resume}):Promise.resolve();
  }
  function stopVoice(message="",handoff=false){
    const p=voice.play;
    voice.play=null;
    let prior=null;
    if(p){
      p.abort.abort();clearTimeout(p.watch);clearTimeout(p.leaseWatch);cancelAnimationFrame(p.frame);
      try{p.source?.stop();}catch{}
      p.source?.disconnect();p.meter?.disconnect();
      const tail=p.played?Math.max(0,Math.min(1000,((p.ctx.baseLatency||0)+(p.ctx.outputLatency||0))*1000)):0;
      prior=(p.ctx.state==="closed"?Promise.resolve():p.ctx.close()).then(async()=>{
        if(tail)await new Promise(r=>setTimeout(r,tail));return true;
      },()=>false);
    }
    sendMouth(0);caption("");$("voice-stop").hidden=true;
    for(const b of $("messages").querySelectorAll("[data-voice-id],[data-handoff-id]"))b.removeAttribute("aria-pressed");
    if(voice.backend!=="off")voiceState(message||idleVoice());
    if(!p)return;
    if(p.ticket){
      const mouth=handoff?clearHandoffMouth():Promise.resolve();
      // A continuity grant requires an observed lease instruction AND a closed
      // output graph. Failure to observe/close only stops this tab, never grants.
      voice.release=prior.then(async quiet=>{await mouth;return quiet&&releaseVoice(p,handoff);});
    }else if(p.claim){
      const abandoned=cancelVoiceClaim(p);
      voice.release=p.claim.then(async r=>{
        await prior;
        if(isVoiceTicket(r?.ticket))await releaseVoice({...p,ticket:r.ticket});
        await abandoned;
      },()=>abandoned);
    }else if(p.request){
      voice.release=p.request.then(async r=>{
        await prior;
        if(p.handoff)return cancelVoiceClaim({...p,resume:r?.request});
        return releaseVoice({...p,ticket:r?.ticket});
      },()=>{});
    }else if(p.resume){voice.release=cancelVoiceClaim(p);}
    return voice.release;
  }
  function voiceButton(m){
    const group=el("div",undefined,"message-actions");
    for(const handoff of [false,true]){
      const b=el("button",handoff?"接续朗读":"朗读","quiet message-voice");b.type="button";
      b.dataset[handoff?"handoffId":"voiceId"]=String(m.id);
      b.hidden=voice.backend==="off"||(handoff&&!voice.handoff);
      b.setAttribute("aria-label",(handoff?"接续朗读":"朗读")+"这条 Amadeus 回复");
      if(voice.play?.id===m.id&&voice.play.handoff===handoff)b.setAttribute("aria-pressed","true");
      b.addEventListener("click",()=>beginVoice(m.id,handoff));group.append(b);
    }
    return group;
  }
  async function pollVoiceLease(p){
    if(!liveVoice(p)||!voice.handoff||!p.ticket)return;
    if(p.lease)return p.lease;
    const job=(async()=>{
      try{
        const result=await api("voice/lease","POST",{ticket:p.ticket},p.session,p.abort.signal,1400);
        if(!liveVoice(p))return;
        if(typeof result?.stop!=="boolean")throw new Failure(0,"bad_response");
        if(result.stop){stopVoice("本页已停止；另一浏览器可核对接续。",true);return;}
        p.leaseWatch=setTimeout(()=>pollVoiceLease(p),315);
      }catch(err){if(liveVoice(p)&&!failSession(err,p.epoch))stopVoice("连接中断，已停止。不会自动接续。");}
    })();
    p.lease=job;try{await job;}finally{if(p.lease===job)p.lease=null;}
  }
  async function claimVoice(p){
    p.request=api("voice/handoff","POST",{message_id:p.id},p.session,undefined,3600);
    const requested=await p.request;if(!liveVoice(p))return null;
    if(!isVoiceRequest(requested?.request))throw new Failure(0,"bad_response");
    p.resume=requested.request;
    voiceState("等待原浏览器确认停播…");
    const until=performance.now()+14000;
    while(liveVoice(p)){
      p.claim=api("voice/claim","POST",{request:p.resume},p.session,undefined,2800);
      const result=await p.claim;if(!liveVoice(p))return null;
      p.claim=null;
      if(result?.status==="ready")return result;
      if(result?.status!=="waiting")throw new Failure(0,"bad_response");
      if(performance.now()>=until)throw new Failure(0,"voice_handoff_timeout");
      await voiceDelay(275,p.abort.signal);
    }
    return null;
  }
  function closeAvatar(){
    sendMouth(0);voice.frame?.remove();voice.frame=null;$("avatar-box").hidden=true;
    $("avatar-notice").textContent="";$("avatar-toggle").setAttribute("aria-expanded","false");$("avatar-toggle").textContent="显示角色";
  }
  function resetVoice(){
    stopVoice();closeAvatar();voice.backend="off";voice.handoff=false;voice.avatar=false;voice.read=null;voice.release=null;
    for(const b of $("messages").querySelectorAll("[data-voice-id],[data-handoff-id]"))b.hidden=true;
    $("voice-panel").hidden=true;$("avatar-toggle").hidden=true;$("voice-route").textContent="未启用";voiceState("");
  }
  async function loadVoice(){
    if(!ui.session||voice.read)return;const e=ui.epoch,r={};voice.read=r;
    try{
      const res=await api("voice");if(!isCurrent(e))return;
      if(res?.node!==ui.session.node||!["off","mock","f1","api"].includes(res.backend)||typeof res.avatar!=="boolean")throw new Failure(0,"bad_response");
      if(res.backend==="off"){if(voice.backend!=="off")resetVoice();return;}
      const changed=voice.backend!==res.backend;voice.backend=res.backend;voice.avatar=res.avatar;voice.handoff=res.handoff===true;
      if(!voice.avatar)closeAvatar();
      $("voice-panel").hidden=false;$("avatar-toggle").hidden=!voice.avatar;
      $("voice-route").textContent=(isHost()?"本主机":voiceLabels[ui.session.node])+(res.backend==="mock"?" · 合成演示":res.backend==="api"?" · TTS API":" · F1");
      for(const b of $("messages").querySelectorAll("[data-voice-id]"))b.hidden=false;
      for(const b of $("messages").querySelectorAll("[data-handoff-id]"))b.hidden=!voice.handoff;
      if(changed&&!voice.play)voiceState(idleVoice());
    }catch(err){if(failSession(err,e))return;if(voice.play)stopVoice("连接中断，已停止。");if(err.status===404&&voice.backend!=="off")resetVoice();}
    finally{if(voice.read===r)voice.read=null;}
  }
  $("avatar-toggle").addEventListener("click",()=>{
    if(!ui.session||!voice.avatar||ui.view!=="chat")return;
    if(voice.frame){closeAvatar();return;}
    const frame=el("iframe");frame.title="本机 Live2D 角色";frame.referrerPolicy="no-referrer";frame.src="/api/voice/avatar/";
    voice.frame=frame;$("avatar-box").hidden=false;$("avatar-notice").textContent="正在加载本机角色…";
    $("avatar-box").append(frame);$("avatar-toggle").textContent="隐藏角色";$("avatar-toggle").setAttribute("aria-expanded","true");
    setTimeout(()=>{if(voice.frame===frame&&!frame.dataset.ready)avatarUnavailable();},6000);
  });
  function avatarUnavailable(){
    if(!voice.frame)return;
    $("avatar-notice").textContent="本机角色不可用，朗读与字幕仍可使用。";voice.frame.hidden=true;
  }
  addEventListener("message",e=>{
    if(e.origin!==location.origin||!voice.frame||e.source!==voice.frame.contentWindow)return;
    if(e.data?.type!=="amadeus-avatar")return;
    if(e.data.state==="ready"){voice.frame.dataset.ready="true";voice.frame.hidden=false;$("avatar-notice").textContent="";}
    if(e.data.state==="unavailable")avatarUnavailable();
    if(e.data.state==="stopped"&&voice.mouthAck?.frame===voice.frame&&e.data.stopRequest===voice.mouthAck.request)
      voice.mouthAck.complete();
  });
  async function watchVoice(p){
    try{
      const s=await api("session","GET",undefined,undefined,p.abort.signal,1250);
      if(!liveVoice(p))return;
      if(!sessionOk(s)||s.device_id!==p.session.device_id||s.csrf!==p.session.csrf||s.node!==p.session.node){gate("登录身份已更换，请重新验证。",true,true);return;}
      p.watch=setTimeout(()=>watchVoice(p),500);
    }catch(err){if(liveVoice(p)&&!failSession(err,p.epoch))stopVoice("连接中断，已停止。");}
  }
  async function beginVoice(id,handoff=false){
    if(!ui.session||voice.backend==="off"||handoff&&!voice.handoff||document.hidden||ui.view!=="chat"||
      !ui.state?.messages.some(m=>m.role==="assistant"&&m.id===id))return;
    if(voice.play?.id===id&&voice.play.handoff===handoff){stopVoice(voice.play.ticket?"已停止朗读。":"已取消请求。");return;}
    stopVoice();const prior=voice.release;
    let ctx;try{ctx=new AudioContext();}catch{voiceState("浏览器不支持本地音频播放；仍可阅读回复。");return;}
    const p={epoch:ui.epoch,id,ctx,session:ui.session,handoff,ticket:null,abort:new AbortController()};
    voice.play=p;$("voice-stop").hidden=false;$("voice-stop").textContent=handoff?"取消接续 Esc":"停止 Esc";voiceState(handoff?"正在请求接续…":"正在准备朗读…");
    for(const b of $("messages").querySelectorAll(handoff?"[data-handoff-id]":"[data-voice-id]"))
      if(b.dataset[handoff?"handoffId":"voiceId"]===String(id))b.setAttribute("aria-pressed","true");
    try{
      // Resume from the click itself, before a network response; the server never starts playback.
      await ctx.resume();if(prior)await prior;if(!liveVoice(p))return;
      watchVoice(p);
      let start;
      if(handoff)start=await claimVoice(p);
      else{p.request=api("voice/start","POST",{message_id:id},p.session);start=await p.request;}
      if(!liveVoice(p))return;
      if(!isVoiceTicket(start?.ticket))throw new Failure(0,"bad_response");
      p.ticket=start.ticket;
      if(!Number.isSafeInteger(start.part_count)||start.part_count<1||start.part_count>8)throw new Failure(0,"bad_response");
      const offset=handoff?start.index:0;
      if(!Number.isSafeInteger(offset)||offset<0||offset>=start.part_count)throw new Failure(0,"bad_response");
      $("voice-stop").textContent="停止 Esc";
      if(handoff)voiceState("接续已确认，从第 "+(offset+1)+" 段开始。");
      pollVoiceLease(p);
      for(let index=offset;index<start.part_count&&liveVoice(p);index++){
        let part, until=performance.now()+55000;
        do{
          part=await api("voice/next","POST",{ticket:p.ticket,index},p.session,p.abort.signal);
          if(!liveVoice(p))return;
          if(part?.status==="waiting"){
            if(performance.now()>=until)throw new Failure(0,"voice_timeout");
            await voiceDelay(170,p.abort.signal);
          }
        }while(liveVoice(p)&&part?.status==="waiting");
        if(!liveVoice(p))return;
        if(part?.status!=="ready"||typeof part.ja!=="string"||typeof part.zh!=="string"||!part.ja||!part.zh||
          part.ja.length>2000||part.zh.length>2000||typeof part.wav!=="string"||!part.wav||part.wav.length>2048060)throw new Failure(0,"bad_response");
        const bytes=Uint8Array.from(atob(part.wav),ch=>ch.charCodeAt(0));
        if(bytes.length<44||String.fromCharCode(...bytes.slice(0,4))!=="RIFF"||String.fromCharCode(...bytes.slice(8,12))!=="WAVE")throw new Failure(0,"bad_response");
        const buffer=await ctx.decodeAudioData(bytes.buffer);if(!liveVoice(p))return;
        if(!Number.isFinite(buffer.duration)||buffer.duration<=0||buffer.duration>16||buffer.numberOfChannels!==1)throw new Failure(0,"bad_response");
        await playVoicePart(p,buffer,part,index,start.part_count);if(!liveVoice(p))return;
        const ack=await api("voice/ack","POST",{ticket:p.ticket,index},p.session,p.abort.signal);
        if(!liveVoice(p))return;
        if(ack?.ok!==true)throw new Failure(0,"bad_response");
      }
      if(liveVoice(p))stopVoice("朗读完成。");
    }catch(err){
      if(!liveVoice(p)||failSession(err,p.epoch))return;
      if(err.code==="voice_handoff_stop"){await pollVoiceLease(p);if(liveVoice(p))stopVoice("本页已停止，接续未确认。");return;}
      stopVoice(err.code==="voice_handoff_unavailable"?"这条回复没有可接续的朗读。请到原浏览器核对。":
        err.code==="voice_handoff_busy"?"已有其他浏览器在等待接续，本页未接管。":
        err.code==="voice_handoff_not_found"||err.code==="voice_handoff_timeout"?"未收到原浏览器停播确认，没有接续。":
        err.code==="voice_busy"?"当前有其他浏览器在朗读，本页不会接管。":
        err.code==="voice_message_not_found"||err.code==="invalid_voice_text"?"该回复暂不能分段朗读，可继续阅读文字。":
        err.code==="network"||err.code==="voice_ticket_not_found"?"连接中断，已停止。请恢复后手动重试。":"朗读未完成，可继续阅读文字。");
    }
  }
  function playVoicePart(p,buffer,part,index,count){
    const ctx=p.ctx,source=ctx.createBufferSource(),meter=ctx.createAnalyser();
    p.source=source;p.meter=meter;source.buffer=buffer;meter.fftSize=512;
    source.connect(meter);meter.connect(ctx.destination);
    const samples=new Float32Array(meter.fftSize);
    return new Promise((resolve,reject)=>{
      const signal=p.abort.signal;
      const finish=err=>{
        signal.removeEventListener("abort",abort);cancelAnimationFrame(p.frame);
        source.onended=null;source.disconnect();meter.disconnect();
        if(p.source===source){p.source=p.meter=null;}
        if(liveVoice(p)){sendMouth(0);caption("");}
        if(err)reject(err);else resolve();
      };
      const abort=()=>{try{source.stop();}catch{}finish();};
      signal.addEventListener("abort",abort,{once:true});
      const tick=()=>{
        if(!liveVoice(p))return;
        // Sample the actual playback graph, not the network packet or the text length.
        meter.getFloatTimeDomainData(samples);
        let sum=0;for(const x of samples)sum+=x*x;
        sendMouth(Math.min(1,Math.sqrt(sum/samples.length)*6));p.frame=requestAnimationFrame(tick);
      };
      source.onended=async()=>{
        // Web Audio signals the end of rendering; let the final queued output
        // traverse the hardware buffer before acknowledging this chunk.
        const delay=Math.max(0,Math.min(250,((ctx.baseLatency||0)+(ctx.outputLatency||0))*1000));
        if(delay)await voiceDelay(delay,signal);if(!signal.aborted)finish();
      };
      if(!liveVoice(p)){abort();return;}
      try{
        source.start();p.played=true;caption(part.ja,part.zh);
        voiceState((voice.backend==="mock"?"合成演示音 · ":"正在朗读 · ")+(index+1)+"/"+count);tick();
      }catch(err){finish(err);}
    });
  }
  // A model choice never changes where this browser writes or resumes a failed generation.
  const compute={enabled:null,models:[],choice:"",backend:null,standalone:false,read:null,task:null,timer:null,fresh:false};
  const route=$("compute-route");
  const notice=text=>{$("compute-notice").textContent=text;};
  function resetCompute(){
    clearTimeout(compute.timer);Object.assign(compute,{enabled:null,models:[],choice:"",backend:null,standalone:false,read:null,task:null,timer:null,fresh:false});
    $("current-route").textContent="本机 · 模拟";delete route.dataset.key;route.replaceChildren(new Option("当前节点 · 离线模拟",""));notice("");$("compute-hint").textContent="";
    $("compute-panel").hidden=true;$("chat-route-badge").textContent="离线模拟";
  }
  function lockCompute(){
    const task=compute.task,ready=!compute.choice||compute.fresh&&compute.models.includes(compute.choice);
    route.disabled=Boolean(task||ui.pending||ui.writing);
    if(task)$("chat-text").disabled=true;
    if(task||!ready)$("chat-form").querySelector("button[type=submit]").disabled=true;
    $("compute-cancel").hidden=!task||task.recover;
    $("compute-cancel").disabled=!task||!task.started||task.cancelling;
    $("compute-check").hidden=!task?.recover;$("compute-check").disabled=Boolean(task?.checking);
    $("compute-leave").hidden=!task?.recover;
    $("compute-check").textContent=task?.notFound?"重试原请求":"核对原请求";
  }
  function options(){
    if(!compute.enabled)return;
    const choice=compute.choice,names=compute.models,offline=choice&&!names.includes(choice),key=JSON.stringify([names,choice,compute.backend,compute.fresh]);
    if(route.dataset.key!==key){
      const opts=[new Option("当前节点 · 离线模拟","")];
      for(const id of names)opts.push(new Option(computePlace()+" · "+id+(compute.backend==="mock"?"（模拟模型）":compute.backend==="api"?"（API 配置）":""),id));
      if(offline){const opt=new Option("不可用 · "+choice,choice);opt.disabled=true;opts.push(opt);}
      route.replaceChildren(...opts);route.value=choice;route.dataset.key=key;
    }
    const store=isHost()?"本主机合成库":nodeName()+"节点",scope=isUnified()?"仅本机回环预演；两端同步状态单独显示。":isHost()?"仅本机 HTTPS 回环，不接电脑或外网。":compute.standalone?"电脑独立服务，当前不向云同步。":"同步进度另见节点状态。";
    const catalog=compute.backend==="api"?"可选择已配置的云端 API，连通性未验证。":"也可选择已就绪的"+computePlace()+"模型。";
    const info=offline?"所选模型已不可用；不会自动切换。":choice?(compute.backend==="mock"?"由"+computePlace()+"上的模拟模型生成。":compute.backend==="api"?"由显式配置的云端 API 生成；目录不代表已验证网络。":"由电脑上的本地模型生成。"):(!compute.fresh?"模型状态待核对。":names.length?catalog:"当前没有已就绪的模型。");
    $("compute-hint").textContent="文字记录保存在"+store+"。"+scope+" "+info;
    $("chat-route-badge").textContent=offline?"模型不可用":choice?(compute.backend==="mock"?computePlace()+" · 模拟":compute.backend==="api"?"云端 API":"电脑推理"):"离线模拟";
    $("current-route").textContent=choice?(offline?"所选模型不可用":computePlace()+" · "+choice):nodeName()+" · 离线模拟";
    if(compute.standalone){$("replica-card").hidden=true;$("replica-controls").hidden=true;$("mast-node").textContent=isHost()?nodeName():"独立电脑节点";$("mast-version").textContent=isHost()?"回环":"文字";}
    lockControls();
  }
  function unavailableCompute(){compute.models=[];compute.fresh=false;options();}
  async function loadCompute(){
    if(!ui.session||ui.session.node==="local"||compute.enabled===false||compute.read)return;
    const e=ui.epoch,stamp={};compute.read=stamp;
    try{
      const res=await api("compute");if(!isCurrent(e))return;
      if(res?.node!==ui.session.node||!Array.isArray(res.models)||!res.models.every(x=>typeof x==="string"&&x.length>0)||!["mock","ollama","api"].includes(res.backend))throw new Failure(0,"bad_response");
      Object.assign(compute,{enabled:true,models:[...new Set(res.models)],fresh:true,backend:res.backend,standalone:res.standalone===true||ui.session.standalone_pc===true});
      $("compute-panel").hidden=false;options();
    }catch(err){if(failSession(err,e))return;if(err.status===404&&compute.enabled===null){compute.enabled=false;return;}unavailableCompute();}
    finally{if(compute.read===stamp)compute.read=null;}
  }
  route.addEventListener("change",()=>{if(compute.task)return;compute.choice=route.value;notice("");options();});
  const taskActive=(t,seq)=>compute.task===t&&isCurrent(t.epoch)&&t.seq===seq;
  function beginCompute(text){
    if(!ui.session||ui.pending||ui.writing||compute.task||!compute.choice)return;
    if(!compute.fresh||!compute.models.includes(compute.choice)){notice("所选模型尚未就绪，未发送。");return;}
    if(!crypto.randomUUID){notice("无法创建操作号，请使用受信任的 HTTPS 或本机回环入口。");return;}
    const t={op_id:crypto.randomUUID(),text,model:compute.choice,epoch:ui.epoch,seq:0};
    compute.task=t;lockControls();notice("正在请求"+computePlace()+"生成……");computeRequest(t,"start");
  }
  async function computeRequest(t,action){
    if(compute.task!==t)return;clearTimeout(compute.timer);
    const seq=++t.seq;t.checking=true;t.cancelling=action==="cancel";lockControls();
    try{
      const data=action==="start"?{op_id:t.op_id,text:t.text,model:t.model}:{op_id:t.op_id};
      const res=await api("compute/"+action,"POST",data,ui.session);if(!taskActive(t,seq))return;
      if(res?.op_id!==t.op_id||res.model!==t.model||res.node!==ui.session.node||!["queued","running","done","failed","cancelled"].includes(res.status))throw new Failure(0,"bad_response");
      t.started=true;t.recover=false;t.notFound=false;
      if(res.status==="queued"||res.status==="running"){
        notice(res.status==="queued"?"已排队，等待"+computePlace()+"。":computePlace()+"正在生成，可取消。");
        compute.timer=setTimeout(()=>computeRequest(t,"status"),300);return;
      }
      compute.task=null;
      if(res.status==="done"){
        $("chat-text").value="";
        notice(isHost()?"回复已保存在本主机合成库。":"回复已保存在"+nodeName()+"节点。");await refresh();return;
      }
      notice(res.status==="cancelled"?"已取消，原文保留；不会自动重试。":res.error==="delivery_uncertain"?"未确认"+computePlace()+"是否执行过，本次未保存回复；不会自动重试。请核对后再决定是否重发。":computePlace()+"生成失败，原文保留；不会改用其他模型。核对后可重新发送。");loadCompute();
    }catch(err){
      if(!taskActive(t,seq)||failSession(err,t.epoch))return;
      if(action==="start"&&!t.started&&!t.recover&&[400,403,409,429].includes(err.status)){
        compute.task=null;notice("这次请求未被接受。请核对模型状态与输入后手动重试。");loadCompute();return;
      }
      t.recover=true;t.notFound=err.status===404&&action==="status";
      notice(t.notFound?"当前会话找不到原请求。请先核对记录，再决定是否用同一操作号重试。":"未确认原请求的结果；不会自动重发。恢复连接后请核对原请求。");
    }finally{if(isCurrent(t.epoch)&&t.seq===seq){t.checking=false;t.cancelling=false;lockControls();}}
  }
  $("compute-cancel").addEventListener("click",()=>{if(compute.task?.started&&!compute.task.cancelling)computeRequest(compute.task,"cancel");});
  $("compute-check").addEventListener("click",()=>{const t=compute.task;if(t?.recover&&!t.checking)computeRequest(t,t.notFound?"start":"status");});
  $("compute-leave").addEventListener("click",async()=>{const t=compute.task;if(t?.recover&&await confirmAction("放弃核对原请求？","这不会取消已经提交的生成。请先检查对话记录，避免重复发送。")&&compute.task===t){compute.task=null;notice("已放弃核对，不会自动重发。");lockControls();refresh();}});
  function refresh(){
    if(!ui.session)return Promise.resolve();
    if(ui.refresh)return ui.refresh;
    const e=ui.epoch,s=ui.session,dr=++ui.deviceRead;
    const job=(async()=>{
      try{
        const current=await api("session");if(!isCurrent(e))return;
        if(!sessionOk(current)||current.device_id!==s.device_id||current.csrf!==s.csrf||current.node!==s.node){gate("登录身份已更换，请重新验证。",true,true);return;}
        const [state,devices]=await Promise.all([api("state"),api("devices")]);if(!isCurrent(e))return;
        if(ui.syncError && $("feedback").textContent===ui.syncError)feedback("");ui.syncError="";
        paintState(state);if(!ui.replicaBusy)paintReplica(state.sync);if(dr===ui.deviceRead)paintDevices(devices);checkTime();setSync(ui.session.node==="local"?"已连接 · 本机":"已连接 · "+nodeName(),true);
      }catch(err){if(failSession(err,e))return;stopVoice("连接中断，已停止。");setSync("同步中断 · 可重连",false);ui.syncError=describe(err);feedback(ui.syncError);}
    })();ui.refresh=job;job.finally(()=>{if(ui.refresh===job)ui.refresh=null;});return job;
  }
  async function bootstrap(){
    gate("正在检查当前节点……");const e=ui.epoch;$("login-btn").disabled=true;
    try{const s=await api("session");if(isCurrent(e))await activate(s);}
    catch(err){if(isCurrent(e))gate(err.status===401?"":describe(err),err.status!==401);}
  }
  $("login-form").addEventListener("submit",async ev=>{
    ev.preventDefault();if(ui.signing)return;const name=$("device-name").value.trim(),password=$("password").value;
    if(!name||[...name].length>64){$("login-status").textContent="设备名称需为 1 至 64 个字符。";return;}
    if(new TextEncoder().encode(password).length>1024){$("login-status").textContent="密码过长。";return;}
    ui.signing=true;const e=ui.epoch;$("login-btn").disabled=true;$("login-status").textContent="正在登录……";
    try{const s=await api("login","POST",{password,device_name:name});if(isCurrent(e))await activate(s);}
    catch(err){if(!isCurrent(e))return;$("password").value="";$("password").focus();$("login-status").textContent=describe(err,true);$("gate-retry").hidden=!!err.status;}
    finally{if(isCurrent(e)){ui.signing=false;$("login-btn").disabled=false;}}
  });
  function editorDefaultDate(){const n=new Date();return [n.getFullYear(),String(n.getMonth()+1).padStart(2,"0"),String(n.getDate()).padStart(2,"0")].join("-");}
  function editAgenda(item=null){
    if(ui.pending||ui.writing){feedback(pendingConflict);return;}ui.edit=item?{...item}:{};$("agenda-form-heading").textContent=item?"编辑日程":"新建日程";
    $("agenda-title").value=item?.title||"";$("agenda-date").value=item?.date||editorDefaultDate();$("agenda-form").hidden=false;$("agenda-title").focus();
    feedback("");
  }
  function cancelEdit(focus=false){ui.edit=null;$("agenda-form").reset();$("agenda-form").hidden=true;if(focus)$("agenda-new").focus();}
  async function deleteAgenda(a){const e=ui.epoch;if(ui.pending||ui.writing){feedback(pendingConflict);return;}
    if(await confirmAction("删除这项日程？",a.date+" · "+a.title)&&isCurrent(e))write("delete",{id:a.id});}
  function write(action,payload){
    if(!ui.session)return;if(ui.pending||ui.writing){feedback(pendingConflict);return;}
    if(!crypto.randomUUID){feedback("此浏览器无法创建操作号。请使用受信任的 HTTPS 或本机回环入口。");return;}
    ui.pending={action,data:{...payload,op_id:crypto.randomUUID()}};submitPending();
  }
  async function submitPending(){
    const p=ui.pending;if(!p||ui.writing||!ui.session)return;
    const e=ui.epoch,s=ui.session;ui.writing=true;lockControls();feedback("正在确认写入……");
    try{
      const state=await api(p.action,"POST",p.data,s);if(!isCurrent(e)||ui.pending!==p)return;
      paintState(state);ui.pending=null;if(p.action==="chat"){$("chat-text").value="";$("messages").scrollTop=$("messages").scrollHeight;}
      if(p.action==="agenda"||(p.action==="delete"&&ui.edit?.id===p.data.id))cancelEdit();
      if(!ui.replicaBusy)paintReplica(state.sync);checkTime();setSync(ui.session.node==="local"?"已连接 · 本机":"已连接 · "+nodeName(),true);feedback(p.action==="chat"?"消息已保存，模拟回复已更新。":p.action==="delete"?"日程已删除。":"日程已保存。");
    }catch(err){
      if(failSession(err,e))return;
      if(err.status!==0&&err.status<500)ui.pending=null;
      else setSync("写入结果待确认",false);
      feedback(describe(err));
    }finally{
      if(isCurrent(e)){ui.writing=false;lockControls();}
    }
  }
  $("chat-form").addEventListener("submit",ev=>{ev.preventDefault();const text=$("chat-text").value.trim();if(!text||[...text].length>2000){feedback(errors.invalid_text);$("chat-text").focus();return;}if(compute.choice)beginCompute(text);else if(!compute.task)write("chat",{text});});
  $("chat-text").addEventListener("keydown",ev=>{if(!ev.isComposing&&ev.key==="Enter"&&(ev.ctrlKey||ev.metaKey)){ev.preventDefault();$("chat-form").requestSubmit();}});
  $("agenda-new").addEventListener("click",()=>editAgenda());$("agenda-cancel").addEventListener("click",()=>cancelEdit(true));
  $("agenda-form").addEventListener("submit",ev=>{ev.preventDefault();if(!ui.edit)return;if(ui.edit.stale){feedback("已保留你的输入，但原日程已改变。取消后请核对最新版本再编辑。");return;}
    const title=$("agenda-title").value.trim(),date=$("agenda-date").value;if(!title||[...title].length>120){feedback(errors.invalid_title);return;}
    write("agenda",{...(ui.edit.id==null?{}:{id:ui.edit.id}),title,date});});
  $("retry-write").addEventListener("click",submitPending);
  $("discard-write").addEventListener("click",async()=>{const e=ui.epoch,p=ui.pending;if(!p||ui.writing)return;
    if(!await confirmAction("不再重试这次写入？","已送达的操作不会被撤销。请同步并核对结果，再决定是否重新提交。")||!isCurrent(e)||ui.pending!==p)return;
    ui.pending=null;lockControls();feedback("已放弃重试，请先核对同步结果。");refresh();});
  async function revoke(d){const e=ui.epoch,s=ui.session;if(ui.deviceAction||!s)return;
    if(!await confirmAction(d.current?"撤销当前浏览器？":"撤销设备访问？",d.name+" 将需要重新登录。")||!isCurrent(e)||ui.deviceAction)return;
    ui.deviceAction=true;lockControls();const dr=++ui.deviceRead;
    try{await api("revoke","POST",{id:d.id},s);if(!isCurrent(e))return;
      if(d.current){gate("当前设备已撤销。",false,true);return;}
      const devices=await api("devices");if(!isCurrent(e))return;if(dr===ui.deviceRead)paintDevices(devices);feedback("设备访问已撤销。");
    }catch(err){if(!failSession(err,e)){feedback(describe(err)+" 请同步设备列表核对结果。");}}
    finally{if(isCurrent(e)){ui.deviceAction=false;lockControls();}}
  }
  $("logout").addEventListener("click",async()=>{const e=ui.epoch,s=ui.session;if(ui.deviceAction||!s)return;
    if(!await confirmAction("退出当前浏览器？","本机工作区会清屏；其他设备不受影响。")||!isCurrent(e)||ui.deviceAction)return;
    ui.deviceAction=true;lockControls();
    try{await api("logout","POST",{},s);if(isCurrent(e))gate("已安全退出。",false,true);}
    catch(err){if(!failSession(err,e))feedback("退出尚未确认。"+describe(err));}
    finally{if(isCurrent(e)){ui.deviceAction=false;lockControls();}}
  });
  for(const b of document.querySelectorAll("[data-view]"))b.addEventListener("click",()=>{showView(b.dataset.view,true);refresh();});
  $("sync-now").addEventListener("click",()=>{feedback("");refresh();});$("gate-retry").addEventListener("click",bootstrap);
  addEventListener("online",()=>{if(ui.session)refresh();});
  addEventListener("offline",()=>{if(ui.session){stopVoice("连接中断，已停止。");setSync("离线 · 等待重连",false);unavailableCompute();}});
  document.addEventListener("visibilitychange",()=>{if(document.hidden)stopVoice();else if(ui.session){loadVoice();refresh();}});
  addEventListener("pagehide",()=>gate());addEventListener("pageshow",ev=>{if(ev.persisted)bootstrap();});
  setInterval(()=>{if(ui.session&&!document.hidden)refresh();},5000);
  setInterval(()=>{if(!document.hidden&&ui.session)loadCompute();},2000);
  document.addEventListener("keydown",ev=>{if(ev.key==="Escape"&&voice.play){ev.preventDefault();stopVoice(voice.play.handoff&&!voice.play.ticket?"已取消接续。":"已停止朗读。");}});
  $("voice-stop").addEventListener("click",()=>stopVoice(voice.play?.handoff&&!voice.play?.ticket?"已取消接续。":"已停止朗读。"));
  bootstrap();
})();
