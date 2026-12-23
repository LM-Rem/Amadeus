/** Real, locally pinned Core diagnostic: drive parent -> opaque frame, sample only numeric renderer output. */
import assert from "node:assert/strict";
export async function verifyStage121({run,frameSid,until}) {
  assert(frameSid,"real isolated stage missing");
  const ctl=(a,v)=>run(`document.querySelector("iframe[src='/live-stage-frame']").contentWindow.postMessage({type:"avatar86-control",action:${JSON.stringify(a)},value:${JSON.stringify(v??null)}},"*")`);
  const inspect=()=>run("JSON.parse(document.body.dataset.performance121 || 'null')",frameSid);
  const wait=(cb,label,ms=7000)=>until(async()=>{const v=await inspect();return v&&cb(v)},label,ms);
  const groups=["anger","joy","neutral","sadness","shy","shy2","smile1","smile2","surprise","unhappy"];
  const more=["random1","random2","random3","random4","random5"];
  let rev=0;
  try {
    assert.deepEqual(await run("[+document.body.dataset.faceCount,+document.body.dataset.motionCount]",frameSid),[10,15]);
    await ctl("diagnostics",true);
    for(const name of groups){
      await ctl("face",name);
      await wait(s=>s.face===name && s.faceReadback>.92,"Core expression "+name);
    }
    await ctl("face","smile");
    await wait(s=>s.face==="smile1"&&s.faceReadback>.92,"legacy smile alias");
    let moving=0;
    for(const name of [...groups,...more]){
      await ctl("motion",{name,revision:++rev});
      await wait(s=>s.motion===name&&s.motionRev===rev&&s.motionAge>=.18,"one-shot "+name);
      const sample=await inspect();if(sample?.motionDelta>.005)moving++;
    }
    assert(moving>0,"no actual motion track moved in Core");
    await ctl("motion",{name:"random5",revision:++rev});
    await wait(s=>s.motion==="random5"&&s.motionAge>.35,"motion timeline");
    await ctl("motion",{name:"random5",revision:rev});
    await wait(s=>s.motion==="random5"&&s.motionAge>.45,"duplicate does not restart");
    await ctl("level",.74);
    await wait(s=>s.jaw>.70&&s.jaw<.78,"PCM driven jaw independent of random motion");
    await wait(s=>s.face==="smile1"&&s.faceReadback>.92&&s.jaw===0,"speech gap holds face but closes mouth");
    await ctl("clear");
    await wait(s=>s.face==="neutral"&&s.motion==="none"&&s.jaw===0,"clear neutral");
    await ctl("motion",{name:"random5",revision:rev});
    assert.equal((await inspect()).motion,"none");
    console.log(JSON.stringify({stage121:true,realLocalCore:true,expressions:10,motions:15,movingTracksObserved:moving}));
  } finally {await ctl("clear");await ctl("diagnostics",false);}
}
