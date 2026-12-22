// Same authenticated answer page; only a bounded mouth level or fixed expression reaches the file-reading sandbox.
(() => {
  "use strict";
  const id=x=>document.getElementById(x), area=id("avatar86"), audio=id("audio");
  if(!area||!audio||location.pathname!=="/current76"||location.protocol!=="https:")return;
  let frame=null,owner=null,verified=false,loaded=false,seq=0,probe=0,health=null,forgetTimer=null,pausedAt=null;
  let ctx=null,analyser=null,media=null,data=null,raf=0,soundAvailable=false;
  const status=t=>{id("a86-note").textContent=t;}, send=(action,value)=>frame?.contentWindow?.postMessage({type:"avatar86-control",action,value},"*");
  function reset(){cancelAnimationFrame(raf);raf=0;id("a86-face").value="neutral";send("clear");}
  function forget(msg){++seq;clearTimeout(health);clearTimeout(forgetTimer);health=forgetTimer=pausedAt=null;reset();
    frame?.remove();frame=null;owner=null;loaded=verified=false;id("a86-open").hidden=false;id("a86-close").hidden=id("a86-label").hidden=true;status(msg);}
  function pause(){++probe;verified=false;reset();send("pause");if(frame){frame.hidden=true;id("a86-label").hidden=true;
    if(pausedAt===null)pausedAt=Date.now();
    if(!forgetTimer)forgetTimer=setTimeout(()=>forget("一分钟内未恢复原会话，本页选材已释放。"),60000);
    status("角色已暂停；一分钟内在本页恢复同一登录可继续，不会重播。");}}
  async function who(signal){const r=await fetch("/api/session",{credentials:"same-origin",cache:"no-store",redirect:"error",signal});
    if(!r.ok)throw Object.assign(Error(),{status:r.status});const x=await r.json();
    if(x.node!=="cloud"||typeof x.csrf!=="string"||typeof x.device_id!=="string"||!x.csrf||!x.device_id)throw Object.assign(Error(),{status:401});
    return x;}
  function same(a,b){return a&&b&&a.csrf===b.csrf&&a.device_id===b.device_id;}
  async function verify(n){
    if(n!==seq||!frame)return;const pending=++probe;clearTimeout(health);
    if(pausedAt!==null&&Date.now()-pausedAt>=60000){forget("会话核对超时，请重新选择本机素材。");return;}
    if(document.hidden||!navigator.onLine){pause();return;}
    try{const s=await who(AbortSignal.timeout(2500));if(n!==seq||pending!==probe||!frame)return;
      if(!same(owner,s)){forget("登录身份已改变，选材已释放。");return;}
      if(document.hidden||!navigator.onLine){pause();return;}
      if(pausedAt!==null&&Date.now()-pausedAt>=60000){forget("会话核对超时，请重新选择本机素材。");return;}
      if(!verified){verified=true;pausedAt=null;clearTimeout(forgetTimer);forgetTimer=null;frame.hidden=false;send("resume");id("a86-label").hidden=!loaded;
        status(loaded?"原会话已核对，角色已恢复；没有重播。":"原会话已核对，可继续选择文件夹。");}
    }catch(e){if(n!==seq||pending!==probe||!frame)return;if(e.status===401||e.status===403){forget("登录已失效，选材已释放。");return;}pause();}
    if(n===seq&&frame)health=setTimeout(()=>verify(n),1500);
  }
  // Keep the audible destination alive if the panel closes; never replace, pause or replay a voice to create movement.
  function prepareAudio(){
    if(!ctx){try{ctx=new AudioContext();}catch{return;}}
    ctx.resume().then(()=>{if(media)return;try{
      const node=ctx.createAnalyser();node.fftSize=256;const src=ctx.createMediaElementSource(audio);
      src.connect(ctx.destination);src.connect(node);media=src;analyser=node;data=new Float32Array(node.fftSize);soundAvailable=true;
    }catch{soundAvailable=false;}}).catch(()=>{soundAvailable=false;});
  }
  function pumping(){if(raf||audio.paused||!verified||!frame||!loaded||!soundAvailable||document.hidden)return;
    const step=()=>{raf=0;if(audio.paused||!verified||!frame||!loaded||document.hidden||!audio.currentSrc.startsWith("blob:"))return;
      analyser.getFloatTimeDomainData(data);let s=0;for(const x of data)s+=x*x;
      send("level",Math.min(1,Math.sqrt(s/data.length)*5));raf=requestAnimationFrame(step);};step();}
  audio.addEventListener("playing",pumping);
  for(const event of ["pause","ended","emptied","abort","error","waiting","stalled","seeking"])audio.addEventListener(event,reset);
  id("a86-face").addEventListener("change",()=>{if(loaded&&verified)send("face",id("a86-face").value);});
  id("a86-open").addEventListener("click",async e=>{
    if(!e.isTrusted||frame||id("a86-open").disabled)return;
    prepareAudio();const n=++seq;id("a86-open").disabled=true;
    try{const current=await who(AbortSignal.timeout(2500));
      if(n!==seq||document.hidden||!navigator.onLine)return;owner=current;verified=true;
      const f=document.createElement("iframe");f.setAttribute("sandbox","allow-scripts");
      f.title="浏览器本地 Live2D 角色";f.width="100%";f.height="310";f.referrerPolicy="no-referrer";
      f.src="/avatar86-frame";frame=f;id("a86-view").append(f);id("a86-open").hidden=true;id("a86-close").hidden=false;
      status("请在下方选择两个本地文件夹；本页不记住下次授权。");
      health=setTimeout(()=>verify(n),1500);
    }catch{if(n===seq)status("无法确认当前登录，未打开选材区。");}finally{id("a86-open").disabled=false;}
  });
  id("a86-close").addEventListener("click",()=>forget("已释放本页角色；聊天与朗读不受影响。"));
  addEventListener("message",e=>{if(!frame||e.origin!=="null"||e.source!==frame.contentWindow||e.data?.type!=="avatar86-state")return;
    if(e.data.state==="escape"){id("stop").click();reset();return;}
    if(e.data.state==="picker"){send(verified?"resume":"pause");return;}
    if(e.data.state==="ready"){loaded=true;id("a86-label").hidden=!verified;status(soundAvailable?"角色已就绪。点已生成的音频播放，口型跟随本机音量。":"角色已就绪；此浏览器未能连接音量分析，仍可正常朗读。");pumping();}
  });
  addEventListener("amadeus-current-stop",reset);addEventListener("keydown",e=>{if(e.key==="Escape")reset();});
  id("stop").addEventListener("click",reset);id("segment").addEventListener("change",reset);
  addEventListener("offline",pause);addEventListener("online",()=>{if(frame)verify(seq);});
  document.addEventListener("visibilitychange",()=>{if(!frame)return;document.hidden?pause():verify(seq);});
  addEventListener("pagehide",()=>forget("本页已退出。"));
})();
