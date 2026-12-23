"""Prove frozen #136 code rejects the explicitly isolated AMF2 candidate, only synthetic directories."""
from pathlib import Path
from tempfile import TemporaryDirectory
import hashlib
import json
import os
import subprocess
import sys
from uuid import uuid4

from tools.build_live_update136 import verify
from amadeus.web_chat_withdrawal import init_candidate, ChatPairV2

OLD_SHA="25b03c9ff063c17401978d6171fdfb74b600abb32eee0f40609fede6540ede18"
OLD_BUNDLE=Path(__file__).resolve().parents[2]/"build/product136/25b03c9ff063c174/Amadeus-Product136-Code.zip"
_PROBE=r"""
from pathlib import Path
import sys,json
slot=Path(sys.argv[1]).resolve();sys.path.insert(0,str(slot))
from amadeus import web_provider_service as gate
assert Path(gate.__file__).is_relative_to(slot)
new,old=map(Path,sys.argv[2:])
for factory in (gate._Store,gate._Pair):
    try:
        handle=factory(new,"cloud")
    except ValueError as exc:
        assert str(exc)=="not_replica_database",str(exc)
    else:
        raise RuntimeError("frozen AMF1 unexpectedly opened AMF2")
pair=gate._Pair(old,"cloud")
try:
    assert pair.store.state()["messages"]==[]
finally:pair.stop()
print(json.dumps({"oldStoreDeniedV2":True,"oldPairDeniedV2":True,"oldOwnStoreWorks":True}))
"""


def hashes(directory):
    return {p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in directory.iterdir() if p.is_file()}


def run():
    with TemporaryDirectory(prefix="amadeus-amf2-slot-fence-") as path:
        root=Path(path).resolve();slot=root/"old-slot";verify(OLD_BUNDLE,OLD_SHA,extract=slot)
        newdir=root/"new-v2";pair=init_candidate(newdir,"cloud");newdb=pair.store.path
        secret="SYNTHETIC-WITHDRAWN-142-NOT-REAL";op=str(uuid4())
        try:
            pair.finish(pair.prepare(secret),op,"テストです。｜临时合成答案。")
            assert secret in str(pair.state()["messages"])
            pair.withdraw(str(uuid4()),op)
            assert secret not in str(pair.state()["messages"])
        finally:pair.stop()
        for f in newdir.iterdir():
            if f.is_file():assert secret.encode() not in f.read_bytes(),"ordinary_body_remains"
        before=hashes(newdir)
        olddir=root/"old-v1";olddir.mkdir(mode=0o700);old=olddir/"web-state.sqlite3"
        env={k:v for k,v in os.environ.items() if k.upper() in {"PATH","PATHEXT","SYSTEMROOT","WINDIR","COMSPEC","PROGRAMFILES","PROGRAMFILES(X86)"}}
        env.update({k:str(root) for k in ("HOME","USERPROFILE","LOCALAPPDATA","TMP","TMPDIR","TEMP")})
        subprocess_result=subprocess.run([sys.executable,"-I","-S","-B","-X","utf8","-c",_PROBE,str(slot),str(newdb),str(old)],
            cwd=root,env=env,capture_output=True,timeout=45,creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
        if subprocess_result.returncode:raise RuntimeError(subprocess_result.stderr.decode(errors="replace").splitlines()[-1])
        assert before==hashes(newdir),"old_code_changed_amf2"
        old_before=hashes(olddir)
        try:ChatPairV2(old,"cloud")
        except ValueError:pass
        else:raise RuntimeError("new AMF2 unexpectedly opened AMF1")
        assert old_before==hashes(olddir),"new_code_changed_amf1"
        pair=ChatPairV2(newdb,"cloud")
        try:assert pair.store.state()["messages"]==[]
        finally:pair.stop()
        return {**json.loads(subprocess_result.stdout.decode().splitlines()[-1]),"newDeniedV1":True,
                "v2WithdrawnBeforeOldOpen":True,"unchangedV2Bytes":True,"unchangedV1Bytes":True,"newOwnStoreWorks":True}

if __name__=="__main__":print(json.dumps(run()))
