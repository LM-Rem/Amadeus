// Input bounds + consent lifetime independent of hardware and network.
import {test} from "node:test";
import assert from "node:assert/strict";
import {createRequire} from "node:module";
const {fileHeader,createFile}=createRequire(import.meta.url)("../../clients/live_ui/visual128.js");
const B=Buffer;
function png(w=32,h=24,{extra="tEXt",trailer=false}={}){
  const chunk=(t,d)=>{const b=B.alloc(12+d.length);b.writeUInt32BE(d.length);b.write(t,4);d.copy(b,8);return b;};
  const hdr=B.alloc(13);hdr.writeUInt32BE(w);hdr.writeUInt32BE(h,4);hdr[8]=8;hdr[9]=2;
  return B.concat([B.from([137,80,78,71,13,10,26,10]),chunk("IHDR",hdr),chunk(extra,B.from("original-metadata")),
    chunk("IDAT",B.alloc(8)),chunk("IEND",B.alloc(0)),...(trailer?[B.from("extra")]:[])]);
}
const jpeg=(w=80,h=30)=>B.from([255,216,255,192,0,11,8,h>>8,h&255,w>>8,w&255,1,1,17,0,255,218,0,8,1,1,0,0,63,0,70,255,0,71,255,217]);
test("predecode verifies format, static image, dimension and source byte ceilings",async()=>{
  const bytes=png(),h=fileHeader(bytes,"image/png");assert.deepEqual([h.width,h.height],[32,24]);
  assert.ok(!B.from(await h.decodeBlob.arrayBuffer()).includes(B.from("original-metadata")));
  assert.throws(()=>fileHeader(png(6001,1)));assert.throws(()=>fileHeader(png(4000,4000)));
  assert.throws(()=>fileHeader(png(50,50,{extra:"acTL"})));assert.throws(()=>fileHeader(png(8,8,{trailer:true})));
  assert.throws(()=>fileHeader(bytes,"image/jpeg"));assert.throws(()=>fileHeader(new Uint8Array(8*1024*1024+1)));
  const j=fileHeader(jpeg(),"image/jpeg");assert.deepEqual([j.width,j.height],[80,30]);assert.throws(()=>fileHeader(jpeg(80,0)));
  assert.throws(()=>fileHeader(jpeg().subarray(0,20)));assert.throws(()=>fileHeader(new Uint8Array(500)));
});
function fixture({ask=async()=>"attach",decode=async()=>({width:32,height:24,close(){}})}={}){
  let now=10,scope="owner:ordinary";const offers=[],changes=[],canvases=[];
  const doc={hidden:false,createElement(t){assert.equal(t,"canvas");const c={width:0,height:0,getContext(){return{fillRect(){},drawImage(){}};},
    toBlob(fn,type){fn(new Blob([new Uint8Array(500)],{type}));}};canvases.push(c);return c;}};
  const app=createFile({document:doc,getScope:()=>scope,clock:()=>now,onChange:x=>changes.push(x.phase),
    decode,ask:(d,o,signal)=>{offers.push(o);return ask(d,o,signal);}});
  return {app,doc,canvases,offers,changes,setScope:x=>scope=x,time:x=>now=x};
}
const file=()=>new Blob([png()],{type:"image/png"});
test("one selected, only reencoded JPEG is offered; cancel or clear invalidates any lease",async()=>{
  const f=fixture(),ver=f.app.begin();await f.app.prepare(file(),ver);assert.equal(f.app.phase,"ready");
  const r=await f.app.review();assert.equal(r.blob,f.offers[0].blob);assert.equal(r.blob.type,"image/jpeg");
  assert.ok(r.valid());assert.ok(f.canvases.every(c=>c.width===0));f.app.clearIf(ver);
  assert.ok(!r.valid()&&r.signal.aborted);r.release();
});
test("late decode cannot reappear after clearing or introduce parallel native decodes",async()=>{
  let resolve,closed=0;const f=fixture({decode:()=>new Promise(ok=>resolve=ok)});
  const a=f.app.begin(),p=f.app.prepare(file(),a);
  while(!resolve)await new Promise(r=>setTimeout(r,1));
  f.app.clear();assert.throws(()=>f.app.begin());resolve({width:32,height:24,close(){closed++;}});
  assert.equal(await p,false);assert.equal(closed,1);assert.equal(f.app.phase,"empty");
  assert.deepEqual(await f.app.review(),{choice:"cancel"});f.app.clear();
});
test("private/ordinary selection cannot cross; text-only and declined offer return no pixels",async()=>{
  for(const answer of ["cancel","text"]){
    const f=fixture({ask:async()=>answer}),v=f.app.begin();await f.app.prepare(file(),v);
    assert.deepEqual(await f.app.review(),{choice:answer});f.app.clear();
  }
  const f=fixture(),v=f.app.begin();await f.app.prepare(file(),v);f.setScope("owner:private");
  assert.deepEqual(await f.app.review(),{choice:"cancel"});f.app.clear();
});
