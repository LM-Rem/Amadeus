"""Independently verify the prior #142/r2 actual code cannot read a migrated AMF2/s4 candidate."""
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4
import hashlib
import json
import os
import subprocess
import sys

from tools.build_live_update142 import verify
from research.clients.web_amf2_migration145 import create_fixture, migrate_fixture, open_migrated

OLD_SHA="1913cb93db9eac9600f3cd9f6f73f2d32fa2a75e147983281648f37ed8f33d0a"
OLD_BUNDLE=Path(__file__).resolve().parents[2]/"build/product142/1913cb93db9eac96/Amadeus-Product142-Code.zip"
_OLD=r"""
from pathlib import Path
import sys,json
slot=Path(sys.argv[1]).resolve();sys.path.insert(0,str(slot))
from amadeus import web_provider_service as gate,web_chat_withdrawal as v2
assert Path(gate.__file__).is_relative_to(slot) and Path(v2.__file__).is_relative_to(slot)
migrated=Path(sys.argv[2]);source=Path(sys.argv[3]);own=gate._Store(source,"cloud")
assert "SYNTHETIC-MIGRATION-149-FIRST" in str(own.state()["messages"])
for cls in (gate._Store,gate._Pair,v2.ChatPairV2):
    try:handle=cls(migrated,"cloud")
    except (ValueError,RuntimeError):pass
    else:raise RuntimeError("released old schema unexpectedly opened migrated store")
print(json.dumps({"oldAMF1DeniedS4":True,"oldAMF2S3DeniedS4":True,"oldSourceStillWorks":True}))
"""


def hashes(directory):
    return {p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in directory.iterdir() if p.is_file()}


def run():
    with TemporaryDirectory(prefix="amadeus-migration-slot-fence-") as path:
        root=Path(path).resolve();slot=root/"prior-slot";verify(OLD_BUNDLE,OLD_SHA,extract=slot)
        f=create_fixture(root/"only-synthetic")
        first=str(uuid4());second=str(uuid4())
        f.cloud.state("chat",{"op_id":first,"text":"SYNTHETIC-MIGRATION-149-FIRST"})
        f.pc.state("chat",{"op_id":second,"text":"SYNTHETIC-MIGRATION-149-INDEPENDENT"})
        f.settle();f.stop();source_paths=(f.cloud.store.path,f.pc.store.path)
        source_before={str(p):hashes(p.parent) for p in source_paths}
        migrate_fixture(f)
        assert source_before=={str(p):hashes(p.parent) for p in source_paths},"source_modified_by_migration"
        pair=open_migrated(f,"cloud")
        try:
            migrated=pair.store.path
            legacy=pair.legacy_source(first)
            assert "SYNTHETIC-MIGRATION-149-FIRST" in str(legacy) and legacy["history_provenance"]=="unknown"
            try:pair.withdraw(str(uuid4()),first)
            except ValueError as exc:assert str(exc)=="legacy_collateral_confirmation_required"
            else:raise RuntimeError("legacy_collateral_without_confirmation")
            pair.withdraw(str(uuid4()),first,accept_unknown_collateral=True)
            assert "SYNTHETIC-MIGRATION-149-FIRST" not in str(pair.state()["messages"])
            try:pair.legacy_source(first)
            except KeyError:pass
            else:raise RuntimeError("withdrawn_legacy_still_readable")
            retained=pair.legacy_source(second)
            assert retained["question"]=="SYNTHETIC-MIGRATION-149-INDEPENDENT" and retained["answer"] is None
            assert retained["unavailable_reason"]=="legacy_unknown_after_withdrawal"
            assert "SYNTHETIC-MIGRATION-149-INDEPENDENT" not in str(pair.state()["messages"])
        finally:pair.stop()
        before=hashes(migrated.parent)
        env={k:v for k,v in os.environ.items() if k.upper() in {"PATH","PATHEXT","SYSTEMROOT","WINDIR","COMSPEC","PROGRAMFILES","PROGRAMFILES(X86)"}}
        env.update({k:str(root) for k in ("HOME","USERPROFILE","LOCALAPPDATA","TMP","TMPDIR","TEMP")})
        result=subprocess.run([sys.executable,"-I","-S","-B","-X","utf8","-c",_OLD,str(slot),str(migrated),str(source_paths[0])],
            cwd=root,env=env,capture_output=True,timeout=45,creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
        if result.returncode:raise RuntimeError(result.stderr.decode(errors="replace").splitlines()[-1])
        assert before==hashes(migrated.parent),"prior_code_changed_migrated_store"
        assert source_before=={str(p):hashes(p.parent) for p in source_paths},"source_snapshot_changed"
        return {**json.loads(result.stdout.decode().splitlines()[-1]),"migratedRevokedBeforeOldOpen":True,"sourceUnchanged":True,"migratedUnchanged":True}

if __name__=="__main__":print(json.dumps(run()))
