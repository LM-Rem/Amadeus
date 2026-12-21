"""Review and offline-verify one .117 independent Windows setup preview."""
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
from research.clients.windows_usability_preview import (
    OUTER as PRIOR, PIN as PRIOR_PIN, BUNDLE as PRIOR_BUNDLE, MANAGER as PRIOR_MANAGER,
)
from tools import build_windows_preview as preview
from tools.build_windows_daily_candidate import publish, put

VERSION = "0.1.0-preview.117"
BUNDLE = f"Amadeus-{VERSION}.zip"
MANAGER = f"Amadeus-Manager-{VERSION}.pyz"
OUTER = ROOT/"build/windows-setup-preview"/f"Amadeus-Windows-Setup-{VERSION}.zip"
PIN = "5bb42a1962342da7df60ba89b3dabf217851871a556ff8fb64f0b0519ead6347"
REVIEWED = {
    "amadeus/desktop.py": "23fbb7c8943a7cc03a8e319e90b4634ff8d53d910208908534bdf49be0d3fe63",
    "amadeus/phone.py": "8db20c41661fb54a86d118371f195fe93d3fe15fd11f9d9d845afed8b9977dfd",
    "amadeus/reflection.py": "73607660b5621214f0917344aea4f5ee5422b765379058cb7e4f2b344b7986c8",
    "amadeus/session.py": "4c00d1075342f0a84d4a28d37437390a0db445624f5032509a9985e028f7b2ae",
    "amadeus/windows_release.py": "915ae26083b2603ba63f63573912a5b3c944a6412f6cbc0c87603ea505bd9dcc",
    "doc/P1使用手册.md": "729a50ca13df3d748ea64a1d5f4ac077b80c69bc04745829b1814bf77c8c34b9",
    "doc/Windows-preview-release.md": "23c92b72df1bf1c77a149600acc6dffe6402eb79a1db618fd0a3929fc40c98ca",
}
SCOPES={"chooser":("test_windows_model_store_picker",6),"diary_mark":("test_diary_window_mark",6),
        "phone_projection":("test_phone_notebook_pause",2),"local_playback":("test_local_delivery",6)}
GUIDE = f"""# Amadeus Windows 易用设置试用 .117

从可信来源取得完整 ZIP，核对另行给出的外包 SHA-256。它是独立试用，不更换默认、不覆盖 .116，不含模型、角色资源、音频、驱动或个人资料。

## 第一次使用

解压到本机空目录，从该目录打开 PowerShell。复制以下四行及变量设置；会使用当前目录下单独的 AmadeusTrial117，避免选到日常档案。也可把 `$trial` 显式换成已验证的原独立预览根，不要用普通应用资料。只在手工运行命令后才执行。

```powershell
$trial = Join-Path (Get-Location).Path 'AmadeusTrial117'
$manager = './{MANAGER}'
py -3 -I -B -X utf8 $manager --root $trial verify ./{BUNDLE}
py -3 -I -B -X utf8 $manager --root $trial install ./{BUNDLE}
py -3 -I -B -X utf8 $manager --root $trial activate {VERSION}
py -3 -I -B -X utf8 $manager --root $trial launch smoke
```

## 可选：给这个试用安装选一次模型仓

只有手工运行下一行才打开 Windows 文件夹选择窗。选择已有目录，再核对它显示的路径和试用根并明确保存；取消会保留原设置。选择不会启动模型、下载文件或改系统配置，也不代表模型已经登记。

```powershell
py -3 -I -B -X utf8 $manager --root $trial model-store choose
```

之后同一个试用根可按包内 doc/Windows-preview-release.md 启动文本或另行准备本机角色素材。不需要真实模型时，到合成自检就可以停止。

日记标记只留在当前窗，不创建任务。Windows 主服务不再把暂停召回的具名札记自动投影给后续手机联机快照；已显示内容无法追回。包没有更换手机端。两版本资料仍独立；只有原 .116 已安装才可手工回退；没有自动迁移。
"""

PICKER = """
from contextlib import redirect_stdout
import io, json, sys, tkinter as tk
from pathlib import Path
from tkinter import filedialog,messagebox
from unittest.mock import Mock,patch
def guard(event,args):
    if event in ("socket.bind","socket.connect","subprocess.Popen","os.startfile"):
        raise AssertionError("installed chooser test must remain offline")
    if event=="import" and args[0].split(".")[0] in ("sounddevice","supertonic","onnxruntime","torch"):
        raise AssertionError("no real model or device")
sys.addaudithook(guard)
installed=Path.cwd()
sys.path.insert(0,str(installed))
from amadeus import windows_release as manager
assert Path(manager.__file__).resolve().parent.parent==installed
root,selected,rejected,assets=map(Path,sys.argv[1:5])
config=root/manager.MODEL_STORE_CONFIG
assert root==installed.parent.parent and not config.exists()

def confirm(title,text,*,parent,default):
    assert isinstance(parent,tk.Tk) and parent.state()=="withdrawn"
    assert str(selected) in text and str(root) in text and default=="no"
    assert not config.exists()
    return True

def choose(path,decision):
    with (patch.object(filedialog,"askdirectory",return_value=str(path)) as dialog,
          patch.object(messagebox,"askyesno",side_effect=decision) as answer,
          redirect_stdout(io.StringIO()) as out):
        assert manager.main(["--root",str(root),"model-store","choose"])==0
    assert dialog.call_args.kwargs["mustexist"]
    return json.loads(out.getvalue()),answer.call_count

first,calls=choose(selected,confirm)
assert first=={"model_store":str(selected),"changed":True} and calls==1
raw=config.read_bytes()
second,calls=choose(rejected,lambda *a,**k:False)
assert second=={"changed":False,"reason":"cancelled"} and calls==1 and config.read_bytes()==raw
with patch.object(manager.subprocess,"run",return_value=Mock(returncode=0)) as dispatch:
    assert manager.launch(root,"gemma")==0
    assert dispatch.call_args.args[0][-4:]==["amadeus.windows_material","gemma","--model-store",str(selected)]
    assert manager.launch(root,"live2d",assets)==0
    assert dispatch.call_args.args[0][-6:]==["amadeus.windows_material","live2d","--material-root",str(assets),"--model-store",str(selected)]
print(json.dumps({"exact_choice_confirmed":True,"declined_replacement_preserved_bytes":True,
                  "gemma_dispatch_only":True,"live2d_dispatch_only":True}))
"""


def read_frozen():
    if checksum(PRIOR)!=PRIOR_PIN:
        raise ValueError("frozen .116 differs")
    with ZipFile(PRIOR) as z:
        raw=z.read(PRIOR_BUNDLE)
        old_manager=z.read(PRIOR_MANAGER)
    with ZipFile(BytesIO(raw)) as z:
        baseline={m["path"]:m["sha256"] for m in json.loads(z.read("manifest.json"))["files"]}
    return raw,old_manager,baseline


def review(bundle,baseline):
    assert_members(bundle,set(baseline),VERSION)
    with ZipFile(bundle) as z:
        actual={n:sha256(z.read(n)).hexdigest() for n in baseline}
    delta={n for n in baseline if actual[n]!=baseline[n]}
    if delta!=set(REVIEWED) or any(actual[n]!=h for n,h in REVIEWED.items()):
        raise ValueError(f"non-reviewed source differs: {sorted(delta)}")


def check_manager(raw,old):
    changed="amadeus/windows_release.py"
    with ZipFile(BytesIO(old)) as prior, ZipFile(BytesIO(raw)) as new:
        if len(new.namelist())!=4 or set(new.namelist())!=set(prior.namelist()) or changed not in new.namelist():
            raise ValueError("manager archive membership differs")
        for name in new.namelist():
            if name==changed:
                if sha256(new.read(name)).hexdigest()!=REVIEWED[changed]:
                    raise ValueError("installed manager differs from reviewed source")
            elif new.read(name)!=prior.read(name):
                raise ValueError("unreviewed change to shared manager member")


def verify(artifact,review_dir,older,old_manager,baseline):
    if PIN and checksum(artifact)!=PIN:
        raise ValueError("outer checksum differs from frozen preview")
    with ZipFile(artifact) as z:
        names={BUNDLE,MANAGER,"README.md"}
        if set(z.namelist())!=names|{"SHA256SUMS.json"} or len(z.namelist())!=4:
            raise ValueError("unexpected outer inventory")
        sums=json.loads(z.read("SHA256SUMS.json"))
        if set(sums)!=names:
            raise ValueError("outer checksum inventory differs")
        for name,h in sums.items():
            raw=z.read(name)
            if sha256(raw).hexdigest()!=h:
                raise ValueError("outer payload digest differs")
            if name==MANAGER:
                check_manager(raw,old_manager)
            put(review_dir/name,raw)
    review(review_dir/BUNDLE,baseline)
    put(review_dir/PRIOR_BUNDLE,older)
    print(json.dumps({"outer_sha256":checksum(artifact),"members":len(baseline),"changes":len(REVIEWED),"sums":sums}),flush=True)

    def cli(execute,case,root,env,manager,*args):
        python=[sys.executable,"-I","-B","-X","utf8",str(manager),"--root",str(root),*map(str,args)]
        return json.loads(execute(python,case,env).splitlines()[-1])

    def installed_suite(execute,installed,env,case):
        harness=case/"fixture"
        put(harness/"tests/__init__.py",b"")
        for name in ("test_diary_receipts",*(n for n,_ in SCOPES.values())):
            entry=f"tests/{name}.py"
            put(harness/entry,preview._read_member(ROOT/entry))
        counts={}
        for scope,(module,expected) in SCOPES.items():
            command=[sys.executable,"-I","-B","-X","utf8","-c",FIXTURE,str(harness),f"tests.{module}"]
            counts[scope]=json.loads(execute(command,installed,env).splitlines()[-1])["checks"]
            if counts[scope]!=expected:
                raise ValueError("installed check count differs")
        selected,rejected,assets=(case/n for n in ("chosen models 合成","declined replacement","assets stub"))
        for path in (selected,rejected,assets):
            path.mkdir()
        command=[sys.executable,"-I","-B","-X","utf8","-c",PICKER,*map(str,(installed.parent.parent,selected,rejected,assets))]
        chosen=json.loads(execute(command,installed,env).splitlines()[-1])
        return {"checks":counts,"installed_chooser":chosen}

    def after_rollback(execute,case,root,old,new,env,make_visible):
        chosen={"model_store":str(case/"chosen models 合成")}
        legacy=case/PRIOR_MANAGER
        put(legacy,old_manager)
        if cli(execute,case,root,env,legacy,"verify",review_dir/PRIOR_BUNDLE)["verified"]!=old:
            raise RuntimeError("exact old manager did not verify frozen bundle")
        if cli(execute,case,root,env,legacy,"activate",old)!={"active":old}:
            raise RuntimeError("exact old manager could not re-select its verified version")
        if cli(execute,case,root,env,legacy,"model-store","show")!=chosen:
            raise RuntimeError("older manager did not preserve the model setting")
        make_visible(new)
        if cli(execute,case,root,env,case/"copy/manager.pyz","model-store","show")!=chosen:
            raise RuntimeError("selected folder differed after return")
        return {"actual_old_manager_verified":True,"shared_trial_setting_survived":True}

    evidence=run(review_dir/MANAGER,review_dir/PRIOR_BUNDLE,review_dir/BUNDLE,
                 private_probe=True,installed_check=installed_suite,return_check=after_rollback)
    print(json.dumps(evidence),flush=True)


def main():
    parser=ArgumentParser(description=__doc__)
    parser.add_argument("--replay",action="store_true")
    args=parser.parse_args()
    older,old_manager,baseline=read_frozen()
    with TemporaryDirectory(dir=ROOT/"build",prefix=".windows-setup117-") as work:
        stage=Path(work)
        if args.replay:
            if not PIN:
                raise ValueError("preview pin not frozen")
            verify(OUTER,stage/"review",older,old_manager,baseline)
            return
        snapshot(stage,set(baseline),VERSION)
        dist=stage/"build/windows-preview"
        review(dist/BUNDLE,baseline)
        payloads={n:preview._read_member(dist/n) for n in (BUNDLE,MANAGER)}
        payloads["README.md"]=GUIDE.encode("utf8")
        payloads["SHA256SUMS.json"]=(json.dumps({n:sha256(raw).hexdigest() for n,raw in sorted(payloads.items())},
                                                indent=2)+"\n").encode("utf8")
        preview_path=stage/OUTER.name
        with ZipFile(preview_path,"x") as z:
            for n,raw in sorted(payloads.items()):
                preview._zip_entry(z,n,raw)
        verify(preview_path,stage/"review",older,old_manager,baseline)
        preview._walk(OUTER.parent.parent,True)
        OUTER.parent.mkdir(exist_ok=True)
        publish([(preview_path,OUTER)])
        print(OUTER.relative_to(ROOT))


if __name__=="__main__":
    main()
