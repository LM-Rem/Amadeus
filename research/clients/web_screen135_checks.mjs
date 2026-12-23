// Real local daily entry, synthetic canvas-backed display ONLY; never use the OS desktop or camera.
import assert from "node:assert/strict";
export async function runScreen135({run,is,type,el,delay,trustedClick}) {
  const click=id=>run(el(id)+".click()");
  const start=async(trusted=false)=>{
    const gen=await run("__s135.calls");
    if(trusted){
      if(await run(el("btn-menu")+".getAttribute('aria-expanded')!=='true'"))await trustedClick("btn-menu");
      await is("!"+el("menu-orbs")+".hidden&&!"+el("btn-screen")+".disabled","screen action visibly available to the user");
      await trustedClick("btn-screen");
    }else await click("btn-screen");
    await is("__s135.calls==="+(gen+1),"one fresh synthetic display selection");
    try {await is(el("video-preview")+".videoWidth===320 && "+el("btn-screen")+".getAttribute('aria-pressed')==='true'","synthetic display active");}
    catch(e){
      const d=await run("({calls:__s135.calls,track:__s135.displays.at(-1)?.readyState,width:document.querySelector('#video-preview').videoWidth,hidden:document.hidden,gate:!document.querySelector('#gate').hidden,pressed:document.querySelector('#btn-screen').getAttribute('aria-pressed'),disabled:document.querySelector('#btn-screen').disabled,notice:document.querySelector('#dock-notice').textContent})");
      throw Error(e.message+" (synthetic fixture: "+JSON.stringify(d)+")");
    }
  };
  const send=async t=>{await type("chat-input",t);await click("chat-send");};
  const review=()=>is("!!document.querySelector('#visual128-review[open] canvas')","explicit one-still permission");
  const choose=k=>run("document.querySelector('#visual128-review [data-choice="+k+"]').click()");
  const settled=()=>is("!"+el("chat-send")+".disabled","finished synthetic turn",21000);
  const counts=()=>run("[__s135.frames.length,__s135.turns.length]");
  await run(`(()=>{
    const f=window.__s135={checkFailure:false,calls:0,frames:[],turns:[],nativeCamera:0,mode:'ok',displays:[]};
    const hash=async b=>Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',await b.arrayBuffer()))).join(',');
    Object.defineProperty(navigator.mediaDevices,'getUserMedia',{configurable:true,value:async()=>{f.nativeCamera++;throw Error('no camera in this test');}});
    Object.defineProperty(navigator.mediaDevices,'getDisplayMedia',{configurable:true,value:async opts=>{
      f.calls++;if(!opts.video||opts.audio!==false)throw Error('invalid display constraints');
      if(f.mode==='deny')throw new DOMException('Cancelled','NotAllowedError');
      const c=document.createElement('canvas');c.width=320;c.height=180;const g=c.getContext('2d'),s=c.captureStream(12),t=s.getVideoTracks()[0];
      f.displays.push(t);const draw=()=>{g.fillStyle=f.color||'#de2540';g.fillRect(0,0,c.width,c.height);t.requestFrame?.();};draw();
      const timer=setInterval(()=>{if(t.readyState==='ended')clearInterval(timer);else draw();},85);
      if(f.mode==='wait')await new Promise(ok=>f.release=ok);return s;
    }});
    const decode=window.createImageBitmap.bind(window);window.createImageBitmap=async (s,...opts)=>{if(s instanceof Blob && s.type==='image/jpeg')f.preview=await hash(s);return decode(s,...opts);};
    const fetch0=window.fetch.bind(window);window.fetch=async(path,opts={})=>{
      const u=new URL(typeof path==='string'?path:path.url,location.href);
      if(u.pathname==='/api/session'&&f.checkFailure)return new Response('{}', {status:401});
      if(u.pathname==='/api/live/vision/frame'){const h=new Headers(opts.headers);f.frames.push({hash:await hash(opts.body),lane:h.get('X-Amadeus-Vision-Lane'),op:h.get('X-Amadeus-Op')});}
      if(['/api/current76/new','/api/live/private/new'].includes(u.pathname))f.turns.push(JSON.parse(opts.body).op_id);
      return fetch0(path,opts);
    };
    return true;
  })()`);
  assert.equal(await run("__s135.calls"),0);
  await click("btn-settings");await is(el("set-provider")+".options.length>0 && "+el("settings-note")+".textContent===''","fixture settings");
  await run(el("set-provider")+".value='server_default';"+el("set-provider")+".dispatchEvent(new Event('change'));"+el("set-vision")+".value='on';"+el("settings-form")+".requestSubmit()");
  await is(el("settings-note")+".textContent.includes('已保存')","fixture visual provider");await run(el("modal-settings")+".close()");
  await is("!"+el("btn-video")+".classList.contains('video-unsupported')","visual capability advertised");
  if(await run(el("btn-voice-toggle")+".getAttribute('aria-pressed')==='true'"))await click("btn-voice-toggle");
  await type("chat-input","拒绝选择保留");await run("__s135.mode='deny'");await click("btn-menu");await trustedClick("btn-screen");
  await is("__s135.calls===1 && !"+el("btn-screen")+".disabled","cancel picker");assert.equal(await run(el("chat-input")+".value"),"拒绝选择保留");
  assert.equal(await run(el("video-pip")+".hidden"),true);
  await run("__s135.mode='ok'");await start();await delay(1200);
  assert.equal(await run(el("btn-visual-recent")+".hidden && "+el("btn-video-flip")+".hidden"),true);
  assert.deepEqual(await counts(),[0,0]);
  await send("核对合成屏幕");await review();
  assert.equal(await run("document.querySelector('#visual128-review').textContent.includes('不会发送视频或系统声音')"),true);
  const hash=await run("__s135.preview");assert.deepEqual(await counts(),[0,0]);await run("__s135.color='#2774de'");await delay(240);
  await choose("attach");await is("__s135.frames.length===1 && __s135.turns.length===1","confirmed one still");await settled();
  const first=await run("({f:__s135.frames[0],t:__s135.turns[0]})");assert.equal(first.f.hash,hash);assert.equal(first.f.op,first.t);assert.equal(first.f.lane,'ordinary');
  await is(el("caption-zh")+".textContent.includes('合成图片')","actual fixture received confirmed frame");
  await send("仍保留的草稿");await review();await choose("cancel");await settled();assert.equal(await run(el("chat-input")+".value"),"仍保留的草稿");assert.deepEqual(await counts(),[1,1]);
  await send("只用文字");await review();await choose("text");await is("__s135.turns.length===2","text fallback");await settled();assert.deepEqual(await counts(),[1,2]);
  await send("浏览器结束共享");await review();await run("__s135.displays.at(-1).dispatchEvent(new Event('ended'))");await settled();
  assert.equal(await run(el("chat-input")+".value"),"浏览器结束共享");
  assert.equal(await run("__s135.displays.at(-1).readyState==='ended' && !document.querySelector('#visual128-review') && "+el("video-pip")+".hidden"),true);
  await start();await send("断网不发送");await review();await run("window.dispatchEvent(new Event('offline'))");await settled();
  assert.deepEqual(await counts(),[1,2]);assert.equal(await run(el("chat-input")+".value"),"断网不发送");
  await run("__s135.mode='wait'");await click("btn-screen");await is("!!__s135.release","display picker pending");
  await run("window.dispatchEvent(new Event('pagehide'));__s135.release();");
  await is("__s135.displays.at(-1).readyState==='ended' && "+el("video-pip")+".hidden","late picker stopped");assert.deepEqual(await counts(),[1,2]);
  await run("__s135.mode='ok'");await start();await send("页面隐藏");await review();
  await run("Object.defineProperty(document,'hidden',{configurable:true,value:true});document.dispatchEvent(new Event('visibilitychange'));delete document.hidden");
  await settled();assert.equal(await run(el("chat-input")+".value"),"页面隐藏");assert.deepEqual(await counts(),[1,2]);
  await start();await run("__s135.checkFailure=true");
  await is("__s135.displays.at(-1).readyState==='ended' && "+el("video-pip")+".hidden","connection/auth loss stops without browser offline",18500);
  await run("__s135.checkFailure=false");
  // Only the transport was simulated unavailable; the isolated server session itself is still live.
  assert.equal(await run("fetch('/api/session',{credentials:'same-origin',cache:'no-store'}).then(r=>r.status)"),200);
  await start(true);await send("私密边界");await review();await click("btn-private");
  await is(el("btn-screen")+".disabled && "+el("video-pip")+".hidden && !document.querySelector('#visual128-review')","private clears screen/renders no old preview");
  await settled();assert.deepEqual(await counts(),[1,2]);assert.equal(await run("__s135.nativeCamera"),0);
  return {syntheticDisplayOnly:true,explicitSelection:true,noSystemAudio:true,noTrafficBeforeReview:true,exactFrozenJPEG:true,operationBound:true,
    textFallback:true,cancelKeepsDraft:true,endedStops:true,offlineStops:true,latePickerStopped:true,hiddenStops:true,authLossStops:true,privateClears:true};
}