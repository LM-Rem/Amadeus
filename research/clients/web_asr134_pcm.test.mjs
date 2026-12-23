// 16kHz PCM contract independently of hardware and UI.
import {createRequire} from "node:module";
import assert from "node:assert/strict";
import {test} from "node:test";
const {resample}=createRequire(import.meta.url)("../../clients/replica116/asr134.js");
test("resampled byte count and little-endian amplitude at common device rates",()=>{
  for(const rate of [8000,16000,44100,48000,96000]){
    const input=new Float32Array(rate).fill(.5),out=resample(input,rate),dv=new DataView(out.buffer);
    assert.equal(out.length,32000);assert.equal(dv.getInt16(0,true),16384);assert.equal(dv.getInt16(10000,true),16384);
    input.fill(-1);assert.equal(new DataView(resample(input,rate).buffer).getInt16(0,true),-32768);
  }
});
test("48kHz alternating samples are averaged, not decimated by picking a single value",()=>{
  const input=new Float32Array(4800);for(let i=0;i<input.length;i++)input[i]=[1,-1,0][i%3];
  assert.ok(resample(input,48000).every(x=>x===0));
});
test("bounded capacity, finite clamping and a sufficiently long mono input",()=>{
  assert.throws(()=>resample(new Float32Array(50),16000));assert.throws(()=>resample(new Float32Array(8000),Infinity));
  assert.throws(()=>resample(new Float32Array(96000*20+1),96000));
  const x=new Float32Array(1600);x.set([NaN,Infinity,1.5,-2]);const view=new DataView(resample(x,16000).buffer);
  assert.deepEqual([0,2,4,6].map(i=>view.getInt16(i,true)),[0,0,32767,-32768]);
});
