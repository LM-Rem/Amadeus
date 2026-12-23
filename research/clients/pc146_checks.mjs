/* Real PC HTTPS + audio graph; test-only synthetic stream, no microphone or true ASR. */
import assert from 'node:assert/strict';
export async function verify146({run,click,wait,until,delay,cmd,diag,ask,el,requests,phase}){
 const id=x=>el('asr134-'+x), has=(x,needle)=>id(x)+'.textContent.includes('+JSON.stringify(needle)+')';
 phase('mount'); await wait('!!'+id('call'),'explicit opt-in');
 await run(`(()=>{
   const stats=window.pc146={requests:0,closed:0,asr:0,reserve:0,chats:0};
   const original=window.fetch.bind(window);
   window.fetch=(u,o)=>{if(u==='/api/pc-dialogue/asr/reserve')stats.reserve++;if(u==='/api/pc-dialogue/asr/transcribe')stats.asr++;if(u==='/api/pc-dialogue/start')stats.chats++;return original(u,o);};
   Object.defineProperty(navigator.mediaDevices,"getUserMedia",{configurable:true,value:async function(opts){
     if(opts.video!==false||opts.audio?.echoCancellation!==true||opts.audio?.noiseSuppression!==true)throw Error('unexpected actual media request');
     stats.requests++;const ctx=new AudioContext();await ctx.resume();const dst=ctx.createMediaStreamDestination(),o=ctx.createOscillator(),gain=ctx.createGain();gain.gain.value=0;o.frequency.value=260;o.connect(gain);gain.connect(dst);o.start();
     const h=ctx.createOscillator(),g2=ctx.createGain(),lfo=ctx.createOscillator(),mod=ctx.createGain();
     h.frequency.value=620;g2.gain.value=0;h.connect(g2);g2.connect(dst);h.start();
     lfo.frequency.value=3.8;mod.gain.value=0;lfo.connect(mod);mod.connect(g2.gain);lfo.start();
     stats.tone=(hz,amp)=>{o.frequency.setValueAtTime(hz,ctx.currentTime);gain.gain.setValueAtTime(amp,ctx.currentTime);g2.gain.setValueAtTime(hz===1160?amp*.58:0,ctx.currentTime);mod.gain.setValueAtTime(hz===1160?amp*.5:0,ctx.currentTime);};
     const track=dst.stream.getAudioTracks()[0],stop=track.stop.bind(track);track.stop=()=>{if(track.readyState!=="ended"){++stats.closed;o.stop();h.stop();lfo.stop();o.disconnect();gain.disconnect();h.disconnect();g2.disconnect();lfo.disconnect();mod.disconnect();ctx.close().catch(()=>{});}stop();};
     return dst.stream;
   }});
 })()`);
 assert.deepEqual(await run('[pc146.requests,'+id('call')+'.getAttribute("aria-pressed")]'),[0,'false']);
 const arm=async()=>{await click('asr134-call');await wait(has('note','等待一次发言'),'front mic armed');};
 const silence=()=>run('pc146.tone(260,0)'), tone=(hz,amp)=>run('pc146.tone('+hz+','+amp+')');
 phase('arm and send'); await arm();phase('sending while armed');await ask('合成可打断的近端声音');phase('awaiting answer');await wait('!'+el('pc-read133')+'.disabled', 'synthetic assistant reply');phase('play command');await click('pc-read133');phase('waiting for audio');
 await wait(el('pc-sub-ja133')+'.textContent==="一つ目よ。"', 'native Japanese WAV');
 phase('echo'); await tone(260,.24);await delay(790);
 assert(await run('!'+el('pc-audio133')+'.paused&&'+id('note')+'.textContent.includes("等待一次发言")'),'echo must not interrupt');
 phase('impulse'); await silence();await delay(180);await tone(1370,.28);await delay(68);await silence();await delay(180);
 assert(await run('!'+el('pc-audio133')+'.paused&&'+id('note')+'.textContent.includes("等待一次发言")'),'short transient must not interrupt');
 phase('barge in'); await tone(1160,.23);
 await wait(has('note','已检测到发言')+'&&'+el('pc-audio133')+'.paused&&!'+el('pc-sub-ja133')+'.textContent','near sustained speech cuts actual audio');
 await until(async()=>{const d=await diag();return d?.face==='neutral'&&d.jaw===0},'neutral stage');await delay(320);await silence();
 phase('end speech'); await wait('!'+id('confirm')+'.hidden&&pc146.closed===1','release mic before preview');
 assert.deepEqual(await run('[pc146.requests,pc146.reserve,pc146.asr,pc146.chats]'),[1,0,0,1]);assert.deepEqual(requests.map(r=>r.index),[0]);
 phase('confirm ASR'); await click('asr134-listen');await click('asr134-confirm');await wait('!'+id('draft')+'.hidden&&'+id('draft')+'.value.includes("合成插话草稿")','confirmed synthetic local ASR');
 await click('asr134-use');assert.equal(await run(el('prompt')+'.value'),'合成插话草稿');assert.deepEqual(await run('[pc146.reserve,pc146.asr,pc146.chats]'),[1,1,1]);
 phase('Escape'); await arm();await cmd('Input.dispatchKeyEvent',{type:'keyDown',key:'Escape',code:'Escape',windowsVirtualKeyCode:27});await cmd('Input.dispatchKeyEvent',{type:'keyUp',key:'Escape',code:'Escape',windowsVirtualKeyCode:27});await wait('pc146.closed===2&&'+id('call')+'.getAttribute("aria-pressed")==="false"','Esc shuts mic');
 phase('private'); await arm();await run(el('switchMode')+'.click()');await wait('pc146.closed===3&&'+el('ordinary')+'.hidden','private switch shuts mic');
 phase('hide'); await arm();await run("Object.defineProperty(document,'hidden',{configurable:true,get:()=>true});document.dispatchEvent(new Event('visibilitychange'));delete document.hidden;");await wait('pc146.closed===4','background event shuts mic without rearm');
 phase('pagehide'); await arm();await run("window.dispatchEvent(new PageTransitionEvent('pagehide'))");await wait('pc146.closed===5&&'+el('workspace')+'.hidden','pagehide cleanup');
 // Actual remote logout while arming is detected by the original authenticated PC session poll.
 phase('restore'); await run('window.dispatchEvent(new PageTransitionEvent("pageshow"))');await wait('!'+el('workspace')+'.hidden', 'same local fixture login');await arm();
 phase('revoke'); await run('api("logout",{})');await run('poll()');await wait('pc146.closed===6&&'+el('workspace')+'.hidden','session withdrawal');
 assert.deepEqual(await run('[pc146.requests,pc146.closed,pc146.reserve,pc146.asr,pc146.chats]'),[6,6,1,1,1]);
 console.log(JSON.stringify({pc146:true,actualIndependentHttps:true,realNativeMediaAndRole:true,mic:'artificial oscillator stream',syntheticEchoIgnoredMs:790,syntheticTransientIgnoredMs:68,nearSustainedStoppedAudio:true,pcmJawAfterInterrupt:0,backgroundAndPagehideEvents:true,scopeRevoked:true,trackCloses:6,asrExplicitCalls:1,implicitChatSends:0,physicalAcoustics:false}));
}
