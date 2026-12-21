"""Review and verify one standalone Windows .114 preview against frozen .113."""
from argparse import ArgumentParser
import ast
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from research.clients.windows_source_delivery import ROOT, assert_members, checksum, snapshot
from research.clients.windows_unified_trial import (
    OUTER as OLD_OUTER, OUTER_PIN as OLD_PIN, BUNDLE as OLD_BUNDLE, MANAGER as OLD_MANAGER,
)
from research.clients.windows_preview_roundtrip import run
from tools import build_windows_preview as preview
from tools.build_windows_daily_candidate import publish, put

VERSION = "0.1.0-preview.114"
BUNDLE = f"Amadeus-{VERSION}.zip"
MANAGER = f"Amadeus-Manager-{VERSION}.pyz"
OUTER = ROOT/"build/windows-unified-followup"/f"Amadeus-Windows-Unified-{VERSION}.zip"
OUTER_PIN = "371e8566fb7549c90d05cd696466c338b03a41509fe7c946e0a5c8eda64667d1"
REVIEWED = {
    "amadeus/core.py": "9045439ca0a4d580fad70304fe975dac1fc3504525b49d39341029d4840eeb7a",
    "amadeus/desktop.py": "f35025bdba09a3b14a1a493cc8ed72fcf996445856af6de739acf654fa31afa3",
    "amadeus/ollama_service.py": "6b80266092d4dbcc001adbb50a871fa8467b8c22e7863918353756e846b54be0",
    "amadeus/persona.py": "9626268ac87f73e3c0afa90a2124fa5de341256acf527f56699fb3f1fdf2000c",
    "amadeus/providers.py": "0a904ffe5e3cb09625deee9bb45022e5c38d06978b8e3ab831663910f56ecbd7",
    "amadeus/self_view.py": "27411dda2d8af15df9dbdbd82d32d9cb1c969c5f652512f4f563d88ce80bf699",
    "amadeus/session.py": "64bcb8c1e28325c36044949fb0872218eaf348a83a69ed1b569b1e71cb376172",
    "amadeus/windows_material.py": "ef8d0de511a3acff5a51c39f280ebb78520212034fcdc1940f8b2042f9f2a6d4",
    "amadeus/windows_release.py": "1097977f08b00a6a7bf5b60b20b7352967b02c37499db4ead13bb58379d04820",
    "amadeus/work_sidebar.py": "40fa63b1997055ad10fe1c4d66ce13328b3af97e612d27485bda163103265dec",
    "doc/P1使用手册.md": "79e8bd485f8a3ef85f0d20f73cfdcb8470b937f4e3006275a6859e80280e8727",
    "doc/Windows-preview-release.md": "d580f380f7fd7612679b60a914e9d748d02a89e38d40854051d6dcd9ca5b7e39",
}
GROUPS = {
    "opinion": "test_persona_continuity40",
    "picture": "test_picture_cancel",
    "work": "test_work_dismiss_undo",
    "setup": "test_windows_install_model_default",
}
CONFIG = "model-store.local.json"
INSTRUCTIONS = f"""# Amadeus Windows 统一试用 .114

单独安装、独立档案，不改变 .113、源码日用入口或现场默认。不含 Gemma 权重、F1 文件、Live2D 素材或用户数据，不会下载或自动联网。只从可信来源取得这一份 ZIP，并核对另行给出的整个 ZIP 哈希。不需要卸载已用版本。

解压到空目录。在 PowerShell 中用已安装的 Python/Tk；如已使用 .113，可在确认其独立预览根后把下方变量替换成同一根（不要选日用应用数据目录），以便回退：

```powershell
$trial = Join-Path $env:LOCALAPPDATA 'AmadeusUnifiedTrial-114'
$manager = './{MANAGER}'
py -3 -I -B -X utf8 $manager --root $trial verify ./{BUNDLE}
py -3 -I -B -X utf8 $manager --root $trial install ./{BUNDLE}
py -3 -I -B -X utf8 $manager --root $trial activate {VERSION}
py -3 -I -B -X utf8 $manager --root $trial launch smoke
```

合成 Mock 自检通过不等于已装真实模型。如果已有另存盘的模型仓，只需明确选择一次（请用实际已存在的目录）：

```powershell
$store = 'D:/LocalModels'
py -3 -I -B -X utf8 $manager --root $trial model-store set $store
py -3 -I -B -X utf8 $manager --root $trial model-store show
py -3 -I -B -X utf8 $manager --root $trial launch gemma
```

之后同一根不必再传模型仓路径。未设置时沿用固定 11434；设置无效时不猜。本机角色素材另按内包 doc/Windows-preview-release.md 准备。若需清除，使用同一根的 model-store clear，不会删模型。预览版本保有独立档案；显式激活已安装旧版时仍用其档案，冻结旧管理器不使用这个设置。没有自动迁移。
"""

SCRIPT = """
import json,os,sys,unittest
from pathlib import Path
from unittest.mock import Mock,patch

def guard(event,args):
    if event in ("socket.bind","socket.connect","subprocess.Popen","os.startfile"):
        raise AssertionError("offline installed fixture")
    if event=="import" and args[0].split(".")[0] in ("sounddevice","supertonic","onnxruntime","torch","sherpa_onnx"):
        raise AssertionError("no device or model runtime")
sys.addaudithook(guard)
installed=Path.cwd()
sys.path[:0]=[str(installed),sys.argv[1]]
import amadeus
from amadeus import windows_release as manager
from amadeus.local import GEMMA
assert Path(amadeus.__file__).resolve().parent.parent == installed
scope=sys.argv[2]
if scope=="suite":
    result=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromName(sys.argv[3]))
    if not result.wasSuccessful() or result.skipped:
        raise SystemExit(1)
    print(json.dumps({"checks": result.testsRun}))
elif scope=="route":
    root,model_store,assets=map(Path,sys.argv[3:6])
    old = sys.argv[6]=="old"
    with patch.object(manager.subprocess,"run",return_value=Mock(returncode=0)) as child:
        assert manager.launch(root,"gemma")==0
        gemma=child.call_args.args[0][7:]
        assert manager.launch(root,"live2d",assets)==0
        role=child.call_args.args[0][7:]
        if old:
            assert gemma==["amadeus.desktop","--local","--model",GEMMA]
            assert role==["amadeus.windows_material","live2d","--material-root",str(assets)]
        else:
            assert gemma==["amadeus.windows_material","gemma","--model-store",str(model_store)]
            assert role==["amadeus.windows_material","live2d","--material-root",str(assets),"--model-store",str(model_store)]
    print(json.dumps({"gemma":True,"live2d":True,"used_setting":not old}))
"""


def review_members(bundle, baseline):
    assert_members(bundle,set(baseline),VERSION)
    with ZipFile(bundle) as z:
        actual={name:sha256(z.read(name)).hexdigest() for name in baseline}
    diff={n for n in baseline if actual[n]!=baseline[n]}
    if diff!=set(REVIEWED) or any(actual[n]!=h for n,h in REVIEWED.items()):
        raise ValueError(f"Unexpected or unreviewed package delta: {sorted(diff)}")
    return len(diff)


def read_old():
    if checksum(OLD_OUTER)!=OLD_PIN:
        raise ValueError("frozen .113 archive changed")
    with ZipFile(OLD_OUTER) as old:
        old_bundle=old.read(OLD_BUNDLE)
        old_manager=old.read(OLD_MANAGER)
    with ZipFile(BytesIO(old_bundle)) as z:
        manifest=json.loads(z.read("manifest.json"))
        base={row["path"]:row["sha256"] for row in manifest["files"]}
    return old_bundle,old_manager,base


def ledger(outer,folder):
    if OUTER_PIN and checksum(outer)!=OUTER_PIN:
        raise ValueError("fixed outer archive checksum no longer matches")
    with ZipFile(outer) as z:
        names={BUNDLE,MANAGER,"README.md"}
        if len(z.namelist())!=4 or set(z.namelist())!=names|{"SHA256SUMS.json"}:
            raise ValueError("unexpected standalone archive inventory")
        sums=json.loads(z.read("SHA256SUMS.json"))
        if set(sums)!=names:
            raise ValueError("standalone digest inventory differs")
        for name,digest in sums.items():
            raw=z.read(name)
            if sha256(raw).hexdigest()!=digest:
                raise ValueError("standalone member digest differs")
            put(folder/name,raw)
    return sums


def run_proof(outer,review,old_bundle,old_manager,base):
    sums=ledger(outer,review)
    changed=review_members(review/BUNDLE,base)
    put(review/OLD_BUNDLE,old_bundle)
    print(json.dumps({"outer_sha256":checksum(outer),"members":len(base),"reviewed_changes":changed,
                      "payloads":sums}),flush=True)

    def control(execute,manager,root,case,env,*args):
        return json.loads(execute([sys.executable,"-I","-B","-X","utf8",str(manager),"--root",str(root),*map(str,args)],
                                  case,env).splitlines()[-1])

    def invoke(execute,installed,environ,case,*args):
        child=[sys.executable,"-I","-B","-X","utf8","-c",SCRIPT,str(case/"fixtures"),*map(str,args)]
        return json.loads(execute(child,installed,environ).splitlines()[-1])

    def prepare_suite(case):
        auditable=case/"fixtures"
        put(auditable/"tests/__init__.py",b"")
        for name in GROUPS.values():
            path=f"tests/{name}.py"
            put(auditable/path,preview._read_member(ROOT/path))
        original=preview._read_member(ROOT/"research/personality/model_trial.py").decode("utf8")
        definition=next(n for n in ast.parse(original).body if isinstance(n,ast.FunctionDef) and n.name=="panel")
        synthetic=ast.get_source_segment(original,definition)
        # Only the already reviewed synthetic panel generator, not any trial logic,
        # appears in the disposable fixture. No tests go into the product ZIP.
        for subpath in ("research","research/personality"):
            put(auditable/subpath/"__init__.py",b"")
        put(auditable/"research/personality/model_trial.py",("import struct,zlib\n"+synthetic+"\n").encode("utf8"))

    def actual_new_check(execute,installed,environ,case):
        root=installed.parent.parent
        prepare_suite(case)
        totals={scope:invoke(execute,installed,environ,case,"suite",f"tests.{name}")["checks"]
                for scope,name in GROUPS.items()}
        if any(totals[k]<v for k,v in {"opinion":4,"picture":4,"work":15,"setup":6}.items()):
            raise ValueError("insufficient installed business evidence")
        model_store=case/"existing synthetic model store"
        assets=case/"material-stub"
        model_store.mkdir()
        assets.mkdir()
        manager=case/"copy/manager.pyz"
        if control(execute,manager,root,case,environ,"model-store","show")!={"model_store":None}:
            raise RuntimeError("trial install preference unexpectedly present")
        result=control(execute,manager,root,case,environ,"model-store","set",model_store)
        if result!={"model_store":str(model_store)}:
            raise RuntimeError("installed manager did not save the chosen model store")
        routed=invoke(execute,installed,environ,case,"route",root,model_store,assets,"new")
        return {"counts":totals,"configure_once_then_safe_route":routed}

    def actual_return(execute,case,root,old,new,env,make_visible):
        model_store=case/"existing synthetic model store"
        assets=case/"material-stub"
        raw=(root/CONFIG).read_bytes()
        manager=case/"copy/manager.pyz"
        prior=case/OLD_MANAGER
        put(prior,old_manager)
        if control(execute,prior,root,case,env,"status")!={"active":old,"installed":[old,new]}:
            raise RuntimeError("frozen manager did not recognize rollback target")
        if control(execute,prior,root,case,env,"activate",old)!={"active":old}:
            raise RuntimeError("frozen manager could not activate its release")
        old_route=invoke(execute,root/"versions"/old,env,case,"route",root,model_store,assets,"old")
        if (root/CONFIG).read_bytes()!=raw:
            raise RuntimeError("rollback changed the saved preference")
        make_visible(new)
        if control(execute,manager,root,case,env,"model-store","show")!={"model_store":str(model_store)}:
            raise RuntimeError("new version did not preserve the saved preference")
        new_route=invoke(execute,root/"versions"/new,env,case,"route",root,model_store,assets,"new")
        return {"legacy_ignores_new_setting":not old_route["used_setting"],"new_setting_restored":new_route["used_setting"]}

    outcome=run(review/MANAGER,review/OLD_BUNDLE,review/BUNDLE,dates=True,private_probe=True,
                installed_check=actual_new_check,return_check=actual_return)
    print(json.dumps(outcome),flush=True)


def main():
    parser=ArgumentParser(description=__doc__)
    parser.add_argument("--replay",action="store_true",help="verify pinned output and replay isolated installation")
    opts=parser.parse_args()
    old_bundle,old_manager,base=read_old()
    with TemporaryDirectory(dir=ROOT/"build",prefix=".unified-followup114-") as tmp:
        stage=Path(tmp)
        if opts.replay:
            if not OUTER_PIN:
                raise ValueError("outer archive has not been pinned")
            run_proof(OUTER,stage/"isolated-review",old_bundle,old_manager,base)
            return
        snapshot(stage,set(base),VERSION)
        dist=stage/"build/windows-preview"
        review_members(dist/BUNDLE,base)
        blobs={name:preview._read_member(dist/name) for name in (BUNDLE,MANAGER)}
        blobs["README.md"]=INSTRUCTIONS.encode("utf8")
        blobs["SHA256SUMS.json"]=(json.dumps({n:sha256(raw).hexdigest() for n,raw in sorted(blobs.items())},indent=2)+"\n").encode("utf8")
        candidate=stage/OUTER.name
        with ZipFile(candidate,"x") as z:
            for name,raw in sorted(blobs.items()):
                preview._zip_entry(z,name,raw)
        run_proof(candidate,stage/"isolated-review",old_bundle,old_manager,base)
        preview._walk(OUTER.parent.parent,True)
        OUTER.parent.mkdir(exist_ok=True)
        publish([(candidate,OUTER)])
        print(OUTER.relative_to(ROOT))


if __name__=="__main__":
    main()
