/* Pure page navigation: no fetch, recording, synthetic clicks, storage, timer or business operation. */
(() => {
  "use strict";
  const id=x=>document.getElementById(x), nav=id("studio-quick");
  if(!nav || location.pathname!=="/studio")return;
  const media=matchMedia("(max-width:680px)"), workspace=id("workspace"),chat=id("view-chat"),sync=id("sync-badge");
  const show=()=>media.matches&&!document.hidden&&!workspace.hidden&&!chat.hidden&&
    navigator.onLine&&sync.dataset.off==="false";
  const btn=k=>nav.querySelector('[data-jump="'+k+'"]');
  function paint(){
    nav.hidden=!show();btn("voice").hidden=id("voice-panel").hidden;
    btn("voice").textContent=id("avatar-toggle").hidden?"朗读区":"角色/朗读";
  }
  nav.addEventListener("click",ev=>{
    const b=ev.target.closest("button[data-jump]");
    if(!show()||!b||b.hidden||!nav.contains(b))return;
    const k=b.dataset.jump;
    let target;
    if(k==="reply"){
      const replies=id("messages").querySelectorAll(".message.assistant");
      target=replies.length?replies[replies.length-1]:id("messages");
    }else if(k==="compose")target=id("chat-text");
    else if(k==="mic")target=id("mic-title");
    else if(k==="voice"&&!id("voice-panel").hidden)target=id("voice-state");
    if(!target||target.disabled)return;
    if(!target.hasAttribute("tabindex")&&target.tagName!=="TEXTAREA")target.tabIndex=-1;
    target.focus({preventScroll:true});
    target.scrollIntoView({block:k==="compose"?"center":"start",inline:"nearest",behavior:"instant"});
  });
  const obs=new MutationObserver(paint);
  for(const node of [workspace,chat,sync,id("voice-panel"),id("avatar-toggle")])
    obs.observe(node,{attributes:true,attributeFilter:["hidden","data-off"]});
  media.addEventListener("change",paint);document.addEventListener("visibilitychange",paint);
  addEventListener("offline",paint);addEventListener("online",paint);
  addEventListener("pagehide",()=>{nav.hidden=true;});addEventListener("pageshow",paint);
  paint();
})();
