"""Isolated source-slot acceptance for native component memory and Memory Lab."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from tools.build_live_update231 import verify
from tools.accept_live_update216 import _PROBE as _PRIOR

_EXTRA=r"""
from research.clients.web_component_dialogue218 import smoke as component_smoke
from research.clients.web_memory_lab225 import Lab
from amadeus.web_component_summary_plan import ComponentSummaryPlanner
from amadeus.web_memory_component_store import ComponentStore
s5=component_smoke()
need(s5["ok"] and s5["derivedAnswerInvalidatedOnBothNodes"] and s5["independentUserOriginalRetained"],"native_component_memory")
need(set(s5["context"])=={"core","raw","work"},"native_component_context")
labroot=scratch/"memory-lab";labroot.mkdir()
lab=Lab(labroot)
try:
    access=LocalAccess("pc",nullcontext)
    lab.ask(access,"扳手在哪？",queries=["扳手"])
    ds=lab.state()
    need(ds["reply"]["state"]=="eligible" and ds["reply"]["trace"],"lab_actual_context")
    lab.withdraw("raw")
    ss=lab.state()
    need(ss["reply"]["state"]!="eligible" and "trace" not in ss["reply"],"lab_trace_withdrawal")
    need((slot/"clients/memory_lab225/index.html").is_file() and (slot/"clients/memory_lab225/lab.js").is_file(),"lab_assets_slot")
finally:lab.close()

component=ComponentStore.initialize(scratch/"component-summary.db",scratch/"component-summary.floor",pair=str(uuid4()),node="cloud")
try:
    u,a=component.append_turn(str(uuid4()),"我不同意修改这个配置。","はい。｜明白。",context=component.freeze((),mode="normal"),mode="normal")
    summary=ComponentSummaryPlanner(component)
    plan=summary.prepare((u,),stream="web",budget=TokenBudget("local-fixture"),allowed=True)
    summary.model_input(plan,allowed=True)
    ref=summary.finish(plan,{"items":[{"slot":0,"category":"decision","quote":"同意修改"}]},allowed=True)
    need(summary.render(ref,allowed=True)["lines"][0]["quote"]=="我不同意修改这个配置。","summary_no_negation_loss")
    component.withdraw(str(uuid4()),"turn",u.operation,mode="normal")
    need(component.status(ref,mode="normal")=="invalid","summary_native_dependency")
finally:component.close()
"""
_ANCHOR="for n,m in sys.modules.copy().items():"
if _PRIOR.count(_ANCHOR)!=1:raise RuntimeError("previous_probe_changed")
_PROBE=_PRIOR.replace(_ANCHOR,_EXTRA+"\n"+_ANCHOR,1).replace(
    "componentGraphPrototype=True)))",
    "componentGraphPrototype=True,componentNativeContext=True,memoryLabTrace=True,extractiveSummaryDependency=True)))")


def accept(path,expected):
    with tempfile.TemporaryDirectory(prefix="amadeus-slot231-") as folder:
        root=Path(folder).resolve();slot=root/"slot";scratch=root/"scratch";scratch.mkdir(mode=0o700)
        verified=verify(path,expected,extract=slot)
        env={k:v for k,v in os.environ.items() if k.upper() in {
            "PATH","PATHEXT","SYSTEMROOT","WINDIR","COMSPEC","PROGRAMFILES","PROGRAMFILES(X86)","NUMBER_OF_PROCESSORS"}}
        env.update({k:str(scratch) for k in ("TMP","TEMP","TMPDIR","HOME","USERPROFILE","LOCALAPPDATA")})
        probe=scratch/"synthetic_probe231.py";probe.write_text(_PROBE,encoding="utf-8")
        run=subprocess.run([sys.executable,"-I","-S","-B","-X","utf8",str(probe),str(slot),str(scratch)],
            cwd=scratch,env=env,capture_output=True,timeout=150,creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
        if run.returncode:
            code=run.stderr.decode(errors="replace").splitlines()[-1:] or ["probe_failed"]
            raise RuntimeError("isolated product candidate: "+code[0][:180])
        return {**verified,**json.loads(run.stdout.decode("utf-8").splitlines()[-1])}


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("zip");p.add_argument("--sha256",required=True)
    args=p.parse_args();print(json.dumps(accept(args.zip,args.sha256),ensure_ascii=False))
if __name__=="__main__":main()