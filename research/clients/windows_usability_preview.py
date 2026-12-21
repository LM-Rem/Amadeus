"""Lock, install, and verify one code-only Windows .116 usability preview."""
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
from research.clients.windows_privacy_preview import (
    OUTER as PRIOR, PIN as PRIOR_PIN, BUNDLE as PRIOR_BUNDLE, MANAGER as PRIOR_MANAGER,
    FIXTURE,
)
from tools import build_windows_preview as preview
from tools.build_windows_daily_candidate import publish, put

VERSION = "0.1.0-preview.116"
BUNDLE = f"Amadeus-{VERSION}.zip"
MANAGER = f"Amadeus-Manager-{VERSION}.pyz"
OUTER = ROOT/"build/windows-usability-preview"/f"Amadeus-Windows-Usability-{VERSION}.zip"
PIN = "36a6f6973fdb5645955e67b6c9f21dece1790c9ef280077f0b32e4dc73cac98a"
REVIEWED = {
    "amadeus/core.py": "2d6edcd0a30d0fe5e8f527324ed5f5e1750ebbd6bcc2e9a73b464ef9e77c62d0",
    "amadeus/desktop.py": "74c80e3ed5674b10506ad4a71b3aef44e1a2f1905caa195c8ec8eb97e3cf0e32",
    "amadeus/local_readiness.py": "47c4ee561e99cc5efefd07a33543c60be7711d4b880956ef3cfdf5cf9548a92f",
    "amadeus/readiness_panel.py": "68533b96a21225bddff6051b246fc588a224152bc19931126c32fffbf913c508",
    "amadeus/reflection.py": "fd73d50f85dd4b3078cf1f65702f61c85d7cd64c86dd8ae11f9a338502aaee75",
    "amadeus/session.py": "2bb9900494e40b163d43b68139912e5947c32d6e92e781c952369b01ee7c6311",
    "amadeus/speech_resume.py": "795e445bd7993738a57432bfb6e6da994c9f709f181cd65bc42e023f17657c70",
    "doc/P1使用手册.md": "ae94e41f8c23a402c9b61e222922d24e5bb283b9ac5a84a0fcd8c362ff70cd4b",
}
SUITES = {"startup":("tests.test_startup_model_status",4),
          "software_delivery":("tests.test_local_delivery",6),
          "reflection_eligibility":("tests.test_reflection",8),
          "diary_window":("tests.test_installed_pause.PausedDiaryWindow.test_hide_then_restore_live_source",1)}
PAUSED_WINDOW = '''
import tkinter as tk
from tests.test_diary_receipts import DiaryReceiptTest

class PausedDiaryWindow(DiaryReceiptTest):
    def report(self):
        self.delivery(self.request("diary",self.day))
        pane,=self.panes("本机日记预览")
        text,=[w for w in pane.winfo_children() if isinstance(w,tk.Text)]
        return text.get("1.0","end")

    def test_hide_then_restore_live_source(self):
        self.assertIn("合成甲原文",self.report())
        self.delivery(self.request("correct",("灯塔","普通合成主题")))
        self.delivery(self.request("mute",("灯塔",True)))
        self.assertIn("暂停召回",self.window.status.get())
        paused=self.report()
        self.assertIn("合成乙原文",paused)
        self.assertNotIn("合成甲原文",paused)
        self.delivery(self.request("private"))
        self.assertFalse(self.panes("本机日记预览"))
        self.delivery(self.request("private"))
        self.assertFalse(self.panes("本机日记预览"))
        self.assertNotIn("合成甲原文",self.report())
        self.delivery(self.request("mute",("灯塔",False)))
        self.assertIn("合成甲原文",self.report())
'''
GUIDE = f"""# Amadeus Windows 可用性试用 .116

主窗区分本机模型登记与验证；本窗固定声播放进度只代表软件排空，不等于人实际听见。暂停召回的来源不进入日记和反思；原文没有被删除。

独立预览不改默认、不覆盖旧包；安装和合成自检不连外网。只包含应用代码和操作说明，不附带模型、角色素材、音频、设置或个人记录。只使用可信来源的完整 ZIP，核对另行提供的 SHA-256。

解压到空目录。在 PowerShell 用已有 Python/Tk；不要把普通应用资料当作试用根。若要继续使用已有 .115 独立预览根，请明确选同一根；模型仓设置留在根内，两版本的资料仍相互独立。

```powershell
$trial = Join-Path $env:LOCALAPPDATA 'AmadeusUsabilityTrial-116'
$manager = './{MANAGER}'
py -3 -I -B -X utf8 $manager --root $trial verify ./{BUNDLE}
py -3 -I -B -X utf8 $manager --root $trial install ./{BUNDLE}
py -3 -I -B -X utf8 $manager --root $trial activate {VERSION}
py -3 -I -B -X utf8 $manager --root $trial launch smoke
```

合成自检不启动模型或设备；真实体验另按包内 doc/Windows-preview-release.md 准备本机模型及素材。已经安装 .115 才能显式切回。没有自动迁移或升级。
"""


def review(bundle,baseline):
    assert_members(bundle,set(baseline),VERSION)
    with ZipFile(bundle) as z:
        actual={n:sha256(z.read(n)).hexdigest() for n in baseline}
    delta={n for n in baseline if actual[n]!=baseline[n]}
    if delta!=set(REVIEWED) or any(actual[n]!=h for n,h in REVIEWED.items()):
        raise ValueError(f"refusing nonreviewed source differences: {sorted(delta)}")


def verify(artifact,review_dir,older,prior_manager,baseline):
    if PIN and checksum(artifact)!=PIN:
        raise ValueError("current preview SHA differs from its frozen pin")
    with ZipFile(artifact) as z:
        names={BUNDLE,MANAGER,"README.md"}
        if set(z.namelist())!=names|{"SHA256SUMS.json"} or len(z.namelist())!=4:
            raise ValueError("outer membership differs")
        sums=json.loads(z.read("SHA256SUMS.json"))
        if set(sums)!=names:
            raise ValueError("outer digest membership differs")
        for n,h in sums.items():
            raw=z.read(n)
            if sha256(raw).hexdigest()!=h or (n==MANAGER and raw!=prior_manager):
                raise ValueError("payload or unchanged manager digest differs")
            put(review_dir/n,raw)
    review(review_dir/BUNDLE,baseline)
    put(review_dir/PRIOR_BUNDLE,older)
    print(json.dumps({"outer_sha256":checksum(artifact),"members":len(baseline),"changes":len(REVIEWED),"sums":sums}),flush=True)

    def settings(execute,case,root,env,manager,*args):
        command=[sys.executable,"-I","-B","-X","utf8",str(manager),"--root",str(root),"model-store",*map(str,args)]
        return json.loads(execute(command,case,env).splitlines()[-1])

    def installed_suite(execute,installed,env,case):
        folder=case/"fixture"
        put(folder/"tests/__init__.py",b"")
        for name in ("startup_model_status","local_delivery","reflection","diary_receipts"):
            p=f"tests/test_{name}.py"
            put(folder/p,preview._read_member(ROOT/p))
        put(folder/"tests/test_installed_pause.py",PAUSED_WINDOW.encode("utf8"))
        result={}
        for scope,(module,count) in SUITES.items():
            checked=execute([sys.executable,"-I","-B","-X","utf8","-c",FIXTURE,str(folder),module],installed,env)
            actual=json.loads(checked.splitlines()[-1])["checks"]
            if actual!=count:
                raise ValueError(f"installed suite count differs: {scope}")
            result[scope]=actual
        store=case/"synthetic model directory"
        store.mkdir()
        expected={"model_store":str(store)}
        matching=case/"copy/manager.pyz"
        root=installed.parent.parent
        if settings(execute,case,root,env,matching,"set",store)!=expected:
            raise RuntimeError("saved model directory did not use preview root")
        if settings(execute,case,root,env,matching,"show")!=expected:
            raise RuntimeError("cached directory differs from explicit setting")
        return result

    def after_rollback(execute,case,root,old,new,env,make_visible):
        expected={"model_store":str(case/"synthetic model directory")}
        prior_bin=case/PRIOR_MANAGER
        put(prior_bin,prior_manager)
        if settings(execute,case,root,env,prior_bin,"show")!=expected:
            raise RuntimeError("frozen manager lost independent model setting on rollback")
        make_visible(new)
        if settings(execute,case,root,env,case/"copy/manager.pyz","show")!=expected:
            raise RuntimeError("model setting changed after return")
        return {"same_per_install_setting":True}

    result=run(review_dir/MANAGER,review_dir/PRIOR_BUNDLE,review_dir/BUNDLE,private_probe=True,
               installed_check=installed_suite,return_check=after_rollback)
    print(json.dumps(result),flush=True)


def main():
    parser=ArgumentParser(description=__doc__)
    parser.add_argument("--replay",action="store_true")
    args=parser.parse_args()
    if checksum(PRIOR)!=PRIOR_PIN:
        raise ValueError("frozen .115 outer archive differs")
    with ZipFile(PRIOR) as z:
        old=z.read(PRIOR_BUNDLE)
        prior_manager=z.read(PRIOR_MANAGER)
    with ZipFile(BytesIO(old)) as z:
        baseline={m["path"]:m["sha256"] for m in json.loads(z.read("manifest.json"))["files"]}
    with TemporaryDirectory(dir=ROOT/"build",prefix=".windows-usability116-") as work:
        stage=Path(work)
        if args.replay:
            if not PIN:
                raise ValueError("candidate pin not frozen")
            verify(OUTER,stage/"review",old,prior_manager,baseline)
            return
        snapshot(stage,set(baseline),VERSION)
        dist=stage/"build/windows-preview"
        review(dist/BUNDLE,baseline)
        payloads={n:preview._read_member(dist/n) for n in (BUNDLE,MANAGER)}
        payloads["README.md"]=GUIDE.encode("utf8")
        payloads["SHA256SUMS.json"]=(json.dumps({n:sha256(raw).hexdigest() for n,raw in sorted(payloads.items())},
                                                indent=2)+"\n").encode("utf8")
        candidate=stage/OUTER.name
        with ZipFile(candidate,"x") as output:
            for name,raw in sorted(payloads.items()):
                preview._zip_entry(output,name,raw)
        verify(candidate,stage/"review",old,prior_manager,baseline)
        preview._walk(OUTER.parent.parent,True)
        OUTER.parent.mkdir(exist_ok=True)
        publish([(candidate,OUTER)])
        print(OUTER.relative_to(ROOT))


if __name__=="__main__":
    main()
