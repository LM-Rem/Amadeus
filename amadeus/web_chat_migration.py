"""Migration-only AMF2/s4 candidate. Source paths are admitted only by the synthetic rehearsal.
No default entry, real data migration, network bootstrap, key import or rollback to AMF1."""
from contextlib import closing, ExitStack, contextmanager
from dataclasses import replace
import json
import os
from pathlib import Path
import sqlite3

from . import web_chat_withdrawal as v2, web_live_context as mem, web_replica as j, web_transport as wire
from . import web_provider_service as v1

S4 = 4
ANCHOR = 0x414D5834
LIMIT = 2048
ROLES=("cloud","pc")
BLOCK="INSPECTION_ONLY"


def need(ok,code):
    if not ok:raise ValueError(code)


def _db(p,mode="rw",timeout=1):
    p=Path(p)
    need(p.is_file() and p.resolve()==p and p.stat().st_nlink==1,"unsafe_file")
    c=sqlite3.connect(p.as_uri()+"?mode="+mode,uri=True,timeout=timeout)
    c.row_factory=sqlite3.Row;c.execute("PRAGMA trusted_schema=OFF")
    return c


def _arc_event(raw,role):
    if type(raw) is not dict or raw.get("action")!="legacy_chat":return v2._event(raw,role)
    b=raw.get("body");need(raw.get("id")==raw.get("op_id"),"invalid_event")
    if b is None:
        j._event({**raw,"action":"agenda"},role)
        return raw.copy()
    need(type(b) is dict and set(b)=={"text","answer","sources","withdrawn","legacy_blocked"},"invalid_event")
    old={k:b[k] for k in ("text","answer","sources","withdrawn")}
    demo_hash=raw["body_hash"];j._hash(demo_hash)
    if b["legacy_blocked"] is not None:
        need(v2._ID(b["legacy_blocked"]) and b["answer"] is None,"invalid_event")
        if not old["withdrawn"]:old["answer"]="redacted"
        demo_hash=j._digest_json(old)
    j._event({**raw,"action":"chat","body":old,"body_hash":demo_hash},role)
    return raw.copy()


class _Store(v2._Store):
    _schema_version=S4
    _parse_event=staticmethod(_arc_event)
    _extra_tables=(*v2._Store._extra_tables,"CREATE TABLE legacy_limits(node TEXT PRIMARY KEY, top INTEGER NOT NULL)")
    @staticmethod
    def _withdraw_target(db,target):
        return db.execute("SELECT 1 FROM events WHERE id=? AND action IN ('chat','legacy_chat') AND held=0",(target,)).fetchone()

    @staticmethod
    def _legacy(db,target):
        return db.execute("SELECT 1 FROM events WHERE action='legacy_chat' AND id=?",(target,)).fetchone() is not None

    @staticmethod
    def _forget(db,target):
        changed=v2._Store._forget(db,target)
        if not _Store._legacy(db,target):return changed
        db.execute("DELETE FROM source_refs WHERE (node,seq) IN (SELECT node,seq FROM events WHERE id=? AND action='legacy_chat')",(target,))
        db.execute("UPDATE events SET body=NULL WHERE id=? AND action='legacy_chat'",(target,))
        # This is a protection policy for UNOBSERVED inputs; do NOT call it a known dependency.
        for row in list(db.execute("SELECT node,seq,body FROM events WHERE action='legacy_chat' AND body IS NOT NULL")):
            b=json.loads(row["body"])
            if b["legacy_blocked"] is None or target<b["legacy_blocked"]:
                b["legacy_blocked"],b["answer"]=target,None
                db.execute("UPDATE events SET body=? WHERE node=? AND seq=?",(j._dump(b),row["node"],row["seq"]))
        return changed

    def _insert(self,db,ev,lim):
        if ev["action"]!="legacy_chat":return super()._insert(db,ev,lim)
        # Runtime exchange cannot create "historical" records beyond both sealed cutover cursors.
        top=db.execute("SELECT top FROM legacy_limits WHERE node=?",(ev["node"],)).fetchone()
        need(top and ev["seq"]<=top[0],"legacy_prefix_immutable")
        need(not ev["unstable"],"quarantined_source")
        b=ev["body"]
        db.execute("INSERT INTO events VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                   (*[ev[k] for k in j._META_FIELDS],j._dump(b) if b is not None else None,0))
        if b is None:self._forget(db,ev["id"]);return
        db.executemany("INSERT INTO source_refs VALUES(?,?,?)",[(r[0],ev["node"],ev["seq"]) for r in b["sources"]])
        for aid in b["withdrawn"]:self._retire(db,aid)
        if b["legacy_blocked"]:self._forget(db,b["legacy_blocked"])

    def _on_replay(self,db,ev):
        if ev["action"]!="legacy_chat":return super()._on_replay(db,ev)
        b=ev["body"]
        if b is None:return self._forget(db,ev["id"])
        changed=False
        if b["legacy_blocked"] is not None:
            need(self._legacy(db,b["legacy_blocked"]),"invalid_legacy_marker")
            changed=self._forget(db,b["legacy_blocked"])
        for aid in b["withdrawn"]:
            if not db.execute("SELECT 1 FROM tombstones WHERE id=?",(aid,)).fetchone():
                self._retire(db,aid);changed=True
        return changed

    def rebuild(self):
        with closing(self._open()) as db,db:
            db.execute("BEGIN IMMEDIATE");self._check(db)
            db.execute("DELETE FROM source_refs");db.execute("DELETE FROM chat_inputs")
            acts={r[0] for r in db.execute("SELECT id FROM tombstones")}
            dead={r[0] for r in db.execute("SELECT id FROM chat_dead")}
            for row in db.execute("SELECT * FROM events"):
                ev=_arc_event(j._wire(row),row["node"]);a,b=ev["action"],ev["body"]
                if a=="chat_withdraw" or (a in ("legacy_chat","chat") and b is None):
                    dead.add(ev["id"]);continue
                if a in ("chat","legacy_chat"):
                    acts.update(b["withdrawn"])
                    db.executemany("INSERT INTO source_refs VALUES(?,?,?)",[(i[0],row["node"],row["seq"]) for i in b["sources"]])
                    if a=="chat":
                        db.executemany("INSERT INTO chat_inputs VALUES(?,?,?)",[(i,row["node"],row["seq"]) for i in b["history"]])
                        if b["clipped_by"]:dead.add(b["clipped_by"])
                    elif b["legacy_blocked"]:dead.add(b["legacy_blocked"])
                else:acts.update(self._proofs(ev))
            for aid in acts:self._retire(db,aid)
            for oid in dead:self._forget(db,oid)
            self._bump(db);return self._snapshot(db)


class MigratedPair(v2.ChatPairV2):
    _store_type=_Store
    _wire_version=3
    _hello="amadeus-imported-history-unknown-v3"
    _exchange_route="/_private/amf2/legacy-history/exchange"

    def __init__(self,p,node,*,external,peer_port=None,tls=None):
        p=Path(p).absolute()
        self.external=Path(external).absolute()
        root=p.parent.parent
        need(p==root/node/v2._DB and node in ROLES and self.external.parent!=root
             and not self.external.is_relative_to(root),"candidate_binding_required")
        with closing(_db(self.external,"ro")) as a:
            need(a.execute("PRAGMA application_id").fetchone()[0]==ANCHOR,"external_checkpoint_required")
            r=a.execute("SELECT phase,target FROM cutover").fetchone()
            need(r and tuple(r)==("armed",str(root)),"unpublished_pair")
            for role in ROLES:
                m=a.execute("SELECT identity FROM floors WHERE node=?",(role,)).fetchone()
                files=(root/role/v2._DB,root/role/(v2._DB+".sync.sqlite3"),root/role/v2._FLOOR)
                need(m and all(f.is_file() and f.resolve()==f and f.stat().st_nlink==1 for f in files),"unpublished_pair")
                with closing(_db(files[0],"ro")) as peer:
                    ident=peer.execute("SELECT identity,node FROM replica WHERE one=1").fetchone()
                    need(peer.execute("PRAGMA application_id").fetchone()[0]==v2.APP and peer.execute(
                         "PRAGMA user_version").fetchone()[0]==S4 and ident and tuple(ident)==(m[0],role),
                         "unpublished_pair")
        super().__init__(p,node,peer_port=peer_port,tls=tls)

    def _vector(self,*,remember=True):
        result=super()._vector(remember=remember)
        with closing(self.store._open()) as db,closing(_db(self.external)) as a,a:
            a.execute("BEGIN IMMEDIATE")
            m=self.store._check(db);mark=a.execute("SELECT * FROM floors WHERE node=?",(self.node,)).fetchone()
            need(mark and m["identity"]==mark["identity"] and all(m[k]>=mark[k] for k in ("head","received","revision")),
                 "external_rollback")
            visible={r[0] for r in db.execute("SELECT id FROM chat_dead")}
            revoked={r[0] for r in a.execute("SELECT id FROM dead WHERE node=?",(self.node,))}
            need(revoked<=visible,"external_rollback")
            if remember and (visible!=revoked or any(m[k]!=mark[k] for k in ("head","received","revision"))):
                a.execute("UPDATE floors SET head=?,received=?,revision=? WHERE node=?",
                          (m["head"],m["received"],m["revision"],self.node))
                a.executemany("INSERT INTO dead VALUES(?,?)",[(self.node,i) for i in visible-revoked])
        return result

    def state(self,action=None,payload=None):
        if action=="chat_withdraw":
            raise ValueError("withdraw_through_confirmed_candidate")
        return super().state(action,payload)

    def withdraw(self,op_id,target,*,mode="normal",accept_unknown_collateral=False):
        need(mode=="normal","ordinary_candidate_required")
        with self.lock:
            self._vector()
            with closing(self.store._open()) as db:
                if self.store._legacy(db,target) and accept_unknown_collateral is not True:
                    raise ValueError("legacy_collateral_confirmation_required")
            return super().state("chat_withdraw",{"op_id":op_id,"id":target})

    def legacy_source(self,op_id,*,mode="normal"):
        need(mode=="normal" and v2._ID(op_id),"ordinary_candidate_required")
        with self.lock:
            self._vector()
            with closing(self.store._open()) as db:
                db.execute("BEGIN")
                r=db.execute("SELECT body FROM events WHERE id=? AND action='legacy_chat' AND held=0 "
                             "ORDER BY modified_ms DESC,counter DESC,node DESC LIMIT 1",(op_id,)).fetchone()
                if not r or r[0] is None:raise KeyError("source_withdrawn_or_missing")
                b=json.loads(r[0]);answer=b["answer"]
                reason="legacy_unknown_after_withdrawal" if b["legacy_blocked"] else "agenda_withdrawn" if b["withdrawn"] else None
                if reason:answer=None
                for aid,node,op in b["sources"]:
                    current=db.execute(mem._CURRENT_AGENDA,(aid,)).fetchone()
                    if current is None or current["op_id"]!=op:
                        answer=None;reason=reason or "agenda_changed";break
                return {"op_id":op_id,"question":b["text"],"answer":answer,"history_provenance":"unknown",
                        "input_agendas":b["sources"],"unavailable_reason":reason}

def _snapshots(stack,root,expected):
    data={}
    for node in ROLES:
        base=root/"legacy"/node;path=base/(node+".db");ledger=base/(node+".db.sync.sqlite3")
        con=[]
        for f,app,schema in ((path,v1.APP,2),(ledger,wire._APP_ID,None)):
            need(f.stat().st_size<=64*1024*1024 and not any(Path(str(f)+s).exists() for s in ("-wal","-shm","-journal")),"nonquiescent_source")
            c=stack.enter_context(closing(_db(f,timeout=0)))
            try:c.execute("BEGIN EXCLUSIVE")
            except sqlite3.OperationalError:raise ValueError("source_writer_active") from None
            need(c.execute("PRAGMA journal_mode").fetchone()[0]=="delete" and c.execute("PRAGMA application_id").fetchone()[0]==app
                 and (schema is None or c.execute("PRAGMA user_version").fetchone()[0]==schema)
                 and c.execute("PRAGMA quick_check").fetchone()[0]=="ok","wrong_or_unhealthy_source")
            c.execute("PRAGMA query_only=ON")
            con.append(c)
        db,l=con;m=dict(db.execute("SELECT * FROM replica WHERE one=1").fetchone());s=dict(l.execute("SELECT * FROM sync_receipt WHERE singleton=1").fetchone())
        need(m["node"]==s["node"]==node and m["identity"]==s["identity"]==expected[node] and
             m["head"]==s["head_floor"]==s["confirmed"] and m["received"]==s["in_floor"]==s["remote_head"],
             "unconfirmed_source_watermark")
        need(all(type(m[k]) is int and 0<=m[k]<=LIMIT for k in ("head","received"))
             and type(m["revision"]) is int and 0<=m["revision"]<=j._MAX_INT,"invalid_source_counters")
        need(db.execute("SELECT count(*) FROM events").fetchone()[0]<=LIMIT and
             not db.execute("SELECT 1 FROM events WHERE held OR unstable LIMIT 1").fetchone(),"source_size_or_clock")
        events=[j._event(j._wire(r),r["node"]) for r in db.execute("SELECT * FROM events ORDER BY node,seq")]
        need(all(e["node"] in ROLES for e in events),"invalid_source_role")
        for role,top in ((node,m["head"]),("cloud" if node=="pc" else "pc",m["received"])):
            need([e["seq"] for e in events if e["node"]==role]==list(range(1,top+1)),"source_sequence_gap")
        ops=dict(db.execute("SELECT op_id,request_hash FROM operations"))
        need(len(ops)<=LIMIT*2 and all(wire._is_id(k) and j._hash(h)==h for k,h in ops.items()) and
             all(ops.get(e["op_id"])==e["request_hash"] for e in events),"operation_mismatch")
        compute=dict(db.execute("SELECT op_id,request_hash FROM compute_receipts")) if db.execute(
             "SELECT 1 FROM sqlite_master WHERE type='table' AND name='compute_receipts'").fetchone() else {}
        need(len(compute)<=LIMIT and all(k in ops and j._hash(h)==h for k,h in compute.items()),"local_receipt_mismatch")
        retired={r[0] for r in db.execute("SELECT id FROM tombstones")}
        proofs={k for e in events for k in j.ReplicaStore._proofs(e)}
        refs={(i[0],e["node"],e["seq"]) for e in events if e["action"]=="chat" for i in e["body"]["sources"]}
        need(retired==proofs and refs=={tuple(r) for r in db.execute("SELECT source_id,node,seq FROM source_refs")},"source_indices_diverged")
        for e in events:
            if e["action"]=="agenda":need((e["body"] is None)==(e["id"] in retired),"source_agenda_redaction")
            if e["action"]=="chat":
                need(set(e["body"]["withdrawn"])=={i[0] for i in e["body"]["sources"] if i[0] in retired},"source_chat_redaction")
        data[node]=(m,s,events,ops,compute)
    cm,cl,events,_,_=data["cloud"];pm,pl,p_events,_,_=data["pc"]
    need(cm["identity"]!=pm["identity"] and cl["peer"]==pm["identity"] and pl["peer"]==cm["identity"]
         and cm["head"]==pm["received"] and pm["head"]==cm["received"],"pair_lineage_mismatch")
    need(events==p_events,"same_watermark_different_events")
    return data


def _seed(folder,node,snap):
    folder.mkdir(mode=0o700);path=folder/v2._DB;s=_Store(path,node);meta,_l,events,ops,compute=snap
    with closing(s._open()) as db,db:
        db.execute("BEGIN IMMEDIATE")
        for role in ROLES:db.execute("INSERT INTO legacy_limits VALUES(?,?)",(role,meta["head"] if role==node else meta["received"]))
        desired=[]
        for ev in events:
            if ev["action"]=="chat":
                ev={**ev,"action":"legacy_chat","body":{**ev["body"],"legacy_blocked":None}}
            desired.append(ev)
            s._insert(db,_arc_event(ev,ev["node"]),j._MAX_WALL)
        db.executemany("INSERT INTO operations VALUES(?,?)",ops.items())
        if compute:
            db.execute("CREATE TABLE compute_receipts(op_id TEXT PRIMARY KEY,request_hash TEXT NOT NULL)")
            db.executemany("INSERT INTO compute_receipts VALUES(?,?)",compute.items())
        db.execute("UPDATE replica SET head=?,received=?,revision=?,clock_ms=?,counter=? WHERE one=1",
                   tuple(meta[k] for k in ("head","received","revision","clock_ms","counter")))
        need([j._wire(r) for r in db.execute("SELECT * FROM events ORDER BY node,seq")]==desired,"import_not_exact")
    with closing(sqlite3.connect(folder/v2._FLOOR)) as floor,floor:
        floor.execute(f"PRAGMA application_id={v2._FLOOR_ID}")
        floor.execute("CREATE TABLE checkpoint(one INTEGER PRIMARY KEY CHECK(one=1),identity TEXT NOT NULL,rev INTEGER NOT NULL)")
        floor.execute("CREATE TABLE revoked(id TEXT PRIMARY KEY)")
        floor.execute("INSERT INTO checkpoint VALUES(1,?,?)",(s.identity(),meta["revision"]))
    return s


def _migrate_stopped_fixture(root,expected,failpoint=None):
    """Internal only: caller created a fresh owned synthetic source and stopped both writers."""
    root=Path(root).absolute();target=root/"candidate";stage=root/".candidate-preparing";outside=root/"external"
    need(root.resolve()==root and (root/"SYNTHETIC_145").is_file() and
         not any(os.path.lexists(p) for p in (target,stage,outside)),"cutover_already_reserved")
    # Nothing below adopts a prior candidate, follows a backup link or removes data.
    with ExitStack() as stack:
        snaps=_snapshots(stack,root,expected)
        outside.mkdir(mode=0o700);stage.mkdir(mode=0o700)
        anchor=outside/"checkpoint.sqlite3"
        with closing(sqlite3.connect(anchor)) as a,a:
            a.execute(f"PRAGMA application_id={ANCHOR}")
            a.execute("CREATE TABLE cutover(phase TEXT,target TEXT,old_cloud TEXT,old_pc TEXT,lineage TEXT)")
            a.execute("CREATE TABLE floors(node TEXT PRIMARY KEY,identity TEXT,head INTEGER,received INTEGER,revision INTEGER)")
            a.execute("CREATE TABLE dead(node TEXT,id TEXT,PRIMARY KEY(node,id))")
            a.execute("INSERT INTO cutover VALUES('preparing',?,?,?,?)",(str(target),expected["cloud"],expected["pc"],
                      j._digest_json(snaps["cloud"][2])))
        stores={}
        for n in ROLES:
            stores[n]=_seed(stage/n,n,snaps[n])
            if failpoint==n:raise ValueError("injected_interruption")
        for n in ROLES:
            m=snaps[n][0];s=stores[n];other="pc" if n=="cloud" else "cloud"
            l=wire._Ledger(s.path,n,s.identity(),0,0)
            l.update(replace(l.current,peer=stores[other].identity(),head_floor=m["head"],in_floor=m["received"],
                             remote_head=m["received"],confirmed=m["head"]))
            with closing(_db(anchor)) as a,a:
                a.execute("INSERT INTO floors VALUES(?,?,?,?,?)",(n,s.identity(),m["head"],m["received"],m["revision"]))
            for f in (stage/n).iterdir():f.chmod(0o600)
        # The binding names *only* the final pair directory. Even an 'armed' checkpoint
        # cannot open the stage. The single rename publishes both nodes at once.
        with closing(_db(anchor)) as a,a:a.execute("UPDATE cutover SET phase='armed'")
        anchor.chmod(0o600)
        if failpoint=="publish":raise ValueError("injected_interruption")
        need(not os.path.lexists(target),"cutover_already_reserved");stage.rename(target)
        return target
