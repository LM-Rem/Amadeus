"""Rebuild the one reviewed, loopback-only #99 candidate. No software installs, provider keys or deployments."""
import argparse
import io
import json
from pathlib import Path
import zipfile
from tools import build_web_host_candidate as base,daily_bundle85 as prev

OUTER="bbc07503d64836d60db04c02d8820ef4e70761a12568493e03c7efc0b6574acc"
INNER="db72bdbf85ca9a8c1db5b4453fae8f1b1b95ddc554d0023f1b7e3a7d39a6d4c6"
BUNDLE="Amadeus-Daily99-Loopback.zip"
ADD={**{"amadeus/"+n+".py":"amadeus/"+n+".py" for n in
    ("web_qwen38_text","web_qwen_audio31","web_successor_pricing","web_successor_loopback","web_successor_voice",
     "web_successor_migrate","web_successor_budget","web_successor_text","web_successor_current","web_turn_reading",
     "web_successor_read99","daily99_snapshot","daily99")},
    **{n:n for n in ("clients/turn95/panel.html","clients/turn95/turn.js","research/clients/web_tls_fixture.py","Amadeus-Daily99.cmd")},
    "README.md":"deploy/successor99/README.md"}
ROOT=Path(__file__).resolve().parents[1]

def frozen():
    outer=base._read(ROOT/"build"/"daily-service85"/OUTER[:16]/"Amadeus-Daily85-Offline.zip",base.MAX_ZIP)
    if base._sha(outer)!=OUTER:raise ValueError("wrong_daily85_base")
    with zipfile.ZipFile(io.BytesIO(outer)) as z:inner=z.read(prev.BUNDLE)
    if base._sha(inner)!=INNER:raise ValueError("wrong_daily85_runtime")
    with zipfile.ZipFile(io.BytesIO(inner)) as z:
        if z.namelist()!=sorted((*prev.MEMBERS,prev.MANIFEST)):raise ValueError("wrong_daily85_members")
        files={n:z.read(n) for n in prev.MEMBERS}
        if prev.entries(files)[prev.MANIFEST]!=z.read(prev.MANIFEST):raise ValueError("wrong_daily85_manifest")
    # Keep the verified shared UI/runtime; do not distribute the old paid service bootstrap/ops as an alternative entry.
    for name in ("amadeus/web_daily_provider85.py","amadeus/web_provider_profile85.py","amadeus/web_provider_ledger85.py"):
        del files[name]
    return files

def assemble():
    basefiles=frozen();pins=json.loads(base._read(ROOT/"deploy/successor99/review99.json",20000))
    if type(pins) is not dict or set(pins)!=set(ADD):raise ValueError("wrong_daily99_contract")
    sources={name:base._source_text(base._read(ROOT/orig,base.MAX_MEMBER)) for name,orig in ADD.items()}
    if {n:base._sha(v) for n,v in sources.items()}!=pins or set(basefiles)&set(sources):raise ValueError("reviewed_source_changed")
    files={**basefiles,**sources,"research/__init__.py":b"","research/clients/__init__.py":b""}
    manifest=base._canonical({"format":"daily99-review-v1","mode":"fresh-loopback-synthetic","liveProvider":False,"canDeploy":False,
        "source85":INNER,"privateMediaIncluded":False,"files":[[n,base._sha(v)] for n,v in sorted(files.items())]})
    return base._archive({**files,"MANIFEST99.json":manifest})

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("--verify-only",action="store_true");a=p.parse_args()
    raw=assemble();digest=base._sha(raw)
    if a.verify_only:print(json.dumps({"sha256":digest,"bytes":len(raw),"written":False}));return
    out=ROOT/"build"/"daily99"/digest[:16]/BUNDLE;base._mkdir(out.parent)
    checksum=out.with_name(out.name+".sha256");line=(digest+"  "+BUNDLE+"\n").encode()
    if out.exists() or checksum.exists():
        if base._read(out,base.MAX_ZIP)!=raw or base._read(checksum,250)!=line:raise ValueError("unexpected_existing_artifact")
    else:base._write_bundle(out,raw,digest)
    print(json.dumps({"zip":str(out),"sha256":digest,"bytes":len(raw),"liveProvider":False}))

if __name__=="__main__":main()
