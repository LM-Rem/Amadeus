(() => {
  "use strict";
  const $ = id => document.getElementById(id);
  let epoch = 0, csrf = "", device = "", revision = null, ticket = "", frozen = null;
  let busy = false, checking = false, expiry = 0, idle = 0;
  const inputs = () => Array.from($("choices").querySelectorAll("input:checked"));
  const msg = text => { $("notice").textContent = text; };
  function reset(label) {
    epoch++; revision = null; busy = false; checking = false; ticket = ""; frozen = null;
    clearTimeout(expiry); clearTimeout(idle);
    $("pick").hidden = $("approval").hidden = $("output").hidden = true;
    $("choices").replaceChildren(); $("evidence").replaceChildren(); $("query").value = ""; $("summary").textContent = "";
    $("prepare").disabled = $("clear").disabled = true; $("load").disabled = false;
    csrf = ""; device = ""; msg(label);
  }
  async function request(route, payload, key = csrf) {
    const ctl = new AbortController(), timer = setTimeout(() => ctl.abort(), 4000);
    try {
      const opt = {credentials:"same-origin", cache:"no-store", redirect:"error", referrerPolicy:"no-referrer", signal:ctl.signal};
      if (payload !== undefined) {
        opt.method = "POST"; opt.headers = {"Content-Type":"application/json","X-CSRF-Token":key};
        opt.body = JSON.stringify(payload);
      }
      const r = await fetch("/api/" + route, opt);
      if (!r.ok) throw new Error(String(r.status));
      return await r.json();
    } finally { clearTimeout(timer); }
  }
  function clear(label, notify=true) {
    const old = csrf; reset(label);
    if (notify && old) request("memory/clear", {}, old).catch(() => {});
  }
  function fail(my, err) {
    if (my !== epoch) return;
    const m = err.message;
    clear(m==="401" ? "登录已失效，已清屏。请返回聊天页重新登录。" :
          m==="409" ? "来源已经变化，已清屏。请重新显示并选择来源。" :
          m==="403" ? "本次许可已失效，已清屏。请重新选择。" :
          "当前无法核对连接或来源，已清屏。重连后请重新选择。", false);
  }
  function choices(kind, label, rows) {
    const box = document.createElement("fieldset"), legend = document.createElement("legend");
    legend.textContent = label; box.append(legend);
    for (const row of rows) {
      const line = document.createElement("label"), check = document.createElement("input");
      check.type = "checkbox"; check.dataset.kind=kind; check.value=row.id;
      line.append(check, document.createTextNode(row.label)); box.append(line);
    }
    if (!rows.length) box.append(document.createTextNode("没有可选记录。"));
    $("choices").append(box);
  }
  function changed() {
    epoch++; busy = false; checking = false; clearTimeout(expiry); ticket=""; frozen=null;
    $("approval").hidden = $("output").hidden = true; $("summary").textContent="";
    $("evidence").replaceChildren(); const n = inputs().length;
    $("prepare").disabled = !n || n>8 || !$("query").value.trim() || revision === null;
    msg(n>8 ? "一次最多核对 8 项，请减少选择。" : "这次选择尚未授权核对。");
  }
  async function load() {
    clear("正在读取本节点的可选来源…", false);
    const my=epoch; $("load").disabled=true; busy=true;
    try {
      const s = await request("session");
      if (my!==epoch) return;
      if (s.memory_sources!==true) throw new Error("403");
      csrf=s.csrf; device=s.device_id;
      const d = await request("memory/sources",{});
      if (my!==epoch) return;
      if (d.device_id!==device) throw new Error("401");
      revision=d.revision;
      choices("agenda","日程",d.agenda); choices("messages","用户原话（节选）",d.messages);
      $("pick").hidden=false; $("clear").disabled=false; busy=false; $("load").disabled=false;
      idle=setTimeout(()=>clear("本页到时，选择与证据已清除。"), 300000);
      msg("选择仅保留在当前页面。可以随时清空。");
    } catch(err) { fail(my,err); }
  }
  async function prepare() {
    if (busy || revision===null) return;
    const my=epoch, checks=inputs(), scope={query:$("query").value.trim(), revision,
      agenda_ids:checks.filter(x=>x.dataset.kind==="agenda").map(x=>x.value),
      message_ids:checks.filter(x=>x.dataset.kind==="messages").map(x=>x.value)};
    busy=true; $("prepare").disabled=true;
    try {
      const d=await request("memory/prepare",scope);
      if (my!==epoch) return;
      frozen=scope; ticket=d.ticket; $("approval").hidden=false;
      $("summary").textContent="仅核对本次选中的 "+checks.length+" 项，查找「"+scope.query+"」。不会发送给模型。";
      $("confirm").disabled=false; busy=false; $("confirm").focus();
      expiry=setTimeout(()=>clear("一次性许可已过期，请重新选取来源。"),d.expires_in*1000);
      msg("尚未读取查询结果。核对范围无误后再确认。");
    } catch(err) { fail(my,err); }
  }
  async function confirm() {
    if (busy || !frozen || !ticket) return;
    const my=epoch, scope=frozen, t=ticket; frozen=null; ticket=""; clearTimeout(expiry);
    busy=true; $("confirm").disabled=true;
    try {
      const d=await request("memory/preview",{...scope,ticket:t});
      if (my!==epoch) return;
      if (d.device_id!==device || d.revision!==revision) throw new Error("409");
      $("approval").hidden=true; $("summary").textContent=""; $("evidence").replaceChildren();
      for (const e of d.evidence) {
        const li=document.createElement("li"), ref=document.createElement("span");
        const kinds={agenda_original:"原定",agenda_current:"当前",agenda_unchanged:"原定与当前相同",user_quote:"用户原话"};
        li.append(document.createTextNode((kinds[e.kind]||"来源")+"："+(e.scheduled_date?e.scheduled_date+" · ":"")+e.text+(e.truncated?"（节选）":"")));
        ref.className="ref"; ref.textContent=(e.origin==="pc"?"电脑":"云节点")+" · 来源 "+e.source_id+" · 操作 "+e.op_id;
        li.append(ref); $("evidence").append(li);
      }
      busy=false; $("output").hidden=false;
      msg(d.status==="no_evidence" ? "所选范围内没有可核对的证据；这不代表事情没有发生。" :
          d.status==="partial" ? "只展示额度内的证据，可缩小范围再查。" : "仅本节点核对完成。没有请求模型。");
    } catch(err) { fail(my,err); }
  }
  async function watch() {
    if (revision===null || checking || document.hidden) return;
    const my=epoch; checking=true;
    try {
      const d=await request("memory/revision");
      if (my!==epoch) return;
      if (device!==d.device_id || revision!==d.revision) throw new Error("409");
    } catch(err) { fail(my,err); }
    finally { if(my===epoch) checking=false; }
  }
  $("load").addEventListener("click",load); $("clear").addEventListener("click",()=>clear("本页已清空。"));
  $("choices").addEventListener("change",changed); $("query").addEventListener("input",changed);
  $("prepare").addEventListener("click",prepare); $("confirm").addEventListener("click",confirm);
  document.addEventListener("visibilitychange",()=>{if(document.hidden) clear("页面已隐藏，选择与证据已清除。");});
  window.addEventListener("pagehide",()=>clear("本页已清空。",false));
  window.addEventListener("offline",()=>clear("连接中断，选择与证据已清除。",false));
  window.addEventListener("pageshow",e=>{if(e.persisted) clear("返回页面，请重新选择来源。",false);});
  setInterval(watch,1200);
})();
