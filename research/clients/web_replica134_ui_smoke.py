"""Isolated Edge DOM with actual PC app + audio graph, artificial oscillator/microphone and fake HTTP."""
from contextlib import redirect_stdout
from io import StringIO
from unittest.mock import patch
from . import web_replica116_ui_smoke as base
from . import web_replica125_ui_smoke as ordinary

_EXTRA=r"""
const pc134={capture:0,asr:0,listen:0,cancel:0,stopped:0,hold:false,unblock:null,wants:[],forbidden:0};
const originalPCFetch=window.fetch.bind(window);
window.fetch=async(url,opt={})=>{
  if(typeof url!=="string" || !url.startsWith("/api/")){++pc134.forbidden;throw Error("only local fixture API");}
  if(!url.includes("/pc-dialogue/asr/"))return originalPCFetch(url,opt);
  const route=url.split("/").at(-1);pc134.wants.push(route);
  if(route==="reserve"){const b=JSON.parse(opt.body);if(b.consent!=="transcribe-reviewed-pcm-only")throw Error("no explicit consent");
    return ans({mode:b.mode,capture:b.capture,ticket:"synthetic-ticket"});}
  if(route==="cancel"){++pc134.cancel;return ans({cancelled:true});}
  if(route==="transcribe"){
    if(!(opt.body instanceof Uint8Array)||opt.body.length<3200||opt.body.length%2||!opt.body.some(v=>v!==0))
       throw Error("no captured synthetic samples");
    pc134.asr++;
    if(pc134.hold)await new Promise(ok=>pc134.unblock=ok);
    return ans({capture:opt.headers["X-Amadeus-Capture"],mode:opt.headers["X-Amadeus-Mode"],draft:"合成测试草稿"});
  }
  throw Error("unexpected fixture route");
};
const ctx134=new AudioContext(),osc134=ctx134.createOscillator();osc134.frequency.value=410;osc134.start();
Object.defineProperty(navigator.mediaDevices,"getUserMedia",{configurable:true,value:async cfg=>{
 if(cfg.video!==false||!cfg.audio)throw Error("unexpected media request");pc134.capture++;
 await ctx134.resume();const dst=ctx134.createMediaStreamDestination();osc134.connect(dst);
 const t=dst.stream.getAudioTracks()[0],stop=t.stop.bind(t);t.stop=()=>{stop();pc134.stopped++;osc134.disconnect(dst);};
 return dst.stream;
}});
const preview134=AudioBufferSourceNode.prototype.start;
AudioBufferSourceNode.prototype.start=function(...a){pc134.listen++;return preview134.apply(this,a);};
"""

_DRIVER=r"""
(async()=>{
const by=id=>document.getElementById(id),sleep=t=>new Promise(r=>setTimeout(r,t)),ck=(x,s)=>{if(!x)throw Error(s)};
const wait=async(fn,msg)=>{for(let n=0;n<170;n++){if(fn())return;await sleep(40);}throw Error(msg)};
async function capture(){by("asr134-record").click();await wait(()=>!by("asr134-stop").hidden,"recording");
 await sleep(620);by("asr134-stop").click();await wait(()=>!by("asr134-confirm").hidden,"locally stopped preview");}
try{
 await wait(()=>by("notice").textContent.includes("请登录"),"signed out");
 by("password").value="synthetic134";by("login").requestSubmit();
 await wait(()=>by("asr134-record")&&!by("pc-asr134").hidden,"actual optional module mounted");
 ck(pc134.capture===0&&pc134.wants.length===0,"no capture on mount");
 await capture();ck(pc134.stopped===1&&pc134.wants.length===0,"stopped without network");
 by("asr134-listen").click();await wait(()=>pc134.listen>0,"local playback");
 ck(!pc134.wants.length,"local listen no network");
 by("asr134-confirm").click();await wait(()=>!by("asr134-draft").hidden,"editable draft");
 ck(startCount===0&&pc134.asr===1&&!by("prompt").value,"transcribe never sends or overwrites");
 by("prompt").value="原草稿";by("asr134-draft").value="已编辑";by("asr134-use").click();
 ck(by("prompt").value==="原草稿 已编辑"&&startCount===0,"only inserts edited draft");
 await capture();pc134.hold=true;by("asr134-confirm").click();await wait(()=>!!pc134.unblock,"delayed response");
 by("switchMode").click();await wait(()=>by("ordinary").hidden&&!by("switchMode").disabled,"private switch");
 pc134.unblock();await sleep(120);
 ck(by("asr134-draft").hidden&&!by("asr134-draft").value&&!by("prompt").value,"no late ordinary draft in private");
 ck(pc134.cancel>=1,"cancel gate sent");pc134.hold=false;
 await capture();by("asr134-cancel").click();ck(pc134.asr===2&&by("asr134-draft").hidden,"private local discard");
 by("logout").click();await wait(()=>by("workspace").hidden,"logout");
 ck(startCount===0&&pc134.stopped===3&&pc134.forbidden===0,"no real media, provider, sends or outside routes");
 by("outcome").textContent="PASS";
}catch(e){by("outcome").textContent="FAIL "+e.message;}
})();
"""

def main():
    actual=(base.SOURCE/"asr134.js").read_text(encoding="utf8")
    fixture=ordinary.FIXTURE.replace('csrf:"synthetic",replica_link:false',
                  'csrf:"synthetic",device_id:"synthetic-owner",pc_asr:true,replica_link:false')+actual+_EXTRA
    original=base.subprocess.Popen
    def spawn(args,*rest,**kwargs):
        if isinstance(args,list) and args and str(args[0]).lower().endswith("msedge.exe"):
            args=[*args[:1],"--autoplay-policy=no-user-gesture-required",*args[1:]]
        return original(args,*rest,**kwargs)
    with patch.object(base,"_FIXTURE",fixture),patch.object(base,"_DRIVER",_DRIVER),patch.object(base.subprocess,"Popen",spawn),redirect_stdout(StringIO()):
        base.main()
    print("PC ASR134 Edge PASS: generated oscillator, full stop, offline preview, confirm, edit/insert, no auto-send, mode cancellation, logout. No actual microphone/model.")

if __name__=="__main__":main()

