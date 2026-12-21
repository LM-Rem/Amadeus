"use strict";
// Run actual event bindings against a deterministic clock, with no DOM dependency.
const fs=require("node:fs");
const path=require("node:path");
const vm=require("node:vm");
const assert=require("node:assert/strict");
const Motion=require("./motion.js");
const html=fs.readFileSync(path.join(__dirname,"stage.html"),"utf8");
const elements={};
for(const [,id] of html.matchAll(/ id="(\w+)"/g)) {
  elements[id]={children:[],append(line){this.children.push(line);},replaceChildren(){this.children=[];}};
}
elements.shot.value="scene";
elements.seed.value="17";
elements.view.getContext=()=>({});
let pose,callback,now=0;
const context={
  Motion,document:{getElementById:id=>elements[id],createElement:()=>({})},
  drawModel:(_,p)=>{pose=p;},performance:{now:()=>now},
  requestAnimationFrame:f=>{callback=f;return 1;},cancelAnimationFrame:()=>{callback=null;}
};
vm.runInNewContext(fs.readFileSync(path.join(__dirname,"stage.js"),"utf8"),context);
function advance(ms){now+=ms;callback(now);}
for(const start of [2700,12900,14600]) {
  elements.time.value=start;
  elements.time.oninput();
  elements.play.onclick();
  advance(10);
  const before=pose;
  elements.cut.onclick();
  assert.deepEqual(pose,before);
  advance(95);
  assert.equal(pose.mouth,0);
  elements.mark.onclick();
  assert.match(elements.marks.children.at(-1).textContent,/打断后/);
  elements.cut.onclick();
  advance(1301);
  assert.equal(callback,null);
  assert.equal(pose.yaw,0);
  assert.equal(pose.mouth,0);
}
elements.clear.onclick();
assert.equal(elements.marks.children.length,0);
elements.shot.value="listen";
elements.shot.onchange();
for(let i=0;i<96;i++) elements.next.onclick();
assert.equal(elements.time.value,4000);
elements.prev.onclick();
assert.ok(elements.time.value<4000);
elements.reset.onclick();
assert.equal(elements.time.value,0);
console.log("Stage controls passed");
