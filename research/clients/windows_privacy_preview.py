"""Build and offline-test one Windows .115 privacy trial from five reviewed deltas."""
from argparse import ArgumentParser
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from research.clients.windows_source_delivery import ROOT, assert_members, checksum, snapshot
from research.clients.windows_preview_roundtrip import run
from research.clients.windows_unified_followup import (
    OUTER as PRIOR, OUTER_PIN as PRIOR_PIN, BUNDLE as PRIOR_BUNDLE, MANAGER as PRIOR_MANAGER,
)
from tools import build_windows_preview as preview
from tools.build_windows_daily_candidate import publish, put

VERSION = "0.1.0-preview.115"
BUNDLE = f"Amadeus-{VERSION}.zip"
MANAGER = f"Amadeus-Manager-{VERSION}.pyz"
OUTER = ROOT/"build/windows-privacy-preview"/f"Amadeus-Windows-Privacy-{VERSION}.zip"
PIN = "f838fbf53b02181e7dd000cb47d78292f11f6af283581682d7d83479e589f68c"
REVIEWED = {
    "amadeus/desktop.py": "edcfabe138cf54f1cefa60ad626e6d0d32ae898fbf413e4b89cf471d9306b3a0",
    "amadeus/pictures.py": "bb48095d869d51afa7e6930ae3dc5505c3730f69c044a98e6642597a85aac593",
    "amadeus/session.py": "af370c1a9b219ac2b497ed351a1a3cc31c7ffe944e2a7139d15ca083411ad1b1",
    "amadeus/work_sidebar.py": "8009d67b1675db3d41cceb9b266e0909384b7e1da2f434b6790851df66254fef",
    "doc/P1使用手册.md": "937d96f985549040b863cea7689f6e9a4bd55dfc7641d728773c9aae67d5286d",
}
CHECKS = {"picture_crop":4,"work_copy_cancel":3,"diary_receipts":4}
GUIDE = f"""# Amadeus Windows 隐私保护试用 .115

此独立预览不改默认入口、不覆盖旧包，不包含模型、角色资源、测试照或你的资料。仅从可信来源取得并核对另行提供的外部 SHA-256。

普通本机选文件后可裁剪，再确认只提交和保存预览选区；原图不变。取消不会提交。Esc 或进入私密后，已撤销的工作草稿复制与迟到日记结果不会补写或弹回。

解压到空目录。在 PowerShell 用已有 Python/Tk；不要把普通应用数据目录设为试用根。若已有 .114 独立安装，可明确选原来那个试用根以便回退，两个版本仍使用各自独立档案。

```powershell
$trial = Join-Path $env:LOCALAPPDATA 'AmadeusPrivacyTrial-115'
$manager = './{MANAGER}'
py -3 -I -B -X utf8 $manager --root $trial verify ./{BUNDLE}
py -3 -I -B -X utf8 $manager --root $trial install ./{BUNDLE}
py -3 -I -B -X utf8 $manager --root $trial activate {VERSION}
py -3 -I -B -X utf8 $manager --root $trial launch smoke
```

合成自检不会联机、启用真实模型或接触真实输入。真实使用另按包内文档准备 Gemma、已有模型仓和本机素材。没有自动迁移。仅在旧版已安装且核对无误时，关闭窗口后可显式切回 `0.1.0-preview.114`。
"""
FIXTURE = """
import json, sys, tkinter, unittest
from pathlib import Path
from unittest.mock import patch

def deny(*args, **kwargs):
    raise AssertionError("attempt to use actual clipboard")
def guard(event,args):
    if event in ("socket.bind","socket.connect","subprocess.Popen","os.startfile"):
        raise AssertionError("installed smoke must be strictly offline")
    if event=="import" and args[0].split(".")[0] in ("sounddevice","supertonic","onnxruntime","torch","sherpa_onnx"):
        raise AssertionError("installed smoke cannot open a real device or model")
sys.addaudithook(guard)
sys.path[:0]=[str(Path.cwd()),sys.argv[1]]
import amadeus
assert Path(amadeus.__file__).resolve().parent.parent==Path.cwd()
# The Work fixture provides its own instance-level replacement. Unintended
# calls from any other window are rejected at the Tk clipboard API.
with (patch.object(tkinter.Misc,"clipboard_get",side_effect=deny),
      patch.object(tkinter.Misc,"clipboard_clear",side_effect=deny),
      patch.object(tkinter.Misc,"clipboard_append",side_effect=deny)):
    result=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromName(sys.argv[2]))
if not result.wasSuccessful() or result.skipped:
    raise SystemExit(1)
print(json.dumps({"checks":result.testsRun}))
"""


def prior():
    if checksum(PRIOR)!=PRIOR_PIN:
        raise ValueError("frozen .114 outer archive differs")
    with ZipFile(PRIOR) as outer:
        old=outer.read(PRIOR_BUNDLE)
        manager=outer.read(PRIOR_MANAGER)
    with ZipFile(BytesIO(old)) as z:
        base={r["path"]:r["sha256"] for r in json.loads(z.read("manifest.json"))["files"]}
    if len(base)!=98:
        raise ValueError("frozen release inventory differs")
    return old,manager,base


def review(bundle,base):
    assert_members(bundle,set(base),VERSION)
    with ZipFile(bundle) as z:
        actual={n:sha256(z.read(n)).hexdigest() for n in base}
    delta={n for n in base if actual[n]!=base[n]}
    if delta!=set(REVIEWED) or any(actual[n]!=h for n,h in REVIEWED.items()):
        raise ValueError(f"publication halted: unreviewed changes {sorted(delta)}")


def installed_suite(execute,installed,env,case):
    folder=case/"fixture"
    put(folder/"tests/__init__.py",b"")
    outcome={}
    for scope,count in CHECKS.items():
        entry=f"tests/test_{scope}.py"
        put(folder/entry,preview._read_member(ROOT/entry))
        result=execute([sys.executable,"-I","-B","-X","utf8","-c",FIXTURE,str(folder),f"tests.test_{scope}"],
                       installed,env)
        actual=json.loads(result.splitlines()[-1])["checks"]
        if actual!=count:
            raise ValueError(f"unexpected check count in {scope}")
        outcome[scope]=actual
    return outcome


def proof(artifact,unpack,old,old_manager,base):
    if PIN and checksum(artifact)!=PIN:
        raise ValueError("frozen outer hash differs")
    with ZipFile(artifact) as z:
        payloads={BUNDLE,MANAGER,"README.md"}
        if set(z.namelist())!=payloads|{"SHA256SUMS.json"} or len(z.namelist())!=4:
            raise ValueError("publication inventory differs")
        sums=json.loads(z.read("SHA256SUMS.json"))
        if set(sums)!=payloads:
            raise ValueError("publication digest inventory differs")
        for name,h in sums.items():
            raw=z.read(name)
            if sha256(raw).hexdigest()!=h or (name==MANAGER and raw!=old_manager):
                raise ValueError("payload digest or matching unchanged manager differs")
            put(unpack/name,raw)
    review(unpack/BUNDLE,base)
    put(unpack/PRIOR_BUNDLE,old)
    print(json.dumps({"outer_sha256":checksum(artifact),"members":len(base),"changes":len(REVIEWED),"sums":sums}),flush=True)
    verified=run(unpack/MANAGER,unpack/PRIOR_BUNDLE,unpack/BUNDLE,private_probe=True,installed_check=installed_suite)
    print(json.dumps(verified),flush=True)


def main():
    parser=ArgumentParser(description=__doc__)
    parser.add_argument("--replay",action="store_true")
    args=parser.parse_args()
    old,old_manager,base=prior()
    with TemporaryDirectory(dir=ROOT/"build",prefix=".windows-privacy115-") as scratch:
        stage=Path(scratch)
        if args.replay:
            if not PIN:
                raise ValueError("archive pin not finalized")
            proof(OUTER,stage/"unpack",old,old_manager,base)
            return
        snapshot(stage,set(base),VERSION)
        dist=stage/"build/windows-preview"
        review(dist/BUNDLE,base)
        raw={name:preview._read_member(dist/name) for name in (BUNDLE,MANAGER)}
        raw["README.md"]=GUIDE.encode("utf8")
        raw["SHA256SUMS.json"]=(json.dumps({n:sha256(x).hexdigest() for n,x in sorted(raw.items())},indent=2)+"\n").encode("utf8")
        artifact=stage/OUTER.name
        with ZipFile(artifact,"x") as z:
            for n,content in sorted(raw.items()):
                preview._zip_entry(z,n,content)
        proof(artifact,stage/"unpack",old,old_manager,base)
        preview._walk(OUTER.parent.parent,True)
        OUTER.parent.mkdir(exist_ok=True)
        publish([(artifact,OUTER)])
        print(OUTER.relative_to(ROOT))


if __name__=="__main__":
    main()
