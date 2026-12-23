/* Live 128: opt-in visual continuity in the visible tab only. Never performs I/O,
 * calls getUserMedia, persists frames, or submits anything to a model. */
(function (root, factory) {
  const api = factory();
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  else root.AmadeusVisual128 = api;
})(typeof globalThis !== "undefined" ? globalThis : this, function () {
  "use strict";
  const SLOT = 3, INTERVAL = 1000, MAX_AGE = 9000, MIN_AGE = 600;
  const SAMPLE_EDGE = 256, MAX_EDGE = 896, MAX_BYTES = 480 * 1024;
  const COLS = 16, ROWS = 12, STALE_REVIEW = 24000;
  const fit = (w,h,edge) => {
    const ratio = Math.min(1,edge / Math.max(w,h));
    return [Math.max(1,Math.round(w*ratio)),Math.max(1,Math.round(h*ratio))];
  };
  function dimensions(v) {
    if (!v || ("readyState" in v && v.readyState < 2)) return null;
    const w=v.videoWidth ?? v.width, h=v.videoHeight ?? v.height;
    return Number.isFinite(w) && Number.isFinite(h) && w>0 && h>0 ? [w,h] : null;
  }
  function canvas(doc,w,h) {
    const c=doc.createElement("canvas"); c.width=w; c.height=h; return c;
  }
  function thumb(doc,v,edge) {
    const size=dimensions(v); if (!size) return null;
    const [w,h]=fit(...size,edge), c=canvas(doc,w,h), ctx=c.getContext("2d");
    if (!ctx) return null; ctx.drawImage(v,0,0,w,h); return c;
  }
  function signature(doc,c) {
    const grid=canvas(doc,COLS,ROWS);
    try {
      const dx=grid.getContext("2d",{willReadFrequently:true}); if (!dx) throw Error("canvas_unavailable");
      dx.drawImage(c,0,0,COLS,ROWS);
      const {data}=dx.getImageData(0,0,COLS,ROWS), sig=new Uint8Array(COLS*ROWS*3);
      for(let i=0,j=0;i<data.length;i+=4) { sig[j++]=data[i];sig[j++]=data[i+1];sig[j++]=data[i+2]; }
      return sig;
    } finally { empty(grid); }
  }
  function empty(c) { if(c){c.width=0;c.height=0;} }
  function discard(s) { if(s){ empty(s.canvas); s.rgb?.fill(0); } }
  // Pure pixel difference, deliberately NOT a semantic movement/action detector.
  function difference(a,b) {
    if (!a || !b || a.length!==COLS*ROWS*3 || b.length!==a.length) return 0;
    let changed=0,total=0;
    for (let i=0;i<a.length;i+=3) {
      const d=Math.max(Math.abs(a[i]-b[i]),Math.abs(a[i+1]-b[i+1]),Math.abs(a[i+2]-b[i+2]));
      if (d>=32) changed++;
      total+=d;
    }
    const n=COLS*ROWS, fraction=changed/n, mean=total/n;
    return fraction>=0.12 && mean>=14 ? mean*fraction : 0;
  }
  function sameShape(a,b) {
    return !!a && !!b && Math.abs(Math.log((a.width/a.height)/(b.width/b.height)))<0.07;
  }
  function earlier(samples,c,sig,now) {
    let best=null, high=0;
    for (const s of samples) {
      const dt=now-s.at;
      if (dt<MIN_AGE || dt>MAX_AGE || !sameShape(s.canvas,c)) continue;
      const score=difference(s.rgb,sig);
      if (score>0 && score>=high) { high=score;best=s; }
    }
    return best;
  }
  function panel(doc,old,cur,seconds) {
    const tile=448, hh=Math.min(500,Math.max(160,Math.round(tile*cur.height/cur.width))), label=38;
    const cc=canvas(doc,tile*2,hh+label),cx=cc.getContext("2d");
    if (!cx) throw Error("canvas_unavailable");
    cx.fillStyle="#131822";cx.fillRect(0,0,cc.width,cc.height);
    for (const [i,im,txt] of [[0,old,"A  EARLIER  -"+seconds+" s"],[1,cur,"B  NOW"]]) {
      const m=Math.min((tile-4)/im.width,(hh-4)/im.height);
      const w=Math.round(im.width*m), h=Math.round(im.height*m);
      cx.drawImage(im,i*tile+(tile-w)/2,label+(hh-h)/2,w,h);
      cx.font="bold 23px sans-serif";cx.fillStyle="white";cx.textAlign="center";
      cx.fillText(txt,(i+.5)*tile,27);
    }
    return cc;
  }
  function jpeg(c,q) { return new Promise(ok=>c.toBlob(ok,"image/jpeg",q)); }
  async function defaultReview(doc,offer,signal) {
    // Decode only the actual frozen JPEG; no object-URL or broader img/connect CSP required.
    if (signal.aborted || !doc.body || typeof createImageBitmap!=="function") return "cancel";
    let bitmap;
    try { bitmap=await createImageBitmap(offer.blob); } catch { return "cancel"; }
    if(signal.aborted){bitmap.close();return "cancel";}
    return new Promise(resolve=>{
      const dlg=doc.createElement("dialog");let display=null;
      dlg.className="glass-modal"; dlg.id="visual128-review"; dlg.setAttribute("aria-labelledby","visual128-title");
      let done=false;
      function finish(choice) {
        if(done) return;done=true;signal.removeEventListener("abort",abort);
        try { if(dlg.open) dlg.close(); } finally { dlg.remove(); empty(display);bitmap?.close();bitmap=null;resolve(choice); }
      }
      const abort=()=>finish("cancel");
      function node(tag,cls,txt,parent=dlg) {
        const n=doc.createElement(tag); if(cls)n.className=cls; if(txt)n.textContent=txt;parent.append(n);return n;
      }
      const head=node("div","modal-head");const title=node("h2",null,"这轮要附上画面吗？",head);title.id="visual128-title";
      const body=node("div","modal-body");display=node("canvas","snap-modal-img",null,body);display.width=bitmap.width;display.height=bitmap.height;
      try {display.getContext("2d").drawImage(bitmap,0,0);}catch {finish("cancel");return;}
      bitmap.close();bitmap=null;display.setAttribute("role","img");display.setAttribute("aria-label",offer.paired?"左图为稍早的画面，右图为当前画面":"本次抓取的单张画面");
      node("p","modal-note",offer.paired
        ?"A 是 "+offer.ageSeconds+" 秒前，B 是当前。只发送这张对照图，不会发送视频。"
        :offer.videoStill?"这是你从本机视频中选定的一帧；只发送预览中这张 JPEG。选择云模型时，该帧会离开本机。不会发送视频、声音、时间点、文件名或原始元数据，模型看不到前后发生了什么。":offer.fileImage?"确认后只将预览的这一张图交给当前视觉模型；选择云模型时图像会离开本机。不会发送文件名、原文件或原图元数据。":offer.singleScreen?"这张图来自你选择共享的屏幕。确认前请检查是否含私人内容；不会发送视频或系统声音。":"没有找到足够明显的近期变化，只附当前这一张。",body);
      node("p","modal-note","此刻仍只在本机预览。取消会保留你的输入。",body);
      const foot=node("div","modal-footer");
      for(const [k,label] of [["cancel","取消并保留输入"],["text","仅发送文字"],["attach","附上此图发送"]]) {
        const btn=node("button","btn",label,foot);btn.type="button";btn.dataset.choice=k;btn.onclick=()=>finish(k);
      }
      dlg.addEventListener("cancel",e=>{e.preventDefault();finish("cancel");},{once:true});
      dlg.addEventListener("close",()=>finish("cancel"),{once:true});
      signal.addEventListener("abort",abort,{once:true});
      try { doc.body.append(dlg);dlg.showModal(); }
      catch { finish("cancel"); }
    });
  }
  function create({document:doc, getVideo, getScope, onChange=()=>{}, clock=()=>performance.now(),
                   setTick=setInterval, clearTick=clearInterval, ask=defaultReview}) {
    let samples=[],timer=null,owner=null,epoch=0,active=false,singleScreen=false,reviewing=false,reviewCtl=null,life=new AbortController();
    function visible() { return !(doc.hidden || doc.visibilityState==="hidden"); }
    function validScope() { return active && visible() && owner!=null && getScope()===owner; }
    function reset() {
      epoch++; owner=null;active=false;singleScreen=false;reviewing=false;
      if(timer!==null)clearTick(timer);timer=null;
      reviewCtl?.abort();reviewCtl=null;life.abort();life=new AbortController();
      for(const sample of samples)discard(sample);samples=[];
      onChange(false);
    }
    function tick() {
      if(!validScope()){ reset();return false; }
      const now=clock(); samples=samples.filter(s=>{ if(now-s.at<=MAX_AGE && now>=s.at)return true; discard(s);return false; });
      const v=getVideo();
      // Video timestamps can be unavailable between camera switches; never record a blank stand-in.
      if(!dimensions(v))return false;
      let c,rgb;
      try {
        c=thumb(doc,v,SAMPLE_EDGE); if(!c)return false;
        rgb=signature(doc,c);
        const prev=samples[samples.length-1];
        if(prev && !sameShape(prev.canvas,c)){for(const s of samples)discard(s);samples=[];}
        else if(prev && !difference(prev.rgb,rgb)){
          // Keep a real anchor during a stable run. Updating its timestamp every
          // second would miss a just-observed change inside the 600ms noise window.
          if(now-prev.at<3000){discard({canvas:c,rgb});return true;}
          discard(samples.pop());
        }
        samples.push({at:now,canvas:c,rgb});
        while(samples.length>SLOT)discard(samples.shift());
        return true;
      } catch { empty(c);rgb?.fill(0); reset();return false; }
    }
    function setEnabled(on, {screen=false}={}) {
      if(!on){ reset();return false; }
      const scope=getScope();
      if(!scope || !visible()){ reset();return false; }
      if(validScope() && singleScreen===screen)return true;
      reset();owner=scope;active=true;singleScreen=screen;onChange(!screen);
      if(screen)return true; // Explicit still capture only; no timer, rolling frame or signature.
      tick();
      if(active)timer=setTick(tick,INTERVAL);
      return active;
    }
    function hide() { if(!visible())reset(); }
    doc.addEventListener("visibilitychange",hide);
    async function review({signal}={}) {
      if(!validScope() || signal?.aborted || reviewing)return {choice:"cancel"};
      const ver=epoch, now=clock(), parentLife=life.signal, ctl=new AbortController();
      const end=()=>ctl.abort();
      signal?.addEventListener("abort",end,{once:true});
      parentLife.addEventListener("abort",end,{once:true});
      // Below is local CPU/Canvas work. Only caller, after confirmed choice, may submit.
      const expire=setTimeout(end,STALE_REVIEW);
      function dispose(){
        clearTimeout(expire);
        signal?.removeEventListener("abort",end);
        parentLife.removeEventListener("abort",end);
      }
      const valid=()=>!ctl.signal.aborted && !signal?.aborted && epoch===ver && validScope() && clock()-now<STALE_REVIEW;
      let cur,out,sig,leased=false;
      reviewCtl=ctl;reviewing=true;
      try {
        cur=thumb(doc,getVideo(),MAX_EDGE); if(!cur || !valid())return {choice:"cancel"};
        if(!singleScreen)sig=signature(doc,cur);
        const prev=singleScreen?null:earlier(samples,cur,sig,now),ageSeconds=prev?Number(((now-prev.at)/1000).toFixed(1)):0;
        out=prev?panel(doc,prev.canvas,cur,ageSeconds):cur;
        const width=out.width,height=out.height;
        let blob=await jpeg(out,.85);
        if(blob?.size>MAX_BYTES && valid())blob=await jpeg(out,.70);
        if(!blob || blob.type!=="image/jpeg" || blob.size<128 || blob.size>MAX_BYTES || !valid())return {choice:"cancel"};
        const offer={blob,width,height,paired:!!prev,ageSeconds,singleScreen};
        let choice;
        try { choice=await ask(doc,offer,ctl.signal); } catch { choice="cancel"; }
        if(!valid())return {choice:"cancel"};
        if(choice==="text")return {choice:"text"};
        if(choice!=="attach")return {choice:"cancel"};
        leased=true;
        return {...offer,choice:"attach",signal:ctl.signal,valid,release:dispose};
      } catch { return {choice:"cancel"}; }
      finally {
        if(!leased)dispose();
        if(reviewCtl===ctl){reviewCtl=null;reviewing=false;}
        if(out && out!==cur)empty(out);empty(cur);sig?.fill(0);
      }
    }
    return {setEnabled,reset,review,get enabled(){return validScope();},dispose(){reset();doc.removeEventListener("visibilitychange",hide);}};
  }
  // #141: bounded local file attachment. Never opens a camera, persists, fetches, or sends.
  const FILE_LIMIT=8*1024*1024, FILE_EDGE=6000, FILE_PIXELS=12_000_000;
  function checkedSize(w,h) {
    if(!Number.isSafeInteger(w)||!Number.isSafeInteger(h)||w<1||h<1||
       w>FILE_EDGE||h>FILE_EDGE||w*h>FILE_PIXELS)throw Error("file_dimensions");
    return [w,h];
  }
  function fileHeader(bytes,mime="") {
    if(!(bytes instanceof Uint8Array)||bytes.length<24||bytes.length>FILE_LIMIT)throw Error("file_size");
    const d=new DataView(bytes.buffer,bytes.byteOffset,bytes.byteLength),N=bytes.length;
    const u16=i=>d.getUint16(i),u32=i=>d.getUint32(i);
    if(u32(0)===0x89504e47 && u32(4)===0x0d0a1a0a) {
      if(mime && mime!=="image/png" || N<45 || u32(8)!==13 || u32(12)!==0x49484452)throw Error("file_type");
      const [width,height]=checkedSize(u32(16),u32(20));let off=8,count=0,seen=false,done=false;
      // Strip all ancillary metadata before native decoding; indexed palette/transparency are pixel data.
      const parts=[bytes.subarray(0,8)];
      for(;off+12<=N;){
        const len=u32(off),t=u32(off+4),end=off+12+len;
        if(++count>4096||end>N||t===0x6163544c||t===0x6663544c||t===0x66644154||t===0x49484452&&off!==8)throw Error("file_format");
        if([0x49484452,0x504c5445,0x74524e53,0x49444154,0x49454e44].includes(t))parts.push(bytes.subarray(off,end));
        else if(!(bytes[off+4]&32))throw Error("file_format");
        if(t===0x49444154)seen=true;
        off=end;if(t===0x49454e44){done=len===0;break;}
      }
      if(!seen||!done||off!==N)throw Error("file_format");
      return {width,height,type:"image/png",decodeBlob:new Blob(parts,{type:"image/png"})};
    }
    if(u16(0)!==0xffd8||mime&&mime!=="image/jpeg")throw Error("file_type");
    // Check all JPEG segments/frames before decode; bytes in an entropy-coded scan are not headers.
    let off=2,width=0,height=0,scans=0,markers=0,inScan=false,done=false;
    while(off<N){
      if(inScan){off=bytes.indexOf(255,off);if(off<0)break;}
      if(bytes[off++]!==255)throw Error("file_format");
      while(off<N && bytes[off]===255)off++;
      const m=bytes[off++];if(m===undefined)throw Error("file_format");
      if(inScan && (m===0 || m>=0xd0&&m<=0xd7))continue;
      inScan=false;
      if(++markers>4096)throw Error("file_format");
      if(m===0xd9){done=true;break;}
      if(m===0xd8||m===0xdc||m===0||m===1||m>=0xd0&&m<=0xd7||off+2>N)throw Error("file_format");
      const n=u16(off);if(n<2||off+n>N)throw Error("file_format");
      if(m>=0xc0&&m<=0xcf && ![0xc4,0xc8,0xcc].includes(m)){
        if(![0xc0,0xc2].includes(m)||width||n<11||bytes[off+2]!==8)throw Error("file_format");
        [width,height]=checkedSize(u16(off+5),u16(off+3));
      }
      if(m===0xda){if(!width||++scans>96)throw Error("file_format");inScan=true;}
      off+=n;
    }
    if(!done||!scans||!width||off!==N)throw Error("file_format");
    // Native decoder applies EXIF orientation if supported. Original JPEG is never the upload Blob.
    return {width,height,type:"image/jpeg",decodeBlob:new Blob([bytes],{type:"image/jpeg"})};
  }
  // #147: local, self-contained non-fragmented AVC MP4, one explicitly frozen frame.
  const VIDEO_LIMIT=24*1024*1024, VIDEO_SECONDS=120, VIDEO_EDGE=2048, VIDEO_PIXELS=2_073_600;
  function videoSize(w,h){
    if(!Number.isSafeInteger(w)||!Number.isSafeInteger(h)||w<1||h<1||w>VIDEO_EDGE||h>VIDEO_EDGE||w*h>VIDEO_PIXELS)throw Error("video_dimensions");
    return [w,h];
  }
  function mp4Header(b,mime=""){
    if(!(b instanceof Uint8Array)||b.length<128||b.length>VIDEO_LIMIT||mime&&mime!=="video/mp4")throw Error("video_file");
    const d=new DataView(b.buffer,b.byteOffset,b.byteLength);let count=0;
    const fail=()=>{throw Error("video_format");},u32=i=>d.getUint32(i),u16=i=>d.getUint16(i);
    const cc=i=>String.fromCharCode(b[i],b[i+1],b[i+2],b[i+3]);
    function boxes(start,end){
      const out=[];while(start<end){if(start+8>end||++count>4096)fail();const n=u32(start);
        if(n<8||start+n>end)fail();out.push({type:cc(start+4),s:start+8,e:start+n});start+=n;}
      return out;
    }
    function one(xs,k){const a=xs.filter(x=>x.type===k);if(a.length!==1)fail();return a[0];}
    const kids=x=>boxes(x.s,x.e);
    function duration(x){
      // Common short, version-0 movie/track durations only. Reject unbounded/live media.
      if(x.e-x.s<20||b[x.s]!==0)fail();
      const t=u32(x.s+12),len=u32(x.s+16),v=len/t;
      if(!t||!len||!Number.isFinite(v)||v>VIDEO_SECONDS)throw Error("video_duration");return v;
    }
    const top=boxes(0,b.length);
    if(top.some(x=>!["ftyp","moov","mdat","free","skip","wide"].includes(x.type))||top[0]?.type!=="ftyp")fail();
    const ft=one(top,"ftyp");if(ft.e-ft.s<8||!["isom","iso2","mp41","mp42","avc1","M4V "].includes(cc(ft.s)))fail();
    one(top,"mdat");const mov=kids(one(top,"moov"));if(mov.some(x=>x.type==="mvex"))fail();
    const seconds=duration(one(mov,"mvhd")),tracks=mov.filter(x=>x.type==="trak");
    if(tracks.length<1||tracks.length>2)fail();let video=null,sound=false;
    for(const track of tracks){
      const md=kids(one(kids(track),"mdia")),hd=one(md,"hdlr");if(hd.e-hd.s<12)fail();
      const type=cc(hd.s+8);duration(one(md,"mdhd"));
      const minf=kids(one(md,"minf")),dr=one(kids(one(minf,"dinf")),"dref");
      if(dr.e-dr.s<8||u32(dr.s)!==0||u32(dr.s+4)!==1)fail();
      const ref=one(boxes(dr.s+8,dr.e),"url ");if(ref.e-ref.s!==4||u32(ref.s)!==1)fail();
      const st=kids(one(minf,"stbl")),sd=one(st,"stsd"),sz=one(st,"stsz");
      if(sz.e-sz.s<12||u32(sz.s+8)>65536||sd.e-sd.s<16||u32(sd.s)!==0||u32(sd.s+4)!==1)fail();
      const entries=boxes(sd.s+8,sd.e);if(entries.length!==1)fail();
      const a=entries[0];if(a.e-a.s<8||u16(a.s+6)!==1)fail();
      if(type==="vide"){
        if(video||a.type!=="avc1"||a.e-a.s<86)fail();
        const config=one(boxes(a.s+78,a.e),"avcC");if(config.e-config.s<7||b[config.s]!==1)fail();
        const [width,height]=videoSize(u16(a.s+24),u16(a.s+26));video={width,height};
      }else if(type==="soun"){
        if(sound||a.type!=="mp4a")fail();sound=true;
      }else fail();
    }
    if(!video)fail();return {...video,duration:seconds};
  }
  function selectVideoStill(doc,file,info,signal){
    if(signal.aborted||doc.hidden||!doc.body)return Promise.resolve(null);
    return new Promise((resolve,reject)=>{
      const dlg=doc.createElement("dialog"),v=doc.createElement("video");
      let url=null,done=false,meta=false,requested=null;
      const cleanup=()=>{
        clearTimeout(timer);signal.removeEventListener("abort",abort);
        v.onloadedmetadata=v.onloadeddata=v.oncanplay=v.onseeked=v.onerror=null;
        freeze.onclick=range.oninput=null;
        try{v.pause();v.removeAttribute("src");v.load();}catch{}
        if(url){URL.revokeObjectURL(url);url=null;}
        if(dlg.open)dlg.close();dlg.remove();
      };
      const finish=(image=null,err=null)=>{if(done){empty(image);return;}done=true;cleanup();err?reject(err):resolve(image);};
      const abort=()=>finish(),timer=setTimeout(abort,120000);
      const node=(tag,text,parent,cls)=>{const e=doc.createElement(tag);if(text)e.textContent=text;if(cls)e.className=cls;parent.append(e);return e;};
      dlg.id="video147-picker";dlg.className="glass-modal";dlg.setAttribute("aria-labelledby","video147-title");
      const head=node("div","",dlg,"modal-head");node("h2","选一帧用来提问",head).id="video147-title";
      const body=node("div","",dlg,"modal-body");node("p","视频只在本机静音查看。拖动时间条，停在想问的画面。不会发送原视频、音轨或时间信息。",body,"modal-note");
      v.muted=true;v.defaultMuted=true;v.playsInline=true;v.preload="metadata";v.disablePictureInPicture=true;v.disableRemotePlayback=true;
      v.className="video147-preview";v.setAttribute("aria-label","本机视频预览，保持暂停");body.append(v);
      const range=node("input","",body);range.type="range";range.step="0.05";range.min="0";range.max="0";range.value="0";range.disabled=true;range.id="video147-time";range.setAttribute("aria-label","选择取帧时刻");
      const stamp=node("output","正在检查视频…",body);stamp.setAttribute("for",range.id);
      const foot=node("div","",dlg,"modal-footer"),cancel=node("button","取消，保留文字",foot,"btn"),freeze=node("button","选定当前这一帧",foot,"btn");
      cancel.type=freeze.type="button";cancel.onclick=abort;freeze.id="video147-freeze";freeze.disabled=true;
      function live(){return !done&&!signal.aborted&&!doc.hidden;}
      function update(){
        if(!live()){abort();return;}if(!meta)return;
        freeze.disabled=v.seeking||v.readyState<2||requested===null||Math.abs(v.currentTime-requested)>.065;
        stamp.textContent=Number(range.value).toFixed(2)+" / "+v.duration.toFixed(2)+" 秒（仅本机）";
      }
      range.oninput=()=>{if(!live()||!meta)return;freeze.disabled=true;
        requested=Math.max(0,Math.min(Number(range.max),Number(range.value)));try{v.currentTime=requested;update();}catch{finish(null,Error("video_seek"));}};
      v.onloadedmetadata=()=>{
        if(!live()){abort();return;}
        try{
          videoSize(v.videoWidth,v.videoHeight);
          if(!((v.videoWidth===info.width&&v.videoHeight===info.height)||(v.videoWidth===info.height&&v.videoHeight===info.width))||
             !Number.isFinite(v.duration)||v.duration<=0||v.duration>VIDEO_SECONDS||Math.abs(v.duration-info.duration)>.3)throw Error("video_format");
          meta=true;range.max=String(Math.max(0,v.duration-.05));range.value="0";range.disabled=false;requested=0;
          // A paused local element on the initial frame; no play(), timer sampling, or audio route.
          v.currentTime=0;update();
        }catch(e){finish(null,e);}
      };
      v.onloadeddata=v.oncanplay=v.onseeked=update;v.onerror=()=>finish(null,Error("video_decode"));
      freeze.onclick=()=>{update();if(!live()||freeze.disabled)return;
        try{const c=thumb(doc,v,MAX_EDGE);if(!c)throw Error("video_frame");finish(c);}catch(e){finish(null,e);}};
      dlg.addEventListener("cancel",e=>{e.preventDefault();abort();},{once:true});dlg.addEventListener("close",abort,{once:true});
      signal.addEventListener("abort",abort,{once:true});
      try{doc.body.append(dlg);dlg.showModal();url=URL.createObjectURL(file);v.src=url;v.load();}catch(e){finish(null,e);}
    });
  }
  function createFile({document:doc,getScope,onChange=()=>{},ask=defaultReview,decode=b=>createImageBitmap(b),clock=()=>performance.now()}){
    let epoch=0,phase="empty",scope=null,offer=null,busy=false,life=new AbortController(),expires=null;
    const cur=ver=>ver===epoch && scope!==null && scope===getScope() && !doc.hidden && !life.signal.aborted;
    function emit(){onChange({phase,videoStill:!!offer?.videoStill,blob:offer?.blob||null,width:offer?.width||0,height:offer?.height||0});}
    function clear(){
      ++epoch;life.abort();life=new AbortController();clearTimeout(expires);expires=null;
      scope=null;offer=null;phase="empty";emit();
    }
    function begin(){
      if(busy)throw Error("file_busy");
      clear();scope=getScope();if(!scope||doc.hidden){clear();throw Error("file_scope");}
      phase="picking";emit();return epoch;
    }
    async function prepare(file,ver){
      if(!cur(ver)||phase!=="picking"||busy)return false;
      busy=true;phase="decoding";emit();let decoded,c,buffer;
      try{
        if(!(file instanceof Blob)||file.size<24||file.size>FILE_LIMIT)throw Error("file_size");
        if(file.type && !["image/png","image/jpeg"].includes(file.type))throw Error("file_type");
        buffer=new Uint8Array(await file.arrayBuffer());if(!cur(ver))return false;
        const h=fileHeader(buffer,file.type);decoded=await decode(h.decodeBlob);if(!cur(ver))return false;
        checkedSize(decoded.width,decoded.height);
        if(!((decoded.width===h.width&&decoded.height===h.height)||(decoded.width===h.height&&decoded.height===h.width)))throw Error("file_format");
        const [w,y]=fit(decoded.width,decoded.height,MAX_EDGE);c=canvas(doc,w,y);
        const ctx=c.getContext("2d",{alpha:false});if(!ctx)throw Error("file_decode");
        ctx.fillStyle="#fff";ctx.fillRect(0,0,w,y);ctx.drawImage(decoded,0,0,w,y);
        decoded.close?.();decoded=null;
        let blob=await jpeg(c,.85);if(blob?.size>MAX_BYTES && cur(ver))blob=await jpeg(c,.68);
        if(!cur(ver))return false;
        if(!blob||blob.type!=="image/jpeg"||blob.size<128||blob.size>MAX_BYTES)throw Error("file_encoding");
        offer={blob,width:w,height:y,fileImage:true,paired:false,ageSeconds:0};phase="ready";
        expires=setTimeout(()=>{if(ver===epoch)clear();},120000);emit();return true;
      }catch(e){if(ver===epoch){clear();throw e;}return false;}
      finally{file=null;buffer?.fill(0);decoded?.close?.();empty(c);busy=false;}
    }
    async function prepareVideo(file,ver){
      if(!cur(ver)||phase!=="picking"||busy)return false;
      busy=true;phase="video-picking";emit();let buffer,c;
      try{
        if(!(file instanceof Blob)||file.size<128||file.size>VIDEO_LIMIT||file.type&&file.type!=="video/mp4")throw Error("video_file");
        buffer=new Uint8Array(await file.arrayBuffer());if(!cur(ver))return false;
        const header=mp4Header(buffer,file.type);buffer.fill(0);buffer=null;
        c=await selectVideoStill(doc,file,header,life.signal);file=null;
        if(!cur(ver))return false;if(!c){clear();return false;}
        let blob=await jpeg(c,.85);if(blob?.size>MAX_BYTES&&cur(ver))blob=await jpeg(c,.68);
        if(!cur(ver))return false;
        if(!blob||blob.type!=="image/jpeg"||blob.size<128||blob.size>MAX_BYTES)throw Error("video_encoding");
        offer={blob,width:c.width,height:c.height,fileImage:true,videoStill:true,paired:false,ageSeconds:0};
        phase="ready";expires=setTimeout(()=>{if(epoch===ver)clear();},120000);emit();return true;
      }catch(e){if(ver===epoch){clear();throw e;}return false;}
      finally{empty(c);buffer?.fill(0);file=null;busy=false;}
    }
    async function review({signal}={}){
      if(phase!=="ready"||!cur(epoch)||signal?.aborted)return {choice:"cancel"};
      const ver=epoch,frozen=offer,now=clock(),ctl=new AbortController(),parent=life.signal;
      const abort=()=>ctl.abort();signal?.addEventListener("abort",abort,{once:true});parent.addEventListener("abort",abort,{once:true});
      const timer=setTimeout(abort,STALE_REVIEW),valid=()=>cur(ver)&&!ctl.signal.aborted&&!signal?.aborted&&clock()-now<STALE_REVIEW;
      function release(){clearTimeout(timer);signal?.removeEventListener("abort",abort);parent.removeEventListener("abort",abort);}
      phase="reviewing";emit();let lease=false;
      try{
        const c=await ask(doc,frozen,ctl.signal);
        if(!valid()||!["text","attach"].includes(c))return {choice:"cancel"};
        if(c==="text")return {choice:"text"};lease=true;
        return {...frozen,choice:"attach",signal:ctl.signal,valid,release};
      }catch{return {choice:"cancel"};}finally{if(!lease)release();}
    }
    return {begin,prepare,prepareVideo,review,clear,get phase(){return phase;},get epoch(){return epoch;},
      clearIf(ver){if(ver===epoch)clear();}};
  }

  return {create,createFile,fileHeader,mp4Header,difference,fit,limits:Object.freeze({SLOT,INTERVAL,MAX_AGE,MIN_AGE,SAMPLE_EDGE,MAX_EDGE,MAX_BYTES})};
});
