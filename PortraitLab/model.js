"use strict";
// Hand-drawn layers, in 512 px scene coordinates. See README for user-supplied reference frames.
function drawModel(c,p) {
  const ink="#392536", outline="#623846", lash="#302336";
  function path(d,color,line=null,w=1) {
    const s=new Path2D(d);
    if(color){c.fillStyle=color;c.fill(s);}
    if(line){c.lineWidth=w;c.strokeStyle=line;c.stroke(s);}
    return s;
  }
  function oval(x,y,a,b,color) {
    c.fillStyle=color;c.beginPath();c.ellipse(x,y,a,b,0,0,Math.PI*2);c.fill();
  }
  function gradient(g,colors) {
    colors.forEach((v,i)=>g.addColorStop(i/(colors.length-1),v));
    return g;
  }
  const shade=(a,b,...colors)=>gradient(c.createLinearGradient(0,a,0,b),colors);
  function glow(x,y,r,color) {
    return gradient(c.createRadialGradient(x,y,0,x,y,r),[color,color.slice(0,7)+"00"]);
  }
  const turn=p.yaw/15, dx=18*turn, sway=p.hair, soft=p.smile;
  const tilt=p.tilt*Math.PI/180;
  const brow=p.brow;
  c.save();
  c.lineJoin="round";
  c.fillStyle=shade(0,512,"#292939","#111729","#0b0d17");c.fillRect(0,0,512,512);
  c.fillStyle=glow(65,22,408,"#96728e61");c.fillRect(0,0,512,512);
  for(const [x,y,r] of [[53,182,1],[52,190,1.3],[32,388,1],[427,100,1],[455,306,1.2],[466,307,.7],[91,76,.65],[395,364,.8]]) {
    oval(x,y,9,9,glow(x,y,9,"#4fa4ee70"));oval(x,y,r,r,"#77bbeb");
  }
  c.translate(256,217+p.breath);
  // Long hair pivots near the crown. Lower strands lag behind the skull.
  const hair=shade(-187,160,"#a04e56","#8b3e48","#662a37","#431d30","#321827");
  const skull=()=>{
    c.translate(dx*.28,p.nod);c.rotate(tilt);
  };
  c.save();
  skull();
  path(`M-128 -41 Q-145 -179 -16 -185 Q115 -199 129 -67 C140 41 115 123 ${150+sway} 218 L-152 211 C${-112+sway} 113 -140 37 -128 -41Z`,hair,ink,1.5);
  for(const sign of [-1,1]) {
    c.save();c.scale(sign,1);
    path(`M114 -26 Q122 134 ${142+sign*sway} 198 L118 191 Q101 69 114 -26`,"#ce656628");
    path(`M99 -15 Q115 126 ${103+sign*sway} 173`,null,"#26172390",2);
    c.restore();
  }
  c.restore();
  // Jacket, shirt, cast shadow under the jaw and four-in-hand knot.
  const coat=shade(150,300,"#d0dce4","#f5f9f9","#bdcdd9");
  const seam="#627086";
  path("M-36 73L-34 159L2 187L34 156L36 76Z",shade(91,164,"#996b73","#d29f97","#edc6b6"),ink);
  path("M-191 303Q-189 211 -177 204L-53 156L-37 138L0 163L37 138L55 156L177 204Q190 212 191 303Z",coat,ink,1.5);
  path("M-55 157L-34 141L1 165L34 141L55 157L29 305H-30Z",shade(155,292,"#8291a7","#eef3f8","#dee2eb"),seam);
  for(const sign of [-1,1]){
    c.save();c.scale(sign,1);
    path("M37 137L57 155L102 224L74 240L111 261L85 300H27L48 182Z","#869aae73");
    path("M42 142L56 153L99 218L67 234L110 256L83 299H29L51 177Z",coat,seam);
    path("M58 225L78 240L68 235Z","#6b7c93");
    path("M175 207Q162 255 133 301L145 260L149 271Z","#8a9dae8c");
    path("M4 163L36 134L50 160L39 213L15 182L11 172Z","#a4afc4");
    path("M1 163C9 149 28 151 37 133L49 157L39 205L18 172Z",shade(140,197,"#b9c7d8","#e2eaf1","#fbfaff"),seam);
    path("M37 142L40 197L45 156Z","#fff9");
    c.restore();
  }
  const satin=gradient(c.createLinearGradient(-16,0,16,0),["#59182d","#ae3347","#80213b"]);
  path("M-7 201L-16 300H17L7 201Z",satin,ink);
  path("M-7 203L0 226L4 200Z","#54112d");
  path("M-18 174L-11 162Q0 159 11 162L18 174L7 203Q0 201 -7 203Z",satin,ink);
  path("M-10 164L-6 188L1 164Z","#f98a913b");
  skull();
  const chin=dx*.84;
  const skin=shade(-83,127,"#ecc0bb","#fff0e5","#fce9df","#ffece3");
  for(const sign of [-1,1]) {
    oval(sign*91,16,11,22,"#e5b8ad");
    oval(sign*94,17,5,13,"#b87573");
  }
  const face=path(`M-99 -54 Q-88 -144 0 -147 Q94 -144 99 -46 L${92+dx*.25} 28 C${89+dx*.3} 74 ${71+dx*.5} 86 ${chin+10} 123 Q${chin} 130 ${chin-10} 123 C${-71+dx*.5} 86 ${-89+dx*.3} 74 ${-92+dx*.25} 28Z`,skin,outline,1.25);
  c.save();c.clip(face);
  path("M-99 -56L-82 26L-85 64L-106 27Z M99 -48L83 23L86 66L111 45Z","#cca19e45");
  c.translate(dx,0);
  // Separate lash edges, upper lid crease, lower lid and iris glints.
  function eye(sign) {
    c.save();
    c.translate(sign*48,0);
    c.scale(-sign*(1-sign*turn*.11),1);
    const lift=sign<0?brow:-.29*brow;
    const a=p.open, cheek=soft*3.7;
    const top=(1-a)*(17-19*soft)-a*(16+p.anticipate*4+cheek);
    const corner=7-13*a-cheek;
    const lower=14-cheek-3*(1-a);
    const inside=8-4*a-cheek;
    const lid=`M-32 ${corner} C-15 ${top-1} 15 ${top-1} 28 ${inside}`;
    const line=`C15 ${top-1+a*(lower+3-top)} -15 ${top-1+a*(lower+9-top)} -32 ${corner}`;
    c.globalAlpha=.28+.72*soft;
    c.save();c.translate(0,25);c.scale(1,.56);
    oval(0,0,33,33,glow(0,0,33,"#ec83817f"));
    c.restore();
    for(let i=-3;i<=3;i++) path(`M${i*4} 21l-2 6`,null,"#cb6e6e45",.7);
    c.globalAlpha=1;
    if(a>.025) {
      c.save();
      const shape=path(lid+line+"Z",shade(top,lower,"#a4a1b3","#f8f7fb","#fff"));
      c.clip(shape);
      c.translate(-sign*(p.gaze*.66-sign*.85),p.lookY);
      oval(0,-1,15.6,16.9,lash);
      oval(0,-1,14.6,16.2,shade(-15,15,"#201d37","#3f396d","#6965ab","#aaa9ef","#ded6fe"));
      oval(0,-2,6.1,8,"#28204bb3");
      path("M-13 0Q-7 11 0 7Q8 9 14 -2Q10 14 0 15Q-12 14 -13 0","#a6b0ff67");
      for(let i=-4;i<=4;i++) {
        const angle=i*.27;
        path(`M${9*Math.sin(angle)} ${9*Math.cos(angle)}l${3*Math.sin(angle)} ${3*Math.cos(angle)}`,null,"#f7ebff77",.7);
      }
      oval(0,12,5,2,"#d8e7ffad");
      oval(sign*7,7,2.7,2.7,"#faffff");oval(-sign*8,-3,1.2,1.2,"#d3d7ff");
      c.restore();
      path(`M-21 ${lower-2}q4 2 8 2 M11 ${lower+1}l4 -1`,null,"#a16d728c",.8);
    }
    path(lid+` C16 ${top-5} -15 ${top-6} -34 ${corner-3}L-40 ${corner-5} L-32 ${corner+1}Q-29 ${corner+3+8*a} -23 ${corner+3+10*a}L-30 ${corner}Z`,lash);
    for(let i=0;i<3;i++) {
      path(`M${-27+4*i} ${corner-3-i*a}l-5 ${-4+8*(1-a)}l7 ${3-8*(1-a)}Z`,lash);
    }
    path(`M-23 ${corner-8} Q-3 ${top-10} 17 ${top-3}`,null,"#8956629c",.9);
    const outer=-25-lift*.45-p.anticipate*3;
    const middle=-33-lift-p.anticipate*6+soft*2;
    const inner=-29+9*p.focus-5*p.anticipate+soft*3;
    path(`M-36 ${outer} Q-8 ${middle} 25 ${inner} Q-5 ${middle+5} -36 ${outer}`,"#673a4b");
    c.restore();
  }
  eye(-1);eye(1);
  c.translate(turn*3,0);
  path("M-2 46L.6 54L2 47Z","#b97d778c");
  path("M-1 46L-.4 51",null,"#8b555990",.8);
  c.translate(-turn*4,0);
  const h=p.mouth, wide=11+soft*6+3*h-6*p.round, y=82-4*soft;
  const edge=`M${-wide} ${y} Q0 ${81+soft*6-h*8} ${wide} ${y-soft}`;
  if(h>.025) {
    c.save();
    const lip=path(edge+` Q0 ${82+soft*6+h*26} ${-wide} ${y}Z`,"#633447","#774254",1);
    c.clip(lip);oval(0,88+5*h,wide*.9,4+5*h,"#cd8288");
    c.globalAlpha=Math.max(0,Math.min(1,(h-.38)*4));
    path(`M-18 76H18V${80-3*h}Q0 ${84-5*h} -18 ${80-3*h}Z`,"#fff1ea");
    c.restore();
  } else path(edge,null,"#814a57",1.15);
  path("M-4 93Q0 95 3 93",null,"#b474763f",1);
  c.restore();
  function drawHair() {
    c.save();c.translate(dx*.53,0);
    const tip=sway*.26;
    const bangs=`M-125 44 Q-156 -168 -21 -184 Q-8 -188 1 -185 Q12 -188 29 -183 Q149 -164 124 50 L103 106 L85 -13 Q58 -40 44 -75 Q34 -30 ${tip+7} 10 L${tip-2} 2 L${tip+3} 16 Q-33 -14 -46 -68 Q-63 -33 -86 -13 L-99 91Z`;
    c.save();c.translate(3,9);path(bangs,"#73405542");c.restore();
    for(const sign of [-1,1]) {
      c.save();c.scale(sign,1);
      const end=sign<0?211:307;
      const flow=sway*sign;
      const lock=`M82 -78 C124 22 ${83+flow} 109 ${sign<0?71+flow:100+flow} 173 Q${sign<0?62:94} 191 ${sign<0?65+flow:59+flow} ${end} C${sign<0?92:84} ${end-36} ${125+flow} 177 123 49 L124 -45Z`;
      path(lock,shade(-80,225,"#833941","#70313c","#4e2130","#381a28"),ink,1.1);
      path(`M94 -39Q112 58 ${93+flow} 131Q120 38 94 -39`,"#d273692f");
      path(`M98 23 Q89 87 ${81+flow} 119 Q90 81 87 -4Z`,"#5b2531",ink,.6);
      path(`M114 30 Q${117+flow} 153 ${sign<0?72+flow:78+flow} ${end-35}`,null,"#ba5a604b",1.3);
      path(`M99 48 Q${115+flow} 132 ${sign<0?61+flow:73+flow} ${end-12} Q${105+flow} 121 99 48`,"#81354396");
      path(`M114 20 Q${119+flow} 159 ${sign<0?79+flow:52+flow} ${end+7}`,null,"#632b3baf",.9);
      c.restore();
    }
    path(bangs,shade(-187,66,"#a35359","#984551","#813844","#652b39","#4d2131"),ink,1.25);
    path(`M-55 -101 Q-41 -28 ${tip+2} 14 Q-20 -17 -19 -64 Q-14 -27 ${tip+7} 9 Q35 -34 41 -72 Q23 -25 14 -19 Q29 -68 18 -105 Q25 -44 4 -16 Q-27 -42 -32 -91 L-30 -45Z`,"#5423358c");
    path(`M-63 -93Q-64 -39 ${-23+tip} -7Q-53 -44 -43 -117 Q-57 -78 -51 -54Z`,"#74313c",ink,.65);
    path(`M50 -110Q52 -57 ${33+tip} -6Q63 -41 69 -95Q60 -62 51 -59Z`,"#7a3340",ink,.7);
    path("M-86 -109Q-106 -22 -88 42Q-96 -64 -72 -105 M79 -107Q94 -31 87 29Q103 -42 79 -107","#632739");
    for(const sign of [-1,1]) {
      c.save();c.scale(sign,1);
      path("M0 -166 Q15 -190 64 -158 Q26 -178 0 -166 M7 -162 Q37 -173 76 -128 Q38 -165 7 -162","#662934a3");
      path("M15 -172Q27 -181 50 -169M69 -150Q109 -119 116 -49",null,"#edada06b",1.6);
      path("M112 -52 Q114 8 101 56 Q109 4 112 -52","#44203095");
      c.restore();
    }
    path("M-106 -62L-98 -93L-98 -82L-87 -102L-92 -76L-95 -79Z M-41 -116L-34 -81L-34 -104L-25 -84L-32 -115L-32 -102Z M58 -120L61 -102L64 -113L69 -89L71 -105L68 -119L66 -104Z M94 -104L104 -80L101 -97Z","#ef959347");
    path("M-19 -105Q-9 -43 3 -32 M34 -119Q42 -82 26 -48 M-73 -123Q-87 -95 -87 -46",null,"#e49b953d",1.2);
    c.restore();
  }
  drawHair();
  c.restore();
}
