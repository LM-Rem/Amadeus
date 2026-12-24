"""Strict digest, prior UI paths, shared QQ cloud daily budget and synthetic slot acceptance."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

from tools.build_live_update207 import verify
from tools.accept_live_update201 import _PROBE as _PRIOR

_HARDENING=r"""
    csrf=h.csrf;h.csrf=""
    need(h.call("/api/logout",{})[0]==403,"admin_invalid_logout_denied")
    h.csrf=csrf
    need(h.api("admin/persona",{"action":"save","expectedRev":1,"personaId":"kurisu-v5","instructions":"合成复核"})["rev"]==2,"admin_bad_request_no_revocation")
    from base64 import b64encode
    import struct,zlib
    def chunk(tag,data):return struct.pack(">I",len(data))+tag+data+struct.pack(">I",zlib.crc32(tag+data))
    png=b"\x89PNG\r\n\x1a\n"+chunk(b"IHDR",struct.pack(">IIBBBBB",1,1,8,2,0,0,0))+chunk(b"IDAT",zlib.compress(b"\x00\xff\xc0\x00"))+chunk(b"IEND",b"")
    draft=h.api("admin/stickers",{"action":"list"})["revision"]
    d=h.api("admin/stickers",{"action":"add","revision":draft,"id":"fixture207","label":"fixture","mime":"image/png","data":b64encode(png).decode()})
    r=h.api("admin/stickers",{"action":"prepare","revision":d["revision"]})
    need(r["status"]=="prepared_not_published" and r["plan"]["added"]==["fixture207"],"sticker_review_prepared")
    need(h.api("admin/stickers",{"action":"check","revision":d["revision"],"sha256":r["sha256"]})["status"]=="current_not_published","sticker_review_check")
    need(not h.api("admin/stickers",{"action":"list"})["active"],"sticker_review_no_publish")
"""
_ANCHOR="    h.logout()"
if _PRIOR.count(_ANCHOR)!=1:raise RuntimeError("previous_probe_changed")
_PROBE=_PRIOR.replace(_ANCHOR,_HARDENING+"\n"+_ANCHOR,1).replace("pcAdminShared=True)))","pcAdminShared=True,adminAuthHardening=True,stickerReviewOnly=True)))")


def accept(path,expected):
    with tempfile.TemporaryDirectory(prefix="amadeus-slot207-") as folder:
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

