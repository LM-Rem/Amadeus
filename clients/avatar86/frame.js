// This script runs only in an opaque sandbox. No HTTP, storage, file handles or transferable bytes to parent.
(() => {
  "use strict";
  const pins=__PINS__, $=id=>document.getElementById(id), parentOrigin=new URL(location.href).origin;
  const root=document.body, note=s=>{$("note").textContent=s;}, tell=(state)=>parent.postMessage({type:"avatar86-state",state},parentOrigin);
  let started=false,dead=false,app=null,model=null,allowed=true,last=0,level=0,face="neutral",tables={};
  const permission=()=>{if(dead||!allowed)throw Error("inactive");};
  async function fromPack(file){
    if(!file||file.size>12*1024*1024||file.size<144)throw Error("pack");
    const bytes=await file.arrayBuffer(), d=new DataView(bytes), bins=[new Map(),new Map()];
    if(new TextDecoder().decode(new Uint8Array(bytes,0,8))!=="AMR86V1!"||d.getUint32(8,true)!==33)throw Error("pack");
    let at=12,i=0;
    for(const group of ["model","runtime"]){for(const name of Object.keys(pins[group]).sort()){
      permission();if(at+4>bytes.byteLength)throw Error("pack");
      const n=d.getUint32(at,true);at+=4;if(n<1||n>2*1024*1024||at+n>bytes.byteLength)throw Error("pack");
      const part=bytes.slice(at,at+n);at+=n;
      const hex=[...new Uint8Array(await crypto.subtle.digest("SHA-256",part))].map(x=>x.toString(16).padStart(2,"0")).join("");
      if(hex!==pins[group][name])throw Error("pack");
      bins[i].set(name,part);
    }i++;}if(at!==bytes.byteLength)throw Error("pack");return bins;
  }
  async function read(input,kind){
    const wanted=pins[kind], result=new Map(), list=[...input.files];
    if(list.length!==Object.keys(wanted).length||list.some(x=>x.size<=0||x.size>2*1024*1024)||
       list.reduce((a,b)=>a+b.size,0)>12*1024*1024)throw Error("selection");
    for(const file of list){
      const parts=file.webkitRelativePath.split("/"), base=parts.shift(),name=parts.join("/");
      if(!base||!Object.hasOwn(wanted,name)||result.has(name))throw Error("selection");
      const bytes=await file.arrayBuffer();permission();
      const dig=[...new Uint8Array(await crypto.subtle.digest("SHA-256",bytes))].map(n=>n.toString(16).padStart(2,"0")).join("");
      if(dig!==wanted[name])throw Error("mismatch");
      result.set(name,bytes);
    }return result;
  }
  async function script(bytes){
    const u=URL.createObjectURL(new Blob([bytes],{type:"text/javascript"}));
    try{await new Promise((ok,fail)=>{const s=document.createElement("script");s.onload=ok;s.onerror=fail;s.src=u;document.head.append(s);});}
    finally{URL.revokeObjectURL(u);}permission();
  }
  function normalizedFiles(files){
    const a=n=>({"红莉栖.moc3":"role.moc3","红莉栖.2048/texture_00.png":"tex.png","红莉栖.physics3.json":"role.physics3.json","红莉栖.cdi3.json":"role.cdi3.json","红莉栖.model3.json":"role.model3.json"}[n]||n);
    const d=new TextDecoder(), out=[];
    for(const [name,bytes] of files){
      let raw=bytes;const alias=a(name);
      if(alias==="role.model3.json"){
        const m=JSON.parse(d.decode(bytes)),r=m.FileReferences;r.Moc=a(r.Moc);r.Textures=r.Textures.map(a);r.Physics=a(r.Physics);r.DisplayInfo=a(r.DisplayInfo);
        for(const e of r.Expressions)e.File=e.File.replace(/^\.\//,"");
        for(const es of Object.values(r.Motions))for(const e of es)e.File=e.File.replace(/^\.\//,"");
        raw=JSON.stringify(m);
      }
      const f=new File([raw],alias,{type:alias.endsWith(".png")?"image/png":alias.endsWith(".json")?"application/json":"application/octet-stream"});
      Object.defineProperty(f,"webkitRelativePath",{value:"role/"+alias});out.push(f);
    }
    for(const [label,fn] of Object.entries({smile:"smile1.exp3.json",shy:"shy.exp3.json",surprise:"surprise.exp3.json"})){
      tables[label]=JSON.parse(d.decode(files.get(fn))).Parameters.filter(x=>["Param3","Param4","Param8","ParamMouthForm"].includes(x.Id)&&x.Blend==="Add"&&Number.isFinite(x.Value));
    }return out;
  }
  function sync(){ $("load").disabled=!allowed||dead||started||(!$("pack").files.length&&(!$("model").files.length||!$("runtime").files.length)); }
  $("pack").addEventListener("change",()=>{if($("pack").files.length){$("model").value=$("runtime").value="";}sync();});
  for(const name of ["model","runtime"])$(name).addEventListener("change",()=>{if($(name).files.length)$("pack").value="";});
  $("model").addEventListener("change",sync);$("runtime").addEventListener("change",sync);
  async function load(e){
    if(!e.isTrusted||!allowed||started||dead)return;started=true;sync();let executed=false;
    try{
      note("正在本浏览器核对文件…");
      const [assets,lib]=$("pack").files.length?await fromPack($("pack").files[0]):[await read($("model"),"model"),await read($("runtime"),"runtime")];permission();
      const source=normalizedFiles(assets);executed=true;note("摘要通过，正在本页加载运行时。");
      await script(lib.get("pixi.min.js"));await script(lib.get("live2dcubismcore.min.js"));
      globalThis.process=Object.freeze({env:Object.freeze({NODE_ENV:"production"})});
      await script(lib.get("cubism4.min.js"));permission();
      const canvas=$("canvas");canvas.hidden=false;
      app=new PIXI.Application({view:canvas,width:Math.max(260,innerWidth-20),height:254,antialias:true,backgroundAlpha:0,resolution:1});
      note("正在创建角色画布。");model=await PIXI.live2d.Live2DModel.from(source,{autoHitTest:false,autoFocus:false,autoUpdate:false});permission();
      const c=model.internalModel.coreModel, ids=new Map(["ParamMouthOpenY","Param3","Param4","Param8","ParamMouthForm"].map(k=>[k,c.getParameterIndex(k)]));
      const set=(k,v)=>{const i=ids.get(k);if(i>=0&&i<c.getParameterCount())c.setParameterValueByIndex(i,Math.max(c.getParameterMinimumValue(i),Math.min(c.getParameterMaximumValue(i),v)));};
      const val=k=>c.getParameterValueByIndex(ids.get(k));
      const b=model.getLocalBounds();if(!(b.width>0&&b.height>0))throw Error("bounds");
      model.anchor.set(.5,.5);app.stage.addChild(model);
      model.scale.set(Math.min(app.screen.width*.87/b.width,app.screen.height*1.32/b.height));model.position.set(app.screen.width/2,app.screen.height*.67);
      model.internalModel.on("beforeModelUpdate",()=>{for(const k of ["Param3","Param4","Param8","ParamMouthForm"])set(k,0);
        if(allowed&&!document.hidden)for(const p of tables[face]||[])set(p.Id,p.Value);
        set("ParamMouthOpenY",allowed&&!document.hidden&&performance.now()-last<220?level:0);
        root.dataset.mouth=val("ParamMouthOpenY").toFixed(3);root.dataset.face=Math.max(val("Param3"),val("Param4"),val("Param8")).toFixed(3);});
      app.ticker.maxFPS=40;app.ticker.add(()=>{if(!dead)model.update(app.ticker.deltaMS);});
      root.dataset.ready="true";$("settings").hidden=true;note("已从本浏览器载入；未上传素材。");tell("ready");
    }catch{
      if(dead)return;
      if(executed){note("渲染未能就绪。请卸载角色后重试；文字和语音仍可使用。");tell("unavailable");}
      else{started=false;sync();note("未通过核对。只需重选不匹配的文件夹；不会上传文件。");tell("selection");}
    }
  }
  $("load").addEventListener("click",load);
  for(const field of ["model","runtime","pack"])$(field).addEventListener("change",e=>{if(!$("load").disabled)load(e);});
  const neutral=()=>{face="neutral";level=0;last=0;if(!dead&&model&&app?.renderer){model.update(0);app.render();}};
  addEventListener("message",e=>{if(e.source!==parent||e.origin!==parentOrigin||e.data?.type!=="avatar86-control")return;
    const d=e.data;if(d.action==="pause"){allowed=false;neutral();sync();return;}if(d.action==="resume"){allowed=true;sync();return;}
    if(d.action==="clear"){neutral();return;}if(!allowed||document.hidden)return;
    if(d.action==="level"&&Number.isFinite(d.value)){level=Math.max(0,Math.min(1,d.value));last=performance.now();}
    if(d.action==="face"&&["neutral","smile","shy","surprise"].includes(d.value))face=d.value;
  });
  addEventListener("keydown",e=>{if(e.key==="Escape"){neutral();tell("escape");}});
  addEventListener("pagehide",()=>{dead=true;level=0;const previous=app;model=app=null;if(previous?.renderer)previous.destroy(false,{children:true,texture:true,baseTexture:true});});
  document.addEventListener("visibilitychange",()=>{if(document.hidden)neutral();});
  tell("picker");
})();
