// This script is served only by the explicit local whole-turn source candidate.
(() => {
  "use strict";
  const el=id=>document.getElementById(id),audio=el("audio"),feedback=s=>{el("status95").textContent=s;};
  if(!audio||!el("quote95"))return;
  const consent={mock:"read-this-reviewed-ordered-turn-mock-once",
    "beijing-strict":"send-this-reviewed-ordered-turn-to-beijing-maia-strict-once",
    "beijing-soft":"send-this-reviewed-ordered-turn-to-beijing-maia-soft-bill-may-exceed-once"};
  let gen=0,turn=null,owner=null,offer=null,cursor=null,run=null,loading=null,closed=false;
  const urls=new Set();
  const release=u=>{if(urls.delete(u))URL.revokeObjectURL(u);};
  function clearMedia(){
    audio.pause();audio.removeAttribute("src");audio.load();audio.hidden=true;
    for(const u of [...urls])release(u);
  }
  function reset(reason,notify=false){
    const t=turn,o=owner;gen++;loading?.abort();loading=null;
    if(run){run.ctl.abort();clearMedia();}
    run=null;cursor=null;offer=null;turn=null;owner=null;
    el("plan95").hidden=true;el("lines95").replaceChildren();el("summary95").textContent="";
    el("agree95").checked=false;el("start95").disabled=el("quote95").disabled=true;
    el("cancel95").hidden=el("play95").hidden=true;el("segment").disabled=false;feedback(reason);
    if(notify&&t&&o)fetch("/api/turn95/stop",{method:"POST",credentials:"same-origin",cache:"no-store",
      redirect:"error",keepalive:true,headers:{"Content-Type":"application/json","X-CSRF-Token":o.csrf},
      body:JSON.stringify({turn:t})}).catch(()=>{});
  }
  async function api(action,data,signal){
    const r=await fetch("/api/turn95/"+action,{method:"POST",credentials:"same-origin",cache:"no-store",redirect:"error",signal,
      headers:{"Content-Type":"application/json","X-CSRF-Token":owner.csrf},body:JSON.stringify(data)});
    if(!r.ok){let m=await r.json().catch(()=>({}));throw Error(typeof m.error==="string"?m.error:"refused");}return r;
  }
  const explain=e=>({turn_budget_insufficient:"剩余次数或预算不足以覆盖整轮，可以改选单段。",
    provider_turn_disabled:"运营设置未启用付费整轮，保留逐段选择。",usage_needs_review:"用量尚未核实，不能继续。",
    usage_or_budget_needs_review:"计量或额度未确认，已停止后续请求，不重试。",turn_unpriced:"本轮含无法核准计价的句段，可改选单段。",
    turn_already_used:"本轮已有尝试过的句段，不能整轮重发。"}[e.message]||"本轮已失效或无法确认，不自动重试。");
  addEventListener("amadeus-turn95-ready",async e=>{
    reset("");if(closed||typeof e.detail?.turn!=="string")return;
    const n=gen,t=e.detail.turn;
    try{const r=await fetch("/api/session",{credentials:"same-origin",cache:"no-store",redirect:"error"});
      if(!r.ok)throw Error();const s=await r.json();
      if(n===gen&&!document.hidden&&s.csrf&&s.device_id){owner=s;turn=t;el("quote95").disabled=false;}
    }catch{if(n===gen)reset("请重新登录。");}
  });
  el("quote95").addEventListener("click",async e=>{
    if(!e.isTrusted||!turn||!owner||run||loading)return;
    const n=gen;loading=new AbortController();el("quote95").disabled=true;
    try{const p=await(await api("quote",{turn},loading.signal)).json();if(n!==gen)return;
      if(!consent[p.mode]||!Array.isArray(p.rows)||p.total!==p.rows.length||p.total<1||p.total>8)throw Error();
      offer=p;el("lines95").replaceChildren(...p.rows.map(row=>{const li=document.createElement("li");
        li.textContent=row.ja+"　"+row.zh;return li;}));
      const route=p.mode==="mock"?"本机模拟音，没有供应商费用。":p.mode==="beijing-strict"?
        "北京百炼 Maia；整轮本地预留最多 "+p.estimate+" 分，不是实际账单。":
        "北京百炼 Maia；整轮估算 "+(p.estimate/1e9).toFixed(5)+" 元，月目标 "+p.tier+" 元是软预算，账单可能超额。";
      el("summary95").textContent=p.total+" 段，最多 "+p.total+" 次请求。"+route+" 只处理下列日语；随时按 Esc。";
      el("plan95").hidden=false;el("agree95").checked=false;el("start95").disabled=true;feedback("此报价没有生成语音。");
    }catch(e){if(n===gen){offer=null;feedback(explain(e));}}
    finally{if(n===gen){loading=null;el("quote95").disabled=!!run;}}
  });
  el("agree95").addEventListener("change",()=>{el("start95").disabled=!offer||!el("agree95").checked||!!run;});
  function activeMedia(r){return run===r&&r.active&&audio.currentSrc===r.active.url&&audio.src===r.active.url;}
  function stage(r){
    if(run!==r||r.active||!r.ready)return;
    r.active=r.ready;r.ready=null;r.started=false;
    el("play95").hidden=true;audio.src=r.active.url;audio.hidden=false;audio.load();
    el("ja").textContent=offer.rows[r.active.i].ja;el("zh").textContent=offer.rows[r.active.i].zh;
    feedback("第 "+(r.active.i+1)+" / "+offer.total+" 段。");
    const clip=r.active;
    audio.play().catch(()=>{if(run===r&&r.active===clip&&!r.started){el("play95").hidden=false;feedback("浏览器未自动播放，请点播放。未预取下一段。");}});
  }
  async function pull(r){
    if(run!==r||r.pending||r.ready||r.next>=offer.total)return;
    if(r.next>0&&(!r.active||!r.started||r.next!==r.active.i+1))return;
    const i=r.next++;r.pending=true;
    try{const response=await api("next",{turn,index:i,cursor},r.ctl.signal);
      if(response.headers.get("Content-Type")!=="audio/wav")throw Error();
      const step=response.headers.get("X-Amadeus-Turn-Step"),blob=await response.blob();
      if(run!==r)return;if(!step||!blob.size)throw Error();
      cursor=step;const url=URL.createObjectURL(blob);urls.add(url);r.ready={i,url};r.pending=false;stage(r);
    }catch(e){if(run===r)reset(explain(e),true);}
  }
  el("play95").addEventListener("click",e=>{if(e.isTrusted&&run?.active)audio.play().catch(()=>feedback("仍不能播放，请核对浏览器音频权限。不会再次生成。"));});
  audio.addEventListener("playing",()=>{const r=run;if(!r||!activeMedia(r)||audio.paused||r.started)return;
    el("play95").hidden=true;r.started=true;pull(r);});
  audio.addEventListener("ended",()=>{const r=run;if(!r||!activeMedia(r)||!audio.ended||!r.started)return;
    r.completed=r.active.i+1;release(r.active.url);r.active=null;r.started=false;
    if(r.completed===offer.total){const count=r.completed;reset("本轮 "+count+" 段已播完，不会重播。");return;}
    stage(r);
  });
  audio.addEventListener("error",()=>{if(run&&activeMedia(run))reset("播放器未能播放这一段，已停止；不会再次生成。",true);});
  el("start95").addEventListener("click",async e=>{
    if(!e.isTrusted||!offer||!el("agree95").checked||run||loading)return;
    const n=gen;loading=new AbortController();el("start95").disabled=el("quote95").disabled=true;
    el("agree95").checked=false;
    try{const a=await(await api("approve",{turn,offer:offer.offer,consent:consent[offer.mode]},loading.signal)).json();
      if(n!==gen)return;cursor=a.cursor;if(!cursor)throw Error();
      run={ctl:new AbortController(),pending:false,ready:null,active:null,started:false,next:0,completed:0};
      el("cancel95").hidden=false;el("segment").disabled=el("say").disabled=el("say-ok").disabled=true;
      feedback("本轮已确认，正在生成第一小段。");await pull(run);
    }catch(e){if(n===gen)reset(explain(e),true);}
    finally{if(n===gen)loading=null;}
  });
  el("cancel95").addEventListener("click",()=>el("stop").click());
  addEventListener("amadeus-current-stop",e=>{closed=!!e.detail?.closed;reset("已停止整轮。",true);});
  addEventListener("offline",()=>reset("已断线，不自动续播。",true));
  addEventListener("pagehide",()=>reset("",true));
})();
