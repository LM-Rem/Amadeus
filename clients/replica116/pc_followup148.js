"use strict";
// All bodies and claim tokens live only in this tab's RAM. No scheduler, notifications,
// browser storage, cloud API or media access. The replica's existing foreground poll drives tick.
window.AmadeusPCWork148=Object.freeze({mount({api,scope}){
  const by=id=>document.getElementById("work-"+id+"148");
  const toggle=by("enable"), paused=by("paused"), diary=by("diary"), close=by("close"),
        note=by("status"), card=by("card"), list=by("list");
  let epoch=0, enabled=false, busy=0, pending=0, view="", cardKey="", listKey="", retry=false;
  const reasons={off:"跟进已关闭。",ready:"跟进已开启。",quiet:"静默时段，不显示建议。",
    none:"今天、明天没有可提示的日程。",daily_limit:"本机今日的提示已结束。",card:"一条当前日程建议。"};
  const current=(e,o)=>e===epoch&&!!o&&scope()===o;
  function erase(){card.replaceChildren();list.replaceChildren();cardKey=listKey="";}
  function buttons(){
    toggle.textContent=enabled?"关闭本次跟进":"本次登录开启跟进";
    toggle.disabled=!!busy;paused.disabled=!enabled||!!busy;diary.disabled=!!busy;close.hidden=!view;
  }
  function suspend(){++epoch;pending=busy=0;erase();note.textContent="已收起上次结果，等待重新核对。";buttons();}
  function reset(){enabled=false;view="";suspend();note.textContent=reasons.off;}
  const request=(action,x={})=>api("pc-followup",{action,mode:"normal",...x});
  const button=(label,fn)=>{const e=document.createElement("button");e.type="button";e.textContent=label;e.onclick=fn;return e;};
  function itemText(i){return i.title+" · 当前 "+i.current_date+" · 原定 "+i.original_date;}
  function paintCard(r){
    const c=r?.card||null, key=JSON.stringify(c);
    if(key===cardKey)return;
    cardKey=key;card.replaceChildren();if(!c)return;
    const p=document.createElement("p");p.textContent=itemText(c);
    card.append(p,button("忽略此修订",()=>mutate("dismiss",{card:c.token})),button("暂停此项",()=>mutate("pause",{card:c.token})));
  }
  function paintList(r,which){
    const entries=r?.entries||[],key=JSON.stringify([which,entries]);if(key===listKey)return;
    listKey=key;list.replaceChildren();if(!which)return;
    if(!entries.length){const li=document.createElement("li");li.textContent=which==="paused"?"没有已暂停的日程。":"今天没有仍有效的日程变更。";list.append(li);return;}
    for(const i of entries){const li=document.createElement("li");li.textContent=itemText(i)+" ";
      if(which==="paused")li.append(button("恢复跟进",()=>mutate("resume",{id:i.id,op_id:i.op_id})));list.append(li);}
  }
  function failure(){erase();note.textContent="无法核对最新来源，已清除旧结果。";}
  async function tick(){
    const owner=scope();if(!owner||busy||pending)return;
    const e=epoch, ticket=++pending;
    try{
      const s=await request("status");if(!current(e,owner))return;
      enabled=s.enabled===true;if(!enabled&&view==="paused")view="";
      const which=view;
      const [r,entries]=await Promise.all([enabled?request("next"):s,which?request(which):null]);
      if(!current(e,owner)||which!==view)return;
      enabled=r.enabled===true;
      if(!enabled&&view==="paused")view="";
      note.textContent=reasons[r.reason]||"已核对最新来源。";paintCard(r);paintList(entries,view);buttons();
    }catch{if(current(e,owner))failure();}
    finally{if(e===epoch&&ticket===pending)pending=0;}
  }
  function changed(){
    // A known source change invalidates every rendered list/card BEFORE async reread.
    // Never pre-empt a mutation that may already be in flight; its completion rereads instead.
    if(busy){erase();return;}
    suspend();void tick();
  }
  async function mutate(action,x={}){
    const owner=scope();if(!owner||busy)return;
    suspend();const e=epoch;busy=1;buttons();
    try{
      const r=await request(action,x);if(!current(e,owner))return;
      enabled=r.enabled===true;if(!enabled&&view==="paused")view="";
    }catch{if(current(e,owner))failure();}
    finally{if(current(e,owner)){busy=0;buttons();void tick();}}
  }
  function choose(which){if(!scope()||busy)return;view=which;suspend();void tick();}
  toggle.onclick=()=>mutate(enabled?"disable":"enable");
  paused.onclick=()=>choose("paused");diary.onclick=()=>choose("diary");close.onclick=()=>choose("");
  return {tick,changed,reset,suspend};
}});
