"""Strict isolated #216 product slot: old daily/admin paths plus lifetime-memory mechanisms."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

from tools.build_live_update216 import verify
from tools.accept_live_update209 import _PROBE as _PRIOR

_MEMORY=r"""
from contextlib import nullcontext
from amadeus.web_memory_window import TokenBudget, select
from amadeus.web_memory_incremental_index import AMF2IncrementalIndex
from amadeus.web_amf2_runtime import AMF2LocalRuntime, LocalAccess
from amadeus.web_lifetime_cognition import LifetimeCognition
from amadeus.web_memory_source_graph import ComponentGraph, Source
from amadeus.web_amf2_planner import AMF2LocalPlanner
from amadeus.web_pc_bridge import LocalPCExecutor
from threading import Event

budget=TokenBudget("local-fixture",count_tokens=lambda s:len(s),context_limit=4096)
history,cost=select([("合成问","はい。","好。")]*15,system="系统",prompt="回顾",budget=budget)
need(len(history)>12 and cost>0,"dynamic_recent_window")
memory_slot=scratch/"lifetime-memory216"
mem=web_chat_withdrawal.init_candidate(memory_slot,"cloud")

class MemoryModel:
    model="local-fixture"
    def __init__(self):self.inputs=[]
    def ready(self):return True
    def generate(self,ctx,prompt,cancel):
        self.inputs.append(ctx)
        return "四段目です。｜在第四格。" if "第四格" in ctx.system_prompt else "はい。｜合成回复。"

class Planner(LocalPCExecutor):
    def __init__(self):self.calls=0
    def catalog(self):
        return {"online":True,"node_name":"fixture","memory_plan_ready":True,
                "llm_models":["local-fixture"],"memory_plan_models":["local-fixture"]}
    def run_memory_plan(self,model,prompt,cancel):
        self.calls+=1
        return {"queries":["云纹扳手"],"remember":None}

try:
    source=str(uuid4());phrase="云纹扳手在第四格。"
    mem.finish(mem.prepare(phrase,max_turns=0,max_agenda=0),source,"はい。｜合成源。")
    for i in range(34):
        mem.finish(mem.prepare("独立近况 "+str(i),max_turns=0,max_agenda=0),str(uuid4()),"はい。｜合成近况。")
    idx=AMF2IncrementalIndex(mem)
    idx.rebuild(mode="normal")
    life_path=memory_slot/"cognition.sqlite3"
    LifetimeCognition.initialize(life_path,mem)
    life=LifetimeCognition(life_path,mem)
    claim=life.propose(source,{"category":"fact","quote":phrase},allowed=True)
    life.review(claim["id"],expected_rev=claim["rev"],decision="approve",allowed=True)
    need(life.recall("云纹扳手",purpose="explicit",allowed=True)["hits"][0]["quote"]==phrase,"cognition_old_fact")
    need(life.recall("早安",purpose="proactive",allowed=True,proactive_allowed=True)["abstain"],"cognition_no_unsolicited_detail")
    backend=MemoryModel();runtime=AMF2LocalRuntime(mem,backend,index=idx)
    access=LocalAccess("web",nullcontext)
    child=str(uuid4())
    result=runtime.chat(access,op_id=child,prompt="回忆位置",queries=["云纹扳手"])
    need("第四格" in runtime.answer(access,child),"long_source_input_actual_reply")
    need(source in backend.inputs[-1].input_turns,"long_source_input_actual_dependency")
    # Next ordinary write only extends the derived cursor; withdrawal invalidates all.
    idx.refresh(mode="normal")
    need(idx.stats()["lastDeltaRows"]==1,"index_append_only")
    runtime.withdraw(access,str(uuid4()),source)
    need(life.recall("云纹扳手",purpose="explicit",allowed=True)["abstain"],"cognition_withdrawn")
    try:
        runtime.answer(access,child)
    except ValueError:pass
    else:raise RuntimeError("derived_answer_not_withdrawn")
    ex=Planner();plan=AMF2LocalPlanner(ex,"local-fixture",enabled=True)
    opid=str(uuid4());cancel=Event()
    need(plan.plan("记得在哪吗？",cancel,allowed=lambda:True,op_id=opid)["queries"]==["云纹扳手"],"local_planner")
    need(plan.valid_plan(opid,allowed=lambda:True,cancel=cancel),"planner_lease")
    plan.configure(False)
    need(not plan.valid_plan(opid,allowed=lambda:True,cancel=cancel),"planner_revoke")
finally:
    mem.stop()
    if "idx" in locals():idx.clear()

graph=ComponentGraph();prior=None
for i in range(100):
    opid=str(uuid4());u=Source("user",opid);a=Source("assistant",opid)
    graph.add(u);graph.add(a,(u,) if prior is None else (u,prior))
    if i==0:first=u
    prior=a
need(graph.stats()["eligible"]==200,"direct_graph_long_chain")
graph.withdraw_turn(first.operation)
need(graph.status(prior)=="dependent_invalid" and graph.stats()["eligible"]==99,"direct_graph_reverse_revoke")
"""
_ANCHOR="for n,m in sys.modules.copy().items():"
if _PRIOR.count(_ANCHOR)!=1:raise RuntimeError("previous_probe_changed")
_PROBE=_PRIOR.replace(_ANCHOR,_MEMORY+"\n"+_ANCHOR,1).replace(
    "adminSettingsSidebar=True)))",
    "adminSettingsSidebar=True,lifetimeTokenWindow=True,incrementalSourceIndex=True,amf2LocalMemory=True,cognitionWithdrawal=True,plannerLease=True,componentGraphPrototype=True)))")


def accept(path,expected):
    with tempfile.TemporaryDirectory(prefix="amadeus-slot216-") as folder:
        root=Path(folder).resolve();slot=root/"slot";scratch=root/"scratch";scratch.mkdir(mode=0o700)
        verified=verify(path,expected,extract=slot)
        env={k:v for k,v in os.environ.items() if k.upper() in {
            "PATH","PATHEXT","SYSTEMROOT","WINDIR","COMSPEC","PROGRAMFILES","PROGRAMFILES(X86)","NUMBER_OF_PROCESSORS"}}
        env.update({k:str(scratch) for k in ("TMP","TEMP","TMPDIR","HOME","USERPROFILE","LOCALAPPDATA")})
        probe=scratch/"synthetic_probe216.py";probe.write_text(_PROBE,encoding="utf-8")
        run=subprocess.run([sys.executable,"-I","-S","-B","-X","utf8",str(probe),str(slot),str(scratch)],
            cwd=scratch,env=env,capture_output=True,timeout=120,creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
        if run.returncode:
            code=run.stderr.decode(errors="replace").splitlines()[-1:] or ["probe_failed"]
            raise RuntimeError("isolated product candidate: "+code[0][:180])
        return {**verified,**json.loads(run.stdout.decode("utf-8").splitlines()[-1])}


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("zip");p.add_argument("--sha256",required=True)
    args=p.parse_args();print(json.dumps(accept(args.zip,args.sha256),ensure_ascii=False))
if __name__=="__main__":main()