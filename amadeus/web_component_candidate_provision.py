"""Prepare-only #288: rederive a private candidate from approved sealed AMF1 shadows.
No network, signing, service start, replay to external channels, or mutation of an
inspection/old writer. Only the OS-pinned #282 launcher exposes formal apply.
"""
from contextlib import ExitStack, closing, contextmanager
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import sqlite3
import tempfile
import sys

from . import web_component_offline_migration as old
from . import web_component_persistent_host as host
from . import web_component_operator_host as op
from . import web_memory_component_store as native
from .web_component_operator_binding import need, canonical, digest, HeldLegacy, running_origins
from .web_component_external_witness import ComponentExternalWitness
from .web_component_transport import PeerReceipt
from .web_memory_component_index import ComponentMemoryIndex

FORMAT = "amadeus-replayed-private-candidate-288-v1"
PROOF = "PREPARATION288.json"
TABLES = ("state", "events", "refs", "components", "edges", "dead")

def _guard_roots(*paths):
    p=[Path(x) for x in paths]
    need(all(x.is_absolute() and x.resolve()==x for x in p),"candidate_absolute_paths")
    host._separate(*p)

@contextmanager
def _replay(cloud,pc,selection_file,manifest_file):
    manifest=old._small_json(manifest_file)
    pair=old._uuid(manifest["pair"])
    with tempfile.TemporaryDirectory(prefix="amadeus-cold-replay-") as td:
        rt=Path(td).resolve(); staging=rt/"inspection"; floors=rt/"floors"
        sel=old.Selection.read(selection_file)
        old._convert(cloud,pc,sel,target=staging,floor=floors,replay_pair=pair,replay_envelope=_nonces(Path(manifest_file).parent,pair))
        match=old._small_json(staging/"inspection-manifest.json")
        need(match==manifest,"candidate_cold_replay_mismatch")
        yield staging,floors,match

def verify_replay_manifest(cloud,pc,selection_file,conversion_file):
    """Recompute, never accept a self-reported target hash. No READY is written."""
    with _replay(cloud,pc,selection_file,conversion_file) as (stage,_,m):
        projection={n:_logic(stage/n/"native.db",False)[0] for n in old.NODES}
        return {"target_manifest":m["target_manifest"],"replay_sha256":digest(m),"replay_projection":projection}

def _logic(path, floor):
    # Old native DBs can be 0644 under their private 0700 inspection directory.
    # Read via URI without attaching/mutating the source. Compare exact schemas,
    # every materialized row and no other objects. Streaming avoids large lists.
    p=host._regular(Path(path))
    need(0<p.stat().st_size<=128*1024*1024,"candidate_inspection_size")
    sig=lambda:(p.stat().st_ino,p.stat().st_dev,p.stat().st_ctime_ns,p.stat().st_size)
    before=sig();old._no_journal(p)
    with closing(sqlite3.connect(p.as_uri()+"?mode=ro",uri=True,timeout=0)) as db:
        db.execute("PRAGMA trusted_schema=OFF");db.execute("PRAGMA query_only=ON");db.execute("BEGIN")
        need(db.execute("PRAGMA application_id").fetchone()==(native.FLOOR if floor else native.APP,)
             and db.execute("PRAGMA user_version").fetchone()==(native.VERSION,)
             and db.execute("PRAGMA journal_mode").fetchone()==("delete",)
             and db.execute("PRAGMA integrity_check").fetchall()==[("ok",)],"candidate_inspection_schema")
        h=sha256();schema=db.execute("SELECT type,name,tbl_name,sql FROM sqlite_schema ORDER BY type,name,tbl_name")
        for row in schema:h.update(canonical(list(row))+b"\n")
        stamp=None
        for tab in (("state",) if floor else TABLES):
            cols=db.execute("PRAGMA table_info("+tab+")").fetchall()
            need(0<len(cols)<64,"candidate_inspection_schema")
            h.update(canonical(tab))
            for row in db.execute("SELECT * FROM "+tab+" ORDER BY "+",".join(str(i) for i in range(1,len(cols)+1))):
                row=list(row)
                if tab=="state":
                    need(stamp is None and len(row)==10 and row[0]==1,"candidate_inspection_state")
                    stamp=old._hex(row[6]);row[6]=None
                h.update(canonical(row)+b"\n")
        need(stamp is not None,"candidate_inspection_state")
    old._no_journal(p);need(sig()==before,"candidate_inspection_changed")
    return h.hexdigest(),stamp

def _inspection(root,floors):
    root=host._directory(Path(root),protected=True);floors=host._directory(Path(floors),protected=True)
    need({x.name for x in root.iterdir()}=={"pc","cloud","INSPECTION_ONLY","inspection-report.json","inspection-manifest.json"}
         and {x.name for x in floors.iterdir()}==set(old.NODES),"candidate_inspection_layout")
    need(old._small_json(root/"INSPECTION_ONLY")=={"purpose":"offline-approved-shadow-conversion","production_cutover_allowed":False},
         "candidate_inspection_marker")
    result={}
    for n in old.NODES:
        for parent,name,isfloor in ((root,"native.db",False),(floors,"native.floor",True)):
            d=host._directory(parent/n,protected=True);need({x.name for x in d.iterdir()}=={name},"candidate_inspection_layout")
            result[n+"/"+name]=_logic(d/name,isfloor)
        need(result[n+"/native.db"][1]==result[n+"/native.floor"][1],"candidate_inspection_floor")
    return result

def _copy_new(src,dst):
    with src.open("rb") as r,os.fdopen(os.open(dst,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600),"wb") as w:
        shutil.copyfileobj(r,w);w.flush();os.fsync(w.fileno())

def _derived_stamp(staging,floors,stamps,epoch):
    # The replay helper creates fresh randomness in its own scratch DB. Both
    # hosts must derive *identical* initial observations. Re-anchor BOTH copies
    # of the scratch checkpoint, never the input inspection nor any live floor.
    for n in old.NODES:
        dbfile=staging/n/"native.db";floor=floors/n/"native.floor"
        stamp=digest([FORMAT,"fresh-epoch",epoch,n,stamps[n+"/native.db"]])
        with closing(sqlite3.connect(dbfile.as_uri()+"?mode=rw",uri=True,isolation_level=None)) as db:
            db.execute("ATTACH DATABASE ? AS witness",(floor.as_uri()+"?mode=rw",))
            db.execute("BEGIN IMMEDIATE")
            for schema in ("main","witness"):
                need(db.execute("UPDATE "+schema+".state SET stamp=? WHERE one=1",(stamp,)).rowcount==1,"candidate_replay_stamp")
            db.commit()

def _input(spec,receipt,cloud,pc,inspection,floors,others=()):
    host._regular(spec.cert);host._regular(spec.key,protected=True)
    home=spec.state;dirs=[home,spec.floor.parent,spec.witness.parent,receipt.parent]
    # Distinct dedicated receipt/floor/witness dirs and an unoccupied state path.
    _guard_roots(*dirs,cloud,pc,inspection,floors)
    for x in dirs:
        host._directory(x.parent,protected=True);host._no_inspection(x)
        need(not any((d/".git").exists() or (d/"AGENTS.md").is_file() for d in x.parents),"candidate_checkout_forbidden")
        for old_path in others:
            p=Path(old_path)
            need(p!=x and x not in p.parents and p not in x.parents,"candidate_reserved_path_overlap")
        need(not os.path.lexists(x),"candidate_destination_exists")
    for x in (spec.floor,spec.witness,receipt):
        need(x.is_absolute() and x.resolve()==x,"candidate_absolute_paths")
    return dirs

def _proof(review,config_hash,retirement,target,inspection_digest,epoch):
    return {"format":FORMAT,"cold_review_sha256":digest(review),"config_sha256":config_hash,
            "retirement_sha256":retirement,"replayed_target":target,"inspected_sha256":inspection_digest,
            "pair":review["pair"],"epoch":epoch,"source":"sealed-all-eligible-replay",
            "startup_granted":False,"external_channels":[]}

def verify_prepared(state,review,config_hash,retirement_sha):
    proof=old._small_json(Path(state)/PROOF)
    need(proof==_proof(review,config_hash,retirement_sha,review["target_manifest"],
                       old._hex(proof["inspected_sha256"]),old._uuid(proof["epoch"])),"candidate_preparation_binding")
    marker=old._small_json(Path(state)/host.MARKER);n=marker["node"]
    need(n in old.NODES and _logic(Path(state)/host.DATA,False)[0]==review["replay_projection"][n],"candidate_prepared_projection_changed")
    return digest(proof)

def _assemble(*,spec,receipt,cloud,pc,selection_file,manifest_file,inspection_floor,review,
              config_hash,retirement,epoch,fence,confirmation,others=(),apply=False):
    # Internal only; the public installed entry supplies HeldLegacy and a
    # protected bootstrap pin, actual owner terminal confirmation and real cfg.
    root=Path(manifest_file).parent
    need(Path(manifest_file)==root/"inspection-manifest.json","candidate_inspection_manifest_path")
    dirs=_input(spec,receipt,cloud,pc,root,inspection_floor,others)
    need(review["pair"]==spec.pair and review["selection_file_sha256"]==old._sha(selection_file)
         and review["conversion_file_sha256"]==old._sha(manifest_file),"candidate_review_changed")
    fence()
    with _replay(cloud,pc,selection_file,manifest_file) as (stage,ff,m):
        need(m["target_manifest"]==review["target_manifest"] and m["pair"]==spec.pair
             and m["approval"]==review["approval"],"candidate_review_changed")
        original=_inspection(root,inspection_floor); rebuilt=_inspection(stage,ff)
        need({k:v[0] for k,v in original.items()}=={k:v[0] for k,v in rebuilt.items()}
             and old._small_json(root/"inspection-report.json")==old._small_json(stage/"inspection-report.json"),
             "candidate_replay_projection_mismatch")
        proof=_proof(review,config_hash,retirement,m["target_manifest"],digest(original),epoch)
        expected=digest({"format":FORMAT,"proof":proof,"node":spec.node,"targets":list(map(str,(spec.state,spec.floor,spec.witness,receipt))),
                         "inputs":list(map(str,(cloud,pc,selection_file,manifest_file,inspection_floor))),
                         "scope":"create-new-private-candidate-only"})
        if not apply:return {"plan_sha256":expected,"node":spec.node,"pair":spec.pair,"epoch":epoch,
                             "selected_count":review["selected_count"],"capture_sha256":review["capture"],"config_sha256":config_hash,
                             "new_paths":{"state":str(spec.state),"floor":str(spec.floor),"witness":str(spec.witness),"receipt":str(receipt)},
                             "purpose":"new-private-candidate-only","legacy_assistant_imported":0,"started":False,"external_channels":[]}
        need(confirmation==expected,"candidate_exact_owner_confirmation_required")
        fence();_derived_stamp(stage,ff,original,epoch)
        for d in dirs:d.mkdir(mode=0o700)
        (spec.state/host.ADMIN).mkdir(mode=0o700)
        _copy_new(stage/spec.node/"native.db",spec.state/host.DATA);_copy_new(ff/spec.node/"native.floor",spec.floor)
        with ExitStack() as stack:
            stores={}
            for n in old.NODES:
                path=spec.state/host.DATA if n==spec.node else stage/n/"native.db"
                floor=spec.floor if n==spec.node else ff/n/"native.floor"
                s=stores[n]=native.ComponentStore(path,floor,pair=spec.pair,node=n);stack.callback(s.close)
            local=stores[spec.node]
            ComponentExternalWitness.initialize(spec.witness,list(stores.values()))
            if os.name=="posix":spec.witness.chmod(0o600)
            idx=ComponentMemoryIndex.initialize(spec.state/host.INDEX,local);stack.callback(idx.close)
            if os.name=="posix":(spec.state/host.INDEX).chmod(0o600)
            idx.refresh(mode="normal",force=True)
            need(PeerReceipt.initialize(receipt,local).get()==(0,0),"candidate_receipt_not_initial")
        # Recheck source material and old-writer fences right before publication.
        need(_inspection(root,inspection_floor)==original and old._sha(selection_file)==review["selection_file_sha256"]
             and old._sha(manifest_file)==review["conversion_file_sha256"],"candidate_inspection_changed")
        from .web_component_cold_capture import verify_pair
        captured=verify_pair(cloud,pc,expected_approval=review["approval"])
        need(captured["pair_capture_sha256"]==review["capture"] and captured["files_sha256"]==review["file_hashes"],"candidate_cold_changed")
        fence();old._write_new(spec.state/PROOF,proof)
        old._write_new(spec.state/host.MARKER,{"format":host.FORMAT,"pair":spec.pair,"node":spec.node,"purpose":"operator-candidate"})
        host.validate_existing(spec,synthetic_fixture=False)
        return {"prepared":True,"node":spec.node,"proof_sha256":digest(proof),"started":False,"external_channels":[]}


def _admin_session():
    if os.name=="nt":
        import ctypes
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    return os.geteuid()==0

def _private_home(path):
    """New directories inherit this ACL. Admin-owned but Everyone-readable is insufficient."""
    from tools.component_control_boot282 import admin_owned
    admin_owned(path)
    if os.name!="nt":
        need(not path.stat().st_mode&0o077,"candidate_private_parent_required")
        return
    import base64, subprocess
    arg=base64.b64encode(str(path).encode("utf-16le")).decode("ascii")
    script="""$p=[Text.Encoding]::Unicode.GetString([Convert]::FromBase64String('ARG'));
$acl=Get-Acl -LiteralPath $p -ErrorAction Stop;$s=[Security.Principal.SecurityIdentifier];
$trusted=@('S-1-5-18','S-1-5-32-544','S-1-3-0');
foreach($r in $acl.GetAccessRules($true,$true,$s)){if($r.AccessControlType -eq 'Allow' -and $r.IdentityReference.Value -notin $trusted){exit 2}};
exit 0""".replace("ARG",arg)
    exe=Path(os.environ["SystemRoot"])/"System32/WindowsPowerShell/v1.0/powershell.exe"
    result=subprocess.run([str(exe),"-NoProfile","-NonInteractive","-EncodedCommand",base64.b64encode(script.encode("utf-16le")).decode("ascii")],
        stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=12,creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
    need(result.returncode==0,"candidate_private_parent_required")

def installed_prepare(action,pins,config_obj,setup_obj,attested,*,cloud,pc,inspection_floor,confirmation=None):
    from . import web_component_operator_entry as entry
    from .web_component_legacy_fence283 import LegacyPathFence
    from tools.component_owner_identity280 import installed_anchor
    need(action in ("plan-candidate","prepare-candidate"),"candidate_action")
    running_origins(pins["slot"])
    cfg=op.parse_config(config_obj);c=cfg.obj;setup=entry.install_shape(setup_obj)
    need(c["purpose"]=="formal-plan" and c["node"]==setup["node"] and c["selection"]["policy"]=="all_eligible"
         and sys.stdin.isatty() and _admin_session(),"candidate_admin_console_required")
    apply=action=="prepare-candidate"
    if apply:old._hex(confirmation)
    else:need(confirmation is None,"candidate_plan_has_no_confirmation")
    installed_anchor(Path(setup["root_public"]),pins["root_pin"])
    ac=c["activation"];selection=Path(c["selection"]["manifest"]);manifest=Path(ac["peer_readiness"])
    review=entry.obj(ac["cold_backup_manifest"])
    entry.evidence(cfg,setup,pins,attested,review)
    node,sync=op._spec(c)
    for p in set([node.state.parent,node.floor.parent.parent,node.witness.parent.parent,sync.receipt.parent.parent]):
        _private_home(p)
    real=entry.review_cold(Path(cloud),Path(pc),review["approval"],selection,manifest)
    need(review==real,"candidate_cold_review_mismatch")
    retired=LegacyPathFence.from_manifest(Path(ac["old_writer_proof"]),expected_sha256=setup["retirement_sha256"],
                node=c["node"],pair=c["pair"],epoch=c["epoch"])
    retired.check_cold();paths=retired.retired_files()
    reserved=[p.parent for p in paths.values()]+[Path(c["legacy"]["directory"]),Path(pins["slot"])]
    with HeldLegacy(c,review["file_hashes"],paths) as held:
        def fence():retired.check_cold();held.check()
        out=_assemble(spec=node,receipt=sync.receipt,cloud=Path(cloud),pc=Path(pc),selection_file=selection,manifest_file=manifest,
                      inspection_floor=Path(inspection_floor),review=review,config_hash=cfg.digest,retirement=setup["retirement_sha256"],
                      epoch=c["epoch"],fence=fence,confirmation=confirmation,others=reserved,apply=apply)
    print(json.dumps(out,sort_keys=True));return 0


def _nonces(root,pair):
    """Original #252 uses a random native id and local conversion timestamp. They
    are NOT imported content or authority. Replay reproduces all other fields
    (including body, recorded time, withdrawal, agenda epoch, origin and op)
    solely from sealed source. Only these incidental fields come from the old run.
    """
    host._directory(root,protected=True)
    need(old._small_json(root/"INSPECTION_ONLY")=={"purpose":"offline-approved-shadow-conversion","production_cutover_allowed":False},
         "candidate_inspection_marker")
    p=host._regular(host._directory(root/"pc",protected=True)/"native.db")
    need(0<p.stat().st_size<=128*1024*1024,"candidate_inspection_size");old._no_journal(p)
    out={}
    with closing(sqlite3.connect(p.as_uri()+"?mode=ro",uri=True,timeout=0)) as db:
        db.execute("PRAGMA trusted_schema=OFF");db.execute("PRAGMA query_only=ON");db.execute("BEGIN")
        need(db.execute("SELECT type FROM sqlite_schema WHERE name='events'").fetchall()==[("table",)]
             and db.execute("PRAGMA application_id").fetchone()==(native.APP,),"candidate_inspection_schema")
        for n,seq,wire in db.execute("SELECT node,seq,wire FROM events ORDER BY node,seq"):
            need(len(out)<4*old.LIMIT and n in old.NODES and type(seq) is int and 0<seq<=4*old.LIMIT
                 and type(wire) is str and len(wire)<8192,"candidate_replay_envelope")
            e=json.loads(wire,object_pairs_hook=old._unique);operation=old._uuid(e["id"]);w=e["written_ms"]
            need(e["pair"]==pair and e["node"]==n and e["seq"]==seq and type(w) is int and 0<=w<=native.MAX_WALL
                 and (n,seq) not in out,"candidate_replay_envelope")
            if e["action"]=="add":
                from uuid import UUID
                need(UUID(operation).version==4,"candidate_replay_envelope")
            out[n,seq]=(operation,w)
    old._no_journal(p)
    return out
