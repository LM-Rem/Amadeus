"""Disposable, non-product installed preview of explicit Ollama model-store routing."""
from pathlib import Path
import json
import os
import subprocess
import sys
from tempfile import TemporaryDirectory

from research.clients.windows_source_delivery import EXTRA, ROOT, assert_members, checksum, snapshot
from research.clients.windows_unified_trial import OUTER, OUTER_PIN
from tools import build_windows_preview as preview

VERSION = "0.1.0-preview.990077"  # Exists only inside a temporary test directory.
FIXTURE = r"""
import os, json, sys
from pathlib import Path
from unittest.mock import Mock,patch

def guard(event,args):
    if event in ("socket.bind","socket.connect","subprocess.Popen","os.startfile"):
        raise AssertionError("real devices, addresses or process launches are forbidden in this fixture")
    if event=="import" and args[0].split(".")[0] in ("sounddevice","supertonic","torch","onnxruntime"):
        raise AssertionError("this route fixture must not open physical devices or load models")
sys.addaudithook(guard)
sys.path.insert(0,str(Path.cwd()))
from amadeus import __file__ as package
from amadeus import avatar, desktop, ollama_service as route, windows_release as release, windows_material as material
from amadeus.local import GEMMA
install,models,assets=map(Path,sys.argv[1:4])
assert Path(package).resolve().parent.parent==Path.cwd() and Path.cwd().parent.parent==install
assert Path(os.environ["OLLAMA_MODELS"])!=models
port=39177
result=[]

def scenario(mode, scenario):
    starts, clients=[], []
    process=Mock()
    process.poll.side_effect=[None,1,1] if scenario=="stale" else None
    process.poll.return_value=None
    def catalog(model, address):
        assert model==GEMMA and address in (route.PORT,port)
        if address==route.PORT:
            return scenario=="existing"
        return scenario in ("owned","stale","cleanup_fault")
    def spawn(command, **kwargs):
        assert command==["fixture-only.exe","serve"]
        assert kwargs["env"]["OLLAMA_HOST"]==f"127.0.0.1:{port}"
        assert kwargs["env"]["OLLAMA_MODELS"]==str(models)
        assert kwargs["env"]["OLLAMA_NO_CLOUD"]=="1"
        starts.append(command)
        return process
    def session(_path,client,**kwargs):
        assert client.model==GEMMA
        clients.append(client.port)
        return Mock()
    def child(command, **kwargs):
        assert kwargs["cwd"]==Path.cwd() and command[7]=="amadeus.windows_material"
        with patch.dict(os.environ,kwargs["env"],clear=True):
            return Mock(returncode=material.main(command[8:]))
    material_root=assets if mode=="live2d" else None
    fake_window=Mock()
    if scenario=="cleanup_fault":
        fake_window.speaker.close.side_effect=RuntimeError("simulated output cleanup failure")
    with (patch.object(route,"target_registered",side_effect=catalog),
          patch.object(route,"available",return_value=True),
          patch.object(route,"local_port",return_value=port),
          patch.object(route,"configured_models",side_effect=AssertionError("explicit route used inherited models")),
          patch.object(route.shutil,"which",return_value="fixture-only.exe"),
          patch.object(route.subprocess,"Popen",side_effect=spawn),
          patch.object(release.subprocess,"run",side_effect=child),
          patch.object(material,"load",return_value={}),
          patch.object(avatar,"find_browser",return_value=True),
          patch.object(desktop,"Window",return_value=fake_window) as window,
          patch.object(desktop.tk,"Tk",return_value=Mock()),
          patch.object(desktop,"Session",side_effect=session),
          patch("amadeus.session.Session",side_effect=session)):
        try:
            code=release.launch(install,mode,material_root,model_store=models)
        except RuntimeError as exc:
            assert scenario=="cleanup_fault" and str(exc)=="simulated output cleanup failure"
            assert clients==[port]
            code=2
        if scenario=="cleanup_fault":
            window.assert_called_once()
        elif scenario in ("existing","owned"):
            want_port=route.PORT if scenario=="existing" else port
            assert code==0 and clients==[want_port]
            window.assert_called_once()
        else:
            assert code==2 and not clients
            window.assert_not_called()
    if scenario=="existing":
        assert not starts
        process.terminate.assert_not_called()
    else:
        assert len(starts)==1
        if scenario=="stale":
            process.terminate.assert_not_called()
        else:
            process.terminate.assert_called_once()
            process.wait.assert_called_once_with(2)
    result.append({"mode":mode,"state":scenario,"accepted":code==0,"window":bool(clients),
                   "port":clients[0] if clients else None, "owned_start":bool(starts)})

for mode in ("gemma","live2d"):
    for state in ("existing","owned","absent","stale","cleanup_fault"):
        scenario(mode,state)
with patch.object(release.subprocess,"run",return_value=Mock(returncode=0)) as runner:
    assert release.launch(install,"gemma")==0
    assert runner.call_args.args[0][-4:]==["amadeus.desktop","--local","--model",GEMMA]
print(json.dumps(result))
"""


def run():
    if checksum(OUTER)!=OUTER_PIN:
        raise ValueError("frozen .113 package differs")
    with TemporaryDirectory(dir=ROOT/"build",prefix=".installed-model-store-test-") as temp:
        lab=Path(temp)
        stage=lab/"source"
        stage.mkdir()
        names=preview.ALLOWED|{EXTRA}
        snapshot(stage,names,VERSION)
        dist=stage/"build/windows-preview"
        bundle=dist/f"Amadeus-{VERSION}.zip"
        manager=dist/f"Amadeus-Manager-{VERSION}.pyz"
        assert_members(bundle,names,VERSION)
        actual=lab/"installed"
        appdata=lab/"standalone-appdata"
        appdata.mkdir()
        models=lab/"selected models"
        models.mkdir()
        wrong=lab/"never selected models"
        wrong.mkdir()
        assets=lab/"selected assets"
        assets.mkdir()
        env={**os.environ,"APPDATA":str(appdata),"LOCALAPPDATA":str(appdata),"OLLAMA_MODELS":str(wrong)}
        command=[sys.executable,"-I","-B","-X","utf8",str(manager),"--root",str(actual)]
        for args in (("verify",bundle),("install",bundle),("activate",VERSION)):
            subprocess.run([*command,*map(str,args)],cwd=dist,env=env,check=True,timeout=30,capture_output=True)
        refusals=[("check",models),("gemma",lab/"missing"),("gemma",actual),("gemma",appdata/"Amadeus")]
        for mode,where in refusals:
            child=subprocess.run([*command,"launch",mode,"--model-store",str(where)],cwd=dist,
                                 env=env,timeout=20,capture_output=True)
            if child.returncode!=2 or b"Traceback" in child.stderr:
                raise RuntimeError("invalid manager input should fail closed")
        result=subprocess.run([sys.executable,"-I","-B","-X","utf8","-c",FIXTURE,str(actual),str(models),str(assets)],
                              cwd=actual/"versions"/VERSION,env=env,timeout=20,encoding="utf8",capture_output=True)
        if result.returncode:
            raise RuntimeError((result.stderr or result.stdout)[-2600:])
        print(json.dumps({"test_only_version":VERSION,"manager_refusals":len(refusals),
                          "installed_routes":json.loads(result.stdout.splitlines()[-1]),
                          "published":False}))
    assert checksum(OUTER)==OUTER_PIN


if __name__=="__main__":
    run()
