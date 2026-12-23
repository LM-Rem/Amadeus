"use strict";
// Local PC presentation. No remote model, role lookup, persistent audio or file upload.
window.AmadeusPCStage133 = (() => {
  function mount({scope, api, wav, view=null}) {
    const $=view?.control || (id=>document.getElementById(id)), audio=$("pc-audio133"), box=$("pc-stage133");
    let frame=null, loaded=false, pendingPack=null, roleSeq=0, current=null, run=null, serial=0;
    let ctx=null, analyser=null, spectrum146=null, samples=null, raf=0, objUrl="", mediaDone=null, endTimer=0, rechecking=false;
    let poseRev=0, voices=[], allowAhead=false, allowAuto=false, owner="", playing=false;
    const note=s=>{$("pc-stage-note133").textContent=s;}, speech=s=>{$("pc-speech-note133").textContent=s;view?.notice?.(s);};
    const same=(t,u)=>!!t&&!!u&&t.owner===u.owner&&t.mode===u.mode&&t.csrf===u.csrf;
    const currentScope=t=>!document.hidden&&same(t,scope());
    const post=(action,value)=>frame?.contentWindow?.postMessage({type:"avatar86-control",action,value},"*");
    function controls(){
      $("pc-voice133").disabled=!voices.length||!!run;
      $("pc-auto133").disabled=!voices.length;$("pc-ahead139").disabled=!voices.length;
      $("pc-read133").disabled=!current||current.used||!voices.length||!!run;
      $("pc-stop133").disabled=!run&&!current;
      $("pc-hide133").disabled=!frame;
      view?.controls?.({current:!!current, used:!!current?.used, running:!!run, hasVoice:!!voices.length});
    }
    function cutMouth(){cancelAnimationFrame(raf);raf=0;post("level",0);}
    function hardPose(){clearTimeout(endTimer);endTimer=0;cutMouth();post("clear");}
    function unclip(){
      if(mediaDone){const done=mediaDone; mediaDone=null;done(false);}
      audio.pause();audio.removeAttribute("src");audio.load();
      if(objUrl){URL.revokeObjectURL(objUrl);objUrl="";}cutMouth();
    }
    function cancel(reason="",notify=true) {
      const old=current, oldRun=run;
      ++serial; run=null;current=null;playing=false;if(oldRun){oldRun.abort.abort();oldRun.ahead=null;}
      unclip();hardPose();$("pc-sub-ja133").textContent="";$("pc-sub-zh133").textContent="";speech(reason);view?.clear?.();controls();
      if(notify&&old&&same(old.scope,scope()))void api("pc-dialogue/stop",{op_id:old.op,mode:old.scope.mode}).catch(()=>{});
    }
    function unload(){
      ++roleSeq;pendingPack=null;post("pause");frame?.remove();frame=null;loaded=false;
      box.replaceChildren();$("pc-pack133").value="";note("未加载角色；角色文件不会上传。");view?.role?.(false,false);controls();
    }
    function reset(reason="",notify=false){cancel(reason,notify);unload();allowAuto=false;allowAhead=false;$("pc-auto133").checked=false;$("pc-ahead139").checked=false;}
    function configure(s) {
      if(owner&&owner!==s.device_id)reset();
      owner=s.device_id||"";voices=Array.isArray(s.pc_voices)?s.pc_voices.filter(x=>typeof x==="string"):[];
      const sel=$("pc-voice133"),prev=sel.value;
      sel.replaceChildren(...voices.map(v=>new Option(v,v)));
      if(voices.includes(prev))sel.value=prev;
      if(!voices.length){allowAuto=false;allowAhead=false;$("pc-auto133").checked=false;$("pc-ahead139").checked=false;}
      $("pc-no-voice133").hidden=!!voices.length;controls();
    }
    function graph(){
      try{
        if(!ctx){
          ctx=new AudioContext();analyser=ctx.createAnalyser();analyser.fftSize=1024;analyser.smoothingTimeConstant=0;
          const src=ctx.createMediaElementSource(audio);
          src.connect(ctx.destination);src.connect(analyser);samples=new Float32Array(analyser.fftSize);
        }
        if(ctx.state!=="running")ctx.resume().catch(()=>{});
      }catch{/* Native media can still play without analysis. */}
    }
    function playbackReference(){
      if(audio.paused||!playing)return {playing:false};
      if(!analyser||!ctx||ctx.state!=="running")return {playing:true};
      spectrum146??=new Float32Array(analyser.frequencyBinCount);
      analyser.getFloatFrequencyData(spectrum146);
      return {playing:true,db:spectrum146,hz:ctx.sampleRate/analyser.fftSize};
    }
    function animate(){
      if(raf||!loaded||!analyser||audio.paused)return;
      const tick=()=>{raf=0;if(!run||!loaded||!playing||audio.paused||!currentScope(current?.scope))return;
        analyser.getFloatTimeDomainData(samples);let sum=0;for(const x of samples)sum+=x*x;
        post("level",Math.min(1,Math.sqrt(sum/samples.length)*5.2));raf=requestAnimationFrame(tick);};tick();
    }
    function pose(t){if(loaded&&t&&currentScope(t.scope)&&view?.autoPose?.()!==false){post("face",t.face);post("motion",{name:t.motion,revision:t.rev});}}
    function newRole(buf){
      unload();pendingPack=buf;
      const f=document.createElement("iframe");f.setAttribute("sandbox","allow-scripts");f.title="Amadeus · 本机 Live2D";f.referrerPolicy="no-referrer";
      f.setAttribute("width","100%");f.setAttribute("height","480");f.src="/pc-stage-frame";frame=f;box.replaceChildren(f);view?.role?.(true,false);controls();
      note(buf?"正在本页核对并加载角色…":"请在角色窗口选择本机 .av86 包，或模型和运行时目录。");
    }
    $("pc-open133").onclick=async()=>{
      if(!scope()||document.hidden)return;
      const s=scope(),n=++roleSeq,file=$("pc-pack133").files?.[0];graph();
      try{
        if(file&&(file.size<144||file.size>12*1024*1024))throw Error();
        const buf=file?await file.arrayBuffer():null;
        if(n!==roleSeq||!currentScope(s))return;newRole(buf);
      }catch{if(n===roleSeq)note("无法读取角色包；请选择本机 .av86 重新核对。");}
    };
    $("pc-hide133").onclick=()=>{cancel("已停止并卸载角色。");unload();};
    window.addEventListener("message",e=>{
      if(e.source!==frame?.contentWindow||e.origin!=="null"||e.data?.type!=="avatar86-state"||!scope())return;
      if(e.data.state==="boot"&&pendingPack){const buffer=pendingPack;pendingPack=null;frame.contentWindow.postMessage({type:"avatar86-pack",buffer},"*",[buffer]);}
      if((e.data.state==="selection"||e.data.state==="unavailable")&&view)view.invalid?.();
      if(e.data.state==="ready"){loaded=true;note("本机角色已就绪。");view?.role?.(true,true);pose(current);animate();}
      if(e.data.state==="escape"){cancel("已停止。");window.dispatchEvent(new Event("amadeus-pc-escape"));}
    });
    function validData(d){return d?.status==="done"&&d.voice_stopped!==true&&typeof d.face==="string"&&Array.isArray(d.parts)&&d.parts.length>0&&d.parts.every(p=>p&&typeof p.ja==="string"&&typeof p.zh==="string");}
    const matches=(t,d)=>validData(d)&&t.scope.mode===d.mode&&t.face===d.face&&t.motion===(d.motion||"none")&&t.parts.length===d.parts.length&&t.parts.every((p,i)=>p.ja===d.parts[i].ja&&p.zh===d.parts[i].zh);
    async function offered(op,m,expected){
      const raw=scope(),s=raw&&{...raw},n=serial;
      if(!currentScope(s)||s.mode!==m||expected!==serial)return;
      let d;try{d=await api("pc-dialogue/show",{op_id:op,mode:m});}catch{return;}
      if(n!==serial||!currentScope(s)||!validData(d)||d.mode!==m)return;
      current={op,scope:s,rev:++poseRev,parts:d.parts.map(p=>({ja:p.ja,zh:p.zh})),face:d.face,motion:d.motion||"none",used:false};
      pose(current);view?.turn?.(current);speech(voices.length?"本轮可在本机朗读。":"本轮仅显示文字与角色表现。");controls();
      if(allowAuto&&voices.length)void play();
    }
    async function watch(){
      const t=current;if(rechecking||!t||!currentScope(t.scope))return;
      rechecking=true;
      try{const d=await api("pc-dialogue/show",{op_id:t.op,mode:t.scope.mode});
        if(t===current&&!matches(t,d))cancel("本轮已失效，声画已收起。");}
      catch{if(t===current)cancel("无法核对本轮，声画已收起。");}
      finally{rechecking=false;}
    }
    async function clip(blob,r,t,p,afterPlaying){
      if(!active(r,t))return false;
      unclip();objUrl=URL.createObjectURL(blob);const url=objUrl;audio.src=url;
      return await new Promise(resolve=>{
        let started=false,settled=false,timer=0;
        const done=ok=>{if(settled)return;settled=true;clearTimeout(timer);
          audio.removeEventListener("playing",onPlay);audio.removeEventListener("ended",ended);audio.removeEventListener("error",fail);
          if(mediaDone===done)mediaDone=null;playing=false;cutMouth();resolve(ok);};
        const onPlay=()=>{if(!active(r,t)||audio.paused||audio.currentSrc!==url){return;}if(started)return;started=true;playing=true;
          clearTimeout(timer);const seconds=Number.isFinite(audio.duration)?Math.min(16,Math.max(0,audio.duration)):16;
          timer=setTimeout(()=>done(false),Math.ceil(seconds*1000)+4500);
          $("pc-sub-ja133").textContent=p.ja;$("pc-sub-zh133").textContent=p.zh;view?.segment?.(t,t.parts.indexOf(p));animate();afterPlaying();};
        const ended=()=>done(started&&active(r,t)),fail=()=>done(false);mediaDone=done;
        audio.addEventListener("playing",onPlay);audio.addEventListener("ended",ended);audio.addEventListener("error",fail);
        // At most 16 s per validated WAV; a stalled decoder must not hold the pose.
        timer=setTimeout(fail,6000);audio.play().catch(fail);
      });
    }
    const active=(r,t)=>run===r&&current===t&&currentScope(t.scope)&&!r.abort.signal.aborted;
    async function play(){
      const t=current,voice=view?.voice ? view.voice() : $("pc-voice133").value;
      if(!t||t.used||run||!currentScope(t.scope)||!voices.includes(voice))return;
      const r={abort:new AbortController(),issued:new Set(),ahead:null};run=r;t.used=true;controls();graph();
      const confirm=async()=>{
        const d=await api("pc-dialogue/show",{op_id:t.op,mode:t.scope.mode});
        if(!active(r,t)||!matches(t,d))throw Error("turn_changed");
      };
      // Keep exactly one issued request per segment, including timed-out/ambiguous results.
      // An opt-out during /show suppresses an early request that has not reached /speak.
      const take=async(index,early)=>{
        await confirm();if(early&&!allowAhead)return null;
        if(!active(r,t)||r.issued.has(index))throw Error("not_current");
        r.issued.add(index);
        const blob=await wav({op_id:t.op,mode:t.scope.mode,index,voice},r.abort.signal);
        if(!active(r,t))throw Error("not_current");
        return blob;
      };
      const next=index=>{
        if(!active(r,t)||!allowAhead||index>=t.parts.length||r.ahead)return;
        const a={index,result:null};r.ahead=a;
        // Attach a rejection handler immediately. A revoked source/failed synthesis cannot
        // let even the current audio keep going as though the answer were still verified.
        a.result=take(index,true).catch(()=>{if(active(r,t))cancel("无法继续本机朗读；已停止，不重试或转用云端。");return null;});
      };
      try{
        for(let index=0;index<t.parts.length;index++){
          const ahead=r.ahead;r.ahead=null;
          if(ahead&&ahead.index!==index)throw Error("out_of_order");
          let blob=ahead?await ahead.result:null;
          if(!active(r,t))return;
          if(blob){await confirm();} // a buffered WAV is not permission to play a stale answer
          else blob=await take(index,false);
          if(!active(r,t))return;
          speech("本机朗读 "+(index+1)+"/"+t.parts.length);
          if(!await clip(blob,r,t,t.parts[index],()=>next(index+1)))throw Error();
        }
        if(active(r,t)){
          run=null;unclip();$("pc-sub-ja133").textContent="";$("pc-sub-zh133").textContent="";
          view?.finished?.(t);
          endTimer=setTimeout(()=>{if(current===t){hardPose();if(!view?.retainCaption)current=null;controls();}},650);
          speech("本轮朗读完成。");controls();
        }
      }catch{if(active(r,t))cancel("本机朗读已停止；不重试或转用云端。");}
    }
    $("pc-read133").onclick=()=>void play();$("pc-stop133").onclick=()=>cancel("已停止。");
    $("pc-ahead139").onchange=e=>{allowAhead=!!e.target.checked&&voices.length>0;};
    $("pc-auto133").onchange=e=>{allowAuto=!!e.target.checked&&voices.length>0;if(allowAuto)graph();else if(run)cancel("已关闭自动朗读。");};
    audio.addEventListener("pause",cutMouth);audio.addEventListener("ended",cutMouth);
    document.addEventListener("visibilitychange",()=>{if(document.hidden){if(scope()?.mode==="private")reset("",true);else cancel("",true);}});
    window.addEventListener("keydown",e=>{if(e.key==="Escape"&&(run||current||frame)){e.preventDefault();cancel("已停止。");}});
    controls();
    // Shared shell-only manual pose controls. Motions share the same monotonic revision
    // as model-driven poses; neither path receives or modifies mouth parameter values.
    function manual(action,value){
      if(!loaded||!currentScope(scope()))return;
      if(action==="motion")post(action,{name:value,revision:++poseRev});
      else if(["face","zoom","viewport","clear"].includes(action))post(action,value);
    }
    function openBuffer(buf){if(!currentScope(scope())||!(buf instanceof ArrayBuffer)||buf.byteLength<144||buf.byteLength>12*1024*1024)return false;newRole(buf);return true;}
    return {reset,configure,offered,watch,cancel,playbackReference,manual,openBuffer,get token(){return serial;}};
  }
  return {mount};
})();
