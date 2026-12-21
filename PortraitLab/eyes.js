"use strict";
const byId = id => document.getElementById(id);
const references = [
  ["正视图",313,349,488,349,403,551],
  ["红莉栖",688,547,958,595,801,880],
  ["三视图",331,153,394,153,363,226]
];
const poses = [["原画"],["直视",0,1],["侧看",-13,1],["半闭",0,.5],["全闭",0,0],["回正",0,1],
  ["左眉",0,1,11,0],["右眉",0,1,0,11],["疑惑",0,.82,11,0]];
const images = references.map(([name]) => {
  const img = new Image();
  img.src = "assets/kurisu/"+name+".png";
  return img;
});
function guides(c, chin=false) {
  c.save();
  c.strokeStyle="#007675aa";
  c.lineWidth=1;
  c.setLineDash([4,3]);
  c.stroke(new Path2D("M0 349H804 M313 215V420 M488 215V420"+(chin?" M180 551H620":"")));
  c.restore();
}
function compare([name,x,y,r,s,cx,cy],i) {
  const wrap = document.createElement("div");
  const view = document.createElement("canvas");
  view.width=520;
  view.height=580;
  const c=view.getContext("2d");
  const angle=Math.atan2(s-y,r-x);
  const scale=175/Math.hypot(r-x,s-y);
  c.translate(-140,0);
  c.save();
  c.translate(313,349);
  c.rotate(-angle);
  c.scale(scale,scale);
  c.translate(-x,-y);
  c.drawImage(images[i],0,0);
  const chin=c.getTransform().transformPoint({x:cx,y:cy});
  c.restore();
  guides(c,true);
  wrap.append(view, name+"　×"+scale.toFixed(2)+"　"+(-angle*180/Math.PI).toFixed(1)+"°",
    document.createElement("br"),"下颌相对偏移约 ("+Math.round(chin.x-263)+", "+Math.round(chin.y-551)+") px");
  byId("refs").append(wrap);
}
function face(c,pose) {
  c.drawImage(images[0],0,0);
  if(pose.length>1) {
    c.save();
    // Replace the eye sockets only. Preserve the cheeks, side locks and nose.
    const area=new Path2D("M236 318L259 318L263 304L346 304L371 350L363 385Q319 391 270 382L263 339L236 340Z M430 350L455 304L535 304L540 318L562 318L562 340L537 339L529 383Q485 391 438 385Z");
    c.clip(area);
    const skin=c.createLinearGradient(0,304,0,382);
    skin.addColorStop(0,"#fae3e000");
    skin.addColorStop(.19,"#fae4e2");
    skin.addColorStop(.5,"#fff2ef");
    skin.addColorStop(.87,"#ffeceb");
    skin.addColorStop(1,"#ffeceb00");
    c.fillStyle=skin;
    c.fillRect(238,304,322,81);
    // Reconstruct the two short sections of side hair under the old lashes.
    for (const [x,shift] of [[235,1.2],[535,-.6]]) {
      for(let y=317;y<343;y++) {
        const weight=Math.min(1,Math.max(0,(y-322)/14));
        c.globalAlpha=1;
        c.drawImage(images[0],x-weight*shift,Math.min(y,322),28,1,x,y,28,1);
        c.globalAlpha=weight;
        c.drawImage(images[0],x+(1-weight)*shift,Math.max(336,y),28,1,x,y,28,1);
      }
      c.globalAlpha=1;
    }
    for(const right of [false,true]) drawEye(c,right,pose[1],pose[2]);
    if(byId("fringe").checked) {
      c.clip(new Path2D("M230 300H272L263 318H230Z M230 339H262L270 384H230Z M288 290Q306 325 322 337L309 289Z M318 284Q336 325 354 347L341 287Z M336 294L376 365L370 287Z M425 290L429 353L463 288Z M470 287L460 339Q479 313 487 287Z M514 293L532 318H566V290Z M536 339L531 383H566V339Z"));
      c.drawImage(images[0],0,0);
    }
    c.restore();
    drawBrow(c,images[0],false,pose[3]??0);
    drawBrow(c,images[0],true,pose[4]??0);
  }
  if(byId("guide").checked) guides(c);
}
let selected=1;
function render() {
  for(const id of ["bust","detail","original"]) {
    const canvas=byId(id);
    const c=canvas.getContext("2d");
    c.resetTransform();
    c.clearRect(0,0,canvas.width,canvas.height);
    if(id==="bust") c.translate(30,52);
    else {c.scale(3,3);c.translate(-200,-255);}
    face(c,poses[id==="original"?0:selected]);
  }
  [...byId("poses").children].forEach((b,i)=>b.setAttribute("aria-pressed",String(i===selected)));
}
Promise.all(images.map(img=>new Promise((resolve,reject)=>{img.onload=resolve;img.onerror=()=>reject(new Error("图片加载失败"));if(img.complete && img.naturalWidth) resolve();}))).then(()=>{
  references.forEach(compare);
  poses.forEach(([name],i)=>{
    const button=document.createElement("button");
    button.textContent=name;
    button.onclick=()=>{selected=i;render();};
    byId("poses").append(button);
  });
  byId("guide").onchange=byId("fringe").onchange=render;
  const index=poses.findIndex(([name])=>name===decodeURIComponent(location.hash.slice(1)));
  if(index!==-1) selected=index;
  render();
  byId("status").textContent="白大褂　/　原图只读　/　瞳距基准 175 px";
}).catch(error=>{byId("status").textContent="无法完成校样，请检查三张本地图及脚本。"+error.message;});


