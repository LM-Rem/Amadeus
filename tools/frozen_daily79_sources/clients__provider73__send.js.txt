(() => {
  "use strict";
  const el=id=>document.getElementById(id), form=el("send"), box=el("current"), consent=el("consent"), go=el("go"), note=el("note");
  let busy=false, epoch=0, ctl=null, owner=null, terminal=false;
  function end(){terminal=true;++epoch;ctl?.abort();box.value="";consent.checked=false;go.disabled=true;note.textContent="此页面已关闭；返回会话重新进入。";}
  async function api(path,buf,s,confirmed=false){
    const headers={Accept:"application/json"};
    if(s){headers["X-CSRF-Token"]=s.csrf;headers["Content-Type"]="application/json";}
    if(confirmed)headers["X-Amadeus-Submit"]="send-current-text-once";
    const r=await fetch("/api/"+path,{method:buf?"POST":"GET",credentials:"same-origin",redirect:"error",cache:"no-store",
      headers,body:buf?JSON.stringify(buf):undefined,signal:ctl.signal});
    if(!r.ok){if([401,403].includes(r.status))end();throw Error("unavailable");}return r.json();
  }
  function same(s){return typeof s?.csrf==="string"&&typeof s?.device_id==="string"&&s.csrf===owner?.csrf&&s.device_id===owner?.device_id;}
  async function enter(){
    go.disabled=true;ctl=new AbortController();
    try{owner=await api("session");if(!terminal&&owner.node==="cloud"&&owner.csrf&&owner.device_id)go.disabled=false;else end();}
    catch{end();}
  }
  box.addEventListener("input",()=>{consent.checked=false;});
  form.addEventListener("submit",async e=>{
    e.preventDefault(); if(!e.isTrusted||terminal||busy||!consent.checked||!box.value.trim()||!owner)return;
    const words=box.value, id=crypto.randomUUID(), current=epoch;
    busy=true;go.disabled=true;box.disabled=true;consent.checked=false;consent.disabled=true;
    try{
      const s=await api("session");if(!same(s)||epoch!==current){end();return;}
      note.textContent="已确认，正在提交一次；不会自动重试。";
      const job=await api("compute/start",{op_id:id,text:words,model:"qwen-flash"},s,true);
      if(terminal||epoch!==current)return;
      box.value="";
      for(let i=0;i<50;i++){
        const result=i===0?job:await api("compute/status",{op_id:id},s);
        if(terminal||epoch!==current)return;
        if(result.status==="done"){note.textContent="已完成。返回会话可查看和朗读答复；朗读为模拟。";return;}
        if(!["running","queued"].includes(result.status))throw Error("not_done");
        await new Promise(ok=>setTimeout(ok,400));
      }
      throw Error("unconfirmed");
    }catch{if(!terminal&&epoch===current)note.textContent="未确认成功。请先回会话核对；失败也可能已计次，不会自动重试。";}
    finally{busy=false;if(!terminal){go.disabled=false;box.disabled=false;consent.disabled=false;}}
  });
  window.addEventListener("pagehide",end);
  document.addEventListener("visibilitychange",()=>{if(document.hidden)end();});
  enter();
})();
