const {test}=require("node:test"),assert=require("node:assert/strict");
const {Performance121,compileCurve,loadPerformance,FACES,MOTIONS}=require("../clients/live_ui/stage.js");
function rig(){
 const names=["Param16","Param4","Param5","ParamAngleX","ParamMouthOpenY"],v=names.map(()=>0);
 const core={getParameterIndex:n=>names.indexOf(n),getParameterCount:()=>v.length,getParameterMinimumValue:i=>i===3?-30:0,
  getParameterMaximumValue:i=>i===3?30:1,setParameterValueByIndex:(i,x)=>{v[i]=x},getParameterValueByIndex:i=>v[i]};
 const tbl={faces:new Map(FACES.map(n=>[n,[{Id:n==="neutral"?"Param16":n==="anger"?"Param5":"Param4",Value:1,Blend:"Add"}]])),
  motions:new Map(MOTIONS.map(n=>[n,{duration:3,curves:[{id:"ParamAngleX",sample:()=>15},{id:"Param4",sample:()=>0}]}]))};
 const p=new Performance121(tbl,core);p.diagnostics=true;
 return {p,v,f:(t,active=true)=>{v.fill(0);return p.frame(t,active)}};
}
test("read all manifest slots; discard all recorded jaw tracks",()=>{
 const a=new Map(),put=(n,v)=>a.set(n,new TextEncoder().encode(JSON.stringify(v))),refs={Expressions:[],Motions:{}};
 for(const n of FACES){refs.Expressions.push({Name:n,File:"./"+n+".exp3.json"});
  put(n+".exp3.json",{Parameters:[{Id:"Param4",Value:1,Blend:"Add"},{Id:"ParamMouthOpenY",Value:1,Blend:"Add"}]});}
 for(const n of MOTIONS){refs.Motions[n]=[{File:"./"+n+".motion3.json"}];put(n+".motion3.json",{Meta:{Duration:1},
  Curves:[{Id:"ParamAngleX",Target:"Parameter",Segments:[0,0,0,1,10]},{Id:"ParamMouthOpenY",Target:"Parameter",Segments:[0,1]}]});}
 put("红莉栖.model3.json",{FileReferences:refs});const {faces,motions}=loadPerformance(a);
 assert.equal(faces.size,10);assert.equal(motions.size,15);
 for(const x of faces.values())assert.deepEqual(x.map(v=>v.Id),["Param4"]);
 for(const x of motions.values())assert.deepEqual(x.curves.map(v=>v.id),["ParamAngleX"]);
 refs.Motions.shy=[{File:"./random3.motion3.json"}];put("红莉栖.model3.json",{FileReferences:refs});assert.throws(()=>loadPerformance(a),/reference/);
});
test("crossfade and held expression, motion independence and actual jaw output",()=>{
 const {p,v,f}=rig();p.setFace("smile",0);p.setMotion({name:"random1",revision:5},0);
 assert.equal(f(90).faceReadback,.5);p.setLevel(.77,250);assert.equal(f(300).jaw,.77);assert.equal(v[1],1);assert.equal(v[3],15);
 assert.equal(f(700).jaw,0);assert.equal(f(2500).face,"smile1");assert.equal(v[1],1);
 p.setFace("anger",2500);f(2590);assert.deepEqual(v.slice(1,3),[.5,.5]);f(2900);assert.equal(v[2],1);assert.equal(v[1],0);
});
test("one revision never replays, including after hard reset",()=>{
 const {p,f}=rig();p.setMotion({name:"shy2",revision:6},100);p.setMotion({name:"shy2",revision:6},800);assert.equal(f(900).motionAge,.8);
 assert.equal(f(4000).motion,"none");p.setMotion({name:"shy2",revision:6},5000);assert.equal(f(5010).motion,"none");
 p.setMotion({name:"shy2",revision:7},5020);p.setLevel(1,5020);p.reset();p.setMotion({name:"shy2",revision:7},5030);
 assert.deepEqual([f(5040).face,f(5040).motion,f(5040).jaw],["neutral","none",0]);p.setMotion({name:"random4",revision:8},5050);assert.equal(f(5060).motion,"random4");
 assert.equal(f(5060,false).motion,"none");
});
test("linear, Bezier, stepped and inverse stepped segments",()=>{
 assert.equal(compileCurve([0,1,0,1,3],false)(.5),2);assert.equal(compileCurve([0,2,2,1,3],false)(.9),2);
 assert.equal(compileCurve([0,2,3,1,3],false)(.1),3);const c=compileCurve([0,0,1,.1,0,.2,1,1,1],false);
 assert.ok(c(.5)>.5);assert.equal(c(-1),0);assert.equal(c(2),1);assert.throws(()=>compileCurve([0,1,0,0,2],false),/curve/);
});
