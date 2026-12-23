// Run only against the disposable live-preview harness. No native camera, microphone or model.
import assert from "node:assert/strict";

export async function runVisual128({run,is,type,el,delay}) {
  const click=id=>run(el(id)+".click()");
  await is("!!window.AmadeusVisual128 && !!document.querySelector('#btn-visual-recent')","visual continuity UI available");
  await click("btn-settings");
  await is(el("set-provider")+".options.length>0 && "+el("settings-note")+".textContent===''", "synthetic settings ready");
  await run(el("set-provider")+".value='server_default';"+el("set-provider")+".dispatchEvent(new Event('change'));"+el("set-vision")+".value='on';"+el("settings-form")+".requestSubmit()");
  await is(el("settings-note")+".textContent.includes('已保存')","fixture visual capability enabled");
  await run(el("modal-settings")+".close()");
  await is("!"+el("btn-video")+".classList.contains('video-unsupported')","fixture vision available");
  if (await run(el("btn-voice-toggle")+".getAttribute('aria-pressed')==='true'")) await click("btn-voice-toggle");
  // Substitute canvas.captureStream. Never call (or retain) the original getUserMedia.
  await run(`(()=>{
    const v=window.__v128={camera:0,frames:[],turns:[]}; let paint;
    v.color=(c)=>{v.next=c;paint?.();};v.color('#df1820');
    Object.defineProperty(navigator.mediaDevices,"getUserMedia",{configurable:true,value:async opts=>{
      if(opts.audio!==false || !opts.video)throw Error('camera-only synthetic fixture');
      v.camera++;const c=document.createElement('canvas');c.width=320;c.height=240;
      const cx=c.getContext('2d');const st=c.captureStream(12),track=st.getVideoTracks()[0];
      const draw=()=>{cx.fillStyle=v.next;cx.fillRect(0,0,c.width,c.height);track.requestFrame?.();};paint=draw;draw();
      const timer=setInterval(()=>{if(track.readyState==='ended'){clearInterval(timer);return;}draw();},90);
      return st;
    }});
    const orig=window.fetch.bind(window);
    v.digest=async b=>Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',await b.arrayBuffer()))).join(',');
    const decode=window.createImageBitmap.bind(window);window.createImageBitmap=async (src,...opts)=>{if(src instanceof Blob && src.type==='image/jpeg'){v.reviewed={hash:await v.digest(src),bytes:src.size};}return decode(src,...opts);};
    window.fetch=async (path,opt={})=>{
      const url=new URL(typeof path==='string'?path:path.url,location.href);
      if(url.pathname==='/api/live/vision/frame') {
        const h=new Headers(opt.headers), rec={hash:await v.digest(opt.body),size:opt.body.size,lane:h.get('X-Amadeus-Vision-Lane'),op:h.get('X-Amadeus-Op')};
        const r=await orig(path,opt);rec.http=r.status;v.frames.push(rec);return r;
      }
      if(url.pathname==='/api/current76/new' || url.pathname==='/api/live/private/new') {
        const body=JSON.parse(opt.body);v.turns.push({op:body.op_id,lane:url.pathname.includes('/private/')?'private':'ordinary'});
      }
      return orig(path,opt);
    };
    return true;
  })()`);
  const send=async msg=>{await type("chat-input",msg);await click("chat-send");};
  const waitCam=()=>is(el("video-preview")+".videoWidth===320 && !"+el("video-pip")+".hidden","canvas synthetic camera ready");
  const waitPreview=()=>is("!!document.querySelector('#visual128-review[open] canvas')","local preview dialog");
  const choose=k=>run("document.querySelector('#visual128-review [data-choice="+k+"]').click()");
  const ready=()=>is("!"+el("chat-send")+".disabled","turn settled",23000);
  const counts=()=>run("[__v128.frames.length,__v128.turns.length]");
  await click("btn-video");await waitCam();
  assert.equal(await run(el("btn-visual-recent")+".getAttribute('aria-pressed')"),"false");
  const cameraChannel=(ch,thr)=>is("(()=>{const c=document.createElement('canvas');c.width=4;c.height=4;const cx=c.getContext('2d');cx.drawImage("+el("video-preview")+",0,0,4,4);return cx.getImageData(2,2,1,1).data["+ch+"]>"+thr+";})()","actual synthetic camera pixels updated");
  await cameraChannel(0,180);await click("btn-visual-recent");await delay(1650);
  await run("__v128.color('#1357e1')");await cameraChannel(2,180);await delay(750);
  assert.deepEqual(await counts(),[0,0],"local observation must send nothing");
  await send("合成测试：两张画面有什么变化？");await waitPreview();
  const frozen=await run(`(async()=>{
    const c=document.querySelector('#visual128-review canvas'),cx=c.getContext('2d');
    const at=x=>Array.from(cx.getImageData(x,Math.floor(c.height*.58),1,1).data).slice(0,3);
    return {...__v128.reviewed,width:c.width,left:at(Math.floor(c.width/4)),right:at(Math.floor(c.width*3/4)),
      labelled:document.querySelector('#visual128-review').textContent.includes('不会发送视频')};
  })()`);
  assert.equal(frozen.width,896);assert.ok(frozen.bytes<=480*1024);assert.equal(frozen.labelled,true);
  assert.ok(frozen.left[0]>180 && frozen.left[2]<65 && frozen.right[0]<65 && frozen.right[2]>180,"A=earlier red, B=now blue");
  assert.deepEqual(await counts(),[0,0],"review does not contact the server");
  await run("__v128.color('#20ce44')");await delay(240);await choose("attach");
  await is("__v128.frames.length===1 && __v128.turns.length===1","one stage and one turn",16000);await ready();
  const first=await run("({f:__v128.frames[0],t:__v128.turns[0]})");
  assert.equal(first.f.hash,frozen.hash,"exact displayed JPEG, not later green camera");
  assert.equal(first.f.lane,"ordinary");assert.ok(first.f.op && first.f.op===first.t.op);assert.ok(first.f.http>=200 && first.f.http<300);
  await is(el("caption-zh")+".textContent.includes('合成图片')","provider fixture confirms it received image content",8000);
  await send("保留我的输入128");await waitPreview();await choose("cancel");await ready();
  assert.equal(await run(el("chat-input")+".value"),"保留我的输入128");assert.deepEqual(await counts(),[1,1]);
  await send("只回答文本128");await waitPreview();await choose("text");
  await is("__v128.turns.length===2","text-only turn");await ready();assert.deepEqual(await counts(),[1,2]);
  await send("切换模式时不应发送");await waitPreview();
  await click("btn-private");await is("!document.querySelector('#visual128-review') && !"+el("private-pill")+".hidden","private switch clears review");
  assert.deepEqual(await counts(),[1,2]);assert.equal(await run(el("btn-visual-recent")+".getAttribute('aria-pressed')"),"false");
  await ready(); // Cancelling on a mode boundary must leave the real submit button usable.
  if(await run(el("video-pip")+".hidden")) {await click("btn-video");await waitCam();}
  await send("私密合成当前一张128");await is("__v128.frames.length===2 && __v128.turns.length===3","old single-image path does not need extra review",15000);
  await ready();const last=await run("({f:__v128.frames[1],t:__v128.turns[2]})");
  assert.ok(last.f.op===last.t.op && last.f.lane==="private" && last.t.lane==="private" && last.f.http===200);
  await is(el("caption-zh")+".textContent.includes('合成图片')","private fixture confirms exact job attachment",8000);
  await click("btn-video-close");await is(el("video-pip")+".hidden","camera closed");
  assert.equal(await run("document.querySelector('#visual128-review')===null"),true);
  return {syntheticCanvasOnly:true,historyBeforeSendLocalOnly:true,earlierRedNowBlue:true,exactReviewedBlob:true,
    linkedLaneAndOperation:true,declineRetainsDraft:true,textOnlyNoImage:true,privacyClears:true,legacySingleInPrivate:true};
}
