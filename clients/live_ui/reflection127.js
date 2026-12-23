/* User-selected ordinary-memory review; no automatic persistence or model call. */
(() => {
  "use strict";
  const $ = id => document.getElementById(id);
  const beijingDate = ms => new Intl.DateTimeFormat("sv-SE", {timeZone:"Asia/Shanghai",year:"numeric",month:"2-digit",day:"2-digit"}).format(new Date(ms));
  function create({apiJson, getSession, isPrivate, getRevision, onUnauthorized}) {
    let serial = 0, shown = null, busy = false, validationCtl = null;
    const inflight = new Set();
    const panel = $("panel-reflection"), start = $("reflection-start"), end = $("reflection-end"), list = $("reflection-sources"), result = $("reflection-result"), output = $("reflection-text"), status = $("reflection-status"), draftButton = $("reflection-draft"), reviewButton = $("reflection-review");
    const selected = () => [...list.querySelectorAll("input[type=checkbox]:checked")].map(e => e.value);
    function controls() {
      reviewButton.disabled = busy || isPrivate();
      const n = selected().length;
      for (const box of list.querySelectorAll("input[type=checkbox]")) box.disabled = busy || isPrivate();
      draftButton.disabled = busy || isPrivate() || !shown || n<1 || n>8;
    }
    function clear(message="") {
      serial++; validationCtl?.abort(); validationCtl = null;
      for(const ctl of inflight)ctl.abort();inflight.clear();
      shown = null; busy = false;
      list.replaceChildren(); output.textContent = ""; result.hidden = true;
      status.textContent = message; controls();
    }
    function open() {
      clear();
      if (!getSession() || isPrivate()) { status.textContent="私密会话不读取普通记忆。"; return; }
      end.value = beijingDate(Date.now()); start.value = beijingDate(Date.now()-6*86400000);
    }
    function revisionChanged(revision) {
      if (shown && shown.revision !== revision) clear("来源已变化，请重新核对。");
    }
    function valid(epoch, owner) {return serial===epoch && getSession()===owner && !!owner && !isPrivate() && !panel.hidden && navigator.onLine;}
    async function readAction(body,epoch,owner) {
      const ctl=new AbortController();inflight.add(ctl);
      const timer=setTimeout(()=>{if(valid(epoch,owner))clear("核对超时，请重新查找。");else ctl.abort();},10000);
      try{return await apiJson("/api/live/reflection",body,{signal:ctl.signal});}
      finally{clearTimeout(timer);inflight.delete(ctl);}
    }
    function sourceRow(source, day, suggested) {
      const label=document.createElement("div");label.className="reflection-source";
      const box=document.createElement("input");box.type="checkbox";box.value=source.op_id;box.checked=suggested.has(source.op_id);box.setAttribute("aria-label",`选择 ${day} 的对话来源`);
      const data=document.createElement("div"), meta=document.createElement("small"), text=document.createElement("div");
      meta.textContent=`${day} · ${source.origin} · ${source.label || source.kind || "普通对话"}${source.reason?" · "+source.reason:""}`;
      text.textContent=`你：${source.user_text}\nAmadeus（当时的原答）：${source.assistant_zh}`;
      const check=document.createElement("button"), original=document.createElement("pre");
      check.className="mini-btn";check.type="button";check.textContent="核对完整原文";original.className="reflection-draft";original.hidden=true;
      check.addEventListener("click",async()=>{
        if(!shown||isPrivate()||busy||!getSession())return;
        if(!original.hidden){original.hidden=true;original.textContent="";return;}
        const chosen=shown,epoch=serial,owner=getSession();check.disabled=true;
        try{
          const out=await readAction({action:"source",mode:"normal",start:chosen.start,end:chosen.end,revision:chosen.revision,view:chosen.view,op_id:source.op_id},epoch,owner);
          if(!valid(epoch,owner))return;
          if(out.revision!==chosen.revision||out.mode!=="normal"||out.source?.op_id!==source.op_id)throw Error("stale_source");
          original.textContent=`你：${out.source.user_text}\nAmadeus：${out.source.answer}`;original.hidden=false;
        }catch(e){if(!valid(epoch,owner))return;if(e.status===401){onUnauthorized();return;}clear("原文来源已变化，请重新核对。");}
        finally{check.disabled=false;}
      });
      data.append(meta,text,check,original);label.append(box,data);
      box.addEventListener("change",()=>{if(selected().length>8)box.checked=false;output.textContent="";result.hidden=true;controls();});
      return label;
    }
    async function review(e) {
      e?.preventDefault();if(!getSession()||isPrivate()||busy)return;
      const first=start.value,last=end.value;clear();busy=true;controls();
      const epoch=serial,owner=getSession(),rev=getRevision();status.textContent="正在核对来源…";
      try {
        const out=await readAction({action:"review",mode:"normal",start:first,end:last},epoch,owner);
        if(!valid(epoch,owner))return;
        if(getRevision()!==rev && getRevision()!==out.revision){clear("来源已变化，请重新核对。");return;}
        if(out.mode!=="normal" || out.start!==first || out.end!==last || !Array.isArray(out.days))throw Error("bad_review");
        shown=out;const suggested=new Set((out.recommended||[]).slice(0,8));
        for(const day of out.days){
          const h=document.createElement("strong");h.textContent=day.day+(day.partial?"（仅近期有效记录）":"");list.append(h);
          for(const source of day.sources||[])list.append(sourceRow(source,day.day,suggested));
        }
        const count=list.querySelectorAll("input[type=checkbox]").length;
        status.textContent=count?`找到 ${count} 条有来源的记录，已推荐若干条，可勾选 1–8 条。`:"这段时间没有可用的普通对话来源。";
      }catch(e){if(!valid(epoch,owner))return;if(e.status===401){onUnauthorized();return;}clear("无法核对，请检查日期范围（最多七天）或稍后重试。");}
      finally{if(serial===epoch){busy=false;controls();}}
    }
    async function draft(){
      if(!shown||busy||isPrivate()||!getSession())return;
      const ids=selected();if(ids.length<1||ids.length>8)return;
      const chosen=shown,epoch=++serial,owner=getSession(),rev=getRevision();busy=true;controls();output.textContent="";result.hidden=true;status.textContent="重新核对所选来源并整理…";
      try{
        const out=await readAction({action:"draft",mode:"normal",start:chosen.start,end:chosen.end,revision:chosen.revision,view:chosen.view,selected:ids},epoch,owner);
        if(!valid(epoch,owner))return;
        if((getRevision()!==rev&&getRevision()!==out.revision)||out.revision!==chosen.revision||out.mode!=="normal"||typeof out.draft?.text!=="string"){clear("来源已变化，请重新核对。");return;}
        if (selected().join("|") !== ids.join("|")) { output.textContent=""; result.hidden=true; status.textContent="选择已变化，请重新整理。"; return; }
        output.textContent=out.draft.text;result.hidden=false;status.textContent="草稿仅在本页显示，未保存或发送。";
      }catch(e){if(!valid(epoch,owner))return;if(e.status===401){onUnauthorized();return;}clear("来源可能已变化或无法核对，请重新查找。");}
      finally{if(serial===epoch){busy=false;controls();}}
    }
    async function validateVisible() {
      if (!shown || busy || validationCtl || isPrivate() || panel.hidden || document.hidden || !$("modal-history").open || !navigator.onLine || !getSession()) return;
      const epoch=serial, owner=getSession(), chosen=shown, ctl=new AbortController(); validationCtl=ctl;
      const timeout=setTimeout(()=>{if(validationCtl===ctl && valid(epoch,owner))clear("来源核对超时，请重新查找。");else ctl.abort();},8000);
      try {
        const out=await apiJson("/api/live/reflection",{action:"validate",mode:"normal",start:chosen.start,end:chosen.end,revision:chosen.revision,view:chosen.view},{signal:ctl.signal});
        if(!valid(epoch,owner))return;
        if(out.mode!=="normal"||out.revision!==chosen.revision||out.view!==chosen.view)clear("来源已变化，请重新核对。");
      } catch(e) {
        if(!valid(epoch,owner)||ctl.signal.aborted)return;
        if(e.status===401){onUnauthorized();return;}clear("来源已变化或无法核对，请重新查找。");
      } finally { clearTimeout(timeout); if(validationCtl===ctl)validationCtl=null; }
    }
    window.setInterval(validateVisible,10000);
    document.addEventListener("visibilitychange",()=>{if(document.hidden)clear("页面已隐藏，请重新核对。");});
    window.addEventListener("pagehide",()=>clear());
    $("reflection-form").addEventListener("submit",review);draftButton.addEventListener("click",draft);
    for(const date of [start,end])date.addEventListener("change",()=>clear());
    $("modal-history").addEventListener("close",()=>clear());window.addEventListener("offline",()=>clear("连接已中断，请重新核对。"));
    return {open,clear,revisionChanged};
  }
  window.AmadeusReflection127=Object.freeze({create});
})();
