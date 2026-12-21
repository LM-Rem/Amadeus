"use strict";
// Coordinates are in the front reference frame. Mirror only geometry, not gaze.
function drawEye(c, right, gaze, opening) {
  c.save();
  if (right) c.transform(-1,0,0,1,801,0);
  const u = 1 - Math.max(0, Math.min(1, opening));
  const ink = "#342337";
  function fill(d, color) {
    c.fillStyle = color;
    c.fill(new Path2D(d));
  }
  function stroke(d, color, width) {
    c.strokeStyle = color;
    c.lineWidth = width;
    c.stroke(new Path2D(d));
  }
  function oval(x,y,rx,ry,color) {
    c.beginPath();
    c.ellipse(x,y,rx,ry,0,0,Math.PI*2);
    c.fillStyle = color;
    c.fill();
  }
  function gradient(top,bottom,colors) {
    const g = c.createLinearGradient(0,top,0,bottom);
    colors.forEach(([v,color])=>g.addColorStop(v,color));
    return g;
  }
  const corner = 333 + 24*u;
  const high = 328 + 42*u;
  const low = 331 + 39*u;
  const inner = 360;
  const lid = 'M265 '+corner+' C300 '+high+' 340 '+low+' 358 '+inner;
  const lower = ' C337 '+(377-4*u)+' 279 '+(377-4*u)+' 265 '+corner;
  if (opening > 0) {
    c.save();
    c.clip(new Path2D(lid+lower+'Z'));
    c.fillStyle = gradient(corner-3,corner+24,[[0,"#8d87a3"],[.48,"#e9e8f2"],[1,"#fff"]]);
    c.fillRect(258,310,110,72);
    const x = 313 + (right ? -1 : 1)*gaze;
    c.translate(x,349);
    oval(0,-3,30,30,"#484069");
    oval(0,-3,28.5,29.5,gradient(-25,22,[[0,"#201930"],[.27,"#3d3f79"],[.6,"#827ede"],[1,"#e0f2ff"]]));
    oval(0,1,17,17,"#989ef544");
    oval(0,-1,9,11,"#41438f99");
    stroke("M-21 -3 Q-19 13 -10 17 M18 -3 Q17 9 13 11","#eeeaff66",1);
    oval(0,15,10,7,"#d6f7ff");
    oval(2,0,5.3,5.3,"#fcfeff");
    oval(-19,6,2,1.4,"white");
    fill("M21 6L31 9L24 10Z M-28 9L-21 7L-25 10Z","white");
    c.restore();
    stroke("M281 365 Q284 368 289 369 M298 370 Q310 372 319 370 M332 370 L341 368","#815364",.8);
  }
  const weight = 1-.45*u;
  fill(lid+' C344 '+(low-11*weight)+' 306 '+(high-9*weight)+' 266 '+(corner-6*weight)+
    ' L245 '+(corner-5)+' L262 '+(corner+1)+' Q266 '+(corner+15*(1-u))+' 277 '+(361+2*u)+' Q269 '+(corner+10*(1-u))+' 268 '+corner+' Z',ink);
  fill('M277 '+(corner-5+6*u)+' l-6 -6 q7 5 18 7Z',ink);
  stroke('M274 '+(corner-10)+' Q319 '+(high-16)+' 346 '+(low+1-19*u),"#92545e88",.85);
  c.restore();
}
// Measured at the front reference resolution. Keep asymmetry across the bridge.
function drawBrow(c, source, right, lift) {
  const start=right?438:251;
  const end=right?549:364;
  const line=x=>right?300+.00192*(x-504)**2:298+.00185*(x-277)**2;
  c.save();
  // Blend only a narrow band along the old arc, including the overlap with the fringe.
  for(let x=start;x<end;x++) {
    const y=Math.round(line(x));
    const slope=right?(x<495?-.38:x<527?.48:0):(x<282?-.32:x<355?.39:0);
    for(let d=-2;d<=2;d++) {
      c.globalAlpha=1;
      c.drawImage(source,x-slope*(d+3),y-3,1,1,x,y+d,1,1);
      c.globalAlpha=(d+3)/6;
      c.drawImage(source,x+slope*(3-d),y+3,1,1,x,y+d,1,1);
    }
  }
  c.globalAlpha=.87;
  c.fillStyle="#4c293b";
  c.beginPath();
  for(const side of [-1,1]) {
    for(let i=0;i<=end-start;i++) {
      const x=side<0?start+i:end-i;
      const t=(x-start)/(end-start);
      const arch=Math.sin(Math.PI*t);
      c.lineTo(x,line(x)+.5-lift*(.55+.45*arch)+side*1.15*arch);
    }
  }
  c.fill();
  c.restore();
}
if (typeof module !== "undefined") module.exports = drawEye;
