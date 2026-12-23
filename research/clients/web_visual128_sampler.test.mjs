// Tests for the browser-side bounded sampler. No OS devices, fetch, storage or real images.
import {test} from 'node:test';
import assert from 'node:assert/strict';
import {createRequire} from 'node:module';
const {create,difference,fit,limits}=createRequire(import.meta.url)('../../clients/live_ui/visual128.js');
class C {
  width=0;height=0;rgb=[0,0,0];panel=[];
  getContext() {
    const c=this;return {
      drawImage(im,...a){c.rgb=[...im.rgb];if(a.length>3)c.panel.push([...im.rgb]);},
      fillRect(){},fillText(){},
      getImageData(){const data=new Uint8ClampedArray(c.width*c.height*4);
        for(let i=0;i<data.length;i+=4)data.set([...c.rgb,255],i);return {data};},
    };
  }
  toBlob(done,kind){done(new Blob([new Uint8Array(512)],{type:kind}));}
}
const colors=[[255,0,0],[0,255,0],[0,0,255],[200,190,100],[40,10,90]];
function fixture(choice='attach'){
  let now=0,scope='session-A-camera-1',cb,next=0;const listeners=new Map(),canvases=[],offers=[],transitions=[];
  const doc={hidden:false,createElement(k){assert.equal(k,'canvas');const c=new C();canvases.push(c);return c;},
    addEventListener(e,fn){listeners.set(e,fn);},removeEventListener(e){listeners.delete(e);}};
  const video={videoWidth:1920,videoHeight:1080,readyState:3,rgb:colors[0]};
  const app=create({document:doc,getVideo:()=>video,getScope:()=>scope,clock:()=>now,
    setTick(fn,ms){assert.equal(ms,1000);cb=fn;return ++next;},clearTick(){cb=null;},
    onChange(v){transitions.push(v);},ask:async(d,offer,signal)=>{
      offers.push(offer);
      if(choice==='wait')return new Promise(ok=>signal.addEventListener('abort',()=>ok('cancel'),{once:true}));
      return choice;
    }});
  return {app,doc,video,canvases,offers,transitions,scope:s=>{scope=s;},
    time:ms=>{now=ms;},sample:(ms,color)=>{now=ms;video.rgb=color;cb?.();},hide:()=>{doc.hidden=true;listeners.get('visibilitychange')?.();}};
}
test('detector ignores slight noise/small corner; sizeable change and downscale supported',()=>{
  assert.deepEqual(fit(1920,1080,896),[896,504]);assert.deepEqual(fit(100,160,256),[100,160]);
  const a=new Uint8Array(16*12*3),b=new Uint8Array(a.length);b.fill(5);assert.equal(difference(a,b),0);
  b.fill(200,0,18);assert.equal(difference(a,b),0);b.fill(255);assert.ok(difference(a,b)>0);
});
test('requires explicit scope; stages at most 3 256px recent changes and emits only one reviewed blob',async()=>{
  const f=fixture();assert.equal(f.app.enabled,false);assert.equal((await f.app.review()).choice,'cancel');
  assert.equal(f.canvases.length,0);assert.equal(f.app.setEnabled(true),true);
  for(let n=1;n<10;n++)f.sample(n*1000,colors[n%5]);
  const alive=f.canvases.filter(c=>c.width>0);assert.equal(alive.length,limits.SLOT);assert.ok(alive.every(c=>Math.max(c.width,c.height)<=256));
  f.time(10100);f.video.rgb=colors[0];const result=await f.app.review();
  assert.equal(result.choice,'attach');assert.ok(result.paired);assert.equal(result.blob,f.offers[0].blob);assert.equal(result.valid(),true);
  f.app.reset();assert.equal(result.valid(),false);assert.equal(result.signal.aborted,true);result.release();f.app.dispose();
  assert.ok(f.canvases.every(c=>!c.width && !c.height));
});
test('unchanged scene and expired earlier samples remain simple single frames',async()=>{
  const f=fixture();f.app.setEnabled(true);f.sample(1300,colors[0]);f.time(2300);
  let r=await f.app.review();assert.ok(!r.paired && r.width===896);r.release();
  f.time(13000);f.video.rgb=colors[1];r=await f.app.review();assert.ok(!r.paired);r.release();f.app.dispose();
});
test('track shape change cannot borrow an earlier incompatible aspect',async()=>{
  const f=fixture();f.app.setEnabled(true);f.time(1500);f.video.videoWidth=480;f.video.videoHeight=800;f.video.rgb=colors[2];
  const r=await f.app.review();assert.ok(!r.paired);r.release();f.app.dispose();
});
test('scope replacement, hidden document and external abort cancel an open review',async()=>{
  for(const action of ['scope','hide','abort']){
    const f=fixture('wait');f.app.setEnabled(true);f.time(1700);
    const ctl=new AbortController(),p=f.app.review({signal:ctl.signal});
    await Promise.resolve();await Promise.resolve();assert.equal(f.offers.length,1);
    if(action==='scope'){f.scope('session-B');f.sample(2700,colors[1]);}else if(action==='hide'){f.hide();}else{ctl.abort();}
    assert.equal((await p).choice,'cancel');
    if(action!=='abort')assert.equal(f.app.enabled,false);
    f.app.dispose();assert.ok(f.canvases.every(c=>!c.width));
  }
});
test('declining image never returns pixels; hidden tab cannot turn observation on',async()=>{
  const f=fixture('text');f.app.setEnabled(true);assert.deepEqual(await f.app.review(),{choice:'text'});
  f.hide();assert.equal(f.app.setEnabled(true),false);f.app.dispose();
});

test('stable scene keeps a real earlier sample when a change follows a timer tick immediately',async()=>{
  const f=fixture();f.app.setEnabled(true);f.sample(1000,colors[0]);f.sample(2000,colors[0]);
  f.time(2050);f.video.rgb=colors[2];const r=await f.app.review();
  assert.equal(r.paired,true);assert.ok(r.ageSeconds>=1);r.release();f.app.dispose();
});

test('screen135 opens without sampling; even after apparent changes only a freshly confirmed single still is offered',async()=>{
  const f=fixture();f.app.setEnabled(true,{screen:true});assert.equal(f.canvases.length,0);
  f.sample(1000,colors[1]);f.sample(2400,colors[3]);assert.equal(f.canvases.length,0);
  const seen=await f.app.review();assert.equal(seen.choice,'attach');assert.equal(seen.singleScreen,true);
  assert.equal(seen.paired,false);assert.equal(seen.ageSeconds,0);assert.equal(f.canvases.length,1);
  assert.equal(f.offers.length,1);assert.equal(f.offers[0].blob,seen.blob);f.hide();assert.equal(seen.valid(),false);
  seen.release();f.app.dispose();
});
