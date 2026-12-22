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
  async function api(action, method="GET", data, session) {
    const ctl=new AbortController(), timer=setTimeout(()=>ctl.abort(),9000);
    const headers={Accept:"application/json"};
    if(method==="POST"){headers["Content-Type"]="application/json"; if(session) headers["X-CSRF-Token"]=session.csrf;}
    try {
      const response=await fetch("/api/"+action,{method,headers,body:method==="POST"?JSON.stringify(data):undefined,
        credentials:"same-origin",cache:"no-store",redirect:"error",signal:ctl.signal});
      let result;try{result=await response.json();}catch{throw new Failure(response.ok?0:response.status,"bad_response");}
      if(!response.ok) throw new Failure(response.status,typeof result?.error==="string"?result.error:"http_error");
      return result;
    } catch(err){if(err instanceof Failure)throw err;throw new Failure(0,"network");}
    finally{clearTimeout(timer);}
  }
  function describe(err,login=false) {
    if(err?.status===401) return login?"密码不正确或登录已失效。":"会话已失效，请重新登录。";
    if(err?.status===409)return "操作号已用于不同内容，请先同步并核对记录。";
    if(err?.status===429)return "尝试过于频繁，请稍后再试。";
    if(err?.code==="bad_response")return "服务返回了无法识别的内容，请检查服务版本。";
    if(!err?.status)return "暂时联系不到本机服务。确认服务已运行后重试。";
    if(err.status===403)return "当前请求未通过会话校验，请刷新页面后重试。";
    return errors[err.code] || (err.status>=500?"服务暂时无法完成操作。":"操作未成功，请同步后核对。");
  }
  const el=(tag,text,cls)=>{const node=document.createElement(tag);if(text!==undefined)node.textContent=text;if(cls)node.className=cls;return node;};
  function empty(target,mark,title,copy){const box=el("div",undefined,"empty");box.append(el("span",mark,"empty-mark"),el("strong",title),el("p",copy));target.replaceChildren(box);}
  const feedback=text=>{$("feedback").textContent=text;};
  const isCurrent=e=>e===ui.epoch;
  function sessionOk(s){return ["local","pc","cloud"].includes(s?.node)&&typeof s.csrf==="string"&&s.csrf.length>0&&typeof s.device_id==="string"&&typeof s.device_name==="string";}
  function setSync(text,connected){
    ui.connected=connected;$("sync-badge").dataset.off=String(!connected);
    if($("sync-text").textContent!==text)$("sync-text").textContent=text;
    lockReplica();
  }
  function checkTime(){$("last-sync").textContent=new Intl.DateTimeFormat("zh-CN",{hour:"2-digit",minute:"2-digit",second:"2-digit",hour12:false}).format(new Date());}
  function lockControls(){
    const held=Boolean(ui.pending)||ui.writing, uncertain=Boolean(ui.pending)&&!ui.writing;
    $("pending-box").hidden=!uncertain;$("pending-count").textContent=ui.pending?"1":"0";
    for(const f of [$("chat-form"),$("agenda-form")])for(const c of f.elements)c.disabled=held;
    $("agenda-new").disabled=held;
    for(const b of $("agenda-list").querySelectorAll("button"))b.disabled=held&&!b.dataset.key.startsWith("history:");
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
    ui.epoch++;ui.session=null;ui.state=null;ui.revision=-1;ui.devicesKey=null;ui.deviceRead++;ui.refresh=null;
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
    $("current-device").textContent=s.device_name;setupReplica(s.node);$("today").textContent=new Intl.DateTimeFormat("zh-CN",{month:"long",day:"numeric",weekday:"long"}).format(new Date());
    empty($("messages"),"···","正在载入记录","正在向本机节点核对。");
    showView("chat");setSync("正在同步",false);lockControls();$("chat-heading").focus({preventScroll:true});
    return refresh();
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
    if(!s.messages.length)empty(log,"◇","从一句话开始","试着问「我有哪些日程？」。这里使用本机离线模拟回复。");
    else{
      const fragment=document.createDocumentFragment();
      for(const m of s.messages){const item=el("article",undefined,"message "+m.role);item.append(el("small",m.role==="user"?"你":"AMADEUS · 模拟"),el("p",m.text,"bubble"));fragment.append(item);}
      log.replaceChildren(fragment);log.scrollTop=stick?log.scrollHeight:scroll;
    }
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
    $("replica-card").hidden=local;$("replica-controls").hidden=node!=="pc";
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
    if(!ui.session||ui.session.node==="local")return;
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
    if(ui.session?.node!=="pc"||ui.replicaBusy||!ui.replica)return;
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
        paintState(state);if(!ui.replicaBusy)paintReplica(state.sync);if(dr===ui.deviceRead)paintDevices(devices);checkTime();setSync(ui.session.node==="local"?"已连接 · 本机":"已连接 · "+nodeNames[ui.session.node],true);
      }catch(err){if(failSession(err,e))return;setSync("同步中断 · 可重连",false);ui.syncError=describe(err);feedback(ui.syncError);}
    })();ui.refresh=job;job.finally(()=>{if(ui.refresh===job)ui.refresh=null;});return job;
  }
  async function bootstrap(){
    gate("正在检查本机连接……");const e=ui.epoch;$("login-btn").disabled=true;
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
    if(!crypto.randomUUID){feedback("此浏览器无法创建操作号。请从本机回环地址使用支持此功能的浏览器。");return;}
    ui.pending={action,data:{...payload,op_id:crypto.randomUUID()}};submitPending();
  }
  async function submitPending(){
    const p=ui.pending;if(!p||ui.writing||!ui.session)return;
    const e=ui.epoch,s=ui.session;ui.writing=true;lockControls();feedback("正在确认写入……");
    try{
      const state=await api(p.action,"POST",p.data,s);if(!isCurrent(e)||ui.pending!==p)return;
      paintState(state);ui.pending=null;if(p.action==="chat"){$("chat-text").value="";$("messages").scrollTop=$("messages").scrollHeight;}
      if(p.action==="agenda"||(p.action==="delete"&&ui.edit?.id===p.data.id))cancelEdit();
      if(!ui.replicaBusy)paintReplica(state.sync);checkTime();setSync(ui.session.node==="local"?"已连接 · 本机":"已连接 · "+nodeNames[ui.session.node],true);feedback(p.action==="chat"?"消息已保存，模拟回复已更新。":p.action==="delete"?"日程已删除。":"日程已保存。");
    }catch(err){
      if(failSession(err,e))return;
      if(err.status!==0&&err.status<500)ui.pending=null;
      else setSync("写入结果待确认",false);
      feedback(describe(err));
    }finally{
      if(isCurrent(e)){ui.writing=false;lockControls();}
    }
  }
  $("chat-form").addEventListener("submit",ev=>{ev.preventDefault();const text=$("chat-text").value.trim();if(!text||[...text].length>2000){feedback(errors.invalid_text);$("chat-text").focus();return;}write("chat",{text});});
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
  addEventListener("offline",()=>{if(ui.session)setSync("离线 · 等待重连",false);});
  document.addEventListener("visibilitychange",()=>{if(!document.hidden&&ui.session)refresh();});
  addEventListener("pagehide",()=>gate());addEventListener("pageshow",ev=>{if(ev.persisted)bootstrap();});
  setInterval(()=>{if(ui.session&&!document.hidden)refresh();},5000);
  bootstrap();
})();
