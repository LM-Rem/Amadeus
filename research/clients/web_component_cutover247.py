"""Independent-process synthetic probe only; JSON on stdin, no CLI production path."""
from pathlib import Path
from tempfile import gettempdir
from datetime import datetime
from uuid import uuid4
import json,sys,hashlib,os
from amadeus.web_memory_preflight import inspect_local,TZ
from amadeus.web_component_cutover import CutoverSpec,sign_probe,target_observation,CutoverCoordinator
from amadeus.web_memory_component_store import ComponentStore
from amadeus.web_component_external_witness import ComponentExternalWitness

def _root(p):
    root=Path(p)
    temp=Path(gettempdir()).resolve()
    if (not root.is_absolute() or root.resolve()!=root or temp not in root.parents
        or not (root/"SYNTHETIC_145").is_file()
        or (root/"SYNTHETIC_145").read_text("ascii")!="isolated synthetic data only\n"
        or not (root/"SYNTHETIC247").is_file()):
        raise ValueError("owned_synthetic_cutover_only")
    return root

def _fingerprint(paths):
    h=hashlib.sha256()
    for p in paths:
        if p.resolve()!=p or not p.is_file() or p.stat().st_size>64*1024*1024:raise ValueError("unsafe_synthetic_source")
        with p.open("rb") as f:
            h.update(bytes(p.name,"ascii"));h.update(b"\0")
            for chunk in iter(lambda:f.read(1024*1024),b""):h.update(chunk)
    return h.hexdigest()

def _store(root,node,spec):
    # New separated synthetic copied slots still carry INSPECTION_ONLY in their
    # parent; this code cannot serve them via the persistent production host.
    d=root/"activation-sim"/node
    if not (d.parent/"INSPECTION_ONLY").is_file():raise ValueError("inspection_only_required")
    return ComponentStore(d/"native.db",root/"activation-floors"/node/"floor.db",pair=spec.pair,node=node)

def run(req):
    root=_root(req["root"]);spec=CutoverSpec(**req["spec"]);node=req["role"]
    if node not in ("cloud","pc"):raise ValueError("invalid_synthetic_node")
    if req["action"]=="probe":
        step=req["step"];oldroot=root/"legacy"/node
        qqroot=root/"qq-frozen" if node=="cloud" else None
        report=inspect_local(oldroot,node,qq_root=qqroot,now=datetime.fromisoformat(req["sample"]).astimezone(TZ))
        p=report["pair"];w=p["watermarks"]
        old={"role":node,"lineage":spec.lineage,"fingerprint":_fingerprint([oldroot/(node+".db"),oldroot/(node+".db.sync.sqlite3")]),
             "frozen":True,"head":w["head"],"received":w["received"],"confirmed":w["confirmed"],
             "events":p["events"]["total"],"metadata_ok":p["metadata_complete"] and not p["blockers"]}
        qq=None;target=None
        if node=="cloud":
            q=report["qq"]
            if any(x["status"]!="observed" for x in q.values()):raise ValueError("synthetic_qq_unavailable")
            qq={"fingerprint":_fingerprint([qqroot/n for n in ("qq_inbox.sqlite3","qq_dialogue.sqlite3","qq_proactive.sqlite3","qq_cloud_daily.sqlite3")]),
                "day":report["sampled_day"],"cap":q["daily_cloud"]["cap"],"used":q["daily_cloud"]["used_today"],
                "attempted":q["proactive"]["attempted_today"],"inbox":q["inbox"]["counts"],
                "receipt":q["dialogue"]["counts"],"outbox":q["proactive"]["counts"]}
        if step in ("F1","F2","F3_CHECK"):
            s=_store(root,node,spec)
            try:target=target_observation(s)
            finally:s.close()
        return sign_probe(spec,node,step,old=old,target=target,qq=qq,key=bytes.fromhex(req["key"]),challenge=req.get("challenge"))
    if req["action"] in ("start","write","write_crash"):
        keys={r:bytes.fromhex(v) for r,v in req["keys"].items()}
        coord=CutoverCoordinator(root/"coord"/"state.db",root/"coord-floor"/"state.db",keys=keys)
        s=_store(root,node,spec)
        witness=ComponentExternalWitness(root/"external247"/"component.db",spec.pair)
        try:
            result=coord.admit_new(s,witness,node,req["token"])
            if req["action"] in ("write","write_crash"):
                # Exercise only a clearly synthetic durable new write. No model,
                # network or real host. Advance external witness before reporting.
                u,a=s.append_turn(str(uuid4()),"synthetic cutover post-commit","はい。｜合成回答。",context=s.freeze([],mode="normal"),mode="normal")
                witness.assess(s,advance=True)
                if req["action"]=="write_crash":os._exit(77) # deliberate synthetic process death, new write already durable
                result=coord.admit_new(s,witness,node,req["token"])
                return {"status":result,"new_op":u.operation}
            return {"status":result}
        finally:s.close()
    raise ValueError("invalid_synthetic_action")

if __name__=="__main__":
    if len(sys.argv)!=1:raise SystemExit("stdin synthetic request only")
    try:print(json.dumps(run(json.load(sys.stdin)),ensure_ascii=True,separators=(",",":")))
    except Exception as e:
        # Fixed failure code only. Parent never receives raw paths/SQL/content.
        code=str(e)
        if not code.isascii() or not code.replace("_","").isalnum() or len(code)>100:code="synthetic_probe_failed"
        print(json.dumps({"error":code}));raise SystemExit(1)
