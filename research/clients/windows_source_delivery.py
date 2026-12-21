"""Rebuild the #65 Windows diagnostic preview from just its reviewed source whitelist."""
from argparse import ArgumentParser
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from tools import build_windows_preview as preview
from tools.build_windows_daily_candidate import publish, put
from research.clients.windows_preview_roundtrip import run

ROOT = Path(__file__).resolve().parents[2]
OLD = ROOT / "build/desktop111/dist/Amadeus-0.1.0-preview.111.zip"
OLD_HASH = "f1d61ae6e1ac0bef2893e314818876fbadf31445d006d3bb71ead9597d779f0a"
VERSION = "0.1.0-preview.112"
EXTRA = "amadeus/pipelined_voice.py"
POLICY = "amadeus/windows_release_policy.py"
DIST = ROOT / "build/desktop112/dist"
BUNDLE = f"Amadeus-{VERSION}.zip"
MANAGER = f"Amadeus-Manager-{VERSION}.pyz"
PINS = {BUNDLE: "485c1dcf624586bc69a0f2e345e2a6bc6dcc05d1f75e1d6a709a3b8951ea3d9f",
        MANAGER: "05fd81d0287674183d8b9179e1c887eac3f7369e91a4ec4e633d990f4354fd36"}


def checksum(path):
    return sha256(preview._read_member(path)).hexdigest()


def assert_members(bundle, members, version=VERSION):
    with ZipFile(bundle) as z:
        manifest = json.loads(z.read("manifest.json"))
        rows = manifest["files"]
        if (set(z.namelist()) != members | {"manifest.json"} or len(z.namelist()) != len(members)+1
                or manifest["version"] != version or {x["path"] for x in rows} != members
                or len(rows) != len(members)):
            raise ValueError("Unexpected runtime manifest/ZIP inventory")
        for row in rows:
            data = z.read(row["path"])
            if len(data) != row["size"] or sha256(data).hexdigest() != row["sha256"]:
                raise ValueError("Member digest differs: "+row["path"])
    return len(members)


def snapshot(stage,members,version):
    for name in sorted(members):
        data = preview._read_member(ROOT/name)
        if len(data) > preview.MAX_MEMBER:
            raise ValueError("Source member too large")
        if name == POLICY:
            anchor = b"pictures playback pocket_import"
            if data.count(anchor) != 1:
                raise ValueError("Unexpected staged policy format")
            data = data.replace(anchor, b"pictures pipelined_voice playback pocket_import")
        put(stage/name,data)
    for mode in ([], ["--manager"]):
        subprocess.run([sys.executable, "-I", "-B", "-X", "utf8",
                        str(stage/"tools/build_windows_preview.py"), "--version", version, *mode],
                       cwd=stage, check=True, timeout=90)


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--replay", action="store_true", help="use the pinned pair without rebuilding")
    args = parser.parse_args()
    if checksum(OLD) != OLD_HASH:
        raise ValueError("Frozen .111 input differs")
    with ZipFile(OLD) as z:
        members = {r["path"] for r in json.loads(z.read("manifest.json"))["files"]}
    if len(members) != 97 or EXTRA in members or (not args.replay and members != preview.ALLOWED):
        raise ValueError("Review a separate version for an altered release whitelist")
    members.add(EXTRA)
    distfiles = (DIST/BUNDLE, DIST/MANAGER)
    if not args.replay:
        with TemporaryDirectory(dir=ROOT/"build", prefix=".desktop112-") as temp:
            stage = Path(temp)
            snapshot(stage,members,VERSION)
            fresh = tuple(stage/"build/windows-preview"/p.name for p in distfiles)
            assert_members(fresh[0], members)
            if any(checksum(p) != PINS[p.name] for p in fresh):
                raise ValueError("Current source no longer reproduces .112; choose a new version")
            preview._walk(DIST.parent.parent,True)
            DIST.parent.mkdir(exist_ok=True)
            preview._walk(DIST.parent,True)
            DIST.mkdir(exist_ok=True)
            publish(list(zip(fresh, distfiles, strict=True)))
    if any(checksum(p) != PINS[p.name] for p in distfiles):
        raise ValueError("Frozen diagnostic hash mismatch")
    print(json.dumps({"members":assert_members(distfiles[0], members), "sha256":{p.name:checksum(p) for p in distfiles}}),flush=True)
    print(json.dumps(run(distfiles[1], OLD, distfiles[0], dates=True, private_probe=True)), flush=True)


if __name__ == "__main__":
    main()
