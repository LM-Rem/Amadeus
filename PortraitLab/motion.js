"use strict";
const Motion = (() => {
  const duration = {listen:4000,doubt:4000,scene:30000};
  const neutral = {gaze:0,lookY:0,yaw:0,tilt:0,nod:0,brow:0,open:1,hair:0,mouth:0,smile:0,breath:0,focus:0,anticipate:0,round:0};
  function ease(t,start,end) {
    const x=Math.max(0,Math.min(1,(t-start)/(end-start)));
    return x*x*(3-2*x);
  }
  function sample(shot,ms,seed=17) {
    if(shot==="scene" && ms>=18000 && ms<19300) {
      const cut=interrupt(track(shot,18000,seed),ms-18000);
      cut.breath=track(shot,ms,seed).breath;
      return cut;
    }
    return track(shot,ms,seed);
  }
  function track(shot,ms,seed) {
    if(!Object.hasOwn(duration,shot) || !Number.isFinite(ms)) throw new RangeError("invalid sample");
    const t=Math.min(duration[shot],Math.max(0,ms));
    const p={...neutral};
    const rise=(a,b)=>ease(t,a,b);
    const pulse=(a,b,c,d)=>rise(a,b)-rise(c,d);
    const lag=seed===29?85:0;
    if(shot==="doubt") {
      p.brow=10*rise(510+lag,1000)-3*rise(1970,2900);
      p.focus=.78*rise(810,1490)-.21*rise(2150,3100);
      p.open=1-.19*rise(1020,1630)+.08*rise(2110,2750);
      return p;
    }
    const scene=shot==="scene";
    const start=(scene?2000:500)+lag;
    const blink=(at,hold=40,release=170)=>pulse(at+lag,at+lag+86,at+lag+86+hold,at+lag+86+hold+release);
    // A fast refixation, a slower lift of the lids and a delayed, damped head turn.
    p.gaze=-11*(1-rise(start,start+165))+1.4*pulse(start+130,start+186,start+186,start+365);
    p.lookY=3*(1-rise(start-20,start+205));
    p.open=(.77+.23*rise(start-45,start+285))*(1-blink((scene?1500:0)+1010));
    p.yaw=-12*(1-rise(start+246,start+1190))+.85*pulse(start+890,start+1220,start+1220,start+1710);
    p.hair=-6*pulse(start+340,start+920,start+920,start+1430)
           +2.7*pulse(start+1430,start+1660,start+1660,start+2250);
    p.nod=3.6*(1-rise(start+106,start+840))+1.2*pulse(start+1090,start+1430,start+1430,start+1870);
    p.anticipate=.48*pulse(start-35,start+240,start+580,start+1600);
    if(!scene) return p;
    p.breath=1.4*Math.sin(t/730)+.6*Math.sin(t/460);
    p.nod+=6*pulse(4230,4590,4650,5260)+3*pulse(7390,7930,8160,9050)
          -3*pulse(9210,10140,11140,11980)-3.6*pulse(12140,12950,12950,13700)
          +2.7*pulse(14140,14450,14520,15040)+2*pulse(16600,16990,17080,17650)
          +4*pulse(19900,20210,20210,20750)+4*pulse(21740,22300,22550,23560);
    p.brow=10*pulse(6150,6680,7570,8570)+2*pulse(12300,12700,13100,14100);
    p.focus=.87*pulse(6410,7190,7910,8770)+.52*pulse(9300,10300,11000,11940);
    p.anticipate+=.76*pulse(11950,12640,13010,13600)+.38*pulse(14900,15400,15500,16100);
    p.tilt=5.8*pulse(6500,7470,8170,9690)-2.6*pulse(9660,10900,11230,12400)
           +1.6*pulse(14900,16100,16300,17700)-6*pulse(21150,22540,23600,26800);
    p.gaze+=-1.6*pulse(3830,3960,4350,4540)+2*pulse(6130,6270,6940,7270)
           +10*pulse(8740,8960,11660,11860)-2*pulse(10370,10520,11340,11550)
           -1.6*pulse(16250,16400,16700,16900)+1.4*pulse(25200,25360,25900,26100);
    p.lookY+=-4.6*pulse(8810,9060,11530,11840)+2.4*pulse(21500,21900,23000,23750);
    p.yaw+=7*pulse(9110,10100,11840,12500)-2*pulse(13600,14200,14800,15800);
    p.hair+=-2*pulse(7000,7630,7780,8700)+3*pulse(21680,22680,22760,23820);
    p.open*=1-.08*pulse(4320,4660,4720,5350)-.22*pulse(6720,7430,8030,9010)
              -.12*pulse(9540,9910,11260,11920)-.22*pulse(21350,22040,23700,25200);
    for(const at of [5360,8390,11320,15200,19950,27780]) p.open*=1-blink(at);
    p.open*=1-blink(22140,405,425);
    // Synthetic phrases use uneven attacks and real closures between groups.
    const syllables=[
      [13200,13350,13560,.58],[13520,13660,13810,.35],[13780,13940,14170,.73],
      [14360,14580,14750,.6],[14700,14830,15080,.38],[15050,15210,15450,.55],
      [15800,15960,16230,.53],[16160,16310,16480,.32],[16440,16620,16800,.7],
      [16740,16910,17120,.41],[17400,17580,17750,.37],[17730,17980,18200,.56]
    ];
    p.mouth=.22*pulse(12500,12960,13040,13240)+.26*pulse(21900,22100,22500,22900);
    for(const [a,b,d,amount] of syllables) p.mouth+=amount*pulse(a,b,b,d);
    p.round=.82*pulse(13480,13620,13680,13860)+.64*pulse(14640,14800,14900,15080)
           +.8*pulse(16010,16220,16330,16490);
    p.smile=.16*pulse(3560,4390,5060,6000)+.23*pulse(15300,16500,17800,19000)
           +.86*pulse(21000,22090,23300,26700)+.14*pulse(21300,22800,26600,29100);
    return p;
  }
  // Revoke the old track immediately. Decay the captured pose, never resample old speech.
  function interrupt(pose,elapsed) {
    if(elapsed<=0) return {...pose};
    const result={};
    const times={mouth:90,round:90,gaze:180,lookY:180,open:210,yaw:660,hair:850,smile:1150};
    for(const key of Object.keys(neutral)) {
      const w=ease(elapsed,0,times[key]||490);
      result[key]=pose[key]+(neutral[key]-pose[key])*w;
    }
    return result;
  }
  function frames(shot,seed) {
    return Array.from({length:duration[shot]*24/1000+1},(_,i)=>{
      const ms=i*1000/24;
      return {frame:i,ms,...sample(shot,ms,seed)};
    });
  }
  return {duration,sample,interrupt,frames};
})();
if(typeof module!=="undefined") module.exports=Motion;


