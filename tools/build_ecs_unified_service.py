"""Pin the exact #56 runtime ZIP inside a separate deterministic ECS operations kit."""
import argparse
import json
from pathlib import Path

from tools import build_web_host_candidate as base, build_web_unified as inner

ROOT = base.REPO
PIN = "816106f08da15cbaebafdf31f20252f43295291e11202c1d134aa2890721f3fe"
FROZEN = ROOT / "build" / "web-unified-candidate" / PIN[:16] / inner.BUNDLE
NAME = "Amadeus-Unified-ECS60.zip"
OPS = ROOT / "deploy" / "ecs-unified"
FILES = ("ops.py", "service.py", "prepare.sh", "RUNBOOK.md",
         "amadeus-unified60.service", "amadeus-unified60-init.service")
TOOLS = ("build_web_unified.py", "build_web_host_candidate.py", "check_web_restore.py")


def package(frozen=FROZEN):
    frozen = Path(frozen).absolute()
    inner.check(frozen, expected=PIN)
    data = base._read(frozen, base.MAX_ZIP)
    if base._sha(data) != PIN:
        raise ValueError("frozen_changed")
    sources = {n: base._source_text(base._read(OPS/n, base.MAX_MEMBER)) for n in FILES}
    sources.update({"tools/"+n: base._source_text(base._read(ROOT/"tools"/n,base.MAX_MEMBER)) for n in TOOLS})
    sources["tools/__init__.py"] = b"# Offline ECS60 packaging helpers.\n"
    return base._archive({**sources, inner.BUNDLE: data})


def build(frozen=FROZEN):
    data = package(frozen)
    sha = base._sha(data)
    path = ROOT/"build"/"ecs-unified-service"/sha[:16]/NAME
    base._mkdir(path.parent)
    base._write_bundle(path,data,sha)
    return {"zip":str(path), "sha256":sha, "innerSha256":PIN, "bytes":len(data)}


if __name__ == "__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--frozen", type=Path, default=FROZEN)
    print(json.dumps(build(p.parse_args().frozen)))
