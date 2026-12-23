// Real local-only page/harness. Files are generated from solid-colour canvases in RAM.
import assert from "node:assert/strict";
export async function runFile141({run,is,type,el,delay}){
  const click=id=>run(el(id)+".click()"),btn="btn-file141",bar="file141-bar";
  await click("btn-settings");await is(el("set-provider")+".options.length>0&&"+el("settings-note")+".textContent===''", "fixture settings ready");
  await run(el("set-provider")+".value='server_default';"+el("set-provider")+".dispatchEvent(new Event('change'));"+el("set-vision")+".value='on';"+el("settings-form")+".requestSubmit()");
  await is(el("settings-note")+".textContent.includes('已保存')","vision on");await run(el("modal-settings")+".close()");await is("!"+el(btn)+".disabled","file affordance enabled");
  if(await run(el("btn-voice-toggle")+".getAttribute('aria-pressed')==='true'"))await click("btn-voice-toggle");
  await run(`(async()=>{
    const f=window.__file141={frames:[],turns:[],picked:0,before:0,late:false,release:null,kind:'png',mark:'synthetic-EXIF-metadata-141'};
    const encode=new TextEncoder(),digest=async b=>Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',await b.arrayBuffer()))).join('.');
    const c=document.createElement('canvas');c.width=500;c.height=300;const cx=c.getContext('2d');cx.fillStyle='#de242a';cx.fillRect(0,0,250,300);cx.fillStyle='#225ccf';cx.fillRect(250,0,250,300);
    const pb=await new Promise(r=>c.toBlob(r,'image/png')),jb=await new Promise(r=>c.toBlob(r,'image/jpeg',.9));
    const P=new Uint8Array(await pb.arrayBuffer()),J=new Uint8Array(await jb.arrayBuffer());
    const str=encode.encode(f.mark+'\\0'),tiff=new Uint8Array(26+str.length),v=new DataView(tiff.buffer);
    tiff.set([73,73,42,0,8,0,0,0]);v.setUint16(8,1,true);v.setUint16(10,0x010e,true);v.setUint16(12,2,true);v.setUint32(14,str.length,true);v.setUint32(18,26,true);tiff.set(str,26);
    const payload=new Uint8Array(6+tiff.length);payload.set([69,120,105,102,0,0]);payload.set(tiff,6);
    const app=new Uint8Array([255,225,(payload.length+2)>>8,(payload.length+2)&255]);
    f.jpeg=new File([J.subarray(0,2),app,payload,J.subarray(2)],'private-filename-141.jpg',{type:'image/jpeg'});
    const td=encode.encode('Comment\\0'+f.mark),chunk=new Uint8Array(td.length+12),dv=new DataView(chunk.buffer);dv.setUint32(0,td.length);
    chunk.set(encode.encode('tEXt'),4);chunk.set(td,8);let crc=0xffffffff;for(const x of chunk.slice(4,8+td.length)){
      crc^=x;for(let i=0;i<8;i++)crc=(crc>>>1)^((crc&1)?0xedb88320:0);
    }dv.setUint32(td.length+8,(crc^0xffffffff)>>>0);
    f.png=new File([P.subarray(0,33),chunk,P.subarray(33)],'private-filename-141.png',{type:'image/png'});
    f.invalid=new File([new Uint8Array(128)],'unsupported.png',{type:'image/png'});
    const click0=HTMLInputElement.prototype.click;
    HTMLInputElement.prototype.click=function(){
      if(this.type!=='file'||this.id!=='file141-selection')return click0.call(this);
      f.picked++;const dt=new DataTransfer();dt.items.add(f[f.kind]);this.files=dt.files;this.dispatchEvent(new Event('change'));};
    const dec=window.createImageBitmap.bind(window);
    window.createImageBitmap=async(b,...a)=>{if(b instanceof Blob){if(f.late){f.late=false;await new Promise(ok=>f.release=ok);}
      f.lastDecoded=await digest(b);}return dec(b,...a);};
    const original=window.fetch.bind(window);
    window.fetch=async(path,opts={})=>{
      const u=new URL(path,location.href);
      if(u.pathname==='/api/live/vision/frame'){
        const b=opts.body,h=new Headers(opts.headers),bytes=new Uint8Array(await b.arrayBuffer());
        const strings=new TextDecoder('windows-1252').decode(bytes);
        f.frames.push({lane:h.get('X-Amadeus-Vision-Lane'),op:h.get('X-Amadeus-Op'),hash:await digest(b),type:b.type,
          size:b.size,metadata:strings.includes(f.mark)||strings.includes('private-filename-141')||
            Array.from(h.entries()).some(([k,v])=>v.includes('private-filename-141')),jpeg:bytes[0]===255&&bytes[1]===216});}
      if(['/api/live/private/new','/api/current76/new'].includes(u.pathname))f.turns.push(JSON.parse(opts.body).op_id);
      return original(path,opts);
    };
    return true;
  })()`);
  const counts=()=>run("[__file141.frames.length,__file141.turns.length]");
  const ready=()=>is("!"+el("chat-send")+".disabled","send button enabled",18000);
  const pic=async k=>{await run("__file141.kind="+JSON.stringify(k));await click(btn);await is("!"+el(bar)+".hidden&&!"+el("file141-thumb")+".hidden&&"+el("file141-thumb")+".naturalWidth>0","decoded local JPEG thumbnail");};
  const send=async txt=>{await type("chat-input",txt);await click("chat-send");};
  const review=()=>is("!!document.querySelector('#visual128-review[open] canvas')","review the exact file image");
  const choose=k=>run("document.querySelector('#visual128-review button[data-choice="+k+"]').click()");
  await type("chat-input","文字保留 141");await run("__file141.kind='invalid'");await click(btn);
  await is(el("dock-notice")+".textContent.includes('无法使用这张图')","unsupported file rejected");
  assert.equal(await run(el("chat-input")+".value"),"文字保留 141");assert.deepEqual(await counts(),[0,0]);
  await pic("png");assert.deepEqual(await counts(),[0,0]);await send("图中左边是什么颜色？");await review();
  const rv=await run(`(()=>{
    const c=document.querySelector('#visual128-review canvas'),d=c.getContext('2d');
    const a=Array.from(d.getImageData(120,100,1,1).data),b=Array.from(d.getImageData(380,100,1,1).data);
    return [__file141.lastDecoded,c.width,c.height,a[0]>180&&a[2]<80,b[2]>150&&b[0]<100,document.querySelector('#visual128-review').textContent.includes('原图元数据')];})()`);
  assert.deepEqual(rv.slice(1),[500,300,true,true,true]);assert.deepEqual(await counts(),[0,0]);await choose("attach");
  await is("__file141.frames.length===1&&__file141.turns.length===1","one file and one normal turn");
  await ready();await is(el("caption-zh")+".textContent.includes('合成图片')","synthetic model confirms normal attachment");
  const first=await run("__file141.frames[0]");assert.equal(first.hash,rv[0]);assert.equal(first.metadata,false);
  assert.ok(first.jpeg&&first.size<=480*1024&&first.type==="image/jpeg"&&first.lane==="ordinary");
  assert.equal(first.op,await run("__file141.turns[0]"));assert.equal(await run(el(bar)+".hidden"),true);
  await pic("jpeg");await send("取消应保留文字");await review();await choose("cancel");await ready();
  assert.deepEqual(await counts(),[1,1]);assert.equal(await run(el("chat-input")+".value"),"取消应保留文字");
  assert.equal(await run(el(bar)+".hidden"),true);await pic("jpeg");await send("只发文字");await review();await choose("text");
  await is("__file141.turns.length===2","text turn");await ready();assert.deepEqual(await counts(),[1,2]);
  await pic("png");await run("window.dispatchEvent(new Event('offline'))");await is(el(bar)+".hidden","offline clears local attachment");
  await pic("png");await run(el("btn-private")+".click()");await is(el(bar)+".hidden&&!"+el("private-pill")+".hidden","private switch clears ordinary picture");
  await pic("jpeg");await send("私密核对单张");await review();const privateHash=await run("__file141.lastDecoded");
  await choose("attach");await is("__file141.frames.length===2&&__file141.turns.length===3","private approved file");await ready();
  const priv=await run("__file141.frames[1]");assert.equal(priv.lane,"private");assert.equal(priv.metadata,false);assert.equal(priv.hash,privateHash);
  assert.equal(priv.op,await run("__file141.turns[2]"));await is(el("caption-zh")+".textContent.includes('合成图片')","private synthetic model received confirmed image");
  await run("__file141.kind='jpeg';__file141.late=true");await click(btn);await is("typeof __file141.release==='function'","late decoder held");
  await run(el("btn-private")+".click();__file141.release()");await delay(300);assert.equal(await run(el(bar)+".hidden"),true);
  await pic("png");await send("隐藏不发送");await review();
  await run("Object.defineProperty(document,'hidden',{configurable:true,value:true});document.dispatchEvent(new Event('visibilitychange'))");
  await ready();assert.equal(await run(el("chat-input")+".value"),"隐藏不发送");assert.deepEqual(await counts(),[2,3]);
  await run("delete document.hidden;document.dispatchEvent(new Event('visibilitychange'))");
  await pic("png");await click("btn-logout");await is("!"+el("gate")+".hidden&&"+el(bar)+".hidden","logout releases draft image");assert.deepEqual(await counts(),[2,3]);
  return {syntheticFilesOnly:true,PNGAndJPEGPixelsConfirmed:true,sourceMetadataAbsent:true,exactReviewedBytes:true,oneShotPerLane:true,
    cancelRetainsText:true,textOnlyNoImage:true,hiddenOfflineLogoutClear:true,lateDecodeIgnored:true};
}

