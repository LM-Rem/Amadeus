"""Review and verify the .118 independent Windows text + optional ASR preview."""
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
from research.clients.windows_privacy_preview import FIXTURE
from research.clients.windows_setup_preview import (
    OUTER as PRIOR, PIN as PRIOR_PIN, BUNDLE as PRIOR_BUNDLE, MANAGER as PRIOR_MANAGER,
)
from tools import build_windows_preview as preview
from tools.build_windows_daily_candidate import publish, put

VERSION = "0.1.0-preview.118"
BUNDLE = f"Amadeus-{VERSION}.zip"
MANAGER = f"Amadeus-Manager-{VERSION}.pyz"
OUTER = ROOT/"build/windows-input-preview"/f"Amadeus-Windows-Input-{VERSION}.zip"
PIN = "3cc3582341f3f2dc3c75794ec4d542472126c02c596f235c7d2dc3e7b464f0ec"
REVIEWED = {
    "amadeus/desktop.py": "e9461ae47fdf5d83d5602f51cacae2d73334466e06d3cd79aae33cc89539fd87",
    "amadeus/phone.py": "a1cab06dfd6378925f7e14d0b7b991b48005c09107a9d887a0807b65f021ad53",
    "amadeus/readiness_panel.py": "2daf4a4266eac973115dab56826b8511e38fbb532dccad44cfebd1bf430fb7a9",
    "amadeus/retrieval.py": "93e8f0c54abf8f9474c50735f62cb5d8911e785155d8146895ca92b8f0c9294f",
    "amadeus/session.py": "cbc5bd02d01a2cf4531ff267aabd7cf7101ad8c1faae0ac472fdeb5d01a6b0c8",
    "amadeus/speech.py": "18c3e53e158165143c0cd907d8cd86887f9d835dfe11578f80f83400b416159a",
    "amadeus/startup_dependencies.py": "2d1247a79d6e5e0d57c85967337c9816b87339d29fe1d08efd2108d356464953",
    "amadeus/windows_material.py": "f2a4fc90755b948a4bd2105507d8948c993fce1e18a55126db35692f0e876d49",
    "amadeus/windows_release.py": "f489d7c7ad13b1c08acdc6697ecda8d94e85f5245a0891b7fb44ac91940d377c",
    "doc/P1使用手册.md": "16f53317084dea0e28140cd3ed8372b5ee80fbe84969bb652d57d4c9c5545dbe",
    "doc/Windows-preview-release.md": "b7b430c47c6a66ba4b76b14c7f837406eace6a8e70bd9f4fc16881539fdf58a0",
    "doc/语音依赖记录.md": "c19d0665e12cd7af84b9ff85f593c278d31e855a029da629096ac12746ff5dba",
}
SCOPES = {
    "link_repair": ("test_usb_link_repair", 7),
    "event_rank": ("test_rank_event_parts", 3),
    "asr_type_fallback": (
        "test_windows_preview_asr.PreviewASRTests.test_type_only_in_real_withdrawn_window_across_private", 1,
    ),
}
GUIDE = f"""# Amadeus Windows 本机输入试用 .118

从可信来源取得完整 ZIP，并核对另行给出的外包 SHA-256。它是独立试用，不替换 .117 或日常默认；不含语言模型、SenseVoice 权重／词表、角色素材、F1 素材、音频、驱动、设备凭据或个人资料。

## 安装与文字模式

解压到电脑上的空目录，从解压处打开 PowerShell。以下命令使用该目录下独立的 AmadeusTrial118，不读取日常档案。

```powershell
$trial = Join-Path (Get-Location).Path 'AmadeusTrial118'
$manager = './{MANAGER}'
py -3 -I -B -X utf8 $manager --root $trial verify ./{BUNDLE}
py -3 -I -B -X utf8 $manager --root $trial install ./{BUNDLE}
py -3 -I -B -X utf8 $manager --root $trial activate {VERSION}
py -3 -I -B -X utf8 $manager --root $trial launch smoke
```

`smoke` 只跑合成自检。需要本机 Gemma 对话时，须已有对应的本机 Ollama 模型；可选 `model-store choose` 为当前试用根指定已有模型仓，显式确认才保存。此选择不下载或启动模型。没有识别素材时，使用 `launch gemma` 走键盘，按住说话和音频转写不可用。

```powershell
py -3 -I -B -X utf8 $manager --root $trial model-store choose
py -3 -I -B -X utf8 $manager --root $trial launch gemma
```

## 可选：本次启动用按住说话

已有项目核验的 SenseVoice 两个文件（`model.int8.onnx`、`tokens.txt`）与本机转写依赖时，按包内 doc/Windows-preview-release.md 的要求替换示意目录。角色素材目录和识别素材目录是两回事。

```powershell
$asr = '<替换成已有的 SenseVoice 本机绝对目录>'
py -3 -I -B -X utf8 $manager --root $trial launch gemma --asr-root $asr
$role = '<替换成已有且已核验的角色素材本机绝对目录>'
py -3 -I -B -X utf8 $manager --root $trial launch live2d --material-root $role --asr-root $asr
```

只在本次显式启动核验识别素材，不扫盘、不复制进安装、不写回原件；缺失、格式不符或校验失败仍可键入。不按住说话就不打开麦克风。日语 F1 朗读与按住说话的转写是不同路径，使用各自已准备的组件。冻结的 .117 没有 `--asr-root` 入口，保留 .117 时请用文字，不要把 .118 的参数套到 .117。

本包还包含 Windows USB 联机重新配对和日程检索内部等价整理，没有更换手机端。只有已装的独立旧版本可手工回退；各版档案独立，不自动迁移。
"""

GUARD = """
import sys
def guard(event,args):
    if event in ("socket.bind","socket.connect","subprocess.Popen","os.startfile"):
        raise AssertionError("installed ASR routing check must remain offline")
    if event=="import" and args[0].split(".")[0] in ("sounddevice","supertonic","onnxruntime","torch","sherpa_onnx"):
        raise AssertionError("installed ASR routing check cannot open audio/model runtime")
sys.addaudithook(guard)
"""
MANAGER_PROBE = GUARD + """
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
archive,root,installed,asr,bad,assets,store,old=map(Path,sys.argv[1:])
sys.path.insert(0,str(archive))
from amadeus import windows_release as release
assert Path(release.__file__).parent.parent==archive
prior=str(old)
if release.status(root)["active"]==prior:
    with patch.object(release.subprocess,"run") as run, redirect_stderr(StringIO()):
        assert release.main(["--root",str(root),"launch","gemma","--asr-root",str(asr)])==2
        run.assert_not_called()
    print(json.dumps({"old_explicit_asr_refused":True}))
    raise SystemExit(0)
with redirect_stdout(StringIO()):
    assert release.main(["--root",str(root),"model-store","set",str(store)])==0
profile=root/"profiles"/installed.name
setting=root/release.MODEL_STORE_CONFIG
saved=setting.read_bytes()
def launch(*args):
    with patch.object(release.subprocess,"run",return_value=SimpleNamespace(returncode=0)) as run, \
         redirect_stderr(StringIO()) as errors:
        assert release.main(["--root",str(root),"launch",*map(str,args)])==0
    run.assert_called_once()
    cmd=run.call_args.args[0]
    child=run.call_args.kwargs
    assert child["cwd"]==installed
    assert child["env"]["APPDATA"]==child["env"]["LOCALAPPDATA"]
    if args[0]=="gemma":
        assert Path(child["env"]["APPDATA"])==profile
    else:
        child_profile=Path(child["env"]["APPDATA"])
        assert not child_profile.exists() and child_profile!=profile
    at=cmd.index("amadeus.windows_material")
    return cmd[at+1:],errors.getvalue()
store_args=["--model-store",str(store)]
implicit,err=launch("gemma")
assert not err and implicit==["gemma",*store_args]
explicit,err=launch("gemma","--asr-root",asr)
assert not err and explicit==["gemma",*store_args,"--asr-root",str(asr)]
invalid,err=launch("gemma","--asr-root","relative-invalid")
assert "文字输入仍可用" in err and invalid==implicit
bad_args,err=launch("gemma","--asr-root",bad)
assert not err and bad_args==["gemma",*store_args,"--asr-root",str(bad)]
live,err=launch("live2d","--material-root",assets,"--asr-root",asr)
assert not err and live==["live2d","--material-root",str(assets),*store_args,"--asr-root",str(asr)]
with patch.object(release.subprocess,"run") as run, redirect_stderr(StringIO()):
    assert release.main(["--root",str(root),"launch","smoke","--asr-root",str(asr)])==2
    run.assert_not_called()
assert setting.read_bytes()==saved
print(json.dumps({"default":implicit,"explicit":explicit,"bad_bytes":bad_args,
                  "live2d":live,"invalid_path_to_type":True,"unsupported_smoke_refused":True}))
"""
RUNTIME_PROBE = GUARD + """
from contextlib import redirect_stderr
from hashlib import sha256
from io import StringIO
import json
from pathlib import Path
from unittest.mock import patch
installed=Path.cwd()
sys.path.insert(0,str(installed))
from amadeus import desktop, windows_material as material
assert Path(material.__file__).resolve().parent.parent==installed
dispatch=json.loads(sys.argv[1])
asr=Path(sys.argv[2])
expected={"tokens.txt":b"synthetic text", "model.int8.onnx":b"synthetic model"}
seen=[]
staged=[]
def record(root):
    if root is not None:
        assert root!=asr
        assert {p.name:p.read_bytes() for p in root.iterdir()}==expected
        staged.append(root)
    seen.append(root is not None)
def gemma(**kw):
    assert kw["argv"][0]=="--local" and kw["preview_model_store"].is_dir()
    record(kw["preview_asr_root"])
def live2d(mode,_role,_stage,*,model_store,asr_root):
    assert mode=="live2d" and model_store.is_dir()
    record(asr_root)
    return 0
def clear():
    assert all(not p.exists() for p in staged)
with (patch.object(material,"ASR_FILES",{n:(len(b),sha256(b).hexdigest()) for n,b in expected.items()}),
      patch.object(material,"find_spec",return_value=object()),
      patch.object(material,"load",return_value={}),
      patch.object(material,"launch_window",side_effect=live2d),
      patch.object(desktop,"main",side_effect=gemma)):
    assert material.main(dispatch["default"])==0
    assert material.main(dispatch["explicit"])==0
    clear()
    with redirect_stderr(StringIO()) as errors:
        assert material.main(dispatch["bad_bytes"])==0
    assert "文字输入仍可用" in errors.getvalue()
    assert material.main(dispatch["live2d"])==0
    clear()
assert seen==[False,True,False,True] and len(staged)==2
assert {p.name:p.read_bytes() for p in asr.iterdir()}==expected
print(json.dumps({"explicit_gemma_and_live2d_verified_fixture":True,"wrong_bytes_to_type":True,
                  "default_no_stage":True,"stages_removed_and_source_unchanged":True}))
"""


def read_frozen():
    if checksum(PRIOR)!=PRIOR_PIN:
        raise ValueError("frozen .117 differs")
    with ZipFile(PRIOR) as outer:
        old, manager = outer.read(PRIOR_BUNDLE), outer.read(PRIOR_MANAGER)
    with ZipFile(BytesIO(old)) as bundle:
        baseline={row["path"]:row["sha256"] for row in json.loads(bundle.read("manifest.json"))["files"]}
    if len(baseline)!=98:
        raise ValueError("frozen allowlist differs")
    return old,manager,baseline


def review(bundle,baseline):
    assert_members(bundle,set(baseline),VERSION)
    with ZipFile(bundle) as archive:
        delta={name:sha256(archive.read(name)).hexdigest() for name in baseline}
    if {n:h for n,h in delta.items() if h!=baseline[n]}!=REVIEWED:
        raise ValueError("source does not match the twelve reviewed changes")


def manager_members(new_raw,old_raw):
    with ZipFile(BytesIO(new_raw)) as new, ZipFile(BytesIO(old_raw)) as old:
        if len(new.namelist())!=4 or set(new.namelist())!=set(old.namelist()):
            raise ValueError("unexpected manager inventory")
        for name in new.namelist():
            if name=="amadeus/windows_release.py":
                if sha256(new.read(name)).hexdigest()!=REVIEWED[name]:
                    raise ValueError("runtime manager not reviewed")
            elif new.read(name)!=old.read(name):
                raise ValueError("non-reviewed manager file")


def verify(artifact,review_dir,older,old_manager,baseline):
    if PIN and checksum(artifact)!=PIN:
        raise ValueError("outer checksum differs from frozen preview")
    with ZipFile(artifact) as archive:
        names={BUNDLE,MANAGER,"README.md"}
        if set(archive.namelist())!=names|{"SHA256SUMS.json"} or len(archive.namelist())!=4:
            raise ValueError("unexpected outer inventory")
        sums=json.loads(archive.read("SHA256SUMS.json"))
        if set(sums)!=names:
            raise ValueError("outer checksum inventory differs")
        for name,digest in sums.items():
            raw=archive.read(name)
            if sha256(raw).hexdigest()!=digest:
                raise ValueError("outer payload digest differs")
            if name==MANAGER:
                manager_members(raw,old_manager)
            put(review_dir/name,raw)
    review(review_dir/BUNDLE,baseline)
    put(review_dir/PRIOR_BUNDLE,older)
    print(json.dumps({"outer_sha256":checksum(artifact),"members":len(baseline),"changes":len(REVIEWED),"sums":sums}),flush=True)

    base=[sys.executable,"-I","-B","-X","utf8"]
    def command(execute,cwd,env,*args):
        return json.loads(execute([*base,*map(str,args)],cwd,env).splitlines()[-1])

    def installed_check(execute,installed,env,case):
        harness=case/"fixture"
        put(harness/"tests/__init__.py",b"")
        for test in ("test_usb_link_repair","test_phone","test_rank_event_parts","test_windows_preview_asr"):
            entry=f"tests/{test}.py"
            put(harness/entry,preview._read_member(ROOT/entry))
        checks={}
        for scope,(name,count) in SCOPES.items():
            observed=command(execute,installed,env,"-c",FIXTURE,harness,f"tests.{name}")["checks"]
            if observed!=count:
                raise ValueError("installed test count differs")
            checks[scope]=observed
        asr,bad,assets,store=(case/n for n in ("ASR 合成","bad bytes","role stub","chosen models 合成"))
        for path in (asr,bad,assets,store):
            path.mkdir()
        for directory,model in ((asr,b"synthetic model"),(bad,b"wrong bytes")):
            put(directory/"tokens.txt",b"synthetic text")
            put(directory/"model.int8.onnx",model)
        root=installed.parent.parent
        archive=case/"copy/manager.pyz"
        dispatch=command(execute,case,env,"-c",MANAGER_PROBE,archive,root,installed,asr,bad,assets,store,
                         PRIOR_BUNDLE.removeprefix("Amadeus-").removesuffix(".zip"))
        runtime=command(execute,installed,env,"-c",RUNTIME_PROBE,json.dumps(dispatch),asr)
        return {"checks":checks,**runtime,"invalid_path_to_type":dispatch["invalid_path_to_type"],
                "unsupported_smoke_refused":dispatch["unsupported_smoke_refused"]}

    def after_rollback(execute,case,root,old,new,env,make_visible):
        expected={"model_store":str(case/"chosen models 合成")}
        old_archive=case/PRIOR_MANAGER
        new_archive=case/"copy/manager.pyz"
        put(old_archive,old_manager)
        def cli(archive,*args):
            return command(execute,case,env,archive,"--root",root,*args)
        if cli(old_archive,"verify",review_dir/PRIOR_BUNDLE)["verified"]!=old:
            raise RuntimeError("exact .117 manager did not verify its bundle")
        if cli(old_archive,"activate",old)!={"active":old} or cli(old_archive,"model-store","show")!=expected:
            raise RuntimeError("old version or setting not recoverable")
        denied=command(execute,case,env,"-c",MANAGER_PROBE,new_archive,root,root/"versions"/old,
                       case/"ASR 合成",case/"bad bytes",case/"role stub",case/"chosen models 合成",old)
        make_visible(new)
        if cli(new_archive,"model-store","show")!=expected:
            raise RuntimeError("selected model store changed after return")
        return {"actual_old_manager_verified":True,"shared_trial_setting_survived":True,**denied}

    evidence=run(review_dir/MANAGER,review_dir/PRIOR_BUNDLE,review_dir/BUNDLE,
                 private_probe=True,installed_check=installed_check,return_check=after_rollback)
    print(json.dumps(evidence),flush=True)


def main():
    parser=ArgumentParser(description=__doc__)
    parser.add_argument("--replay",action="store_true")
    args=parser.parse_args()
    old,old_manager,baseline=read_frozen()
    if not args.replay and OUTER.exists():
        raise SystemExit("preview already exists; use --replay")
    with TemporaryDirectory(dir=ROOT/"build",prefix=".windows-input118-") as temp:
        stage=Path(temp)
        if args.replay:
            if not PIN:
                raise ValueError("preview pin not frozen")
            verify(OUTER,stage/"review",old,old_manager,baseline)
            return
        snapshot(stage,set(baseline),VERSION)
        dist=stage/"build/windows-preview"
        review(dist/BUNDLE,baseline)
        payloads={name:preview._read_member(dist/name) for name in (BUNDLE,MANAGER)}
        payloads["README.md"]=GUIDE.encode("utf8")
        payloads["SHA256SUMS.json"]=(json.dumps({n:sha256(b).hexdigest() for n,b in sorted(payloads.items())},
                                                indent=2)+"\n").encode("utf8")
        candidate=stage/OUTER.name
        with ZipFile(candidate,"x") as archive:
            for name,raw in sorted(payloads.items()):
                preview._zip_entry(archive,name,raw)
        verify(candidate,stage/"review",old,old_manager,baseline)
        preview._walk(OUTER.parent.parent,True)
        OUTER.parent.mkdir(exist_ok=True)
        publish([(candidate,OUTER)])
        print(OUTER.relative_to(ROOT))


if __name__=="__main__":
    main()
