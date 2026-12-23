/** Test-only observation of native audio & local transport; no production debug hooks. */
import assert from 'node:assert/strict';
export async function check139({run,click,wait,until,delay,cmd,diag,ask,el,requests}){
 const state=()=>run('window.__139'), aud=()=>el('pc-audio133');
 await run(`(()=>{
   const old=window.fetch.bind(window),audio=document.getElementById('pc-audio133');
   let a=window.__139={events:[],peak:0,pending:0};
   window.fetch=async(url,opts)=>{if(String(url)!=='/api/pc-dialogue/speak')return old(url,opts);
     const p=JSON.parse(opts.body);a.events.push({what:'request',idx:p.index,at:performance.now()});
     a.peak=Math.max(a.peak,++a.pending);try{const r=await old(url,opts);a.events.push({what:'received',idx:p.index,at:performance.now()});return r;}finally{--a.pending;}
   };
   for(const what of ['playing','ended'])audio.addEventListener(what,()=>a.events.push({what,at:performance.now()}));
 })()`);
 const askReady=async name=>{await ask('合成连续139'+name);await wait('!'+el('pc-read133')+'.disabled','current turn '+name);};
 const clearLog=()=>run('window.__139.events.length=0;window.__139.peak=0');
 const full=async(lead)=>{
   await askReady(lead?'提前':'串行');await clearLog();
   if(lead)await click('pc-ahead139');
   await click('pc-read133');
   await until(async()=>{const o=await state();return o.events.filter(e=>e.what==='ended').length===3},'all three native segments');
   const o=await state(),get=k=>o.events.filter(e=>e.what===k),p=get('playing'),end=get('ended'),req=get('request');
   assert.deepEqual(req.map(e=>e.idx),[0,1,2]);assert.equal(p.length,3);assert.equal(o.peak,1);
   for(let i=1;i<3;i++){assert(req[i].at>=p[i-1].at);if(lead)assert(req[i].at<end[i-1].at);else assert(req[i].at>=end[i-1].at);}
   return {gaps:[1,2].map(i=>Math.round(p[i].at-end[i-1].at)),first:Math.round(p[0].at-req[0].at)};
 };
 assert.equal(await run(el('pc-ahead139')+'.checked'),false);
 const serial=await full(false),lead=await full(true);
 assert(serial.gaps.every(x=>x>=220),'serial must include synthetic provider delay');
 assert(lead.gaps.every(x=>x<Math.min(...serial.gaps)-75),'prefetch should remove most provider delay');
 const readyBuffered=async title=>{
   await askReady(title);await clearLog();const n=requests.length;await click('pc-read133');
   await until(async()=>{const o=await state();return o.events.some(e=>e.what==='received'&&e.idx===1)&&o.events.filter(e=>e.what==='playing').length===1},'buffered only next');
   const d=await diag();assert.equal(d.face,'shy');assert(Number.isFinite(d.jaw));
   return {n,packet:requests.at(-1)};
 };
 const checkQuiet=async(n,title)=>{
   await delay(2350);const o=await state();assert.equal(o.events.filter(e=>e.what==='playing').length,1,title+' no buffered playback');
   assert.deepEqual(requests.slice(n).map(x=>x.index),[0,1],title+' no unconfirmed third');
   assert(await run(aud()+'.paused&&!'+el('pc-sub-ja133')+'.textContent'),title+' quiet');
 };
 const esc=await readyBuffered('打断');await cmd('Input.dispatchKeyEvent',{type:'keyDown',key:'Escape',code:'Escape',windowsVirtualKeyCode:27});
 await cmd('Input.dispatchKeyEvent',{type:'keyUp',key:'Escape',code:'Escape',windowsVirtualKeyCode:27});await checkQuiet(esc.n,'Esc');
 const revoke=await readyBuffered('撤回');await run('api("pc-dialogue/stop",'+JSON.stringify({op_id:revoke.packet.op_id,mode:'ordinary'})+')');await checkQuiet(revoke.n,'server stop');
 const failed=await askReady('预取失败');await clearLog();const nf=requests.length;await click('pc-read133');
 await wait(el('pc-speech-note133')+'.textContent.includes("不重试")','prefetch failure');await checkQuiet(nf,'synthesis failure');
 assert(await run(el('chats')+'.textContent.includes("合成连续139预取失败")'));
 const priv=await readyBuffered('私密');await run(el('switchMode')+'.click()');await wait(el('ordinary')+'.hidden&&!'+el('pc-ahead139')+'.checked','reset scope');await checkQuiet(priv.n,'private reset');
 console.log(JSON.stringify({pc139:true,sample:'independent HTTPS + local Edge/native audio + synthetic 380ms provider delay',serialGapMs:serial.gaps,prefetchGapMs:lead.gaps,firstRequestToPlayingMs:[serial.first,lead.first],ttsRequestPeak:1,escClearsBuffered:true,revocationBeforePromotion:true,failedPrefetchPreservesText:true,privateResetsOptIn:true,physicalAudio:false}));
}
