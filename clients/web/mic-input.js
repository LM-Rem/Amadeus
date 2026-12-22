/* Optional /mic page only. No storage, automatic prompts, speech service, or chat submission. */
(() => {
  "use strict";
  const el=id=>document.getElementById(id), pane=el("mic-pane"), player=el("mic-audio");
  if(!pane)return;
  const limit=30, maxBytes=1024*1024, local=pane.dataset.asr==="local", rate=16000;
  const studio=pane.dataset.micStudio==="true"&&location.pathname==="/studio";
  const localProtocol=location.protocol==="https:"||(studio&&location.protocol==="http:");
  const unsupported=!window.isSecureContext||!localProtocol||location.hostname!=="127.0.0.1"||
    !navigator.mediaDevices?.getUserMedia||!window.MediaRecorder;
  let gen=0, state="idle", owner=null, media=null, rec=null, chunks=[], size=0, blob=null,url=null, timer=null,abort=null;
  const status=copy=>{el("mic-status").textContent=copy;};
  const visible=()=>!document.hidden&&!el("workspace").hidden&&!el("view-chat").hidden&&
    el("sync-badge").dataset.off==="false"&&navigator.onLine;
  const idle=()=>unsupported?(studio?"此浏览器不能在当前安全回环页面录音；仍可键盘输入。":"此浏览器不能在本机 HTTPS 上录音；仍可键盘输入。"):
    !visible()?"等待本机连接。":local?"点「开始录音」才会申请麦克风。本机转写已启用。":"点「开始录音」才会申请麦克风。此入口仅可试听，未启用本机转写。";
  function paint(){
    el("mic-start").disabled=Boolean(unsupported)||state!=="idle"||!visible();
    el("mic-stop").hidden=state!=="record";
    el("mic-clear").hidden=state==="idle";
    player.hidden=!blob;
    el("mic-asr").hidden=!local||!blob||state!=="preview";
    el("mic-review").hidden=state!=="review";
  }
  function stopTracks(stream){for(const t of stream?.getTracks()??[]){t.onended=null;t.stop();}}
  function releaseRecording(){
    clearTimeout(timer);timer=null;
    if(rec){rec.ondataavailable=rec.onstop=rec.onerror=null;if(rec.state!=="inactive"){try{rec.stop();}catch{}}}
    rec=null;stopTracks(media);media=null;chunks=[];size=0;
  }
  function clear(copy){
    ++gen;abort?.abort();abort=null;releaseRecording();state="idle";owner=null;blob=null;
    player.pause();player.removeAttribute("src");if(url){URL.revokeObjectURL(url);url=null;}player.load();
    el("mic-draft").value="";paint();status(copy??idle());
  }
  async function session(signal){
    const r=await fetch("/api/session",{credentials:"same-origin",cache:"no-store",redirect:"error",signal});
    if(!r.ok)throw Error("session");
    const s=await r.json();
    if(s.node!=="pc"||typeof s.csrf!=="string"||!s.csrf||typeof s.device_id!=="string"||!s.device_id)throw Error("session");
    return s;
  }
  function active(g){return gen===g&&visible();}
  async function begin(ev){
    if(!ev.isTrusted||state!=="idle"||unsupported||!visible())return;
    const g=++gen;state="permission";paint();status("等待麦克风权限。可点「丢弃」取消。");
    // Stop the app's own active playback before recording. Never synthesize audio to do this.
    if(!el("voice-stop").hidden)el("voice-stop").click();
    abort=new AbortController();
    try{
      const current=await session(abort.signal);if(!active(g))return;owner=current;
      const stream=await navigator.mediaDevices.getUserMedia({audio:{channelCount:1,echoCancellation:true},video:false});
      if(!active(g)){stopTracks(stream);return;}
      media=stream;
      const pref=["audio/webm;codecs=opus","audio/mp4","audio/webm"].find(x=>MediaRecorder.isTypeSupported(x));
      rec=new MediaRecorder(stream,pref?{mimeType:pref,audioBitsPerSecond:64000}:undefined);
      const mime=rec.mimeType;
      rec.ondataavailable=event=>{
        if(g!==gen||!event.data.size)return;
        size+=event.data.size;
        if(size>maxBytes){clear("录音超过本页上限，已丢弃。");return;}
        chunks.push(event.data);
      };
      rec.onstop=()=>{
        if(g!==gen)return;
        if(!active(g)||!chunks.length){clear("未获得可试听的录音，已清除。");return;}
        blob=new Blob(chunks,{type:mime||chunks[0].type});releaseRecording();url=URL.createObjectURL(blob);
        player.src=url;state="preview";paint();
        status(local?"录音已停止。可先试听，再决定是否交给本机转写。":"录音已停止，仅在本页可试听；未配置转写。");
      };
      rec.onerror=()=>{if(g===gen)clear("录音失败，已释放麦克风；可以键盘输入。");};
      for(const t of stream.getAudioTracks())t.onended=()=>{if(g===gen)clear("麦克风已断开，草稿已清除。");};
      rec.start(200);state="record";paint();status("正在录音，最多 30 秒。结束后仅在本页试听。");
      timer=setTimeout(finish,limit*1000);
    }catch(err){if(g===gen)clear(err.name==="NotAllowedError"?"未获得麦克风权限，未保存录音；仍可键盘输入。":"未能开始录音，已释放麦克风；请核对本机设备和会话。");}
  }
  function finish(){
    if(state!=="record")return;
    state="finishing";paint();clearTimeout(timer);timer=null;
    try{rec.stop();stopTracks(media);status("正在准备本页试听。");}catch{clear("录音未完成，已丢弃。");}
  }
  async function pcm(audioBlob){
    const ctx=new OfflineAudioContext(1,1,rate), b=await ctx.decodeAudioData(await audioBlob.arrayBuffer());
    if(!b.length||b.sampleRate!==rate||b.duration>limit+.75||b.numberOfChannels<1||b.numberOfChannels>2)throw Error("format");
    const len=Math.min(b.length,rate*limit),out=new DataView(new ArrayBuffer(len*2));
    const a=b.getChannelData(0),d=b.numberOfChannels===2?b.getChannelData(1):null;
    for(let i=0;i<len;i++){const x=d?(a[i]+d[i])*.5:a[i];out.setInt16(i*2,Math.round(Math.max(-1,Math.min(1,x))*(x<0?32768:32767)),true);}
    return out.buffer;
  }
  async function transcribe(ev){
    if(!ev.isTrusted||!local||!blob||state!=="preview"||!visible())return;
    const g=gen,raw=blob;state="recognizing";player.pause();abort=new AbortController();
    const ctl=abort;paint();status("已确认，仅交给本机离线识别。不会生成聊天消息。");
    const timeout=setTimeout(()=>ctl.abort(),45000);
    try{
      const s=await session(ctl.signal);
      if(!active(g))return;
      if(s.device_id!==owner?.device_id||s.csrf!==owner?.csrf){clear("会话已变更，草稿已清除。");return;}
      const data=await pcm(raw);if(!active(g))return;if(ctl.signal.aborted)throw Error("timeout");
      const r=await fetch("/api/mic/transcribe",{method:"POST",headers:{"Content-Type":"application/octet-stream","X-CSRF-Token":s.csrf},
        body:data,credentials:"same-origin",cache:"no-store",redirect:"error",signal:ctl.signal});
      if(!active(g))return;
      if(r.status===401||r.status===403){clear("会话已变更，草稿已清除。");return;}
      if(!r.ok)throw Error("asr");
      const {draft}=await r.json();if(!active(g))return;
      if(typeof draft!=="string"||!draft.trim()||[...draft].length>2000)throw Error("draft");
      el("mic-draft").value=draft;state="review";paint();status("请核对并可修改转写。放入输入框也不会自动发送。");
    }catch{if(g===gen){state="preview";paint();status("本机暂未返回可用转写；可重试听或再次明确确认。");}}
    finally{clearTimeout(timeout);if(abort===ctl)abort=null;}
  }
  el("mic-start").addEventListener("click",begin);el("mic-stop").addEventListener("click",finish);
  el("mic-clear").addEventListener("click",()=>clear("已丢弃本页语音草稿。"));
  el("mic-asr").addEventListener("click",transcribe);
  el("mic-insert").addEventListener("click",async ev=>{
    if(!ev.isTrusted||state!=="review"||!visible())return;
    const g=gen;let valid;
    try{const s=await session();valid=s.device_id===owner?.device_id&&s.csrf===owner?.csrf;}catch{valid=false;}
    if(!active(g))return;if(!valid){clear("会话已失效，草稿已清除。");return;}
    const input=el("chat-text"),draft=el("mic-draft").value.trim();
    if(input.disabled||!draft){status("没有可插入的文字，或文字输入暂不可用。");return;}
    const text=input.value+(input.value?"\n":"")+draft;
    if([...text].length>2000){status("合并后超过 2,000 字，请先缩短输入或草稿。");return;}
    input.value=text;input.dispatchEvent(new Event("input",{bubbles:true}));clear("已放入输入框。请核对后手动发送。");input.focus();
  });
  let wasVisible=visible();
  function watch(){const now=visible();if(!now&&state!=="idle")clear("离开对话、断网或会话失效，语音草稿已清除。");else{paint();if(state==="idle"&&now!==wasVisible)status(idle());}wasVisible=now;}
  const observer=new MutationObserver(watch);
  for(const id of ["workspace","view-chat","sync-badge"])observer.observe(el(id),{attributes:true,attributeFilter:["hidden","data-off"]});
  document.addEventListener("visibilitychange",watch);addEventListener("offline",watch);
  addEventListener("pagehide",()=>clear("页面已关闭，语音草稿已释放。"));
  addEventListener("keydown",ev=>{if(ev.key==="Escape"&&state!=="idle")clear("已丢弃本页语音草稿。");});
  paint();status(idle());
})();
