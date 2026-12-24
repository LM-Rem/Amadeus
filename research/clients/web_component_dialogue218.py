"""Run a disposable native s5 memory dialogue without any real user data, model or internet."""
from contextlib import ExitStack,nullcontext
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4
import json

from amadeus.web_amf2_runtime import LocalAccess
from amadeus.web_component_evidence_reply import ComponentEvidenceReply
from amadeus.web_memory_component_store import ComponentStore
from amadeus.web_memory_component_index import ComponentMemoryIndex
from amadeus.web_component_lifetime import ComponentLifetime

class LocalFixture:
    model="synthetic-218"
    def ready(self):return True
    def generate(self,ctx,prompt,cancel):
        if cancel.is_set():raise ValueError("cancelled")
        if all(x in ctx.system_prompt for x in ("纸签","拼图","第四格")):
            return "分かった。｜找到了纸签、拼图和第四格这三条原始材料。"
        return "そう。｜知道了。"

def smoke():
    def uid():return str(uuid4())
    with TemporaryDirectory(prefix="amadeus-s5-synthetic-") as tmp,ExitStack() as stack:
        owner=uid();root=Path(tmp)
        def new(who):
            st=ComponentStore.initialize(root/(who+".db"),root/(who+".floor"),pair=owner,node=who)
            stack.callback(st.close);return st
        pc,peer=new("pc"),new("cloud")
        index=ComponentMemoryIndex.initialize(root/"search.db",pc);stack.callback(index.close)
        life=ComponentLifetime(pc)
        view=ComponentEvidenceReply(pc,LocalFixture(),enabled=True,index=index,lifetime=life);access=LocalAccess("pc",nullcontext)
        def plain(text):
            return pc.append_turn(uid(),text,"はい。｜好的。",context=pc.freeze([],mode="normal"),mode="normal")
        def ask(text,**kw):
            return view.generate(access,op_id=uid(),prompt=text,**kw)
        def sync():
            while batch:=pc.export(peer.stats(mode="normal")["received"],mode="normal"):
                peer.ingest(batch,authenticated_peer="pc",mode="normal")
        note=plain("决定：把纸签放在桌上。")
        ask("接着聊。",recent=[note]);ev=ask("从新的短期窗口继续。",recent=[])
        if len(ev["workingCreated"])!=1:raise ValueError("missing_working_extract")
        fav=plain("我一直喜欢拼图。")
        prop,=view.cognition.after_commit(*fav,stream="pc",allowed=True)
        grant=view.cognition.review(prop["proposal"],decision="approve",allowed=True)
        life.set_policy(grant,importance="important",allowed=True)
        plain("扳手放在第四格。")
        out=ask("帮我回顾一下。",queries=["扳手"])
        if set(out["groups"])!={"core","raw","work"}:raise ValueError("incomplete_context")
        answer=view.answer(access,out["answer"]);sync()
        if peer.read(out["answer"],mode="normal")!=answer:raise ValueError("missing_peer_answer")
        view.cognition.revoke_grant(grant,allowed=True);sync()
        if any(s.status(out["answer"],mode="normal")!="invalid" for s in (pc,peer)):
            raise ValueError("stale_approval")
        if peer.read(out["user"],mode="normal")!="帮我回顾一下。":raise ValueError("lost_user_source")
    return {"ok":True,"syntheticReply":answer,"context":out["groups"],"recentTurns":out["recent"],
            "derivedAnswerInvalidatedOnBothNodes":True,"independentUserOriginalRetained":True,"realModels":0,"remoteRequests":0}

if __name__=="__main__":
    import sys
    if len(sys.argv)!=1:raise SystemExit("synthetic only; no database or destination options")
    print(json.dumps(smoke(),ensure_ascii=False))
