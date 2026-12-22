"""One compatible runtime slot for ECS79's existing verified operator. No deployment or network."""
import io
import json
from pathlib import Path
import zipfile
from tools import build_web_host_candidate as base, daily_bundle79 as rt

ROOT=base.REPO
OUTER="416f12ae7cab3787590e118fe5032fcc879f16c0bf2084f16cc31b56eef66a51"
RUNTIME="16204f5e4a2f7b61266b0287575626b798031dbf709c855c161f234610abffb8"
GATE="amadeus/web_provider_service.py"
ORIGINAL_GATE="44b2f05785006d3d2b090c839c8bc785c005cc29623caebec44dacf597c3cd92"
SOURCE=ROOT/"build/daily-service79"/OUTER[:16]/"Amadeus-Daily79-Offline.zip"


def once(source,old,new):
    if source.count(old)!=1:raise ValueError("unexpected_gate_shape")
    return source.replace(old,new,1)


def package(path=SOURCE):
    outer=base._read(Path(path).absolute(),base.MAX_ZIP)
    if base._sha(outer)!=OUTER:raise ValueError("expected_reviewed_79_kit")
    with zipfile.ZipFile(io.BytesIO(outer)) as z:runtime=z.read(rt.BUNDLE)
    if base._sha(runtime)!=RUNTIME:raise ValueError("expected_reviewed_79_runtime")
    with zipfile.ZipFile(io.BytesIO(runtime)) as z:files={n:z.read(n) for n in rt.MEMBERS}
    if base._sha(files[GATE])!=ORIGINAL_GATE:raise ValueError("expected_reviewed_gate")
    source=files[GATE].decode()
    guard=base._source_text(base._read(ROOT/"deploy/daily-credential81/credential_guard.py.inc",base.MAX_MEMBER)).decode()
    marker="def protected_dir(value, *, state=False):"
    source=once(source,marker,guard+"\n\n"+marker)
    mark="    info = p.lstat()\n    if (not stat.S_ISDIR(info.st_mode)"
    source=once(source,mark,"    info = p.lstat()\n    if not state and _systemd_dir81(p):\n        return p\n    if (not stat.S_ISDIR(info.st_mode)")
    mark="    s = path.lstat()\n    if (not stat.S_ISREG(s.st_mode)"
    source=once(source,mark,"    s = path.lstat()\n    if credential and _systemd_file81(path, s):\n        return s\n    if (not stat.S_ISREG(s.st_mode)")
    mark="        b = f.read(limit + 1)"
    source=once(source,mark,"        if info.st_mode & 0o077 and not _systemd_file81(source, info, f.fileno()):\n            refuse()\n"+mark)
    mark="    if files == BASE:\n        return None"
    source=once(source,mark,"    if files in (BASE, BASE | EXTRA):\n        for name in files:\n            file_info(creds / name, credential=True)  # metadata/ACL, never Key bytes\n"+mark)
    compile(source,GATE,"exec");files[GATE]=source.encode()
    return base._archive(rt.entries(files))


def build():
    data=package();sha=base._sha(data)
    target=ROOT/"build"/"daily-credential81"/sha[:16]/rt.BUNDLE
    base._mkdir(target.parent)
    check=target.with_name(target.name+".sha256")
    if target.exists() or check.exists():
        if base._read(target,base.MAX_ZIP)!=data or base._read(check,512)!=(sha+"  "+target.name+"\n").encode("ascii"):
            raise ValueError("existing_candidate_differs")
    else:base._write_bundle(target,data,sha)
    rt.check(target,expected=sha)
    return {"zip":str(target),"sha256":sha,"bytes":len(data),"changes":[GATE]}


if __name__=="__main__":print(json.dumps(build()))
