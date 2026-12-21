"""Install frozen .113 in a disposable root and inspect its routing with only mock I/O."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from research.clients.windows_unified_trial import BUNDLE, MANAGER, OUTER, OUTER_PIN, ROOT, VERSION

FIXTURE = r"""
import sys
from pathlib import Path
from unittest.mock import Mock,patch
def guard(event,args):
    if event in ("socket.bind","socket.connect","subprocess.Popen","os.startfile"):
        raise RuntimeError("fixture must never open sockets or launch owner services")
sys.addaudithook(guard)
install_root,material = map(Path,sys.argv[1:3])
sys.path.insert(0,str(Path.cwd()))
from amadeus import __file__ as package
from amadeus import desktop, windows_release as release, windows_material as mat, avatar
from amadeus import local_readiness as readiness, ollama_service as routing
from amadeus.local import GEMMA
import json
assert Path(package).resolve().parent.parent == Path.cwd()
assert Path.cwd().parent.parent == install_root
with patch.object(release.subprocess,"run",return_value=Mock(returncode=0)) as child:
    assert release.launch(install_root,"gemma")==0
    args, opts=child.call_args
    assert args[0][-4:]==["amadeus.desktop","--local","--model",GEMMA]
    assert opts["env"]["OLLAMA_MODELS"]==str(material/"synthetic-models")
    assert release.launch(install_root,"live2d",material)==0
    assert child.call_args.args[0][-4:]==["amadeus.windows_material","live2d","--material-root",str(material)]
checked=[]
def fake_session(_path,provider,*args,**kwargs):
    assert provider.name=="ollama" and provider.port==11434 and provider.model==GEMMA
    checked.append(provider.port)
    return Mock()
def register_only(path):
    if path=="/api/version":
        return {"version":"synthetic"}
    assert path in ("/api/tags","/api/ps")
    return {"models":[]}
with (patch.object(desktop,"Session",side_effect=fake_session),
      patch.object(desktop,"Window",return_value=Mock()),
      patch.object(desktop.tk,"Tk",return_value=Mock()),
      patch("sys.argv",["desktop","--local","--model",GEMMA]),
      patch.object(desktop.LocalOllama,"start_for",side_effect=AssertionError("installed gemma must not start service"))):
    desktop.main()
with (patch("amadeus.session.Session",side_effect=fake_session),
      patch.object(desktop,"Window",return_value=Mock()),
      patch.object(desktop.tk,"Tk",return_value=Mock()),
      patch.object(avatar,"find_browser",return_value=True)):
    assert mat.launch_window("live2d",{},material)==0
assert checked==[11434,11434]
inspect = readiness.inspect
with patch.object(readiness,"inspect",side_effect=lambda model: inspect(model,register_only)):
    installed_result=mat.resident_check()
    assert installed_result=={"service":"responsive","installed":False,"resident":False,"ready_for_qualification":False}
with (patch.object(routing,"target_registered",side_effect=lambda model,port: port==11435),
      patch.object(routing,"available",return_value=True),patch.object(routing,"local_port",return_value=11435),
      patch.object(routing.LocalOllama,"_launch",autospec=True) as start):
    launch=routing.LocalOllama()
    def simulate_launch(instance,port,folder):
        assert folder==material/"synthetic-models" and port==11435
        instance.process=Mock()
        instance.process.poll.return_value=None
        return True
    start.side_effect=simulate_launch
    assert launch.start_for(GEMMA) and launch.port==11435
print(json.dumps({"installed_gemma":checked[0],"installed_live2d":checked[1],
                  "empty_registry":installed_result,"explicit_source_route":launch.port}))
"""


def run():
    if os.name != "nt":
        raise ValueError("installed preview only runs on Windows")
    if hashlib.sha256(OUTER.read_bytes()).hexdigest()!=OUTER_PIN:
        raise ValueError("unexpected installed trial archive")
    with TemporaryDirectory(dir=ROOT/"build",prefix=".first-run113-") as temp:
        lab=Path(temp)
        models=lab/"materials/synthetic-models"
        models.mkdir(parents=True)
        fake=lab/"fake-appdata"
        fake.mkdir()
        installed=lab/"install"
        with ZipFile(OUTER) as z:
            for name in (BUNDLE,MANAGER):
                (lab/name).write_bytes(z.read(name))
        manager=[sys.executable,"-I","-B","-X","utf8",str(lab/MANAGER),"--root",str(installed)]
        env={**os.environ,"APPDATA":str(fake),"LOCALAPPDATA":str(fake),"OLLAMA_MODELS":str(models)}
        for argv in (("verify",lab/BUNDLE),("install",lab/BUNDLE),("activate",VERSION)):
            subprocess.run([*manager,*map(str,argv)],cwd=lab,env=env,check=True,timeout=30,capture_output=True)
        check=subprocess.run([*manager,"launch","check"],cwd=lab,env=env,timeout=30,capture_output=True)
        if check.returncode not in (0,2):
            raise ValueError("installed first-run dependency check did not execute")
        result=subprocess.run([sys.executable,"-I","-B","-X","utf8","-c",FIXTURE,
                               str(installed),str(models.parent)],cwd=installed/"versions"/VERSION,
                              env=env,timeout=30,encoding="utf8",capture_output=True)
        if result.returncode:
            raise RuntimeError(result.stderr[-2400:])
        print(json.dumps({"installed":VERSION,"dependency_check":check.returncode,
                          "simulated_routes":json.loads(result.stdout.splitlines()[-1]),
                          "owner_service_accessed":False}))


if __name__ == "__main__":
    run()
