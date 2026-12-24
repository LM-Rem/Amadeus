"""Explicit offline AMF1 cold-shadow to inspection-only s5 converter.

Never touches a live state, creates a service-ready marker, uses SSH, or
discovers any path. Operator supplies already copied and approved cold shadows
with a pre-existing exact manifest. This module cannot establish real stop or
owner authorization by itself; an external trusted cutover controller must do so.
"""
from contextlib import contextmanager,ExitStack,closing
from dataclasses import dataclass
from collections import Counter
from hashlib import sha256
import argparse,json,os,re,sqlite3,stat
from pathlib import Path
from uuid import UUID,uuid4,uuid5,NAMESPACE_URL

from . import web_replica as old, web_memory_component_store as new
from .web_memory_preflight import inspect_local,compare_observations,AMF1_APP,SYNC_APP

NODES=("cloud","pc")
LIMIT=2048
BYTES=64*1024*1024
MARKER="AMF1_APPROVED_COLD_SHADOW.json"
FORMAT="amadeus-amf1-offline-shadow-v1"
SELECTION="amadeus-amf1-offline-selection-v1"
_HEX=re.compile(r"[0-9a-f]{64}\Z")
_TABLES={"replica","operations","events","source_refs","tombstones"}

def need(ok,code):
    if not ok:raise ValueError(code)
def _uuid(x):
    try:
        if type(x) is str and str(UUID(x))==x:return x
    except ValueError:pass
    raise ValueError("invalid_migration_id")
def _hex(x):need(type(x) is str and bool(_HEX.fullmatch(x)),"invalid_shadow_digest");return x
def _json(o):return json.dumps(o,ensure_ascii=True,sort_keys=True,separators=(",",":"),allow_nan=False)
def _hash(o):return sha256(_json(o).encode("ascii")).hexdigest()
def _unique(items):
    out={}
    for k,v in items:
        need(k not in out,"invalid_shadow_manifest");out[k]=v
    return out
def _path(p,*,directory=False,exists=True):
    p=Path(p)
    need(p.is_absolute() and p.resolve()==p and p.exists()==exists,"explicit_detached_shadow_path_required")
    if exists:
        st=p.lstat()
        need((stat.S_ISDIR(st.st_mode) if directory else stat.S_ISREG(st.st_mode) and st.st_nlink==1)
             and not getattr(st,"st_file_attributes",0)&getattr(stat,"FILE_ATTRIBUTE_REPARSE_POINT",0x400)
             and (os.name!="posix" or not st.st_mode&0o077),"unsafe_shadow_file")
    return p
def _signature(p):
    s=_path(p).stat()
    return (s.st_dev,s.st_ino,s.st_size,s.st_mtime_ns,s.st_ctime_ns)
def _sha(p,maximum=BYTES):
    p=Path(p)
    a=_signature(p);need(0<a[2]<=maximum,"shadow_size_limit")
    h=sha256()
    with p.open("rb") as f:
        for chunk in iter(lambda:f.read(1024*1024),b""):h.update(chunk)
    need(_signature(p)==a,"shadow_changed")
    return h.hexdigest()
def _no_journal(p):
    need(not any(os.path.lexists(str(p)+s) for s in ("-wal","-shm","-journal")),"nonquiescent_shadow")
def _small_json(p,limit=256*1024):
    p=Path(p)
    initial=_signature(p);need(0<initial[2]<=limit,"invalid_shadow_manifest")
    raw=p.read_bytes();need(_signature(p)==initial,"shadow_manifest_changed")
    try:return json.loads(raw.decode("utf8"),object_pairs_hook=_unique)
    except (UnicodeError,ValueError,TypeError,RecursionError):raise ValueError("invalid_shadow_manifest") from None

@dataclass(frozen=True,repr=False)
class Selection:
    approval:str
    readmitted_user_ops:tuple
    def __post_init__(self):
        _uuid(self.approval)
        need(type(self.readmitted_user_ops) is tuple and len(self.readmitted_user_ops)<=LIMIT,
             "explicit_user_selection_required")
        need(len({_uuid(x) for x in self.readmitted_user_ops})==len(self.readmitted_user_ops),"duplicate_user_selection")
    @classmethod
    def read(cls,p):
        o=_small_json(p)
        need(type(o) is dict and set(o)=={"format","approval","readmitted_user_ops"} and o["format"]==SELECTION
             and type(o["readmitted_user_ops"]) is list,"explicit_user_selection_required")
        return cls(o["approval"],tuple(o["readmitted_user_ops"]))

@dataclass(frozen=True,repr=False)
class Shadow:
    root:Path
    node:str
    identity:str
    approval:str
    marker_hash:str
    files:tuple
    hashes:tuple
    signatures:tuple
    def recheck(self):
        need(_sha(self.root/MARKER)==self.marker_hash,"shadow_manifest_changed")
        for p,h,s in zip(self.files,self.hashes,self.signatures):
            _no_journal(p);need(_signature(p)==s and _sha(p)==h,"shadow_changed")

def _shadow(root,node,selection):
    root=_path(root,directory=True)
    # Manifest is an existing explicit operator certification, not inferred from
    # a directory or writable live service. Converter never creates this marker.
    p=root/MARKER;marker_hash=_sha(p,256*1024);o=_small_json(p)
    need(_sha(p,256*1024)==marker_hash,"shadow_manifest_changed")
    need(type(o) is dict and set(o)=={"format","purpose","approval","node","identity","stopped","files"}
         and o["format"]==FORMAT and o["purpose"]=="operator-approved-cold-backup"
         and o["approval"]==selection.approval and o["node"]==node and o["stopped"] is True
         and type(o["files"]) is dict and set(o["files"])=={"business","sync"},"cold_shadow_approval_required")
    identity=_uuid(o["identity"])
    files=(root/(node+".db"),root/(node+".db.sync.sqlite3"))
    hashes=tuple(_hex(o["files"][k]) for k in ("business","sync"))
    sigs=tuple(_signature(f) for f in files)
    s=Shadow(root,node,identity,selection.approval,marker_hash,files,hashes,sigs);s.recheck()
    return s

@contextmanager
def _ro(path,app,schema=None):
    sig=_signature(path);need(sig[2]<=BYTES,"shadow_size_limit");_no_journal(path)
    with path.open("rb") as f:
        header=f.read(100)
    need(len(header)==100 and header[:16]==b"SQLite format 3\x00" and header[18:20]==b"\x01\x01","nonquiescent_shadow")
    db=sqlite3.connect(path.as_uri()+"?mode=ro",uri=True,timeout=.1)
    try:
        db.row_factory=sqlite3.Row;db.execute("PRAGMA trusted_schema=OFF");db.execute("PRAGMA query_only=ON");db.execute("BEGIN")
        # sqlite3.Row doesn't compare equal to tuple. Check exact singleton.
        need(db.execute("PRAGMA application_id").fetchone()[0]==app and (schema is None or db.execute("PRAGMA user_version").fetchone()[0]==schema)
             and db.execute("PRAGMA journal_mode").fetchone()[0]=="delete"
             and [tuple(x) for x in db.execute("PRAGMA quick_check")]==[("ok",)],"wrong_or_unhealthy_shadow")
        yield db
        need(_signature(path)==sig,"shadow_changed");_no_journal(path)
    finally:db.close()

def _single(db,sql):
    rows=db.execute(sql).fetchmany(2);need(len(rows)==1,"invalid_shadow_metadata");return dict(rows[0])
def _tables(db,required,extra=()):
    rows=db.execute("SELECT type,name FROM sqlite_master WHERE name NOT LIKE 'sqlite_%'").fetchall()
    names={r["name"] for r in rows if r["type"]=="table"}
    need(required<=names<=required|set(extra) and all(r["type"] in ("table","index") for r in rows),"unknown_shadow_schema")
def _node(db,ledger,shadow):
    _tables(db,_TABLES,("compute_receipts",));_tables(ledger,{"sync_receipt"})
    m=_single(db,"SELECT * FROM replica WHERE one=1");l=_single(ledger,"SELECT * FROM sync_receipt WHERE singleton=1")
    n=shadow.node
    need(m["node"]==l["node"]==n and m["identity"]==l["identity"]==shadow.identity and
         m["head"]==l["head_floor"]==l["confirmed"] and m["received"]==l["in_floor"]==l["remote_head"],"unconfirmed_shadow_watermark")
    need(all(type(m[k]) is int and 0<=m[k]<=LIMIT for k in ("head","received"))
         and type(m["revision"]) is int and m["revision"]>=0,"shadow_event_limit")
    count=db.execute("SELECT count(*) FROM events").fetchone()[0]
    need(count<=LIMIT and not db.execute("SELECT 1 FROM events WHERE held OR unstable LIMIT 1").fetchone(),"shadow_event_limit_or_quarantine")
    events=[]
    for r in db.execute("SELECT * FROM events ORDER BY node,seq"):
        e=old._event(old._wire(r),r["node"])
        need(e["node"] in NODES,"invalid_shadow_role");events.append(e)
    need(len({e["op_id"] for e in events})==len(events),"ambiguous_shadow_operation")
    for role,top in ((n,m["head"]),("pc" if n=="cloud" else "cloud",m["received"])):
        need([e["seq"] for e in events if e["node"]==role]==list(range(1,top+1)),"shadow_sequence_gap")
    ops=dict(db.execute("SELECT op_id,request_hash FROM operations"))
    need(len(ops)==db.execute("SELECT count(*) FROM operations").fetchone()[0] and len(ops)<=LIMIT*2 and all(_uuid(k)==k and _hex(h)==h for k,h in ops.items())
         and all(ops.get(e["op_id"])==e["request_hash"] for e in events),"shadow_operation_mismatch")
    if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='compute_receipts'").fetchone():
        compute=dict(db.execute("SELECT op_id,request_hash FROM compute_receipts"))
        need(len(compute)<=LIMIT and all(k in ops and _hex(h)==h for k,h in compute.items()),"shadow_receipt_mismatch")
    retired={r[0] for r in db.execute("SELECT id FROM tombstones")}
    proofs={k for e in events for k in old.ReplicaStore._proofs(e)}
    refs={(i[0],e["node"],e["seq"]) for e in events if e["action"]=="chat" for i in e["body"]["sources"]}
    need(retired==proofs and refs=={tuple(r) for r in db.execute("SELECT source_id,node,seq FROM source_refs")},"shadow_source_indices_diverged")
    for e in events:
        if e["action"]=="agenda":need((e["body"] is None)==(e["id"] in retired),"shadow_redaction_mismatch")
        if e["action"]=="chat":need(set(e["body"]["withdrawn"])=={i[0] for i in e["body"]["sources"] if i[0] in retired},"shadow_redaction_mismatch")
    return m,l,events,retired

def _order(e):return e["modified_ms"],e["counter"],e["node"],e["op_id"]

@contextmanager
def _verified(cloud,pc,selection):
    need(type(selection) is Selection,"cold_shadow_approval_required")
    shadows={n:_shadow(d,n,selection) for n,d in (("cloud",cloud),("pc",pc))}
    a,b=(shadows[r].root for r in NODES)
    need(a!=b and a not in b.parents and b not in a.parents,"independent_shadow_directories_required")
    # Metadata-only assessment first. Only after every explicit manifest and
    # bounded ordinary metadata preflight passed may this offline verifier read bodies.
    reports={n:inspect_local(shadows[n].root,n) for n in NODES}
    cmp=compare_observations(reports["cloud"],reports["pc"])
    need(cmp["both_locally_unblocked"] and cmp["numeric_cross_watermarks_match"],"shadow_metadata_not_settled")
    with ExitStack() as stack:
        d={}
        for n,s in shadows.items():
            db=stack.enter_context(_ro(s.files[0],AMF1_APP,2))
            l=stack.enter_context(_ro(s.files[1],SYNC_APP))
            d[n]=_node(db,l,s)
        cm,cl,events,dead=d["cloud"];pm,pl,pev,pdead=d["pc"]
        need(cm["identity"]!=pm["identity"] and cl["peer"]==pm["identity"] and pl["peer"]==cm["identity"]
             and cm["head"]==pm["received"] and pm["head"]==cm["received"],"shadow_pair_lineage_mismatch")
        need(events==pev and dead==pdead,"same_watermark_different_shadow_events")
        choices=set(selection.readmitted_user_ops)
        live={}
        for e in events:
            if e["action"]=="agenda" and e["id"] not in dead and e["body"] is not None:live.setdefault(e["id"],[]).append(e)
        legacy={};blocked=0;inspection=0
        for e in events:
            if e["action"]!="chat":continue
            b=e["body"]
            if b["withdrawn"] or b["answer"] is None or any(a not in live or
                (max(live[a],key=_order)["node"],max(live[a],key=_order)["op_id"])!=(node,ver) for a,node,ver in b["sources"]):
                blocked+=1;continue
            inspection+=1
            if not b["sources"]:legacy[e["op_id"]]=e
        need(choices<=set(legacy),"legacy_user_re_admission_refused")
        out={"production_cutover_allowed":False,"inspection_only":True,"source_event_count":len(events),
             "current_agenda_count":len(live),"historical_agenda_version_count":sum(len(v)-1 for v in live.values()),
             "withdrawn_agenda_count":len(dead),"legacy_chat_blocked":blocked,
             "legacy_chat_inspection_only":inspection,"re_admitted_user_count":len(choices),"legacy_assistant_imported":0}
        yield shadows,events,dead,live,legacy,out
        for s in shadows.values():s.recheck()

def inspect_shadows(cloud,pc,selection):
    with _verified(cloud,pc,selection) as (_,e,d,live,legacy,report):
        return dict(report)

def _roots(cloud,pc,target,floor):
    c,p=(_path(x,directory=True) for x in (cloud,pc))
    t,f=(_path(x,exists=False) for x in (target,floor))
    dirs=(c,p,t,f)
    need(len(set(dirs))==4 and all(x not in y.parents and y not in x.parents for i,x in enumerate(dirs) for y in dirs[i+1:])
         and t.parent.is_dir() and f.parent.is_dir(),"isolated_output_locations_required")
    need(not any(os.path.lexists(x) for x in (t,f)),"new_offline_target_required")
    return t,f

def _write_new(path,obj):
    with os.fdopen(os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600),"w",encoding="utf8") as fd:
        fd.write(_json(obj));fd.flush();os.fsync(fd.fileno())

def convert(cloud,pc,selection,*,target,floor):
    return _convert(cloud,pc,selection,target=target,floor=floor,replay_pair=None)

def _convert(cloud,pc,selection,*,target,floor,replay_pair,replay_envelope=None):
    """#288 may replay a prior pair in a new inspection-only scratch tree."""
    target,floor=_roots(cloud,pc,target,floor);made=False
    stores={};report=None;manifest=None
    try:
        with _verified(cloud,pc,selection) as (shadows,events,dead,live,legacy,report):
            pair=str(uuid4()) if replay_pair is None else _uuid(replay_pair);lineage=_hash(events)
            need(pair not in {s.identity for s in shadows.values()},"new_identity_required")
            target.mkdir(mode=0o700);made=True
            _write_new(target/"INSPECTION_ONLY",{"purpose":"offline-approved-shadow-conversion","production_cutover_allowed":False})
            floor.mkdir(mode=0o700)
            for n in NODES:
                (target/n).mkdir(mode=0o700);(floor/n).mkdir(mode=0o700)
                stores[n]=new.ComponentStore.initialize(target/n/"native.db",floor/n/"native.floor",pair=pair,node=n)
            epochs={(e["node"],e["seq"]):i for group in live.values() for i,e in enumerate(sorted(group,key=_order),1)}
            # Preserve all authoritatively proven tombstones, including ones whose
            # only surviving evidence is a redacted agenda/chat (no content reconstruction).
            deletes=[e for e in events if e["action"]=="delete"];represented={e["id"] for e in deletes}
            extra={}
            for subject in sorted(dead-represented):
                proof=min((e for e in events if subject in old.ReplicaStore._proofs(e)),key=_order)
                extra.setdefault(proof["node"],[]).append((subject,proof["modified_ms"]))
            users={};agendas={}
            choices=set(selection.readmitted_user_ops)
            for n,s in stores.items():
                operations=[e for e in events if e["node"]==n and ((n,e["seq"]) in epochs or e["action"]=="delete" or e["op_id"] in choices)]
                with s._tx(True) as (db,m):
                    for e in operations:
                        seq=m["head"]+1
                        nonce,written=(None,None) if replay_envelope is None else replay_envelope[n,seq]
                        if e["action"]=="agenda":
                            body=json.dumps(e["body"],ensure_ascii=False,separators=(",",":"))
                            r,w=new._new_add(pair,n,seq,"agenda",e["op_id"],body,agenda=[e["id"],epochs[n,e["seq"]]],event_id=nonce,recorded_ms=e["modified_ms"],written_ms=written)
                            agendas[e["op_id"]]=r
                        elif e["action"]=="delete":
                            w=new._event(pair,n,seq,e["op_id"],"withdraw",target=["agenda_subject",e["id"]],recorded_ms=e["modified_ms"],written_ms=written)
                        else:
                            need(legacy.get(e["op_id"]) is e,"legacy_user_re_admission_refused")
                            r,w=new._new_add(pair,n,seq,"user",e["op_id"],e["body"]["text"],event_id=nonce,recorded_ms=e["modified_ms"],written_ms=written)
                            users[e["op_id"]]=r
                        s._admit(db,m,w)
                    for subject,stamp in extra.get(n,()):
                        event_id=str(uuid5(NAMESPACE_URL,"amadeus-offline-shadow:"+pair+":"+subject))
                        w=new._event(pair,n,m["head"]+1,event_id,"withdraw",target=["agenda_subject",subject],recorded_ms=stamp,written_ms=None if replay_envelope is None else replay_envelope[n,m["head"]+1][1])
                        s._admit(db,m,w)
                    if operations or extra.get(n):s._bump(db,m)
            for dst,src in (("pc","cloud"),("cloud","pc")):
                cur=0
                while batch:=stores[src].export(cur,mode="normal"):
                    stores[dst].ingest(batch,authenticated_peer=src,mode="normal");cur=batch[-1]["seq"]
            manifests=[]
            for s in stores.values():
                for r in users.values():
                    e=legacy[r.operation];c=s.describe(r,mode="normal")
                    need(c.text==e["body"]["text"] and c.recorded_ms==e["modified_ms"] and not c.parents,"target_user_mismatch")
                for subject,group in live.items():
                    ordered=sorted(group,key=_order)
                    # Read exact versions individually (no truncation of large timeline).
                    for i,e in enumerate(ordered,1):
                        r=agendas[e["op_id"]];c=s.inspect_agenda_version(r,mode="normal")
                        need(c.agenda==(subject,i) and json.loads(c.text)==e["body"] and c.recorded_ms==e["modified_ms"]
                             and c.state==("eligible" if e is ordered[-1] else "retired"),"target_agenda_mismatch")
                with s._tx() as (db,m):
                    rows=[tuple(r) for r in db.execute("SELECT node,seq,wire,body FROM events ORDER BY node,seq")]
                    for n,seq,wire,body in rows:new._wire({**json.loads(wire),"body":body},pair,n)
                    need(not db.execute("SELECT 1 FROM components WHERE kind NOT IN ('agenda','user') LIMIT 1").fetchone(),"target_legacy_assistant_import")
                    need({r[0] for r in db.execute("SELECT op FROM dead WHERE kind='agenda_subject'")}==dead,"target_tombstone_mismatch")
                    manifests.append(_hash(rows))
            need(manifests[0]==manifests[1],"target_pair_event_mismatch")
            report={**report,"candidate_created":True,"synthesized_tombstones":len(dead-represented)}
            manifest={"format":"amadeus-s5-offline-inspection-v1","approval":selection.approval,"pair":pair,
                      "source_lineage":lineage,"selected_digest":_hash(sorted(choices)),"target_manifest":manifests[0],
                      "inspection_only":True,"production_cutover_allowed":False}
        # _verified has rechecked both immutable sources. Only now publish a
        # protected inspection report; no readiness marker and no host launch.
        for s in stores.values():s.close()
        stores.clear()
        _write_new(target/"inspection-report.json",report)
        _write_new(target/"inspection-manifest.json",manifest)
        return dict(report)
    except BaseException:
        if made:
            try:_write_new(target/"CONVERSION_FAILED",{"inspection_only":True})
            except OSError:pass
        raise
    finally:
        for s in stores.values():s.close()

def main(argv=None):
    p=argparse.ArgumentParser(description="Explicit approved cold-shadow inspection conversion. Never starts a service.")
    p.add_argument("--cloud-shadow",required=True);p.add_argument("--pc-shadow",required=True);p.add_argument("--approval-file",required=True)
    p.add_argument("--target");p.add_argument("--floor");p.add_argument("--inspect-only",action="store_true")
    p.add_argument("--acknowledge-inspection-only",action="store_true",required=True)
    q=p.parse_args(argv)
    try:
        selection=Selection.read(q.approval_file)
        if q.inspect_only:
            need(q.target is None and q.floor is None,"inspect_has_no_target")
            result=inspect_shadows(q.cloud_shadow,q.pc_shadow,selection)
        else:
            need(q.target is not None and q.floor is not None,"explicit_output_required")
            result=convert(q.cloud_shadow,q.pc_shadow,selection,target=q.target,floor=q.floor)
        print(_json(result))
    except Exception as exc:
        code=str(exc)
        if not re.fullmatch(r"[a-z0-9_]{1,80}",code):code="offline_conversion_refused"
        print(_json({"inspection_only":True,"production_cutover_allowed":False,"error":code}));return 1
    return 0

if __name__=="__main__":raise SystemExit(main())
