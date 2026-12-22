/** Used by the existing isolated Edge fixture. Records only indices/events, never grants or actual audio. */
import assert from "node:assert/strict";
export async function verify95({run,is,el,trusted,type,command,getNetwork}){
  await run(`(()=>{const a=document.getElementById("audio"),trace=window.trace95=[];
    for(const k of ["playing","ended","emptied"])a.addEventListener(k,()=>trace.push({k,t:a.currentTime}),true);
    // Deterministic simulation only of a browser autoplay denial; the second attempt uses real HTML media.
    let rejectFirst=true;const nativePlay=a.play.bind(a);a.play=()=>{if(rejectFirst){rejectFirst=false;
      return Promise.reject(new DOMException("synthetic blocked autoplay","NotAllowedError"));}return nativePlay();};
    const original=window.fetch;window.fetch=function(u,opts){
      if(u==="/api/turn95/next")trace.push({k:"next",i:JSON.parse(opts.body).index,paused:a.paused});
      return original.apply(this,arguments);
    };
  })()`);
  async function plan(){
    await is('document.getElementById("quote95").disabled===false',"quote enabled");await trusted("quote95");
    await is('document.getElementById("plan95").hidden===false',"turn price review");
    assert.equal(await run(el("lines95")+".children.length"),3);
    assert(await run(el("summary95")+".textContent.includes('最多 3 次')"));
    assert(await run(el("start95")+".disabled"));await trusted("agree95");await trusted("start95");
  }
  assert.equal(await run('trace95.filter(x=>x.k==="next").length'),0);
  await plan();await is('!document.getElementById("play95").hidden',"manual play after simulated autoplay refusal");
  await new Promise(ok=>setTimeout(ok,350));
  assert.deepEqual(await run("trace95.filter(x=>x.k==='next').map(x=>x.i)"),[0]);
  await trusted("play95");await is('document.getElementById("status95").textContent.includes("已播完")',"all three confirmed clips played");
  const t=await run("trace95.slice()");
  assert.deepEqual(t.filter(x=>x.k==="next").map(x=>x.i),[0,1,2]);
  assert.equal(t.filter(x=>x.k==="playing").length,3);assert.equal(t.filter(x=>x.k==="ended").length,3);
  for(const i of [1,2]){
    const at=t.findIndex(x=>x.k==="next"&&x.i===i);
    assert.equal(t.slice(0,at).filter(x=>x.k==="playing").length,i);
    assert.equal(t.slice(0,at).filter(x=>x.k==="ended").length,i-1);
    assert.equal(t[at].paused,false);
  }
  assert(await run(el("audio")+".paused&&!"+el("audio")+".hasAttribute('src')"));
  await type("words","第二轮合成问题");await trusted("ask-ok");await trusted("ask");await plan();
  await is("trace95.filter(x=>x.k==='next').length===5","one overlapping prefetch in the next turn");
  for(const type_ of ["keyDown","keyUp"])await command("Input.dispatchKeyEvent",{type:type_,key:"Escape",code:"Escape",windowsVirtualKeyCode:27});
  await is("document.getElementById('review').hidden&&document.getElementById('audio').paused&&!document.getElementById('audio').hasAttribute('src')","Esc disposed");
  await new Promise(ok=>setTimeout(ok,850));
  assert.deepEqual(await run("trace95.filter(x=>x.k==='next').map(x=>x.i)"),[0,1,2,0,1]);
  assert.equal(getNetwork().outside,0);assert.equal(getNetwork().exceptions,0);
  console.log(JSON.stringify({ok:true,provider:"none",beforeConsent:0,threePlayedOnce:true,
    prefetchOnlyWhilePlaying:true,simulatedAutoplayBlockNoPrefetch:true,secondTurnSent:[0,1],escapeSuppressedLast:true,
    audioElementCount:await run("document.querySelectorAll('#audio').length"),...getNetwork()}));
}
