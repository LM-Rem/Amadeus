// Isolated viewer only. Receives current PCM level, never chat text or an executable model command.
(() => {
  "use strict";
  const origin=location.origin, root=document.body, select=document.getElementById("face");
  const report=(state,extra={})=>parent.postMessage({type:"amadeus-avatar",state,...extra},origin);
  let current=0,updated=-Infinity,active="",version=0,overlay=[],app=null,model=null,draw=null,ended=false;
  const clear=()=>{version++;active="";overlay=[];select.value="";current=0;updated=-Infinity;draw?.();};
  const stopClick=e=>{if(e.target?.closest?.("#voice-stop,#logout"))clear();};
  const escape=e=>{if(e.key==="Escape")clear();};
  parent.addEventListener("keydown",escape,true);parent.document.addEventListener("click",stopClick,true);
  addEventListener("keydown",escape,true);
  addEventListener("message",e=>{
    if(e.origin!==origin||e.source!==parent||e.data?.type!=="amadeus-mouth"||!Number.isFinite(e.data.level))return;
    current=Math.max(0,Math.min(1,e.data.level));updated=performance.now();
    if(e.data.level===0&&Number.isSafeInteger(e.data.stopRequest)){clear();report("stopped",{stopRequest:e.data.stopRequest});}
  });
  document.addEventListener("visibilitychange",()=>{if(document.hidden)clear();});
  async function resource(name) {
    const r=await fetch(name,{credentials:"same-origin",cache:"no-store",redirect:"error"});
    if(!r.ok)throw Error("unavailable");return r.json();
  }
  function close(){
    if(ended)return;ended=true;clear();select.disabled=true;
    parent.removeEventListener("keydown",escape,true);parent.document.removeEventListener("click",stopClick,true);
    draw=null;if(app){app.destroy(false,{children:true,texture:true,baseTexture:true});app=null;}
  }
  addEventListener("pagehide",close,{once:true});
  async function setup(){
    const manifest=await resource("model/model.model3.json");
    const allow=new Set(["smile1","shy","surprise"]);
    const exp=new Map((manifest.FileReferences.Expressions||[]).filter(e=>allow.has(e.Name)&&/^part\/[0-9]{2}\.exp3\.json$/.test(e.File)).map(e=>[e.Name,e.File]));
    const canvas=document.getElementById("avatar");
    if(ended)return;
    app=new PIXI.Application({view:canvas,resizeTo:window,antialias:true,backgroundAlpha:0,resolution:Math.min(1.5,devicePixelRatio),autoDensity:true});
    model=await PIXI.live2d.Live2DModel.from("model/model.model3.json",{autoHitTest:false,autoFocus:false,autoUpdate:false});
    if(ended){model.destroy();return;}
    const core=model.internalModel.coreModel,ids=["ParamMouthOpenY","ParamMouthForm","Param3","Param4","Param8"];
    const p=new Map(ids.map(name=>[name,core.getParameterIndex(name)]).filter(([name,i])=>Number.isInteger(i)&&i>=0&&i<core.getParameterCount()));
    if(!p.has(ids[0]))throw Error("mouth unavailable");
    const write=(name,v)=>{const i=p.get(name);if(i!==undefined)core.setParameterValueByIndex(i,Math.max(core.getParameterMinimumValue(i),Math.min(core.getParameterMaximumValue(i),v)));};
    const read=name=>p.has(name)?core.getParameterValueByIndex(p.get(name)):0;
    const b=model.getLocalBounds();if(!(b.width>0&&b.height>0))throw Error("bounds unavailable");
    model.anchor.set(.5,.5);app.stage.addChild(model);
    const compose=()=>{const {width,height}=app.screen;model.scale.set(Math.min(width*.86/b.width,height*1.37/b.height));model.position.set(width/2,height*.65);};
    app.renderer.on("resize",compose);compose();
    model.internalModel.on("beforeModelUpdate",()=>{
      for(const name of ids.slice(1))write(name,0);
      for(const [name,value] of overlay)write(name,value);
      write(ids[0],document.hidden||performance.now()-updated>200?0:current);
      root.dataset.mouth=read(ids[0]).toFixed(3);root.dataset.face=active;
      root.dataset.faceLevel=Math.max(read("Param3"),read("Param4"),read("Param8")).toFixed(3);
    });
    draw=()=>{model.update(0);app?.render();};
    select.addEventListener("change",async()=>{
      const name=select.value,v=++version;active="";overlay=[];
      if(!name||!exp.has(name)){draw();return;}
      try{
        const json=await resource("model/"+exp.get(name));if(ended||v!==version)return;
        overlay=json.Parameters.filter(x=>ids.slice(1).includes(x.Id)&&x.Blend==="Add"&&Number.isFinite(x.Value)).map(x=>[x.Id,x.Value]);
        active=overlay.length?name:"";draw();
      }catch{if(v===version){clear();}}
    });
    for(const opt of select.options)if(opt.value&&!exp.has(opt.value)) opt.disabled=true;
    select.disabled=false;
    let first=true;app.ticker.maxFPS=45;
    app.ticker.add(()=>{if(ended)return;model.update(app.ticker.deltaMS);if(first){first=false;report("ready");}});
  }
  setup().catch(()=>{close();report("unavailable");});
})();
