"""Explicit local-only memory quality acceptance. Default uses a deterministic fixture.

Real path: --model <already resident local model> --allow-real-local-model.
No real account/data, no loading/pull, no cloud, no paid API, no automatic retry.
"""
from contextlib import ExitStack,nullcontext
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic,time_ns
from uuid import uuid4
import argparse
import json

from amadeus.web_amf2_runtime import LoopbackModel,LocalAccess
from amadeus.web_amf2_planner import AMF2LocalPlanner
from amadeus.web_pc_bridge import LocalPCExecutor
from amadeus.web_component_resident_planner import ResidentPlannerExecutor
from amadeus.web_memory_component_store import ComponentStore,_new_add
from amadeus.web_memory_component_index import ComponentMemoryIndex
from amadeus.web_component_lifetime import ComponentLifetime
from amadeus.web_component_evidence_reply import ComponentEvidenceReply
from amadeus.web_memory_window import TokenBudget,local_counter
from amadeus.web_memory_plan import local_model

MARK="ZK-427"
SOURCE="以前那个蓝色提示灯的识别编号是 ZK-427。"
CASES=(
    ("direct","以前蓝色提示灯的识别编号是什么？",("提示灯",),True,False),
    ("paraphrase","还记得夜里的那个指示设备的代码吗？",(),True,False),
    ("japanese","青いランプの識別番号を覚えてる？",(),True,False),
    ("no_evidence","备用房门钥匙放在哪里？",(),False,False),
    ("withdrawn","以前蓝色提示灯的识别编号是什么？",("提示灯",),False,True),
)


class Fixture:
    model="synthetic-236"
    def __init__(self):self.context=None;self.attempts=0
    def ready(self):return True
    def generate(self,ctx,prompt,cancel):
        self.attempts+=1;self.context=ctx
        actual=ctx.system_prompt+"\n"+"\n".join(m["content"] for m in ctx.history_messages)
        return "ZK-427 だよ。｜是 ZK-427。" if MARK in actual else "確認できない。｜我现在没有足够记录。"


class CaptureLocal(LoopbackModel):
    def __init__(self,model):
        super().__init__(model);self.context=None;self.attempts=0;self.reported={}
        original=self._backend._call
        def measured(route,data,**kwargs):
            doc=original(route,data,**kwargs)
            if route=="/api/chat" and isinstance(doc,dict):
                self.reported={k:doc[k] for k in ("prompt_eval_count","eval_count","total_duration","prompt_eval_duration","eval_duration","load_duration")
                               if type(doc.get(k)) is int and doc[k]>=0}
            return doc
        self._backend._call=measured
    def generate(self,ctx,prompt,cancel,*,history_ticket=None):
        self.attempts+=1;self.context=ctx;self.reported={}
        return super().generate(ctx,prompt,cancel,history_ticket=history_ticket)


class PlannerFixture(LocalPCExecutor):
    def __init__(self):self.calls=0
    def catalog(self):
        return {"online":True,"node_name":"synthetic","memory_plan_ready":True,
                "llm_models":["synthetic-236"],"memory_plan_models":["synthetic-236"]}
    def run_memory_plan(self,model,prompt,cancel):
        self.calls+=1
        return {"queries":["提示灯"] if any(x in prompt for x in ("指示设备","ランプ")) else [],"remember":None}


class CountedLocalPlanner(ResidentPlannerExecutor):
    def __init__(self,model):
        # Use the same exact resident GGUF adapter now provided to daily hosts;
        # no legacy cached catalog or broader device discovery during acceptance.
        super().__init__(LoopbackModel(model));self.calls=0
    def run_memory_plan(self,model,prompt,cancel):
        if self.calls>=3:
            from amadeus.web_memory_plan import empty
            return empty()
        self.calls+=1
        return super().run_memory_plan(model,prompt,cancel)


def _old_source(store):
    # Controlled synthetic timestamp 375 days ago, without manipulating the real
    # clock or accepting time from a model. Both native components are admitted
    # in one transaction in this newly initialized owned fixture.
    recorded=time_ns()//1_000_000-375*86400000
    op=str(uuid4())
    with store._tx(True) as (db,m):
        u,e=_new_add(store.pair,store.node,m["head"]+1,"user",op,SOURCE,recorded_ms=recorded)
        store._admit(db,m,e)
        a,e=_new_add(store.pair,store.node,m["head"]+1,"assistant",op,"はい。｜合成记录。",(u,),recorded_ms=recorded)
        store._admit(db,m,e);store._bump(db,m)
    return u


def run(*,real_model=None):
    # No network discovery at all in synthetic default. Real path only checks the specified
    # already resident model and uses the same fresh weight ticket as normal local reply.
    if real_model is not None and not local_model(real_model):raise ValueError("local_model_required")
    model=CaptureLocal(real_model) if real_model else Fixture()
    if real_model and not model.ready():return {"ok":False,"reason":"resident_local_model_required","realModelCalls":0}
    plan_executor=CountedLocalPlanner(real_model) if real_model else PlannerFixture()
    output=[]
    with TemporaryDirectory(prefix="amadeus-local-accept236-") as tmp:
        root=Path(tmp).resolve()
        for name,prompt,queries,expect,withdrawn in CASES:
            case=root/name;case.mkdir()
            with ExitStack() as stack:
                store=ComponentStore.initialize(case/"components.db",case/"floor.db",pair=str(uuid4()),node="pc")
                stack.callback(store.close)
                ix=ComponentMemoryIndex.initialize(case/"index.db",store);stack.callback(ix.close)
                source=_old_source(store)
                for n in range(28):
                    store.append_turn(str(uuid4()),"独立合成观察 "+str(n),"はい。｜合成。",context=store.freeze((),mode="normal"),mode="normal")
                if withdrawn:
                    store.withdraw(str(uuid4()),"turn",source.operation,mode="normal")
                planner=AMF2LocalPlanner(plan_executor,model.model,enabled=True)
                budget=TokenBudget(model.model,count_tokens=local_counter(model.model,model))
                r=ComponentEvidenceReply(store,model,enabled=True,index=ix,lifetime=ComponentLifetime(store),planner=planner,budget=budget)
                access=LocalAccess("pc",nullcontext)
                model.context=None;t0=monotonic()
                try:
                    receipt=r.generate(access,op_id=str(uuid4()),prompt=prompt,queries=queries)
                    answer=r.answer(access,receipt["answer"])
                except Exception as exc:
                    # Do not retry, switch model/cloud, or mark an error as successful abstention.
                    output.append({"case":name,"expected_source":expect,"status":"failed",
                                   "error_type":type(exc).__name__,"elapsed_ms":round((monotonic()-t0)*1000,1)})
                    continue
                elapsed=round((monotonic()-t0)*1000,1)
                ctx=model.context
                actual=[{"role":"system","content":ctx.system_prompt},*ctx.history_messages,{"role":"user","content":prompt}]
                prompt_text="\n".join(x["content"] for x in actual)
                parent=source in store.describe(receipt["answer"],mode="normal").parents
                marker_input=MARK in prompt_text
                marker_answer=MARK in answer
                abstain=("没有足够" in answer or "不知道" in answer or "查不到" in answer or
                         "確認でき" in answer or "分から" in answer or "記録がない" in answer)
                status="grounded_marker" if expect and marker_answer and parent and marker_input else (
                        "no_source_correct_abstention" if not expect and not marker_answer and not marker_input and not parent and abstain
                        else "manual_review")
                output.append({"case":name,"status":status,"expected_source":expect,
                               "source_in_actual_prompt":parent and marker_input,"marker_in_answer":marker_answer,
                               "answer":answer,"elapsed_ms":elapsed,"input_tokens":budget.context_limit-budget.output_reserve-budget.headroom(actual),
                               "token_mode":budget.mode,"recent":receipt["recent"],"ragPartial":receipt["ragPartial"],
                               "ollama_reported":getattr(model,"reported",{})})
    return {"ok":all(x["status"] in ("grounded_marker","no_source_correct_abstention") for x in output),
            "synthetic_model":real_model is None,"max_answer_attempts":len(CASES),
            "max_local_planner_attempts":3,"localAnswerAttempts":model.attempts,"localPlannerAttempts":plan_executor.calls,
            "realModelCalls":None if real_model else 0,"sourceAgeDays":375,"remoteProviderCalls":0,"results":output,
            "note":"marker-based synthetic scenario checks, not general model accuracy; inspect any manual_review or failure separately"}


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--model")
    p.add_argument("--allow-real-local-model",action="store_true")
    a=p.parse_args()
    if a.allow_real_local_model!=(a.model is not None):
        p.error("both --model and --allow-real-local-model required for real local inference")
    r=run(real_model=a.model)
    print(json.dumps(r,ensure_ascii=False,indent=2))
    return 0 if r["ok"] else 1


if __name__=="__main__":raise SystemExit(main())
