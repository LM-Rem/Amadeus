(() => {
  "use strict";
  const report=state=>parent.postMessage({type:"amadeus-avatar",state},location.origin);
  let mouth=0,received=-Infinity,resetMouth=null;
  addEventListener("message",event=>{
    if(event.origin!==location.origin||event.source!==parent||event.data?.type!=="amadeus-mouth")return;
    const value=event.data.level;if(typeof value!=="number"||!Number.isFinite(value))return;
    mouth=Math.min(1,Math.max(0,value));received=performance.now();
    if(value===0&&Number.isSafeInteger(event.data.stopRequest)&&resetMouth){
      resetMouth();
      parent.postMessage({type:"amadeus-avatar",state:"stopped",stopRequest:event.data.stopRequest},location.origin);
    }
  });
  document.addEventListener("visibilitychange",()=>{mouth=0;received=-Infinity;});
  async function setup(){
    const canvas=document.getElementById("avatar");
    if(!globalThis.PIXI?.live2d?.Live2DModel)throw Error("renderer missing");
    const app=new PIXI.Application({view:canvas,resizeTo:window,antialias:true,backgroundAlpha:0,resolution:Math.min(1.5,devicePixelRatio),autoDensity:true});
    try{
      const model=await PIXI.live2d.Live2DModel.from("model/model.model3.json",
        {autoHitTest:false,autoFocus:false,autoUpdate:false});
      const core=model.internalModel.coreModel,idx=core.getParameterIndex("ParamMouthOpenY");
      const bounds=model.getLocalBounds();
      if(!Number.isInteger(idx)||idx<0||idx>=core.getParameterCount()||!(bounds.width>0&&bounds.height>0))throw Error("mouth unavailable");
      const lo=core.getParameterMinimumValue(idx),hi=core.getParameterMaximumValue(idx);
      if(!Number.isFinite(lo)||!Number.isFinite(hi)||hi<=0||lo>0)throw Error("invalid mouth range");
      model.anchor.set(.5,.5);app.stage.addChild(model);
      function compose(){const {width,height}=app.screen;
        const scale=Math.min(width*.86/bounds.width,height*1.37/bounds.height);
        model.scale.set(scale);model.position.set(width/2,height*.65);}
      app.renderer.on("resize",compose);compose();
      model.internalModel.on("beforeModelUpdate",()=>{
        // A detached/stopped parent or stalled browser never leaves a mouth pose latched.
        const value=document.hidden||performance.now()-received>200?0:Math.max(lo,Math.min(hi,mouth));
        core.setParameterValueByIndex(idx,value);
        document.body.dataset.mouth=core.getParameterValueByIndex(idx).toFixed(3);
      });
      resetMouth=()=>{
        core.setParameterValueByIndex(idx,0);model.update(0);app.render();
        document.body.dataset.mouth=core.getParameterValueByIndex(idx).toFixed(3);
      };
      let announced=false;app.ticker.maxFPS=45;
      app.ticker.add(()=>{model.update(app.ticker.deltaMS);if(!announced){announced=true;report("ready");}});
      addEventListener("pagehide",()=>app.destroy(false,{children:true,texture:true,baseTexture:true}),{once:true});
    }catch(err){app.destroy(false,{children:true,texture:true,baseTexture:true});throw err;}
  }
  setup().catch(()=>report("unavailable"));
})();
