"use strict";
const {test}=require('node:test'),a=require('node:assert/strict');
const {bands146,gate146,mount}=require('../clients/replica116/asr134.js');
const db=hz=>{const p=new Float32Array(512);p.fill(-110);p[Math.round(hz/46.875)]=-16;return p;};
const mouth=db(1100);mouth[Math.round(540/46.875)]=-20;mouth[Math.round(2100/46.875)]=-21;
const mic=bands146(mouth,46.875), echo=bands146(db(260),46.875),ref={playing:true,db:db(260),hz:46.875};
const frame=(over={})=>({rms:.12,ms:40,mic,playback:{playing:false},level:'balanced',capturing:false,...over});
test('no very short signal, quiet room, or unknown playing reference produces a capture',()=>{
 for(const over of [{rms:.002},{playback:{playing:true}}, {mic:null}]){
 const g=gate146();for(let i=0;i<40;i++)a.notEqual(g(frame(over)),'begin');}
 const g=gate146();for(let j=0;j<12;j++){a.notEqual(g(frame()),'begin');a.notEqual(g(frame({rms:0})),'begin');}
});
test('playback-like microphone signal is suppressed, while sustained distinct foreground energy interrupts',()=>{
 const g=gate146();for(let i=0;i<30;i++)a.equal(g(frame({mic:echo,playback:ref})),'echo');
 for(let i=0;i<5;i++)a.equal(g(frame({playback:ref})),'candidate');a.equal(g(frame({playback:ref,rms:.19})),'begin');
 for(let j=0;j<17;j++)a.equal(g(frame({rms:0,capturing:true})),'capture');a.equal(g(frame({rms:0,capturing:true})),'finish');
});
test('stationary multi-band fan/steady tone with no envelope change do not begin a call',()=>{
 const g=gate146();for(let i=0;i<100;i++)a.notEqual(g(frame()),'begin');
 const m=bands146(db(1160),46.875);for(let i=0;i<60;i++)a.notEqual(g(frame({rms:i%2?.12:.17,mic:m})),'begin');
});
test('sensitivity choices affect gating, and held room echo is not treated as immediate new voice',()=>{
 const loud=gate146(),soft=gate146();for(let i=0;i<6;i++){a.equal(loud(frame({rms:.02,level:'noisy'})),'idle');const out=soft(frame({rms:i===5?.026:.018,level:'soft'}));if(i===5)a.equal(out,'begin');}
 const g=gate146();g(frame({playback:ref,mic:echo}));for(let i=0;i<6;i++)a.equal(g(frame({mic:echo})),'echo');
});
test('Esc before pending permission resolves closes the late virtual track without opening an audio graph or transcript',async()=>{
 const listeners={},ids={},doc={hidden:false,addEventListener(k,h){listeners['d'+k]=h;},removeEventListener(){},createElement(){return element();}};
 function element(){return {ownerDocument:doc,children:[],append(e){this.children.push(e);ids[e.id]=e},setAttribute(){},replaceChildren(){}};}
 let grant,calls=0,stopped=0,interrupts=0;const host={isSecureContext:true,navigator:{mediaDevices:{getUserMedia:async()=>{++calls;return new Promise(r=>grant=r);}}},
 addEventListener(k,h){listeners[k]=h},removeEventListener(){},fetch(){throw Error('unexpected transfer');}};
 let who={owner:'fixture',csrf:'fixture',mode:'ordinary'};
 const app=mount({getScope:()=>who,onRecordStart:()=>{interrupts++;},putDraft:()=>{throw Error('unexpected transcript');},host,document:doc,container:element()});
 a.equal(calls,0);const wait=ids['asr134-call'].onclick();a.equal(calls,1);app.prepareTurn();listeners.keydown({key:'Escape'});grant({getTracks(){return[{stop(){stopped++}}]}});await wait;
 a.equal(stopped,1);a.equal(interrupts,0);a.equal(ids['asr134-draft'].hidden,true);app.dispose();
});
