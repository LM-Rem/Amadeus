"""Deterministic capacity workload; no user DB, real model, network or migration.

Default builds a modest actual native s5 workload and a larger simple ledger,
not another 100k-event stress test. Projection uses measured deltas.
"""
import argparse
from contextlib import ExitStack
import json
from pathlib import Path
import random
from tempfile import TemporaryDirectory
from time import perf_counter
from uuid import uuid4

from amadeus.web_amf2_runtime import LocalAccess
from amadeus.web_component_capacity import ComponentCapacityReport
from amadeus.web_component_evidence_reply import ComponentEvidenceReply
from amadeus.web_component_lifetime import ComponentLifetime
from amadeus.web_memory_component_index import ComponentMemoryIndex
from amadeus.web_memory_component_store import ComponentStore
from amadeus.web_memory_window import TokenBudget
from contextlib import nullcontext


MODE="normal"
SEED=234
ACK="そうね。｜好的。"


def uid():return str(uuid4())


class FixtureAnswer:
    model="synthetic-capacity-234"
    def ready(self):return True
    def generate(self,ctx,prompt,cancel):
        if cancel.is_set():raise ValueError("cancelled")
        return ACK


def measured(root,*,units,rich,seed):
    rng=random.Random(seed)
    with ExitStack() as stack:
        root.mkdir(0o700)
        st=ComponentStore.initialize(root/"memory.db",root/"floor.db",pair=uid(),node="pc")
        stack.callback(st.close)
        idx=ComponentMemoryIndex.initialize(root/"index.db",st)
        stack.callback(idx.close)
        report=ComponentCapacityReport(st,idx)
        subjects={}
        proposals=0;agenda=0;withdrawals=0
        if rich:
            life=ComponentLifetime(st)
            runtime=ComponentEvidenceReply(st,FixtureAnswer(),enabled=True,index=idx,lifetime=life,budget=TokenBudget())
            stack.callback(runtime.clear)
        user_refs=[]

        def execute(n):
            nonlocal proposals,agenda,withdrawals
            if rich:
                # Real ordinary runtime, not a forged SQL projection. Periodic
                # task decisions move out of its actual selected window; explicit
                # user preferences become reviewed grants and follow-up policies.
                if n%17==0:
                    prompt=f"我一直喜欢合成主题{n}。"
                elif n%9==0:
                    prompt=f"下一步：保留合成校准记录{n}。"
                else:
                    a=rng.choice(("观测记录","测试笔记","线路检查","绘图参照","拼图编号"))
                    prompt=f"今天检查{a}{n}，测试编号{rng.randrange(10000,99999)}。"+"这是普通合成内容。"*rng.randrange(2,10)
                access=LocalAccess("pc" if n%3 else "qq",nullcontext)
                queries=["校准记录"] if n%11==0 else []
                out=runtime.generate(access,op_id=uid(),prompt=prompt,queries=queries)
                user_refs.append(out["user"])
                if n%17==0:
                    # Runtime handles postcommit extraction; idempotent re-read
                    # returns only its already genuine proposal.
                    hints=runtime.cognition.after_commit(out["user"],out["answer"],stream=access.channel,allowed=True)
                    for x in hints:
                        if (ref:=x.get("proposal")) is not None:
                            grant=runtime.cognition.review(ref,decision="approve",allowed=True)
                            life.set_policy(grant,importance="normal",proactive=False,allowed=True)
                            proposals+=1
                            break
                if n%12==0:
                    subject=subjects.setdefault(n//24,uid())
                    st.append_agenda(subject,uid(),f"合成观测窗口{n//24}日程：2031-04-{(n%24)+1:02d}",mode=MODE)
                    agenda+=1
                if n%29==0 and len(user_refs)>3:
                    ref=user_refs[-4]
                    if st.status(ref,mode=MODE)=="eligible":
                        st.withdraw(uid(),"turn",ref.operation,mode=MODE);withdrawals+=1
            else:
                previous=user_refs[-1] if user_refs else None
                u,_=st.append_turn(uid(),f"合成独立输入 {n}，编号 {rng.randrange(100000,999999)}。",
                    ACK,context=st.freeze([previous] if previous else [],mode=MODE),mode=MODE)
                user_refs.append(u)
        warm=16 if rich else 64
        for n in range(warm):execute(n)
        idx.refresh(mode=MODE)
        initial=report.capture(mode=MODE,allowed=True)
        init_counts=(proposals,agenda,withdrawals)
        started=perf_counter()
        for n in range(warm,warm+units):execute(n)
        idx.refresh(mode=MODE)
        elapsed=perf_counter()-started
        final=report.capture(mode=MODE,allowed=True)
        profile=report.growth(initial,final,units=units)
        result=report.report(mode=MODE,allowed=True,observation=final,profile=profile,daily_units=(25,50,100,200))
        result.update(workload="ordinary-runtime-plus-review-window-agenda" if rich else "two-component-native",
                      seed=seed,warmupUnits=warm,measuredUnits=units,elapsedSeconds=round(elapsed,3),
                      approvedClaims=proposals-init_counts[0],agendaVersions=agenda-init_counts[1],
                      withdrawals=withdrawals-init_counts[2],networkCalls=0,realModels=0,
                      caveat="Synthetic short-text workload; actual natural-language index terms, attachments, review, sync, prompt selection and future schema alter rates.")
        return result


def run(turns=96,bulk_turns=1000,seed=SEED):
    if not (type(turns) is type(bulk_turns) is type(seed) is int and 24<=turns<=240 and
            128<=bulk_turns<=2000 and 0<=seed<2**31):
        raise ValueError("capacity_fixture_bounds")
    with TemporaryDirectory(prefix="amadeus-capacity234-bench-") as tmp:
        p=Path(tmp).resolve()
        results=[measured(p/"rich",units=turns,rich=True,seed=seed),
                 measured(p/"bulk",units=bulk_turns,rich=False,seed=seed)]
        try:
            import resource
            import sys
            raw=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
            peak=int(raw if sys.platform=="darwin" else raw*1024)
        except ImportError:peak=None
        return {"syntheticOnly":True,"processPeakRssBytes":peak,
                "processPeakRssScope":"fixture process only, not production ECS","cases":results}


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--turns",type=int,default=96)
    p.add_argument("--bulk-turns",type=int,default=1000)
    p.add_argument("--seed",type=int,default=SEED)
    a=p.parse_args()
    print(json.dumps(run(a.turns,a.bulk_turns,a.seed),ensure_ascii=False,separators=(",",":")))
