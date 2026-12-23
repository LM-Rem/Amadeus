// Isolated real Edge + loopback daily entry; generate all source bytes locally, no user files.
import assert from "node:assert/strict";
import {syntheticMP4} from "./web_video147_fixture.mjs";
export async function runVideo147({run,is,type,el,delay}){
  const fixture=syntheticMP4().toString("base64"),click=id=>run(el(id)+".click()");
  await click("btn-settings");await is(el("set-provider")+".options.length>0&&"+el("settings-note")+".textContent===''", "fixture settings");
  await run(el("set-provider")+".value='server_default';"+el("set-provider")+".dispatchEvent(new Event('change'));"+el("set-vision")+".value='on';"+el("settings-form")+".requestSubmit()");
  await is(el("settings-note")+".textContent.includes('已保存')","vision on");await run(el("modal-settings")+".close()");
  if(await run(el("btn-voice-toggle")+".getAttribute('aria-pressed')==='true'"))await click("btn-voice-toggle");
  await run(`(()=>{
    const data=Uint8Array.from(atob(${JSON.stringify(fixture)}),x=>x.charCodeAt(0)),s=window.__v147={frames:[],turns:[],videoUrls:new Set(),plays:0,late:false,release:null};
    const file=new File([data],'private-filename-147.mp4',{type:'video/mp4'});s.get=file;
    const open=URL.createObjectURL.bind(URL),revoke=URL.revokeObjectURL.bind(URL);
    URL.createObjectURL=b=>{const u=open(b);if(b.type==='video/mp4')s.videoUrls.add(u);return u;};
    URL.revokeObjectURL=u=>{s.videoUrls.delete(u);return revoke(u);};
    const play=HTMLMediaElement.prototype.play;HTMLMediaElement.prototype.play=function(){if(this.closest('#video147-picker'))s.plays++;return play.call(this);};
    const inputClick=HTMLInputElement.prototype.click;HTMLInputElement.prototype.click=function(){
      if(this.id!=='video147-selection')return inputClick.call(this);
      const dt=new DataTransfer();dt.items.add(s.get);this.files=dt.files;this.dispatchEvent(new Event('change'));};
    const raw=Blob.prototype.arrayBuffer;file.arrayBuffer=async()=>{if(s.late){s.late=false;await new Promise(ok=>s.release=ok);}return raw.call(file);};
    const hash=async b=>Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',await raw.call(b)))).join('.');
    const decode=window.createImageBitmap.bind(window);window.createImageBitmap=async(b,...a)=>{if(b instanceof Blob&&b.type==='image/jpeg')s.reviewHash=await hash(b);return decode(b,...a);};
    const fetch0=window.fetch.bind(window);window.fetch=async(p,o={})=>{
      const u=new URL(p,location.href),h=new Headers(o.headers);
      if(o.body===file||o.body instanceof Blob&&o.body.type==='video/mp4')throw Error('original media must not be uploaded');
      if(u.pathname==='/api/live/vision/frame'){
        const b=o.body,arr=new Uint8Array(await raw.call(b)),txt=new TextDecoder('windows-1252').decode(arr);
        s.frames.push({op:h.get('X-Amadeus-Op'),lane:h.get('X-Amadeus-Vision-Lane'),hash:await hash(b),mime:b.type,jpeg:arr[0]===255&&arr[1]===216,n:b.size,
          marker:txt.includes('synthetic-only-metadata-147')||txt.includes('private-filename-147')||Array.from(h.values()).join().includes('private-filename-147')});
      }else if(['/api/current76/new','/api/live/private/new'].includes(u.pathname)){s.turns.push(JSON.parse(o.body).op_id);}
      return fetch0(p,o);
    };return true;
  })()`);
  const ready=()=>is("!"+el("chat-send")+".disabled","ready for next turn",18000),counts=()=>run("[__v147.frames.length,__v147.turns.length]");
  const open=async()=>{await click("btn-video147");await is("!!document.querySelector('#video147-picker[open] video')&&!"+el("video147-time")+".disabled","local MP4 parsed and paused",10000);};
  const frame=async(seconds)=>{await open();await run(el("video147-time")+".value="+seconds+";"+el("video147-time")+".dispatchEvent(new Event('input'))");
    await is("!"+el("video147-freeze")+".disabled&&!document.querySelector('#video147-picker video').seeking","explicit seek ready");
    assert.deepEqual(await run("(()=>{const v=document.querySelector('#video147-picker video');return [v.paused,v.muted,Math.abs(v.currentTime-"+seconds+")<.065,__v147.videoUrls.size];})()"),[true,true,true,1]);
    await click("video147-freeze");await is("!"+el("file141-thumb")+".hidden&&"+el("file141-thumb")+".naturalWidth>0","frozen video frame selected");assert.equal(await run("__v147.videoUrls.size"),0);};
  const review=async prompt=>{await type("chat-input",prompt);await click("chat-send");await is("!!document.querySelector('#visual128-review[open] canvas')","one exact JPEG confirmation");};
  const choose=k=>run("document.querySelector('#visual128-review button[data-choice="+k+"]').click()");
  const pixels=()=>run("(()=>{const c=document.querySelector('#visual128-review canvas'),p=c.getContext('2d').getImageData(75,45,1,1).data;return {r:p[0],b:p[2],w:c.width,h:c.height,hash:__v147.reviewHash,clear:document.querySelector('#visual128-review').textContent.includes('模型看不到前后')};})()");
  await type("chat-input","选择阶段不发送");await open();await run("document.querySelector('#video147-picker .modal-footer button').click()");await is("!document.querySelector('#video147-picker')&&__v147.videoUrls.size===0","picker cancel releases video");
  assert.equal(await run(el("chat-input")+".value"),"选择阶段不发送");await frame(.3);await click("file141-remove");await is(el("file141-bar")+".hidden","remove frozen JPEG before send");assert.deepEqual(await counts(),[0,0]);
  await frame(1.5);assert.deepEqual(await counts(),[0,0]);await review("我手动选的视频单帧是什么颜色？");const blue=await pixels();assert.ok(blue.b>180&&blue.r<40&&blue.w===160&&blue.h===90&&blue.clear);
  assert.deepEqual(await counts(),[0,0]);await choose("attach");await is("__v147.frames.length===1&&__v147.turns.length===1","one frame one ordinary turn");await ready();await is(el("caption-zh")+".textContent.includes('合成图片')","ordinary fixture receives image");
  const one=await run("__v147.frames[0]");assert.equal(one.hash,blue.hash);assert.equal(one.op,await run("__v147.turns[0]"));assert.ok(one.jpeg&&one.n<=480*1024&&one.mime==='image/jpeg'&&one.lane==='ordinary'&&!one.marker);
  await frame(.4);await review("取消后保留文字");await choose("cancel");await ready();assert.equal(await run(el("chat-input")+".value"),"取消后保留文字");assert.deepEqual(await counts(),[1,1]);
  await frame(.4);await review("仅文字");await choose("text");await is("__v147.turns.length===2","text-only turn");await ready();assert.deepEqual(await counts(),[1,2]);
  await open();await run("window.dispatchEvent(new Event('offline'))");await is("!document.querySelector('#video147-picker')&&__v147.videoUrls.size===0","disconnect releases source");
  await open();await run("Object.defineProperty(document,'hidden',{configurable:true,value:true});document.dispatchEvent(new Event('visibilitychange'))");await is("!document.querySelector('#video147-picker')&&__v147.videoUrls.size===0","hidden releases source");
  await run("delete document.hidden;document.dispatchEvent(new Event('visibilitychange'))");
  await frame(1.5);await click("btn-private");await is(el("file141-bar")+".hidden&&!"+el("private-pill")+".hidden","mode clears old frozen image");
  await frame(.4);await review("私密核对红色一帧");const red=await pixels();assert.ok(red.r>180&&red.b<40&&red.clear&&red.hash!==blue.hash);
  await choose("attach");await is("__v147.frames.length===2&&__v147.turns.length===3","one private frame");await ready();await is(el("caption-zh")+".textContent.includes('合成图片')","private fixture receives image");
  const two=await run("__v147.frames[1]");assert.equal(two.hash,red.hash);assert.ok(two.lane==='private'&&!two.marker&&two.jpeg);assert.equal(two.op,await run("__v147.turns[2]"));
  await run("__v147.late=true");await click("btn-video147");await is("typeof __v147.release==='function'","source read held");await click("btn-private");await run("__v147.release()");await delay(250);
  assert.equal(await run("!document.querySelector('#video147-picker')&&__v147.videoUrls.size===0&&"+el("file141-bar")+".hidden"),true);
  await open();await click("btn-logout");await is("!"+el("gate")+".hidden&&!document.querySelector('#video147-picker')&&__v147.videoUrls.size===0","logout closes source");
  assert.deepEqual(await counts(),[2,3]);assert.equal(await run("__v147.plays"),0);
  return {syntheticMP4Only:true,localAACNeverPlayed:true,releasedAllVideoURLs:true,explicitFreezeRedBlue:true,exactJPEGConfirmed:true,
    metadataAndFileNotSent:true,ordinaryAndPrivateOneShot:true,cancelTextOnlyHideOfflineLogoutAndLateRead:true};
}

