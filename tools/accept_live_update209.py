"""Strict digest, prior UI paths, shared QQ cloud daily budget and synthetic slot acceptance."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

from tools.build_live_update209 import verify
from tools.accept_live_update207 import _PROBE as _PRIOR

_DESIGN=r"""
    hp=h.call("/admin")[1]
    need(b'id="sidebar"' in hp and b'data-view="overview"' in hp and b'data-view="stickers"' in hp,"admin_settings_shell")
    css=h.call("/admin.css")[1]
    need(b"#sidebar" in css and b"position:fixed" in css,"admin_sidebar_styles")
"""
_ANCHOR="    h.logout()"
if _PRIOR.count(_ANCHOR)!=1:raise RuntimeError("previous_probe_changed")
_PROBE=_PRIOR.replace(_ANCHOR,_DESIGN+"\n"+_ANCHOR,1).replace("stickerReviewOnly=True)))","stickerReviewOnly=True,adminSettingsSidebar=True)))")


def accept(path,expected):
    with tempfile.TemporaryDirectory(prefix="amadeus-slot209-") as folder:
        root=Path(folder).resolve();slot=root/"slot";scratch=root/"scratch";scratch.mkdir(mode=0o700)
        verified=verify(path,expected,extract=slot)
        env={k:v for k,v in os.environ.items() if k.upper() in {
            "PATH","PATHEXT","SYSTEMROOT","WINDIR","COMSPEC","PROGRAMFILES","PROGRAMFILES(X86)","NUMBER_OF_PROCESSORS"}}
        env.update({k:str(scratch) for k in ("TMP","TEMP","TMPDIR","HOME","USERPROFILE","LOCALAPPDATA")})
        run=subprocess.run([sys.executable,"-I","-S","-B","-X","utf8","-c",_PROBE,str(slot),str(scratch)],
            cwd=scratch,env=env,capture_output=True,timeout=90,creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
        if run.returncode:
            code=run.stderr.decode(errors="replace").splitlines()[-1:] or ["probe_failed"]
            raise RuntimeError("isolated product candidate: "+code[0][:180])
        return {**verified,**json.loads(run.stdout.decode("utf-8").splitlines()[-1])}


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("zip");p.add_argument("--sha256",required=True)
    args=p.parse_args();print(json.dumps(accept(args.zip,args.sha256),ensure_ascii=False))
if __name__=="__main__":main()

