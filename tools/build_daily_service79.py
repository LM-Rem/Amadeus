"""Assemble offline AMF1 candidate. Reads reviewed local sources only; never connects or installs."""
import io
import json
from pathlib import Path
import zipfile

from tools import build_ecs_unified_service as old, build_web_host_candidate as base, daily_bundle79 as rt

ROOT=base.REPO
DIR=ROOT/"deploy/daily-service"
OUT="Amadeus-Daily79-Offline.zip"
KIT=("ops79.py","service79.py","amadeus-daily79.service","amadeus-daily79-init.service",
     "prepare.sh","RUNBOOK.md","amadeus-daily79-text.conf.example","reviewed-sources.json")
LEGACY={"ops60.py":"deploy/ecs-unified/ops.py",**{"tools/"+n:"tools/"+n for n in old.TOOLS}}


def package(frozen=old.FROZEN):
    raw=base._read(Path(frozen).absolute(),base.MAX_ZIP)
    if base._sha(raw)!=old.PIN: raise ValueError("original_unified56_required")
    pins=json.loads((DIR/"reviewed-sources.json").read_text(encoding="utf-8"))
    if set(pins)!=set(rt.EXTRA)|set(rt.PATCHED)|set(LEGACY.values()): raise ValueError("incomplete_review")
    def checked(path):
        # #85: fixed snapshots of the reviewed #73/#75/#76 members, not the moving working tree.
        src=(ROOT/"tools/frozen_daily79_sources"/(path.replace("/","__")+".txt")
             if path in (*rt.EXTRA,*rt.PATCHED) else ROOT/path)
        b=base._source_text(base._read(src,base.MAX_MEMBER))
        if base._sha(b)!=pins[path]: raise ValueError("review_changed:"+path)
        return b
    with zipfile.ZipFile(io.BytesIO(raw)) as z: files={n:z.read(n) for n in rt.frozen.MEMBERS}
    files.update({n:checked(n) for n in (*rt.EXTRA,*rt.PATCHED)})
    runtime=base._archive(rt.entries(files));sha=base._sha(runtime)
    kit={n:base._source_text(base._read(DIR/n,base.MAX_MEMBER)) for n in KIT}
    kit.update({out:checked(src) for out,src in LEGACY.items()})
    kit.update({"tools/__init__.py":b"# AMF1 code-only kit.\n",
                "tools/daily_bundle79.py":base._source_text(base._read(ROOT/"tools/daily_bundle79.py",base.MAX_MEMBER)),
                "runtime.sha256":(sha+"  "+rt.BUNDLE+"\n").encode("ascii"),rt.BUNDLE:runtime})
    return base._archive(kit),sha


def build():
    raw,inner=package();sha=base._sha(raw);out=ROOT/"build/daily-service79"/sha[:16]/OUT
    base._mkdir(out.parent)
    checksum=out.with_name(out.name+".sha256")
    if out.exists() or checksum.exists():
        # No overwrite/repair, even for a partial older build. Identical independently recomputed bytes are success.
        if base._read(out,base.MAX_ZIP)!=raw or base._read(checksum,512)!=(sha+"  "+OUT+"\n").encode("ascii"):
            raise ValueError("different_existing_candidate")
    else:
        base._write_bundle(out,raw,sha)
    return {"zip":str(out),"sha256":sha,"runtimeSha256":inner,"bytes":len(raw)}


if __name__=="__main__":print(json.dumps(build()))
