"""Isolated source-slot acceptance for native component memory and Memory Lab."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from tools.build_live_update251 import verify
from tools.accept_live_update244 import _PROBE as _PRIOR

_EXTRA=r"""
import os
from amadeus.web_component_persistent_host import NodeSpec,FORMAT,MARKER,persistent_host
from amadeus.web_component_external_witness import ComponentExternalWitness
from amadeus.web_component_witness_recovery import recover_local
from amadeus.web_memory_component_index import ComponentMemoryIndex
from amadeus import web_component_cutover,web_component_perception,web_component_persistent_qq,web_component_recall_strategy,web_component_resident_planner
root251=scratch/"persistent251";root251.mkdir(mode=0o700)
state251=root251/"pc";floor251=root251/"floor-pc";ext251=root251/"independent";peer251=root251/"cloud";pf251=root251/"floor-cloud"
for path251 in (state251,floor251,ext251,peer251,pf251):path251.mkdir(mode=0o700)
(state251/"admin").mkdir(mode=0o700)
pair251=str(uuid4());native251=state251/"native.db";nativefloor251=floor251/"native.floor";witness251=ext251/"external.db"
with closing(ComponentStore.initialize(native251,nativefloor251,pair=pair251,node="pc")) as left251,closing(ComponentStore.initialize(peer251/"native.db",pf251/"native.floor",pair=pair251,node="cloud")) as right251:
    saved251,_=left251.append_turn(str(uuid4()),"PersistentMarker251","はい。｜明白。",context=left251.freeze((),mode="normal"),mode="normal")
    ComponentMemoryIndex.initialize(state251/"search.db",left251).close()
    ComponentExternalWitness.initialize(witness251,[left251,right251])
mark251=state251/MARKER;mark251.write_text(json.dumps({"format":FORMAT,"pair":pair251,"node":"pc","purpose":"synthetic-fixture"}),encoding="utf8")
if os.name=="posix":
    for f251 in (mark251,native251,nativefloor251,state251/"search.db",witness251,Path(key)):f251.chmod(0o600)
spec251=NodeSpec(state251,nativefloor251,witness251,Path(leaf),Path(key),pair251,"pc")
for attempt251 in range(2):
    with persistent_host(spec251,pw,allow_start=True,synthetic_fixture=True) as server251:
        ports.add(server251.server_port)
        try:
            browser251=Browser244(server251,ca)
            need(browser251.call("/api/login",{"device_name":"fixture251","password":pw})[0]==200,"persistent_login")
            need(b"PersistentMarker251" in browser251.call("/api/state")[1],"persistent_existing_memory")
            if attempt251==0:
                need(browser251.call("/api/current76/new",{"op_id":str(uuid4()),"text":"AfterRestart251","confirm_current_text":True})[0]==200,"persistent_native_write")
            else:need(b"AfterRestart251" in browser251.call("/api/state")[1],"persistent_restart")
        finally:ports.discard(server251.server_port)
with closing(ComponentStore(native251,nativefloor251,pair=pair251,node="pc")) as old251:
    op251=str(uuid4());ComponentExternalWitness(witness251,pair251).reserve_withdrawal(old251,op251,"turn",saved251.operation)
need(recover_local(spec251,op251,allow_recovery=True,synthetic_fixture=True)["ok"],"persistent_exact_withdrawal_recovery")
with persistent_host(spec251,pw,allow_start=True,synthetic_fixture=True) as server251:
    ports.add(server251.server_port)
    try:
        browser251=Browser244(server251,ca);need(browser251.call("/api/login",{"device_name":"fixture251","password":pw})[0]==200,"persistent_recovered_login")
        need(b"PersistentMarker251" not in browser251.call("/api/state")[1],"persistent_revoked_source_absent")
        need(b"AfterRestart251" in browser251.call("/api/state")[1],"persistent_independent_source_retained")
    finally:ports.discard(server251.server_port)
"""
_ANCHOR="for n,m in sys.modules.copy().items():"
if _PRIOR.count(_ANCHOR)!=1:raise RuntimeError("previous_probe_changed")
_PROBE=_PRIOR.replace(_ANCHOR,_EXTRA+"\n"+_ANCHOR,1).replace(
    "nativeAdminWithdrawal=True)))",
    "nativeAdminWithdrawal=True,componentPersistentRestart=True,componentWitnessRecovery=True)))")


def accept(path,expected):
    with tempfile.TemporaryDirectory(prefix="amadeus-slot251-") as folder:
        root=Path(folder).resolve();slot=root/"slot";scratch=root/"scratch";scratch.mkdir(mode=0o700)
        verified=verify(path,expected,extract=slot)
        env={k:v for k,v in os.environ.items() if k.upper() in {
            "PATH","PATHEXT","SYSTEMROOT","WINDIR","COMSPEC","PROGRAMFILES","PROGRAMFILES(X86)","NUMBER_OF_PROCESSORS"}}
        env.update({k:str(scratch) for k in ("TMP","TEMP","TMPDIR","HOME","USERPROFILE","LOCALAPPDATA")})
        probe=scratch/"synthetic_probe251.py";probe.write_text(_PROBE,encoding="utf-8")
        run=subprocess.run([sys.executable,"-I","-S","-B","-X","utf8",str(probe),str(slot),str(scratch)],
            cwd=scratch,env=env,capture_output=True,timeout=150,creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
        if run.returncode:
            code=run.stderr.decode(errors="replace").splitlines()[-1:] or ["probe_failed"]
            raise RuntimeError("isolated product candidate: "+code[0][:180])
        return {**verified,**json.loads(run.stdout.decode("utf-8").splitlines()[-1])}


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("zip");p.add_argument("--sha256",required=True)
    args=p.parse_args();print(json.dumps(accept(args.zip,args.sha256),ensure_ascii=False))
if __name__=="__main__":main()