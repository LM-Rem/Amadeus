/* Independent PC audio draft. No capture at mount; no auto-transcription, saving or chat submission. */
(function(root,factory){
  const api=factory();
  if(typeof module!=="undefined" && module.exports)module.exports=api;
  else root.AmadeusPCASR134=api;
})(typeof globalThis==="undefined"?this:globalThis,function(){
  "use strict";
  const RATE=16000, SECONDS=20, BASE="/api/pc-dialogue/asr/";
  function resample(samples,rate){
    if(!Number.isFinite(rate)||rate<8000||rate>96000||!(samples instanceof Float32Array)||
       samples.length>SECONDS*rate||samples.length<Math.ceil(.1*rate))throw Error("invalid_pcm");
    const n=Math.floor(samples.length*RATE/rate),out=new ArrayBuffer(2*n),dv=new DataView(out);
    // Area-weighted averaging at downsample; linear interpolation for an 8kHz input device.
    for(let j=0;j<n;j++){
      const start=j*rate/RATE,end=Math.min(samples.length,(j+1)*rate/RATE);
      let v=0;
      if(rate>=RATE){
        for(let k=Math.floor(start);k<Math.ceil(end);k++)v+=samples[k]*(Math.min(k+1,end)-Math.max(start,k));
        v/=end-start;
      }else{
        const k=Math.floor(start),f=start-k;v=samples[k]*(1-f)+samples[Math.min(k+1,samples.length-1)]*f;
      }
      v=Number.isFinite(v)?Math.max(-1,Math.min(1,v)):0;
      dv.setInt16(j*2,Math.round(v*(v<0?32768:32767)),true);
    }
    return new Uint8Array(out);
  }
  // Local transient/echo gate, not speaker identification, ASR, or a wake word.
  const EDGE146=[90,180,280,410,570,760,980,1250,1550,2050,2750,3650,4700];
  const SENSE146={soft:.012,balanced:.026,noisy:.055};
  function bands146(db,hz){
    if(!db||!Number.isFinite(hz)||hz<=0)return null;
    const out=Array(EDGE146.length-1).fill(0);let norm=0;
    for(let j=0;j<out.length;j++){
      for(let k=Math.max(1,Math.ceil(EDGE146[j]/hz));k<Math.min(db.length,Math.ceil(EDGE146[j+1]/hz));k++)
        if(Number.isFinite(db[k]))out[j]+=10**(Math.max(-115,Math.min(0,db[k]))/10);
      out[j]=Math.sqrt(out[j]);norm+=out[j]*out[j];
    }
    if(norm<1e-9)return null;norm=Math.sqrt(norm);return out.map(v=>v/norm);
  }
  function gate146(){let voiced=0,quiet=0,now=0,refs=[],recent=[];
    return function gate({rms,ms,mic,playback,level,capturing}){
      now+=ms;const ref=bands146(playback?.db,playback?.hz);
      refs=refs.filter(x=>now-x.at<300);
      if(playback?.playing&&ref)refs.push({at:now,bands:ref});
      const echo=!!mic&&refs.some(v=>v.bands.reduce((a,x,i)=>a+x*mic[i],0)>.89);
      const realRef=!!playback?.db?.length&&Number.isFinite(playback.hz)&&playback.hz>0;
      const speechBands=mic?.filter(v=>v>.15).length||0;
      const candidate=speechBands>=2&&rms>=(SENSE146[level]||SENSE146.balanced)*(playback?.playing?1.25:1)
        &&!echo&&!(playback?.playing&&!realRef);
      if(capturing){quiet=candidate?0:quiet+ms;return quiet>=720?"finish":"capture";}
      voiced=candidate?voiced+ms:0;
      if(!candidate){recent=[];return echo?"echo":"idle";}
      recent=recent.filter(x=>now-x.at<=320);recent.push({at:now,rms,mic});
      const moving=recent.some(x=>Math.abs(x.rms-rms)>.13*Math.max(x.rms,rms)||
          x.mic.reduce((a,v,i)=>a+v*mic[i],0)<.966);
      return voiced>=240&&moving?"begin":"candidate";
    };
  }
  function mount({container,getScope,onRecordStart=()=>{},getPlaybackReference=()=>({playing:false}),putDraft,host=globalThis,document:doc=container.ownerDocument}){
    let epoch=0,phase="empty",pending=null,pcm=null,stream=null,rec=null,player=null,ctl=null,sampled=null;
    const controls={},uid="asr134-";
    function elem(tag,id,text,p=container){const e=doc.createElement(tag);if(id)e.id=uid+id;if(text)e.textContent=text;p.append(e);return e;}
    container.replaceChildren();const header=elem("strong","title","本机语音草稿");
    elem("p",null,"只有手动录音、确认后才交给本机识别。识别结果不会自动发送。");
    const row=elem("div",null,null);
    for(const [k,t] of [["record","录音"],["stop","停止录音"],["listen","本机试听"],["confirm","确认在本机转写"],["cancel","丢弃并清除"]]){
      const b=controls[k]=elem("button",k,t,row);b.type="button";
    }
    const callRow=elem("div","call-row",null),call=controls.call=elem("button","call","开始前台通话（等我开口）",callRow);
    call.type="button";call.setAttribute("aria-pressed","false");
    const sensitivity=elem("select","sensitivity",null,callRow);sensitivity.setAttribute("aria-label","插话灵敏度");
    for(const [v,l] of [["balanced","标准"],["soft","轻声"],["noisy","嘈杂环境"]]){const o=elem("option",null,l,sensitivity);o.value=v;}sensitivity.value="balanced";
    elem("p",null,"默认关麦。开启后仅在此页前台等待一次发言；切后台、Esc 或两分钟无发言会关麦。只有识别到持续发言才打断朗读，短噪声与相似回声会被抑制。录音不会自动转写或发送。",callRow);
    const draft=elem("textarea","draft",null);draft.setAttribute("aria-label","可编辑的本机转写草稿");draft.maxLength=2000;
    const use=controls.use=elem("button","use","放入输入框（不发送）");use.type="button";
    const note=elem("p","note","");note.setAttribute("role","status");note.setAttribute("aria-live","polite");
    function scope(){const a=getScope();return a && a.owner && a.csrf && ["ordinary","private"].includes(a.mode)?a:null;}
    function same(a,b){return !!a && !!b && a.owner===b.owner && a.csrf===b.csrf && a.mode===b.mode;}
    const current=(g,s)=>g===epoch && !doc.hidden && same(scope(),s);
    function paint(msg){
      const ok=!!scope();container.hidden=!ok;
      for(const [k,show] of Object.entries({record:phase==="empty",stop:phase==="record",listen:phase==="review",confirm:phase==="review",
          cancel:phase!=="empty",use:phase==="draft"}))controls[k].hidden=!show;
      const armed=phase==="call-wait"||phase==="call-listen"||(phase==="record"&&!!rec?.call);
      call.hidden=phase!=="empty"&&!armed;call.textContent=armed?"关闭前台通话并清除":"开始前台通话（等我开口）";
      call.setAttribute("aria-pressed",String(armed));sensitivity.disabled=phase!=="empty";
      draft.hidden=phase!=="draft";if(msg!==undefined)note.textContent=msg;
    }
    function disconnect(n){try{n?.disconnect();}catch{}}
    function endStream(s){try{s?.getTracks().forEach(t=>t.stop());}catch{}}
    function recordOff(){
      const r=rec;rec=null;if(r){clearTimeout(r.timer);if(r.node)r.node.onaudioprocess=null;disconnect(r.src);disconnect(r.meter);disconnect(r.node);disconnect(r.mute);r.ctx.close().catch(()=>{});}
      endStream(stream);stream=null;return r;
    }
    function soundOff(){if(player){try{player.source.stop();}catch{}disconnect(player.source);player.ctx.close().catch(()=>{});player=null;}}
    function wipePCM(){if(pcm)pcm.fill(0);pcm=null;}
    const auth=(s)=>({"X-CSRF-Token":s.csrf,"Accept":"application/json"});
    async function postJSON(url,data,s,signal){const r=await host.fetch(BASE+url,{method:"POST",credentials:"same-origin",redirect:"error",cache:"no-store",
      headers:{...auth(s),"Content-Type":"application/json"},body:JSON.stringify(data),signal});
      if(!r.ok)throw Error("http_"+r.status);return await r.json();}
    function cancelPermit(p){if(p?.ticket)postJSON("cancel",{capture:p.capture,ticket:p.ticket,mode:p.scope.mode},p.scope).catch(()=>{});}
    function clear(){++epoch;ctl?.abort();ctl=null;cancelPermit(pending);pending=null;
      const r=recordOff();r?.chunks.forEach(c=>c.fill(0));soundOff();wipePCM();sampled=null;draft.value="";phase="empty";paint("");}
    function refresh(){if(sampled && !same(sampled,scope()))clear();else paint();}
    async function record(auto=false){
      if(phase!=="empty"||doc.hidden||!scope())return;
      clear();const g=epoch,s=scope();sampled=s;phase=auto?"call-wait":"arming";paint("正在等待麦克风许可…");
      let permitTimer;
      try{
        if(!auto)await onRecordStart();if(!current(g,s))return;
        if(!host.isSecureContext||!host.navigator.mediaDevices?.getUserMedia)throw Error();
        if(auto)permitTimer=setTimeout(()=>{if(current(g,s)&&phase==="call-wait"){clear();paint("等待麦克风许可已超时。");}},30000);
        const audio=auto?{channelCount:1,echoCancellation:true,noiseSuppression:true,autoGainControl:false}:{channelCount:1};
        const ac=await host.navigator.mediaDevices.getUserMedia({audio,video:false});clearTimeout(permitTimer);
        if(!current(g,s)){endStream(ac);return;}
        stream=ac;const Audio=host.AudioContext||host.webkitAudioContext;if(!Audio)throw Error();
        const ctx=new Audio(),r=rec={ctx,chunks:[],count:0,timer:null,src:null,node:null,mute:null,meter:null,call:auto};
        if(ctx.sampleRate<8000||ctx.sampleRate>96000)throw Error();
        r.src=ctx.createMediaStreamSource(ac);r.node=ctx.createScriptProcessor(2048,1,1);r.mute=ctx.createGain();
        r.mute.gain.value=0;r.src.connect(r.node);r.node.connect(r.mute);r.mute.connect(ctx.destination);
        let db,gate;if(auto){r.meter=ctx.createAnalyser();r.meter.fftSize=1024;r.meter.smoothingTimeConstant=0;
          db=new Float32Array(r.meter.frequencyBinCount);r.src.connect(r.meter);gate=gate146();}
        const wipe=()=>{r.chunks.forEach(c=>c.fill(0));r.chunks=[];r.count=0;};
        const capture=input=>{const n=Math.min(input.length,SECONDS*ctx.sampleRate-r.count);
          if(n>0){r.chunks.push(input.slice(0,n));r.count+=n;}if(r.count>=SECONDS*ctx.sampleRate)stop();};
        r.node.onaudioprocess=e=>{
          if(!current(g,s)||rec!==r||!["record","call-listen"].includes(phase))return;
          const input=e.inputBuffer.getChannelData(0);
          if(!auto){capture(input);return;}
          r.meter.getFloatFrequencyData(db);
          let power=0;for(const v of input)power+=v*v;
          let playback;try{playback=getPlaybackReference();}catch{playback={playing:true};}
          const verdict=gate({rms:Math.sqrt(power/input.length),ms:input.length*1000/ctx.sampleRate,
            mic:bands146(db,ctx.sampleRate/r.meter.fftSize),playback,level:sensitivity.value,capturing:phase==="record"});
          if(phase==="call-listen"){
            if(verdict!=="candidate"&&verdict!=="begin"){wipe();return;}
            // Bound the pre-onset buffer even when a steady non-speech signal persists.
            while(r.chunks.length&&r.count+input.length>ctx.sampleRate*.38){const c=r.chunks.shift();r.count-=c.length;c.fill(0);}
            capture(input); // only candidate onset, not a ring of silent/background microphone PCM
            if(verdict==="begin"){
              phase="record";clearTimeout(r.timer);
              r.timer=setTimeout(()=>{if(current(g,s)&&rec===r)stop();},SECONDS*1000);
              try{Promise.resolve(onRecordStart()).catch(()=>{if(current(g,s)&&rec===r)clear();});}
              catch{clear();return;}
              paint("已检测到发言，正在录音；停顿后关麦待试听，Esc 可丢弃。");
            }
          }else{capture(input);if(verdict==="finish"&&rec===r)stop();}
        };
        for(const t of ac.getTracks()){if(auto)t.addEventListener("mute",()=>{if(current(g,s)&&rec===r){clear();paint("麦克风已被暂停，已结束通话。");}},{once:true});t.addEventListener("ended",()=>{
          if(!current(g,s)||rec!==r)return;
          if(auto){clear();paint("麦克风已失效，已关麦并丢弃未确认输入。");}else stop();
        },{once:true});}
        if(auto)r.timer=setTimeout(()=>{if(current(g,s)&&rec===r){clear();paint("麦克风启动超时，已关闭。");}},8000);
        await ctx.resume();if(!current(g,s)||rec!==r)return;clearTimeout(r.timer);
        phase=auto?"call-listen":"record";
        r.timer=setTimeout(()=>{if(!current(g,s)||rec!==r)return;if(auto){clear();paint("等待发言已结束，麦克风已关闭。");}else stop();},auto?120000:SECONDS*1000);
        paint(auto?"前台通话：麦克风已开启，正在本页等待一次发言。未转写、未发送。":"正在本机录音，最长 20 秒。");
      }catch{if(current(g,s)){clear();paint("无法开始录音。请检查安全连接、麦克风许可或浏览器音频支持。");}}
      finally{clearTimeout(permitTimer);}
    }
    function stop(){
      if(phase!=="record")return;
      const r=recordOff();if(!r)return;
      let flat;
      try{flat=new Float32Array(r.count);let off=0;for(const c of r.chunks){flat.set(c,off);off+=c.length;}
        pcm=resample(flat,r.ctx.sampleRate);phase="review";paint("已停止（"+(pcm.length/32000).toFixed(1)+" 秒）。可先试听；尚未转写。");
      }catch{clear();paint("录音太短或设备格式不支持。");}
      finally{flat?.fill(0);r.chunks.forEach(c=>c.fill(0));}
    }
    async function listen(){
      if(phase!=="review"||!pcm||!same(sampled,scope())||doc.hidden)return;
      soundOff();const g=epoch,s=sampled;
      try{const Audio=host.AudioContext||host.webkitAudioContext,ctx=new Audio(),source=ctx.createBufferSource();
        player={ctx,source};const b=ctx.createBuffer(1,pcm.length/2,RATE),to=b.getChannelData(0),dv=new DataView(pcm.buffer,pcm.byteOffset,pcm.byteLength);
        for(let i=0;i<to.length;i++)to[i]=dv.getInt16(i*2,true)/32768;
        source.buffer=b;source.connect(ctx.destination);source.onended=()=>{if(player?.source===source)soundOff();};
        await ctx.resume();if(current(g,s)&&player?.source===source)source.start();
      }catch{soundOff();if(current(g,s))paint("暂时无法试听；仍可选择丢弃或手动确认。");}
    }
    async function transcribe(){
      if(phase!=="review"||!pcm||doc.hidden||!same(sampled,scope()))return;
      const s=sampled,g=epoch,capture=host.crypto.randomUUID(),cc=new AbortController();ctl=cc;
      phase="waiting";soundOff();paint("正在请本机识别（不会发送聊天）…");
      let permit;
      try{
        const r=await postJSON("reserve",{capture,mode:s.mode,consent:"transcribe-reviewed-pcm-only"},s,cc.signal);
        if(r.capture!==capture||r.mode!==s.mode||typeof r.ticket!=="string")throw Error();
        permit={capture,ticket:r.ticket,scope:s};
        if(!current(g,s)){cancelPermit(permit);return;}pending=permit;
        const response=await host.fetch(BASE+"transcribe",{method:"POST",headers:{...auth(s),"Content-Type":"application/octet-stream",
            "X-Amadeus-Capture":capture,"X-Amadeus-Mode":s.mode,"X-Amadeus-ASR-Ticket":r.ticket},
          credentials:"same-origin",redirect:"error",cache:"no-store",body:pcm,signal:cc.signal});
        if(!response.ok)throw Error("http_"+response.status);
        const out=await response.json();
        if(!current(g,s))return;
        if(out.capture!==capture||out.mode!==s.mode||typeof out.draft!=="string"||!out.draft.trim()||out.draft.length>4000)throw Error();
        wipePCM();draft.value=out.draft;phase="draft";paint("转写完成，可编辑。只有点放入输入框后才会带回聊天，仍需另行发送。");
      }catch{if(current(g,s)){phase="review";paint("本机转写未完成。录音仍在本页；可重新确认或丢弃，不会转用云端。");}}
      finally{if(permit&&current(g,s)&&phase!=="draft")cancelPermit(permit);if(pending===permit)pending=null;if(ctl===cc)ctl=null;}
    }
    function insert(){if(phase!=="draft"||doc.hidden||!same(sampled,scope())||!draft.value.trim())return;
      if(putDraft(draft.value.trim())===false){paint("输入框已满，请缩短草稿后再放入。");return;}
      clear();paint("已放入输入框，尚未发送。");}
    controls.call.onclick=()=>{if(phase==="empty")return record(true);clear();paint("前台通话已关闭。");};
    controls.record.onclick=()=>record(false);controls.stop.onclick=stop;controls.listen.onclick=listen;
    controls.confirm.onclick=transcribe;controls.cancel.onclick=()=>clear();controls.use.onclick=insert;
    const hide=()=>{if(doc.hidden)clear();};doc.addEventListener("visibilitychange",hide);host.addEventListener("pagehide",clear);
    const esc=e=>{if(e.key==="Escape"&&(phase==="call-wait"||phase==="call-listen"||rec?.call)){clear();paint("已停止前台通话，未发送。");}};
    const stageEscape=()=>esc({key:"Escape"});host.addEventListener("keydown",esc);host.addEventListener("amadeus-pc-escape",stageEscape);
    const prepareTurn=()=>{if((phase==="call-listen"||phase==="call-wait")&&same(sampled,scope())&&!doc.hidden)return;clear();};
    paint();return{clear,refresh,prepareTurn,dispose(){host.removeEventListener("keydown",esc);host.removeEventListener("amadeus-pc-escape",stageEscape);clear();doc.removeEventListener("visibilitychange",hide);host.removeEventListener("pagehide",clear);container.replaceChildren();}};
  }
  return {mount,resample,bands146,gate146};
});
