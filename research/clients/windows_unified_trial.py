"""Freeze one standalone Windows .113 preview and verify the actual installed payload."""
from argparse import ArgumentParser
from hashlib import sha256
import json
import subprocess
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from research.clients.windows_source_delivery import (
    EXTRA, OLD, OLD_HASH, ROOT, assert_members, checksum, snapshot,
)
from research.clients.windows_preview_roundtrip import run
from research.clients.pocket_unified_gate import static as pocket_static
from tools import build_windows_preview as preview
from tools.build_windows_daily_candidate import publish, put

VERSION = "0.1.0-preview.113"
BUNDLE = f"Amadeus-{VERSION}.zip"
MANAGER = f"Amadeus-Manager-{VERSION}.pyz"
OUTER = ROOT / "build/windows-unified-trial" / f"Amadeus-Windows-Unified-{VERSION}.zip"
OUTER_PIN = "1bc3956cb8e2732a2c4dbfcb5143c2b672aa99dd073c761ec1aa80c174f7abb2"
TEST_RUN = (
    "tests.test_windows_unified_surfaces", "tests.test_desktop_voice_fault",
    "tests.test_work_dismiss_undo", "tests.test_document_retry.RetryTransportTest",
    *(f"tests.test_document_retry.RetryWindowTest.test_{name}" for name in (
      "escape_private_close_and_replacement_withdraw_retry",
      "explicit_retry_reuses_frozen_source_and_only_current_question",
      "forged_citation_and_post_failure_clear_source", "late_failure_cannot_return_after_revoke")),
    "tests.test_ollama_model_route",
    "tests.test_local_retry", "tests.test_retrieval",
)
TEST_FILES = ("test_windows_unified_surfaces", "test_desktop_voice_fault", "test_work_dismiss_undo",
              "test_document_retry", "test_document_qa", "test_ollama_model_route", "test_local_retry", "test_retrieval")
INSTRUCTIONS = f"""# Amadeus Windows 统一试用（独立 .113）

不改变日用启动器、默认版本或普通记录。包含项目代码和离线管理器，不包含模型、第三方角色素材、密钥或数据库；首次安装不会自动启动或联网。只用从可信渠道取得且核对外部 SHA-256 的整个外包。

解压到一个新的本机目录，在 PowerShell 中运行；已有合适 Python/Tk，且试用根自行选择，勿用日用档案路径：

```powershell
$trial = Join-Path $env:LOCALAPPDATA 'AmadeusUnifiedTrial-113'
py -3 -I -B -X utf8 ./{MANAGER} --root $trial verify ./{BUNDLE}
py -3 -I -B -X utf8 ./{MANAGER} --root $trial install ./{BUNDLE}
py -3 -I -B -X utf8 ./{MANAGER} --root $trial activate {VERSION}
py -3 -I -B -X utf8 ./{MANAGER} --root $trial launch smoke
```

`smoke` 只用隔离合成记录自检。需要体验本机模型或角色时另按内包手册配置；不会主动下载资源或继承普通档案。版本资料独立；旧版本可用新管理器在同一隔离根按其原版本号主动切回。不要用旧管理器装此新包。

【限制】通过真实 Windows Tk 合成验证；不是已发布默认包、实体音频或生产跨端验收。
"""


def installed_checks(execute, folder, env, scratch):
    # Only tests explicitly reviewed for no outside network/model/device access.
    harness = scratch/"fixture"
    put(harness/"tests/__init__.py",b"")
    for name in TEST_FILES:
        path = "tests/"+name+".py"
        put(harness/path, preview._read_member(ROOT/path))
    snippet = """
import json, os, sys, unittest
from pathlib import Path
workspace = Path.cwd()
if Path(os.environ["LOCALAPPDATA"]).name != workspace.name:
    raise SystemExit("wrong installed preview profile")
def audit(event, args):
    if event in ("socket.bind", "socket.connect", "subprocess.Popen", "os.startfile"):
        raise RuntimeError("unexpected network or started process")
    if event == "import" and args[0].split(".")[0] in ("sounddevice","supertonic","onnxruntime","torch","sherpa_onnx"):
        raise RuntimeError("unexpected real device/model")
sys.addaudithook(audit)
sys.path[:0] = [str(workspace),sys.argv[1]]
import amadeus
if Path(amadeus.__file__).resolve().parent.parent != workspace:
    raise SystemExit("fixture is not executing the installed app")
suite = unittest.defaultTestLoader.loadTestsFromNames(sys.argv[2:])
result = unittest.TextTestRunner(verbosity=2).run(suite)
if not result.wasSuccessful() or result.skipped:
    raise SystemExit(1)
print(json.dumps({"installed":workspace.name,"checks":result.testsRun}))
"""
    output = execute([sys.executable,"-I","-B","-X","utf8","-c",snippet,str(harness),*TEST_RUN],folder,env)
    data = json.loads(output.splitlines()[-1])
    if data["installed"] != VERSION or data["checks"] < 30:
        raise ValueError("incomplete installed trial evidence")
    return data


def staged_evidence(outer, review, members, *, check=installed_checks):
    if OUTER_PIN and checksum(outer) != OUTER_PIN:
        raise ValueError("frozen unified preview identity differs")
    with ZipFile(outer) as z:
        names = {BUNDLE, MANAGER, "README.md", "SHA256SUMS.json"}
        if set(z.namelist()) != names or len(z.namelist()) != len(names):
            raise ValueError("standalone preview archive must contain only the preview pair and directions")
        ledger = json.loads(z.read("SHA256SUMS.json"))
        if set(ledger) != {BUNDLE, MANAGER, "README.md"}:
            raise ValueError("wrong standalone ledger members")
        for name, expected in ledger.items():
            raw = z.read(name)
            if sha256(raw).hexdigest() != expected:
                raise ValueError("standalone preview ledger differs")
            put(review/name,raw)
    size = assert_members(review/BUNDLE, members, VERSION)
    print(json.dumps({"outer_sha256":checksum(outer),"members":size,"payloads":ledger}),flush=True)
    result = run(review/MANAGER,OLD,review/BUNDLE,dates=True,private_probe=True,installed_check=check)
    print(json.dumps(result),flush=True)


def installed_pocket_story(_execute, folder, env, scratch):
    report=scratch/"installed-pocket-story.json"
    # Within the manager-owned profile and exact installed package. The repo
    # provides only the harness; every application import must resolve to .113.
    code=r"""
import json, os, re, sys
from pathlib import Path
root=Path.cwd().resolve()
case=Path(sys.argv[1]).resolve()
profile=Path(os.environ["LOCALAPPDATA"]).resolve()
output=Path(sys.argv[3]).resolve()
release=case/"installed"
assert root==release/"versions"/"0.1.0-preview.113"
assert profile==release/"profiles"/root.name and Path(os.environ["APPDATA"]).resolve()==profile
assert (release/".amadeus-preview-root").is_file()
assert output.parent==case and not output.exists()
sys.path[:0]=[str(root),sys.argv[2]]
import amadeus
from research.clients.pocket_unified_gate import SDK,installed_pair_story
runners={str((SDK/p).resolve()).lower() for p in ("platform-tools/adb.exe","emulator/emulator.exe")}
def only_isolated(event,args):
    if event in {"socket.bind","socket.connect"}:
        assert args[1][0]=="127.0.0.1", "only loopback allowed"
    if event=="subprocess.Popen":
        executable=args[0]
        if executable is None:
            # Windows audit emits a CreateProcess command line when executable
            # is inferred. Only allow a single exact known executable token.
            argv=args[1]
            first=re.match(r'^"([^"]+)"(?:\s|$)|^([^"\s]+)(?:\s|$)',argv) if isinstance(argv,str) else None
            assert first, "malformed process command"
            executable=first.group(1) or first.group(2)
        assert str(Path(executable).resolve()).lower() in runners, "unexpected process"
    if event=="os.startfile":
        raise RuntimeError("unexpected app launch")
    if event=="import" and args[0].split(".")[0] in ("sounddevice","supertonic","onnxruntime","torch","sherpa_onnx"):
        raise RuntimeError("unexpected host audio or model")
sys.addaudithook(only_isolated)

def package_modules():
    loaded={n:Path(m.__file__).resolve() for n,m in tuple(sys.modules.items())
            if n=="amadeus" or n.startswith("amadeus.") if getattr(m,"__file__",None)}
    assert {"amadeus.session","amadeus.archive","amadeus.phone","amadeus.playback","amadeus.work_inbox"}.issubset(loaded)
    assert all(p.is_relative_to(root/"amadeus") for p in loaded.values()), "checkout module is not installed code"
    return sorted(loaded)

package_modules()
proof=installed_pair_story()
modules=package_modules()
assert proof["firstStory"]["removedSourcesAbsentAfterRecovery"]
assert proof["firstStory"]["freshPhoneReadAfterWithdrawal"]
assert proof["voiceOwner"]["noOverlapObserved"] and proof["voiceOwner"]["phoneDrained"]==[2]
assert proof["voiceOwner"]["pcDrained"]==[1,3]
result={"installedVersion":root.name,"installedAmadeusModules":len(modules),
        "oneAndroidInstallation":True,"sameSyntheticDesktopSession":False,
        "productionReady":False,"physicalDevice":False,"observed":proof}
with output.open("x",encoding="utf8") as f:
    json.dump(result,f,ensure_ascii=True)
print(json.dumps(result,ensure_ascii=True),flush=True)
"""
    subprocess.run([sys.executable,"-I","-B","-X","utf8","-u","-c",code,str(scratch),str(ROOT),str(report)],
                   cwd=folder,env=env,check=True,timeout=750)
    data=json.loads(report.read_text(encoding="utf8"))
    if data.get("installedVersion")!=VERSION or not data.get("oneAndroidInstallation"):
        raise ValueError("wrong installed Pocket comparison")
    return data


def main():
    parser=ArgumentParser(description=__doc__)
    parser.add_argument("--replay",action="store_true")
    parser.add_argument("--pocket-story",action="store_true",help="Run an isolated Pocket story instead of .113 unit fixtures")
    opts=parser.parse_args()
    if opts.pocket_story and not opts.replay:
        parser.error("--pocket-story is verification only; supply --replay")
    if checksum(OLD) != OLD_HASH:
        raise ValueError(".111 rollback anchor differs")
    with ZipFile(OLD) as base:
        members = {row["path"] for row in json.loads(base.read("manifest.json"))["files"]}
    if len(members)!=97 or EXTRA in members or (not opts.replay and members!=preview.ALLOWED):
        raise ValueError("unexpected baseline inventory")
    members.add(EXTRA)
    with TemporaryDirectory(dir=ROOT/"build",prefix=".windows-unified113-") as temp:
        stage=Path(temp)
        if opts.replay:
            if not OUTER_PIN:
                raise ValueError("no external hash has been pinned")
            if opts.pocket_story:
                print(json.dumps({"pocketFrozen":pocket_static()}),flush=True)
            staged_evidence(OUTER,stage/"review",members,
                            check=installed_pocket_story if opts.pocket_story else installed_checks)
            if opts.pocket_story:
                assert checksum(OUTER)==OUTER_PIN
                print("INSTALLED .113 / PINNED POCKET STORY PASS after rollback and cleanup.",flush=True)
            return
        snapshot(stage,members,VERSION)
        dist=stage/"build/windows-preview"
        payloads={name:preview._read_member(dist/name) for name in (BUNDLE,MANAGER)}
        payloads["README.md"]=INSTRUCTIONS.encode("utf8")
        payloads["SHA256SUMS.json"]=(json.dumps({n:sha256(raw).hexdigest() for n,raw in sorted(payloads.items())},indent=2)+"\n").encode("utf8")
        outer=stage/OUTER.name
        with ZipFile(outer,"x") as archive:
            for n,raw in sorted(payloads.items()):
                preview._zip_entry(archive,n,raw)
        staged_evidence(outer,stage/"review",members)
        preview._walk(OUTER.parent.parent,True)
        OUTER.parent.mkdir(exist_ok=True)
        publish([(outer,OUTER)])
        print(OUTER.relative_to(ROOT))


if __name__ == "__main__":
    main()
