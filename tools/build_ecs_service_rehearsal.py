"""Package the unchanged, pinned #31 ZIP plus the ECS45 loopback operations kit."""
import argparse
import hashlib
import io
import json
from pathlib import Path
import stat
import zipfile

if __package__:
    from . import build_web_host_candidate as inner
else:
    import build_web_host_candidate as inner

ROOT = Path(__file__).resolve().parents[1]
OPS = ROOT / "deploy" / "ecs-service-rehearsal"
FROZEN_SHA = "16459ab019ceee6ec77906dfab3c32eeffa742a7d6d90db02b06855b47acd714"
FROZEN = ROOT / "build" / "web-host-candidate" / "3a653a65d82e85bd" / inner.BUNDLE_NAME
NAME = "Amadeus-ECS-Service-Rehearsal.zip"
SOURCES = {n: OPS/n for n in ("service.py", "prepare.sh", "backup.sh", "probe.py", "amadeus-ecs45.service", "RUNBOOK.md")}
SOURCES.update({n: ROOT/"tools"/n for n in ("build_web_host_candidate.py", "check_web_restore.py")})


def package(frozen):
    data = inner._read(Path(frozen).absolute(), inner.MAX_ZIP)
    if hashlib.sha256(data).hexdigest() != FROZEN_SHA:
        raise ValueError("not the frozen #31 candidate")
    inner._preflight(data)
    parts = {inner.BUNDLE_NAME: data}
    for name, path in SOURCES.items():
        parts[name] = inner._source_text(inner._read(path, inner.MAX_MEMBER))
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_STORED) as archive:
        for name, body in sorted(parts.items()):
            entry = zipfile.ZipInfo(name, (1980, 1, 1, 0, 0, 0))
            entry.create_system = 3
            entry.external_attr = (stat.S_IFREG | 0o644) << 16
            archive.writestr(entry, body)
    return buf.getvalue()


def build(frozen=FROZEN):
    data = package(frozen)
    digest = hashlib.sha256(data).hexdigest()
    dest = ROOT/"build"/"ecs-service-rehearsal"/digest[:16]/NAME
    dest.parent.mkdir(parents=True, exist_ok=True)
    inner._parents(dest)
    try:
        with dest.open("xb") as handle:
            handle.write(data)
    except FileExistsError:
        if inner._read(dest, inner.MAX_ZIP) != data:
            raise ValueError("refusing to replace existing output")
    return {"file": str(dest), "bytes": len(data), "sha256": digest, "innerSha256": FROZEN_SHA}


if __name__ == "__main__":
    opts = argparse.ArgumentParser(description=__doc__)
    opts.add_argument("--frozen", type=Path, default=FROZEN)
    print(json.dumps(build(opts.parse_args().frozen), sort_keys=True))
