/* Independent PC bindings for the daily Web surface. Only the verified local renderer and
 * PC speech/recognition adapters are used. Only verified, explicitly remembered local roles may be cached. */
"use strict";
window.AmadeusPCMedia157 = (() => {
  function mount({api, scope, wav, notify, putDraft, getVoice}) {
    const $=id=>document.getElementById(id), btn=$("btn-voice-toggle"), host=$("pc-asr-host");
    const make=(tag,cls,text)=>{const n=document.createElement(tag);if(cls)n.className=cls;if(text)n.textContent=text;return n;};
    const read=make("button","mini-btn","朗读");read.type="button";read.id="pc-read-turn";
    read.title="用设置中的电脑声线朗读本次回答";btn.parentElement.insertBefore(read,btn);
    // Legacy controls that don't need a second visible widget. The actual role chooser is
    // inside the opaque frame; the actual voice selector is the shared Settings tab.
    const auto=make("input"),pack=make("input"),voices=make("select"),speech=make("span");
    pack.type="file";auto.type="checkbox";
    const controls={
      "pc-stage133":$("avatar-stage"),"pc-audio133":$("live-audio"),"pc-stage-note133":$("a-note"),
      "pc-speech-note133":speech,"pc-pack133":pack,"pc-open133":$("a-open"),"pc-hide133":$("a-close"),
      "pc-read133":read,"pc-stop133":$("btn-stop"),"pc-ahead139":$("speech-prefetch-optin"),
      "pc-auto133":auto,"pc-voice133":voices,"pc-no-voice133":make("span"),
      "pc-sub-zh133":make("span"),"pc-sub-ja133":make("span")
    };
    let identity="",session=null,showJa=false,watchTimer=0,liveTurn=null,asr=null,asrDialog=null,ready=false;
    function toast(text){if(text)notify?.(text);}
    function syncToggle(){
      btn.setAttribute("aria-pressed",String(auto.checked));btn.classList.toggle("active",auto.checked);
      btn.title=auto.checked?"自动朗读：已开启（仅本机）":"自动朗读：已关闭（点击开启，仅本机）";
      $("voice-toggle-icon").querySelector("use")?.setAttribute("href",auto.checked?"#i-vol-on":"#i-vol-off");
    }
    function setLang(){const on=showJa&&!!$("caption-ja").textContent;$("caption-ja").hidden=!on;$("btn-lang").setAttribute("aria-pressed",String(showJa));}
    function labels(t,index=-1){
      const p=index<0?null:t.parts[index];
      $("caption-zh").textContent=p?p.zh:t.parts.map(v=>v.zh).join("");
      $("caption-ja").textContent=p?p.ja:t.parts.map(v=>v.ja).join("");setLang();
      const n=$("seg-indicator");n.hidden=t.parts.length<2;n.textContent=p?(index+1)+" / "+t.parts.length:t.parts.length+" 段";
      $("caption-box").hidden=false;
    }
    function poll(){
      clearTimeout(watchTimer);if(!liveTurn||document.hidden)return;
      const saved=liveTurn;watchTimer=setTimeout(async()=>{await stage.watch();if(saved===liveTurn)poll();},2400);
    }
    function clear(){
      liveTurn=null;clearTimeout(watchTimer);watchTimer=0;
      $("caption-ja").textContent=$("caption-zh").textContent=$("seg-indicator").textContent="";
      $("seg-indicator").hidden=$("caption-box").hidden=true;setLang();
    }
    // Only an explicitly selected .av86 is stored. No filename/path, credential, transcript,
    // thumbnail or audio; no cross-origin address or fetch. Browser storage can be evicted.
    const remember=make("button","btn-ghost","记住本机角色包…"), picker=make("input");picker.id="pc-remember-file";
    remember.type="button";remember.id="pc-remember-role";picker.type="file";picker.accept=".av86";picker.hidden=true;
    const erase=$("a-clear-cache");erase.textContent="清除此浏览器记住的角色";erase.parentElement.append(remember,picker);
    let cacheEpoch=0,tx=null,approval=null,opened=false,tried="",pickerEpoch=-1;
    const ordinaryScope=()=>{const sc=scope();return !document.hidden&&sc?.mode==="ordinary"&&session&&sc.owner?sc:null;};
    const eligible=(epoch,sc)=>{const a=ordinaryScope();return !!a&&!!sc&&cacheEpoch===epoch&&a.csrf===sc.csrf&&a.owner===sc.owner;};
    function invalidate(){++cacheEpoch;approval=null;pickerEpoch=-1;picker.value="";if(tx){try{tx.abort();}catch{}tx=null;}}
    function availability(){
      const allowed=!!window.indexedDB&&!!ordinaryScope();remember.hidden=erase.hidden=!allowed;
      // The server starts the conflicting cloud cache action disabled. Only enable the PC-local
      // action after authentication in an ordinary foreground session; update all inherited labels.
      remember.disabled=erase.disabled=!allowed;erase.setAttribute("aria-disabled",String(!allowed));
      erase.title=allowed?"清除当前浏览器、当前设备名称记住的角色":"普通会话登录后可清除本浏览器角色";
      erase.setAttribute("aria-label",erase.title);
    }
    async function cache(op,sc,epoch,buf){
      const name="amadeus-private-pc-role-v1",dbs=window.indexedDB;
      if(!dbs||!eligible(epoch,sc))return;
      // device_id/CSRF rotate on every login. Use the explicitly named local browser profile
      // inside this authenticated origin, not a session token or a raw login/device label.
      const label=session?.device_name;if(typeof label!=="string"||!label||label.length>64)throw Error("no_local_profile");
      const digest=await window.crypto.subtle.digest("SHA-256",new TextEncoder().encode("role-v1:"+label));
      const key=Array.from(new Uint8Array(digest),v=>v.toString(16).padStart(2,"0")).join("");
      if(op!=="put"&&typeof dbs.databases==="function"&&!(await dbs.databases()).some(x=>x.name===name))return;
      if(!eligible(epoch,sc))return;
      return await new Promise((resolve,reject)=>{
        const req=dbs.open(name,1);req.onupgradeneeded=()=>{if(eligible(epoch,sc))req.result.createObjectStore("roles");else req.transaction.abort();};
        req.onerror=()=>reject(Error("browser_store_unavailable"));
        req.onsuccess=()=>{const db=req.result;db.onversionchange=()=>db.close();
          if(!eligible(epoch,sc)){db.close();resolve();return;}
          try{const tr=db.transaction("roles",op==="get"?"readonly":"readwrite");tx=tr;
            const store=tr.objectStore("roles");let got;
            if(op==="get"){const r=store.get(key);r.onsuccess=()=>{got=r.result;};}
            else if(op==="put")store.put(buf,key);else store.delete(key);
            const end=()=>{if(tx===tr)tx=null;db.close();};tr.oncomplete=()=>{end();resolve(got);};
            tr.onabort=tr.onerror=()=>{end();reject(Error("browser_store_failed"));};
          }catch(e){db.close();reject(e);}
        };
      });
    }
    async function restoreRole(){
      availability();const sc=ordinaryScope();if(!sc||!window.indexedDB||opened||tried===sc.csrf)return;
      tried=sc.csrf;const epoch=cacheEpoch;
      try{const buf=await cache("get",sc,epoch);if(buf instanceof ArrayBuffer&&eligible(epoch,sc)&&!opened)stage.openBuffer(buf);}
      catch{if(eligible(epoch,sc))$("a-note").textContent="浏览器未能读取已记住的角色。仍可手动载入。";}
    }
    remember.title="记住角色：只存于本浏览器，使用相同设备名称登录普通会话时自动载入；不上传。共用浏览器请勿记住。";
    remember.onclick=()=>{if(!ordinaryScope())return;invalidate();pickerEpoch=cacheEpoch;picker.click();};
    picker.onchange=async()=>{
      const sc=ordinaryScope(),epoch=pickerEpoch,file=picker.files?.[0];picker.value="";
      if(!file||!eligible(epoch,sc))return;
      if(!/\.av86$/i.test(file.name)||file.size<144||file.size>12*1024*1024){toast("请选择不超过 12 MiB 的 .av86 角色包。");return;}
      try{const buf=await file.arrayBuffer();if(!eligible(epoch,sc)||!stage.openBuffer(buf.slice(0)))return;
        approval={sc,epoch,buf};}
      catch{if(eligible(epoch,sc))toast("无法读取本机角色文件。");}
    };
    function saveIfApproved(){
      const a=approval;approval=null;if(!a||!eligible(a.epoch,a.sc))return;
      void cache("put",a.sc,a.epoch,a.buf).then(()=>{if(eligible(a.epoch,a.sc))toast("本浏览器已记住验证通过的角色，下次普通登录会自动载入。");})
        .catch(()=>{if(eligible(a.epoch,a.sc))toast("角色已载入，但浏览器未能保存，下次需要重新选择。");});
    }
    erase.onclick=async()=>{const sc=ordinaryScope();if(!sc)return;invalidate();const epoch=cacheEpoch;tried=sc.csrf;
      try{await cache("delete",sc,epoch);if(eligible(epoch,sc))toast("已清除记住的角色；本次已载入的角色可继续使用。");}
      catch{if(eligible(epoch,sc))toast("清除失败，请重试或在浏览器中清除此站点数据。");}
    };
    const stage=window.AmadeusPCStage133.mount({scope,api,wav,view:{
      control:id=>controls[id],voice:()=>getVoice?.()||"",retainCaption:true,
      autoPose:()=>$("auto-face").checked,clear,
      notice:text=>{if(/无法|不重试|失效/.test(text))toast(text);},
      controls:({current,used,running,hasVoice})=>{
        read.hidden=!current||used||!hasVoice;btn.disabled=!hasVoice;
        $("btn-stop").hidden=!current;speech.setAttribute("aria-live","polite");
        if(running&&speech.textContent)read.title=speech.textContent;
      },
      turn:t=>{liveTurn=t;labels(t);poll();},
      segment:(t,i)=>{if(t===liveTurn&&i>=0)labels(t,i);},
      finished:t=>{if(t===liveTurn)labels(t);},
      invalid:()=>{approval=null;},
      role:(isOpen,ok)=>{
        opened=isOpen;if(!opened)approval=null;if(ok)saveIfApproved();ready=ok;$("stage-prompt").hidden=$("a-open").hidden=opened;$("a-close").hidden=!opened;$("a-controls").hidden=!ok;
        if(opened&&$("modal-avatar").open)$("modal-avatar").close();
        if(ok){stage.manual("zoom",Number($("zoom-range").value)/100);viewport();}
      }
    }});
    function viewport(){if(ready)stage.manual("viewport",{w:window.innerWidth,h:window.innerHeight});}
    window.addEventListener("resize",viewport);
    availability();
    $("stage-prompt").onclick=()=>$("a-open").click();
    $("btn-avatar").onclick=()=>{if(scope()&&!$("modal-avatar").open)$("modal-avatar").showModal();};
    $("zoom-range").oninput=()=>{const v=Number($("zoom-range").value);$("zoom-val").textContent=v+"%";stage.manual("zoom",v/100);};
    function chips(container,attr,action){$(container).addEventListener("click",e=>{
      const b=e.target.closest("button[data-"+attr+"]");if(!b||!$(container).contains(b))return;
      for(const x of $(container).querySelectorAll("button"))x.classList.toggle("active",x===b);
      stage.manual(action,b.dataset[attr]);
    });}
    chips("face-chips","face","face");chips("motion-chips","motion","motion");
    $("auto-face").onchange=()=>{if(!$("auto-face").checked)stage.manual("clear");else if(liveTurn){stage.manual("face",liveTurn.face);stage.manual("motion",liveTurn.motion);}};
    $("btn-lang").onclick=()=>{showJa=!showJa;setLang();};
    btn.onclick=()=>{if(!scope()||btn.disabled)return;auto.checked=!auto.checked;auto.onchange({target:auto});syncToggle();};
    function closeASR(){if(asrDialog?.open)asrDialog.close();asr?.clear();if(host)host.hidden=true;}
    function makeASR(){
      if(asr||!host||!window.AmadeusPCASR134)return;
      asrDialog=make("dialog","glass-modal");asrDialog.id="pc-asr-dialog";
      asrDialog.setAttribute("aria-label","本地语音输入");const head=make("div","modal-head"),title=make("h2","","语音输入");
      const close=make("button","icon-close","×");close.type="button";close.setAttribute("aria-label","关闭录音并丢弃未使用的草稿");
      head.append(title,close);host.classList.add("modal-body");document.body.append(asrDialog);asrDialog.append(head,host);
      close.onclick=closeASR;asrDialog.addEventListener("close",()=>{if(!asrDialog.open){asr?.clear();host.hidden=true;}});
      asr=window.AmadeusPCASR134.mount({container:host,getScope:()=>session?.pc_asr===true?scope():null,
        onRecordStart:()=>stage.cancel("已停止朗读，准备录音。"),getPlaybackReference:stage.playbackReference,
        putDraft:text=>{const ok=putDraft(text);if(ok!==false&&asrDialog.open)asrDialog.close();return ok;}});
      for(const b of host.querySelectorAll("button"))b.classList.add("btn-ghost");
      host.querySelector("textarea")?.classList.add("search-input");host.querySelector("select")?.classList.add("select-input");
      // Hide the module's redundant title: the native dialog already has a visible heading.
      const old=$("asr134-title");if(old)old.hidden=true;host.hidden=true;
    }
    $("btn-mic").onclick=()=>{
      if(!scope()||document.hidden||session?.pc_asr!==true||!asr){toast("这个副本没有启用本机语音识别。");return;}
      asr.refresh();host.hidden=false;if(!asrDialog.open)asrDialog.showModal();
    };
    function refresh(){
      const canASR=!!scope()&&!!window.AmadeusPCASR134&&session?.pc_asr===true;
      const mic=$("btn-mic");mic.disabled=!canASR;mic.title=canASR?"录音、试听与本机转写（不自动发送）":"本机语音识别未启用";
      if(canASR)makeASR();else closeASR();
      if(asrDialog?.open)asr.refresh();syncToggle();availability();
    }
    function reset(){
      invalidate();tried="";stage.reset("",true);closeASR();identity="";session=null;availability();showJa=false;setLang();syncToggle();
      if($("modal-avatar").open)$("modal-avatar").close();$("auto-face").checked=true;
    }
    function setMode(){invalidate();tried="";stage.reset("",true);closeASR();showJa=false;setLang();syncToggle();void restoreRole();}
    function cancel(){stage.cancel("",true);asr?.prepareTurn();if(!asrDialog?.open&&host)host.hidden=true;}
    function escape(){closeASR();}
    window.addEventListener("keydown",e=>{if(e.key==="Escape")escape();});
    window.addEventListener("amadeus-pc-escape",escape);
    window.addEventListener("pagehide",reset);
    document.addEventListener("visibilitychange",()=>{if(document.hidden){invalidate();closeASR();syncToggle();}availability();});
    clear();refresh();
    return {reset,setMode,cancel,refresh,
      onSession(s){
        if(!s){reset();return;}
        const a=scope(),id=JSON.stringify([s.device_id,a?.csrf]);
        if(identity&&identity!==id)reset();identity=id;session=s;stage.configure(s);refresh();void restoreRole();
      },
      onReply(d){if(!d||liveTurn?.op===d.op_id||d.voice_stopped===true||!d.op_id||d.mode!==scope()?.mode||document.hidden)return;
        return stage.offered(d.op_id,d.mode,stage.token);},
      watch:stage.watch
    };
  }
  return {mount};
})();
