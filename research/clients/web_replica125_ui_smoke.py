"""Isolated Windows Edge with actual PC page+JS; synthetic in-page transport, no user profile."""
from contextlib import redirect_stdout
from io import StringIO
from unittest.mock import patch
from . import web_replica116_ui_smoke as base

FIXTURE = r"""
let fixtureMode="ordinary", signed=false, turns=new Map(), ordinary=[], ver=0, hold=false, startCount=0;
const ans=(o,s=200)=>new Response(JSON.stringify(o),{status:s});
window.fetch=async(url,opts={})=>{
  const b=opts.body?JSON.parse(opts.body):{}, r=url.replace("/api/",""), sync={status:"offline",pending:0},
    session={csrf:"synthetic",replica_link:false,pc_dialogue:true,pc_mode:fixtureMode};
  if(r==="login"){signed=true; return ans(session)}
  if(!signed) return ans({},401);
  if(r==="session")return ans(session);
  if(r==="logout"){signed=false;return ans({})}
  if(r==="state")return fixtureMode==="ordinary"?ans({revision:ver,sync,agenda:[],messages:ordinary}):ans({},409);
  if(r==="replica/status")return ans({revision:ver,sync});
  if(r==="pc-dialogue/models")return ans({models:["synthetic-local:1","synthetic-local:2"]});
  if(r==="pc-dialogue/mode"){fixtureMode=b.mode; turns.clear();return ans({mode:fixtureMode})}
  if(r==="pc-dialogue/start"){++startCount;turns.set(b.op_id,b);return ans({status:"running",mode:fixtureMode})}
  if(r==="pc-dialogue/stop"){turns.delete(b.op_id);return ans({status:"cancelled",mode:fixtureMode})}
  if(r==="pc-dialogue/show"){
    const t=turns.get(b.op_id);if(!t)return ans({},404);
    if(hold)return ans({status:"running",mode:fixtureMode});
    if(fixtureMode==="private")return ans({status:"done",mode:fixtureMode,answer:"こんにちは。｜你好。"});
    if(t.mode!=="ordinary")throw Error("old mode");
    ordinary.push({role:"user",text:t.text},{role:"assistant",text:"こんにちは。｜你好。"});++ver;
    return ans({status:"done",mode:fixtureMode});
  }
  throw Error("unexpected fixture route");
};
"""
DRIVER = r"""
(async()=>{
const by=id=>document.getElementById(id), sleep=t=>new Promise(r=>setTimeout(r,t));
const until=async(p,l)=>{for(let i=0;i<160;i++){if(p())return;await sleep(30)}throw Error(l)};
const ck=(c,l)=>{if(!c)throw Error(l)};
try{
 await until(()=>by("notice").textContent.includes("请登录"),"initial");by("password").value="synth";by("login").requestSubmit();
 await until(()=>by("model").options.length===2,"catalog");by("model").value="synthetic-local:2";
 by("prompt").value="ordinary UI";by("chatForm").requestSubmit();
 await until(()=>by("chats").textContent.includes("ordinary UI"),"persistent ordinary render");
 by("switchMode").click();await until(()=>by("ordinary").hidden&&!by("switchMode").disabled,"private switch");
 ck(!by("chats").textContent,"no ordinary DOM in private");
 by("prompt").value="private <b>only</b>";by("chatForm").requestSubmit();await until(()=>by("privateLog").textContent.includes("こんにちは"),"private render");
 ck(!by("privateLog").querySelector("b")&&!ordinary.some(v=>v.text.includes("private")),"private isolation");
 by("switchMode").click(); await until(()=>!by("ordinary").hidden&&!by("switchMode").disabled,"return to ordinary");
 ck(!by("privateLog").textContent && by("chats").textContent.includes("ordinary UI"),"private wiped");
 hold=true;by("prompt").value="cancel me";by("chatForm").requestSubmit();await until(()=>startCount===3,"send");
 window.dispatchEvent(new KeyboardEvent("keydown",{key:"Escape"}));await until(()=>by("chatNotice").textContent.includes("已停止"),"esc");
 ck(!by("chats").textContent.includes("cancel me"),"late isolation");by("logout").click();
 await until(()=>by("workspace").hidden,"logout");ck(!by("prompt").value,"draft wipe");
 by("outcome").textContent="PASS";
}catch(e){by("outcome").textContent="FAIL "+e.message}
})();
"""

def main():
    with patch.object(base,"_FIXTURE",FIXTURE), patch.object(base,"_DRIVER",DRIVER), redirect_stdout(StringIO()):
        base.main()
    print("PC #125 isolated Edge DOM PASS: choose model, ordinary reply, private reply/clear, Esc, logout; fixture transport")

if __name__=="__main__":
    main()

