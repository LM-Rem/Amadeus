"""Rebuild the offline daily candidate with reviewed local bytes; never fetch, publish, install, or create a credential."""
import io
import json
from pathlib import Path
import zipfile
from tools import build_daily_credential81 as compat,build_web_host_candidate as base,daily_bundle85 as rt

ROOT=base.REPO
D=ROOT/"deploy/daily-service85"
OPS=ROOT/"deploy/daily-service88"
OUT="Amadeus-Daily85-Offline.zip"
BASE_RUNTIME="3a548e5e47a588f884f90206274ecfb85d0b5ad4b6293224aa5d3466823b33e7"
OPS88=("ops88.py","service88.py","cost_floor88.py","RUNBOOK-88.md")
NEW=("ledger85.py","amadeus-daily85-service.conf.example","amadeus-daily85-init.conf.example",
     "provider-policy.example.json","RUNBOOK-85.md")
OLD=("ops79.py","ops60.py","amadeus-daily79.service","amadeus-daily79-init.service",
     "tools/__init__.py","tools/daily_bundle79.py")
PIN="reviewed85.json"


def source(path):
    return base._source_text(base._read(path,base.MAX_MEMBER))


def originals():
    outer=base._read(compat.SOURCE,base.MAX_ZIP)
    if base._sha(outer)!=compat.OUTER:raise ValueError("frozen_79_required")
    inner=compat.package()
    if base._sha(inner)!=BASE_RUNTIME:raise ValueError("frozen_acl_81_required")
    with zipfile.ZipFile(io.BytesIO(inner)) as z:
        files={n:z.read(n) for n in rt.previous.MEMBERS}
    if files[compat.GATE]!=source(ROOT/compat.GATE):raise ValueError("fixed_credential_acl_required")
    with zipfile.ZipFile(io.BytesIO(outer)) as z:
        kit={n:z.read(n) for n in z.namelist() if n in OLD or n.startswith("tools/")}
    return files,kit


def additions():
    files={n:source(ROOT/n) for n in (*rt.ADD,*rt.REVISED)}
    kit={n:source(D/n) for n in NEW}
    kit.update({n:source(OPS/n) for n in OPS88})
    kit["tools/daily_bundle85.py"]=source(ROOT/"tools/daily_bundle85.py")
    return files,kit


def package():
    old,kit=originals();files,new=additions()
    pins=source(D/PIN)
    if json.loads(pins)!={n:base._sha(v) for n,v in {**files,**new}.items()}:
        raise ValueError("unreviewed_current_sources")
    runtime=base._archive(rt.entries({**old,**files}));digest=base._sha(runtime)
    return base._archive({**kit,**new,PIN:pins,rt.BUNDLE:runtime,
                         "runtime.sha256":(digest+"  "+rt.BUNDLE+"\n").encode()}),digest


def build():
    raw,inner=package();sha=base._sha(raw)
    out=ROOT/"build/daily-service85"/sha[:16]/OUT;base._mkdir(out.parent)
    check=out.with_name(OUT+".sha256")
    if out.exists() or check.exists():
        if base._read(out,base.MAX_ZIP)!=raw or base._read(check,512)!=(sha+"  "+OUT+"\n").encode("ascii"):
            raise ValueError("existing_candidate_differs")
    else:base._write_bundle(out,raw,sha)
    return {"zip":str(out),"sha256":sha,"runtimeSha256":inner,"bytes":len(raw)}


if __name__=="__main__":print(json.dumps(build()))
