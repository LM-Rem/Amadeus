/** Isolated actual live page + actual local synthetic HTTPS/PCM. Added 380ms transport delay
 * makes a reproducible difference measurable. No historical audio, real user data or provider.
 */
import assert from "node:assert/strict";
const sleep=ms=>new Promise(r=>setTimeout(r,ms));
export async function verifySpeech126({run,frameSid,until,click,command}) {
  const ev=()=>run("window.__s126.events.slice()");
  const is=(expr,desc,ms=13000)=>until(()=>run(expr),desc,ms);
  const setPref=on=>run(`(()=>{const b=document.getElementById('speech-prefetch-optin');b.checked=${on};b.dispatchEvent(new Event('change',{bubbles:true}))})()`);
  const start=async name=>{
    await run(`(()=>{window.__s126.events=[];window.__s126.revoke=false;const i=document.getElementById('chat-input');i.value=${JSON.stringify("合成连续语音126"+name)};i.dispatchEvent(new Event('input',{bubbles:true}));})()`);
    await click("chat-send");
  };
  const esc=async()=>{for(const type of ["keyDown","keyUp"])await command("Input.dispatchKeyEvent",{type,key:"Escape",code:"Escape",windowsVirtualKeyCode:27})};
  const done=async()=>{await is("window.__s126.events.filter(e=>e.k==='end').length>=3 && document.getElementById('btn-stop').hidden","three segments completed");return ev()};
  const requests=a=>a.filter(x=>x.k==="req");
  const plays=a=>a.filter(x=>x.k==="play");
  const ends=a=>a.filter(x=>x.k==="end");
  const gaps=a=>[plays(a)[1].t-ends(a)[0].t,plays(a)[2].t-ends(a)[1].t].map(Math.round);
  await run(`(()=>{
    const a=document.getElementById('live-audio'), original=window.fetch.bind(window);
    const s=window.__s126={events:[],inFlight:0,max:0,revoke:false,original,handlers:{}};
    const log=(k,v={})=>s.events.push({k,t:performance.now(),...v});
    window.fetch=async function(url,options){
      const u=new URL(url instanceof Request?url.url:url,location.href);
      if(!u.pathname.match(/^\\/api\\/(?:current76|live\\/private)\\/(?:speak|show)$/))return original(url,options);
      if(u.pathname.endsWith('/show')){
        if(s.revoke&&s.events.some(e=>e.k==='req'&&e.i===1)){
          s.revoke=false;log('deny-promote');return new Response(JSON.stringify({status:'done',parts:[]}),{headers:{'Content-Type':'application/json'}});
        }
        return original(url,options);
      }
      const body=JSON.parse(options.body);
      log('req',{i:body.index,consent:body.consent});
      s.inFlight++;s.max=Math.max(s.max,s.inFlight);
      try{
        const reply=await original(url,options);
        if(options.signal?.aborted)throw new DOMException('test cancellation','AbortError');
        await new Promise((res,rej)=>{
          const cancel=()=>{clearTimeout(tm);rej(new DOMException('test cancellation','AbortError'))};
          const tm=setTimeout(()=>{options.signal?.removeEventListener('abort',cancel);res()},380);
          options.signal?.addEventListener('abort',cancel,{once:true});
        });
        log('got',{i:body.index}); return reply;
      }finally{s.inFlight--}
    };
    s.handlers.play=()=>{const t=performance.now();const i=s.events.filter(e=>e.k==='play').length;log('play',{i});
      setTimeout(()=>log('caption',{index:i,ja:document.getElementById('caption-ja').textContent,zh:document.getElementById('caption-zh').textContent,
        seg:document.getElementById('seg-indicator').textContent}),10)};
    s.handlers.end=()=>log('end');
    a.addEventListener('playing',s.handlers.play);a.addEventListener('ended',s.handlers.end);
  })()`);
  const diag=flag=>run(`document.querySelector("iframe[src='/live-stage-frame']")?.contentWindow.postMessage({type:'avatar86-control',action:'diagnostics',value:${flag}},"*")`);
  try {
    if(frameSid){
      await diag(true);
      await run(`(()=>{window.__s126peak=0;window.__s126timer=setInterval(()=>{const v=JSON.parse(document.body.dataset.performance121||'null');if(v)window.__s126peak=Math.max(v.jaw,window.__s126peak)},20)})()`,frameSid);
    }
    assert.equal(await run("document.getElementById('speech-prefetch-optin').checked"),false);
    await start("基线");const base=await done();
    assert.deepEqual(requests(base).map(e=>e.i),[0,1,2]);
    assert(requests(base)[1].t>=ends(base)[0].t,"default may not prefetch");
    const firstGap=gaps(base);
    await setPref(true);
    await start("连续");const fast=await done();
    assert.deepEqual(requests(fast).map(e=>e.i),[0,1,2]);
    assert(requests(fast).every(e=>e.consent==="send-reviewed-japanese-segment-once"));
    for(let i=1;i<3;i++)assert(requests(fast)[i].t>=plays(fast)[i-1].t && requests(fast)[i].t<ends(fast)[i-1].t,"one ahead only after actual playing");
    const captions=fast.filter(e=>e.k==="caption"), gap=gaps(fast);
    assert.deepEqual(captions.map(c=>c.zh),["这是第一段。","这是第二段。","这是第三段。"]);
    assert.deepEqual(captions.map(c=>c.ja),["一つ目よ。","二つ目よ。","三つ目よ。"]);
    assert.deepEqual(captions.map(c=>c.seg),["1/3","2/3","3/3"]);
    assert.equal(await run("window.__s126.max"),1);
    const peak=frameSid?await run("window.__s126peak",frameSid):null;
    if(frameSid)assert(peak>0,"PCM drives actual Core jaw");
    await start("打断");
    await is("window.__s126.events.some(e=>e.k==='req'&&e.i===1)","prefetch accepted before Escape");
    await esc();await sleep(900);const after=await ev();
    assert.deepEqual(requests(after).map(r=>r.i),[0,1]);assert.equal(plays(after).length,1);
    assert(await run("document.getElementById('live-audio').paused && document.getElementById('btn-stop').hidden"));
    await run("document.querySelectorAll('.seg-pill')[1].click()");await sleep(500);
    assert.deepEqual(requests(await ev()).map(r=>r.i),[0,1],"aborted submitted segment may not be reissued");
    // A manually selected cached clip is replayable only after source/show, without new TTS.
    await run("document.querySelectorAll('.seg-pill')[0].click()");
    await is("window.__s126.events.filter(e=>e.k==='play').length===2 && document.getElementById('btn-stop').hidden","manual cached handover");
    assert.equal(requests(await ev()).length,2);
    // Server-side session/source checks have separate true TLS tests. Force their
    // stale-source shape at the promotion boundary to prove a ready blob stays silent.
    await start("撤回");await is("window.__s126.events.some(e=>e.k==='req'&&e.i===1)","lookahead before changed source");
    await run("window.__s126.revoke=true");
    await is("window.__s126.events.some(e=>e.k==='deny-promote') && document.getElementById('btn-stop').hidden","cached speech rejected on changed source");
    assert.equal(plays(await ev()).length,1);assert.equal(requests(await ev()).length,2);
    // Disable while audible. The already issued lookahead may settle; the next is not requested early.
    await start("关预取");await is("window.__s126.events.some(e=>e.k==='req'&&e.i===1)","second segment submitted");
    await setPref(false);const off=await done();assert(requests(off)[2].t>=ends(off)[1].t);
    console.log(JSON.stringify({speech126:true,legacyConsent:true,syntheticDeliveryDelayMs:380,serialGapMs:firstGap,prefetchGapMs:gap,
      firstPlayMs:Math.round(plays(fast)[0].t-requests(fast)[0].t),ttsRequestPeak:1,coreJawPeak:peak,sourceChangeStopped:true,escNoReplay:true,
      firstSource:"loopback synthetic PCM",acousticMeasurement:false}));
  } finally {
    await setPref(false);await esc();
    if(frameSid){await run("clearInterval(window.__s126timer);delete window.__s126timer;delete window.__s126peak",frameSid);await diag(false);}
    await run(`(()=>{const s=window.__s126;if(!s)return;const a=document.getElementById('live-audio');a.removeEventListener('playing',s.handlers.play);a.removeEventListener('ended',s.handlers.end);window.fetch=s.original;delete window.__s126})()`);
  }
}
