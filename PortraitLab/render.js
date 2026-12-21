"use strict";
const params=new URLSearchParams(location.search);
const shot=params.get("shot");
const seed=Number(params.get("seed"));
if(Object.hasOwn(Motion.duration,shot) && [17,29].includes(seed)) {
  const canvas=document.querySelector("canvas");
  const ctx=canvas.getContext("2d",{willReadFrequently:true});
  const frames=Motion.frames(shot,seed);
  let base;
  const lines=[];
  for(const frame of frames) {
    drawModel(ctx,frame);
    // Compare the background, shoulders and all pixels outside the doubt eye region.
    const pixels=new Uint32Array(ctx.getImageData(0,0,512,512).data.buffer);
    if(!base) base=pixels;
    let changes=0,unexpected=0,shoulderPixels=0;
    for(let i=0;i<pixels.length;i++) {
      if(pixels[i]===base[i]) continue;
      changes++;
      const x=i%512,y=i>>>9;
      // The long forelocks reach the jacket. Keep both shoulders and tie knot fixed in listen.
      const lock=(x>=116 && x<=210)||(x>=297 && x<=390);
      const shoulder=shot==="scene" && y>=419 && x>=63 && x<449;
      if(shoulder && (x<116 || x>=390)) shoulderPixels++;
      if(x<63 || x>=449 || y<20 || (shot==="listen" && y>=430 && !lock) ||
        (shot==="doubt" && (x<160 || x>352 || y<169 || y>245))) unexpected++;
    }
    lines.push(JSON.stringify({frame,changes,unexpected,shoulderPixels,png:canvas.toDataURL().split(",")[1]}));
  }
  document.querySelector("pre").textContent=lines.join("\n");
}

