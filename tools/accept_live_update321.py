"""Isolated source-slot acceptance for native component memory and Memory Lab."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from tools.build_live_update321 import verify
from tools.accept_live_update312 import _PROBE as _PRIOR

_EXTRA=r"""
from tools import component_personal_recovery315,component_pc_managed316,component_cloud_credentials317
from amadeus import web_component_systemd_credential317
"""
_ANCHOR="for n,m in sys.modules.copy().items():"
if _PRIOR.count(_ANCHOR)!=1:raise RuntimeError("previous_probe_changed")
_PROBE=_PRIOR.replace(_ANCHOR,_EXTRA+"\n"+_ANCHOR,1).replace(
    "formalMemoryMediaTransportImports=True)))",
    "formalMemoryMediaTransportImports=True,personalCredentialToolsImported=True)))")

def accept(path,expected):
    with tempfile.TemporaryDirectory(prefix="amadeus-slot321-") as folder:
        root=Path(folder).resolve();slot=root/"slot";scratch=root/"scratch";scratch.mkdir(mode=0o700)
        verified=verify(path,expected,extract=slot)
        from tools.component_control_boot282 import verify as independent_verify
        attested=independent_verify(slot,Path(path).absolute(),expected)
        if attested['release_sha256']!=expected:raise RuntimeError('independent_slot_digest')
        verified['independentBootstrapAttestation']=True
        env={k:v for k,v in os.environ.items() if k.upper() in {
            "PATH","PATHEXT","SYSTEMROOT","WINDIR","COMSPEC","PROGRAMFILES","PROGRAMFILES(X86)","NUMBER_OF_PROCESSORS"}}
        env.update({k:str(scratch) for k in ("TMP","TEMP","TMPDIR","HOME","USERPROFILE","LOCALAPPDATA")})
        probe=scratch/"synthetic_probe321.py";probe.write_text(_PROBE,encoding="utf-8")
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