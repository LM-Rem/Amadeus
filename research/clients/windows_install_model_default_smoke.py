"""Disposable installed model-store settings, .113 rollback and isolation."""
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from research.clients.windows_source_delivery import EXTRA, ROOT, assert_members, checksum, snapshot
from research.clients.windows_unified_trial import BUNDLE as OLD, MANAGER as OLD_MANAGER, OUTER, OUTER_PIN
from tools import build_windows_preview as preview

VERSION = "0.1.0-preview.990078"  # Temporary only; never placed in a publication directory.
LEGACY = "0.1.0-preview.113"
FIXTURE = r"""
import json, sys
from pathlib import Path
from unittest.mock import Mock, patch
def guard(event,args):
    if event in ("socket.bind","socket.connect","subprocess.Popen","os.startfile"):
        raise AssertionError("no connection or real launcher in simulated dispatch")
sys.addaudithook(guard)
home,first,second,chosen,alternate,assets,state= sys.argv[1:]
home,first,second,chosen,alternate,assets=map(Path,(home,first,second,chosen,alternate,assets))
sys.path.insert(0,str(Path.cwd()))
from amadeus import windows_release as manager
from amadeus.local import GEMMA
assert Path(manager.__file__).resolve().parent.parent==Path.cwd()
assert Path.cwd().parent.parent==home
results=[]
with patch.object(manager.subprocess,"run",return_value=Mock(returncode=0)) as run:
    def invoke(root,mode="gemma",override=None):
        assert manager.launch(root,mode,assets if mode=="live2d" else None,model_store=override)==0
        argc=run.call_args.args[0]
        return argc[7:]
    def chosen_by(root,mode,expected,override=None):
        argv=invoke(root,mode,override)
        if expected is not None:
            assert argv[0:2]==["amadeus.windows_material",mode] and argv[-2:]==["--model-store",str(expected)]
        elif mode=="gemma":
            assert argv==["amadeus.desktop","--local","--model",GEMMA]
        results.append(f"{state}/{mode}/"+("explicit" if override else "saved" if expected else "default"))
    if state=="save":
        chosen_by(first,"gemma",chosen)
        chosen_by(first,"live2d",chosen)
        chosen_by(second,"gemma",None)
        chosen_by(first,"gemma",alternate,alternate)
        count=run.call_count
        try:
            invoke(first,override=home/"invalid")
        except manager.ReleaseError:
            assert run.call_count==count
        else:
            raise AssertionError("invalid explicit choice cannot fall back")
    elif state=="invalid":
        count=run.call_count
        for mode in ("gemma","live2d"):
            try:
                invoke(first,mode)
            except manager.ReleaseError:
                assert run.call_count==count
            else:
                raise AssertionError("invalid saved choice must not dispatch")
        for mode,module in (("check","amadeus.startup_check"),("mock","amadeus.desktop"),
                            ("smoke","amadeus.windows_release")):
            assert invoke(first,mode)[0]==module
        chosen_by(first,"gemma",alternate,alternate)
    elif state=="old":
        chosen_by(first,"gemma",None)
        assert invoke(first,"live2d")==["amadeus.windows_material","live2d","--material-root",str(assets)]
        try:
            invoke(first,override=alternate)
        except manager.ReleaseError:
            pass
        else:
            raise AssertionError("legacy preview cannot receive a new explicit slot")
    elif state=="clear":
        chosen_by(first,"gemma",None)
        chosen_by(second,"gemma",None)
print(json.dumps(results))
"""


def run():
    if checksum(OUTER)!=OUTER_PIN:
        raise ValueError("frozen .113 differs")
    with TemporaryDirectory(dir=ROOT/"build",prefix=".install-default-smoke-") as work:
        lab=Path(work)
        stage=lab/"source"
        stage.mkdir()
        names=preview.ALLOWED|{EXTRA}
        snapshot(stage,names,VERSION)
        dist=stage/"build/windows-preview"
        new=dist/f"Amadeus-{VERSION}.zip"
        manager=dist/f"Amadeus-Manager-{VERSION}.pyz"
        assert_members(new,names,VERSION)
        with ZipFile(OUTER) as outer:
            for name in (OLD,OLD_MANAGER):
                (lab/name).write_bytes(outer.read(name))
        first,second,chosen,alternate,assets,appdata=[lab/n for n in
            ("first","second","recorded model store","temporary alternative","assets","ordinary substitute")]
        for p in (chosen,alternate,assets,appdata):
            p.mkdir()
        ordinary=appdata/"Amadeus"
        ordinary.mkdir()
        sentinel=ordinary/"p1.sqlite3"
        sentinel.write_bytes(b"ordinary sentinel, not a database")
        env={**os.environ,"APPDATA":str(appdata),"LOCALAPPDATA":str(appdata),
             "OLLAMA_MODELS":str(lab/"not the chosen folder")}

        def cli(app,root,*args,expect=0):
            child=subprocess.run([sys.executable,"-I","-B","-X","utf8",str(app),"--root",str(root),*map(str,args)],
                                 cwd=lab,env=env,timeout=30,encoding="utf8",capture_output=True)
            if child.returncode!=expect:
                raise RuntimeError((child.stderr or child.stdout)[-2200:])
            return child.stdout

        for root in (first,second):
            cli(manager,root,"install",new)
            cli(manager,root,"activate",VERSION)
        cli(lab/OLD_MANAGER,first,"install",lab/OLD)
        old_status=json.loads(cli(lab/OLD_MANAGER,first,"status"))
        assert old_status=={"active":VERSION,"installed":sorted([LEGACY,VERSION])}
        assert json.loads(cli(manager,first,"model-store","show"))=={"model_store":None}
        assert json.loads(cli(manager,first,"model-store","set",chosen))=={"model_store":str(chosen)}
        assert json.loads(cli(manager,first,"model-store","show"))=={"model_store":str(chosen)}
        assert json.loads(cli(manager,second,"model-store","show"))=={"model_store":None}
        config=first/"model-store.local.json"
        saved=config.read_bytes()

        def simulated(label):
            proc=subprocess.run([sys.executable,"-I","-B","-X","utf8","-c",FIXTURE,
                                 *map(str,(first,first,second,chosen,alternate,assets,label))],
                                cwd=first/"versions"/VERSION,env=env,timeout=30,encoding="utf8",capture_output=True)
            if proc.returncode:
                raise RuntimeError((proc.stderr or proc.stdout)[-2600:])
            return json.loads(proc.stdout.splitlines()[-1])

        checks=simulated("save")
        config.write_bytes(b"synthetic invalid profile choice")
        cli(manager,first,"model-store","show",expect=2)
        checks.extend(simulated("invalid"))
        cli(manager,first,"activate",LEGACY)
        cli(lab/OLD_MANAGER,first,"activate",LEGACY)
        assert json.loads(cli(lab/OLD_MANAGER,first,"status"))=={"active":LEGACY,"installed":sorted([LEGACY,VERSION])}
        checks.extend(simulated("old"))
        assert config.read_bytes()==b"synthetic invalid profile choice"
        config.write_bytes(saved)
        cli(manager,first,"activate",VERSION)
        checks.extend(simulated("save"))
        assert json.loads(cli(manager,first,"model-store","clear"))=={"model_store":None}
        assert not config.exists()
        checks.extend(simulated("clear"))
        assert not (second/config.name).exists()
        assert not list(first.glob(".p11-model-store-*"))
        assert sentinel.read_bytes()==b"ordinary sentinel, not a database"
        print(json.dumps({"temporary_version":VERSION,"rollback":[VERSION,LEGACY,VERSION],
                          "dispatch_checks":checks,"config_absent_after_clear":True,
                          "second_install_unchanged":True,"ordinary_sentinel_untouched":True}))
    assert checksum(OUTER)==OUTER_PIN


if __name__=="__main__":
    run()
