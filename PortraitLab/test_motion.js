"use strict";
const assert=require("node:assert/strict");
const M=require("./motion.js");
for(const seed of [17,29]) {
  for(const shot of Object.keys(M.duration)) {
    const frames=M.frames(shot,seed);
    assert.equal(frames.length,shot==="scene"?721:97);
    assert.equal(frames.at(-1).ms,M.duration[shot]);
    for(const f of frames) {
      assert.ok(Object.values(f).every(Number.isFinite));
      assert.ok(f.open>=0 && f.open<=1 && f.mouth>=0 && f.mouth<=1);
      if(shot!=="scene") assert.equal(f.mouth,0);
      if(shot==="doubt") assert.equal(Math.abs(f.yaw)+Math.abs(f.gaze)+Math.abs(f.hair),0);
    }
    if(shot==="listen") {
      const first=key=>frames.findIndex(f=>f[key]!==frames[0][key]);
      assert.ok(first("gaze")>0 && first("gaze")<first("yaw") && first("yaw")<first("hair"));
      assert.ok(frames.some(f=>f.open<.02));
      assert.equal(frames.at(-1).gaze+frames.at(-1).yaw+frames.at(-1).hair,0);
    }
    if(shot==="doubt") assert.ok(frames.at(-1).brow>0 && frames.at(-1).open<1);
  }
  for(const t of [2700,12900,14600]) {
    const p=M.sample("scene",t,seed);
    assert.deepEqual(M.interrupt(p,0),p);
    assert.equal(M.interrupt(p,90).mouth,0);
    assert.equal(M.interrupt(p,1200).yaw,0);
    assert.equal(M.interrupt(p,1800).mouth,0);
    if(t===2700) assert.ok(p.yaw<0 && M.interrupt(p,90).yaw<0);
    else assert.ok(p.mouth>0);
  }
  assert.ok(M.sample("scene",18000,seed).mouth>0);
  assert.equal(M.sample("scene",18090,seed).mouth,0);
  assert.ok(M.sample("scene",24500,seed).smile>0);
  const scene=M.frames("scene",seed);
  const phrase=scene.filter(f=>f.ms>13300 && f.ms<18000);
  assert.ok(phrase.some(f=>f.mouth===0),"speech needs rests");
  assert.ok(phrase.some(f=>f.round>.5 && f.mouth>.2));
  assert.ok(scene.some(f=>f.open===0 && f.smile>.8));
  assert.ok(scene.some(f=>f.open===0 && f.smile<.1));
  assert.ok(M.sample("scene",12600,seed).anticipate>.6);
  assert.ok(M.sample("scene",7150,seed).focus>.7);
  for(const [i,f] of scene.entries()) {
    for(const key of ["focus","anticipate","round","smile"]) {
      assert.ok(f[key]>=0 && f[key]<=1);
    }
    if(i===0) continue;
    for(const [key,limit] of Object.entries({yaw:1,tilt:.5,nod:1.3,hair:1,smile:.07,brow:1.4})) {
      assert.ok(Math.abs(f[key]-scene[i-1][key])<limit,key+" jumped at "+f.ms);
    }
  }
}
assert.notDeepEqual(M.frames("listen",17),M.frames("listen",29));
console.log("Motion checks passed");
