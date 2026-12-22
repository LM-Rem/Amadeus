(() => {
  "use strict";
  const el=id=>document.getElementById(id), audio=el("audio");
  let mode="mock", planYuan=null, owner=null, turn=null, op=null, epoch=0, ctl=null, parts=[], url=null, active=false, checking=false, closed=false;
  const note=text=>{el("note").textContent=text;};
  async function session(){
    const r=await fetch("/api/session",{credentials:"same-origin",cache:"no-store",redirect:"error"});
    if(!r.ok)throw Error();return r.json();
  }
  function clearAudio(){
    audio.pause();audio.removeAttribute("src");audio.load();audio.hidden=true;
    if(url) URL.revokeObjectURL(url);url=null;
  }
  function stop(message,forget=false){
    const id=turn, pending=op, previous=owner; ++epoch; ctl?.abort();ctl=null;active=false;turn=null;op=null;parts=[];
    clearAudio();el("review").hidden=true;el("segment").replaceChildren();el("ja").textContent=el("zh").textContent="";
    el("say-ok").checked=false;el("say").disabled=el("stop").disabled=true;
    el("ask-ok").checked=false;if(forget){owner=null;el("words").value="";closed=true;}
    el("ask").disabled=!owner||closed;
    if((id||pending)&&previous)fetch("/api/current76/stop",{method:"POST",headers:{"Content-Type":"application/json","X-CSRF-Token":previous.csrf},
      credentials:"same-origin",cache:"no-store",redirect:"error",keepalive:true,body:JSON.stringify(id?{turn:id}:{op_id:pending})}).catch(()=>{});
    dispatchEvent(new CustomEvent("amadeus-current-stop",{detail:{closed:!!forget}}));
    note(message);
  }
  async function api(action,data,signal){
    const r=await fetch("/api/current76/"+action,{method:"POST",headers:{"Content-Type":"application/json","X-CSRF-Token":owner.csrf},
      credentials:"same-origin",cache:"no-store",redirect:"error",signal,body:JSON.stringify(data)});
    if(!r.ok){const error=(await r.json().catch(()=>({}))).error;
      throw Error(error==="usage_needs_review"?"usage_needs_review":"request_refused");}return r;
  }
  function choose(){
    clearAudio();el("say-ok").checked=false;el("say").disabled=true;
    const i=Number(el("segment").value),p=parts[i];
    el("ja").textContent=p?.ja||"";el("zh").textContent=p?.zh||"";
    const soft=mode==="beijing-soft";
    const priced=soft?Number.isInteger(p?.estimateNano)&&p.estimateNano>0:
      mode!=="beijing-strict"||Number.isInteger(p?.reserveFen)&&p.reserveFen>0;
    el("consent-text").textContent=soft?(priced?
      "同意仅发送此段日语。北京百炼 Maia；本地估算 "+(p.estimateNano/1e9).toFixed(5)+" 元。月目标 "+planYuan+" 元是软预算，账单可能超额；用量不清时停发。":
      "这段不适用已核准的用量规则，不能发送。"):mode!=="beijing-strict"?"仅同意这段显示的日语原文，本次占用一次语音请求":
      !priced?"这段文字暂无核准的计价规则，不能发给语音服务。":
      "同意仅将以上日语发送给北京百炼（Maia），本次先预留 "+p.reserveFen+" 分和一次请求。不自动重试。";
    el("say-ok").disabled=active||!p||p.used||!priced;
  }
  function paint(data){
    parts=data.parts;mode=data.mode;planYuan=data.planYuan??null;el("segment").replaceChildren(...parts.map((p,i)=>{
      const o=document.createElement("option");o.value=String(i);o.textContent=(i+1)+" / "+parts.length+(p.used?" · 已使用":"");return o;}));
    el("route").textContent=data.mode==="mock"?"本机模拟音，不向任何供应商发送。":mode==="beijing-soft"?"北京百炼 · qwen3-tts-flash · Maia 日语。按同一响应的用量对账，软预算不是供应商硬停。不发中文、问题或历史。":mode==="beijing-strict"?"北京百炼 · qwen3-tts-flash · Maia 日语。只发所选句，不发中文、问题或历史。本地预留不等于实际账单。":"外部语音服务，可能计费。只发送所选日语，不发送中文字幕、问题或历史。";
    el("review").hidden=false;choose();
  }
  el("question").addEventListener("submit",async e=>{
    e.preventDefault();if(!e.isTrusted||!owner||closed||!el("ask-ok").checked||!el("words").value.trim())return;
    const words=el("words").value;stop("正在处理已确认的问题。");
    const n=epoch, id=op=crypto.randomUUID();ctl=new AbortController();el("ask").disabled=true;el("stop").disabled=false;
    try{
      const fresh=await session();
      if(n!==epoch)return;if(fresh.csrf!==owner.csrf||fresh.device_id!==owner.device_id){stop("会话已改变，请重新进入。",true);return;}
      const first=await (await api("new",{op_id:id,text:words,confirm_current_text:true},ctl.signal)).json();if(n!==epoch)return;
      turn=first.turn;el("words").value="";
      for(let i=0;i<70;i++){
        const result=await(await api("show",{turn},ctl.signal)).json();if(n!==epoch)return;
        if(result.status==="done"){el("ask").disabled=false;paint(result);note("答复已到。未生成语音，先选择并核对本段。");return;}
        if(!["queued","running"].includes(result.status))throw Error();
        await new Promise(resolve=>setTimeout(resolve,300));if(n!==epoch)return;
      }throw Error();
    }catch{if(n===epoch)stop("本轮未确认或已失效；不会重发。");}
  });
  el("words").addEventListener("input",()=>{el("ask-ok").checked=false;});
  el("segment").addEventListener("change",choose);
  el("say-ok").addEventListener("change",()=>{el("say").disabled=!el("say-ok").checked||active;});
  el("say").addEventListener("click",async e=>{
    if(!e.isTrusted||!turn||!owner||active||!el("say-ok").checked)return;
    const n=epoch,i=Number(el("segment").value);if(!Number.isInteger(i)||!parts[i]||parts[i].used)return;
    active=true;parts[i].used=true;el("segment").disabled=true;el("say-ok").checked=false;el("say").disabled=el("say-ok").disabled=true;
    clearAudio();note("已确认本段。取消不能撤回已经到达语音端的文字，也不会返还已扣次数。");
    try{
      const request={turn,index:i,consent:"send-reviewed-japanese-segment-once"};
      if(mode==="beijing-strict"){
        request.consent="send-this-japanese-segment-once-to-beijing-maia-with-reservation";
        request.reserveFen=parts[i].reserveFen;
      }else if(mode==="beijing-soft"){
        request.consent="send-this-japanese-segment-once-to-beijing-maia-soft-bill-may-exceed-v1";
        request.planYuan=planYuan;request.estimateNano=parts[i].estimateNano;
      }
      const r=await api("speak",request,ctl.signal);
      if(n!==epoch)return;
      if(r.headers.get("Content-Type")!=="audio/wav")throw Error();
      const blob=await r.blob();if(n!==epoch)return;
      url=URL.createObjectURL(blob);audio.src=url;audio.hidden=false;
      note("已生成这一段。点播放器试听；重新播放已返回音频不会再次请求。");
    }catch(error){if(n===epoch)note(error.message==="usage_needs_review"?
      "本次用量未核实，已停发此账本的后续请求。请先核对供应商记录，不要重试。":
      "本段没有可用音频；不自动重试。");}
    finally{el("segment").disabled=false;if(n===epoch){active=false;el("segment").selectedOptions[0].textContent=(i+1)+" / "+parts.length+" · 已使用";}}
  });
  setInterval(async()=>{
    if(!owner||closed||checking||!turn||!parts.length)return;
    checking=true;const n=epoch;
    try{const state=await(await api("show",{turn},ctl.signal)).json();if(n===epoch&&state.status!=="done")throw Error();}
    catch{if(n===epoch)stop("会话、来源或连接已失效，停止播放并清除本页。",true);}
    finally{checking=false;}
  },850);
  el("stop").addEventListener("click",()=>stop("本轮已停止。"));
  addEventListener("keydown",e=>{if(e.key==="Escape")stop("本轮已停止。");});
  addEventListener("pagehide",()=>stop("页面已关闭。",true));
  addEventListener("offline",()=>stop("网络已断开，旧语音已丢弃。",true));
  document.addEventListener("visibilitychange",()=>{if(document.hidden)stop("页面已离开，请返回会话重新进入。",true);});
  session().then(s=>{if(!closed&&s.node==="cloud"&&s.csrf&&s.device_id){owner=s;el("ask").disabled=false;}}).catch(()=>stop("请重新登录。",true));
})();
