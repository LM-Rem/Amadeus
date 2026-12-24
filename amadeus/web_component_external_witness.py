"""Candidate independent component rollback witness for controlled restores.

No data/body/key/provider, no network and no deployment. The operator must place
this file on an independently protected failure domain and invoke the gate BEFORE
serving a restored node; co-restoring this witness is not protected.
"""
from contextlib import closing
from pathlib import Path
import os
import sqlite3
import stat
from threading import RLock
from uuid import UUID
from .web_memory_component_store import ComponentStore,NODES,MAX_EVENTS,MAX_NODES

APP=0x41435735
VERSION=1


def _path(p):
    p=Path(p).absolute()
    if p.resolve()!=p:raise ValueError("external_witness_path")
    if p.exists():
        st=p.lstat()
        if not stat.S_ISREG(st.st_mode) or st.st_nlink!=1 or (os.name=="posix" and st.st_mode&0o077):
            raise ValueError("external_witness_path")
    return p


def _capture(store):
    if not isinstance(store,ComponentStore):raise ValueError("component_store_required")
    with store._tx() as (db,m):
        if any(type(m[k]) is not int or not 0<=m[k]<=MAX_EVENTS for k in ("head","received")):
            raise ValueError("invalid_external_source")
        dead={tuple(x) for x in db.execute("SELECT kind,op FROM dead")}
        invalid={x[0]:x[1] for x in db.execute("SELECT key,state FROM refs WHERE state IN ('invalid','retired')")}
        if len(dead)>MAX_EVENTS or len(invalid)>MAX_NODES:
            raise ValueError("external_witness_capacity")
        return dict(m),dead,invalid


class ComponentExternalWitness:
    @classmethod
    def initialize(cls,path,stores):
        """Explicit setup for the two bound, authorized nodes, never reopen by creating."""
        path=_path(path)
        if type(stores) not in (tuple,list) or len(stores)!=2 or any(not isinstance(s,ComponentStore) for s in stores):
            raise ValueError("two_component_nodes_required")
        if {s.node for s in stores}!=set(NODES) or len({s.pair for s in stores})!=1:
            raise ValueError("component_witness_pair")
        if any(path==s.path or path==s.floor or path.parent in (s.path.parent,s.floor.parent) for s in stores):
            raise ValueError("separate_witness_location_required")
        observations=[_capture(s) for s in stores]
        with path.open("xb"):pass
        if os.name=="posix":path.chmod(0o600)
        with closing(sqlite3.connect(path.as_uri()+"?mode=rw",uri=True)) as db,db:
            db.execute("PRAGMA application_id="+str(APP));db.execute("PRAGMA user_version="+str(VERSION))
            db.execute("CREATE TABLE state(node TEXT PRIMARY KEY,pair TEXT,head INTEGER,received INTEGER,revision INTEGER,stamp TEXT)")
            db.execute("CREATE TABLE dead(node TEXT,kind TEXT,op TEXT,PRIMARY KEY(node,kind,op)) WITHOUT ROWID")
            db.execute("CREATE TABLE denied(node TEXT,source TEXT,state TEXT,PRIMARY KEY(node,source)) WITHOUT ROWID")
            db.execute("CREATE TABLE intent(node TEXT,event TEXT,kind TEXT,op TEXT,PRIMARY KEY(node,event)) WITHOUT ROWID")
            for m,dead,denied in observations:
                db.execute("INSERT INTO state VALUES(?,?,?,?,?,?)",(m["node"],m["pair"],m["head"],m["received"],m["revision"],m["stamp"]))
                db.executemany("INSERT INTO dead VALUES(?,?,?)",[(m["node"],kind,op) for kind,op in dead])
                db.executemany("INSERT INTO denied VALUES(?,?,?)",[(m["node"],key,state) for key,state in denied.items()])
        return cls(path,stores[0].pair)

    def __init__(self,path,pair):
        self.path=_path(path);self.pair=pair;self._lock=RLock()
        self._file=self.path.stat().st_dev,self.path.stat().st_ino
        with closing(self._connect(False)) as db:
            rows=db.execute("SELECT node,pair FROM state").fetchall()
            if set(rows)!={("cloud",pair),("pc",pair)}:
                raise ValueError("component_witness_pair")

    def _connect(self,write):
        if (self.path.stat().st_dev,self.path.stat().st_ino)!=self._file:
            raise ValueError("external_witness_replaced")
        db=sqlite3.connect(self.path.as_uri()+"?mode="+("rw" if write else "ro"),uri=True,timeout=1)
        try:
            if db.execute("PRAGMA application_id").fetchone()[0]!=APP or db.execute("PRAGMA user_version").fetchone()[0]!=VERSION:
                raise ValueError("external_witness_schema")
            if write:db.execute("BEGIN IMMEDIATE")
            return db
        except BaseException:
            db.close();raise

    def assess(self,store,*,advance=False):
        """Fail closed on old/contradictory metadata; report aggregates, never source IDs.

        On authorized commit the caller must advance before acknowledging. A restore
        must assess before any candidate reads. Connectivity/unavailability is not proof.
        """
        if type(advance) is not bool or not isinstance(store,ComponentStore) or store.pair!=self.pair:
            raise ValueError("component_witness_pair")
        # Keep the source snapshot stable for the witness operation. Never model or network.
        with store._lock,self._lock:
            now,dead,denied=_capture(store)
            node=now["node"]
            with closing(self._connect(advance)) as db,db:
                mark=db.execute("SELECT head,received,revision,stamp FROM state WHERE node=? AND pair=?",(node,self.pair)).fetchone()
                if not mark or any(now[k]<mark[i] for i,k in enumerate(("head","received","revision"))) or (
                    now["revision"]==mark[2] and now["stamp"]!=mark[3]):
                    raise ValueError("external_witness_rollback")
                prior_dead={tuple(x) for x in db.execute("SELECT kind,op FROM dead WHERE node=?",(node,))}
                prior_denied=dict(db.execute("SELECT source,state FROM denied WHERE node=?",(node,)))
                if (not prior_dead<=dead or any(key not in denied or (state=="invalid" and denied[key]!="invalid")
                        for key,state in prior_denied.items())):
                    raise ValueError("external_witness_revocation_missing")
                pending=list(db.execute("SELECT event,kind,op FROM intent WHERE node=?",(node,)))
                if any(not self._required(kind,op)<=dead for _,kind,op in pending):
                    raise ValueError("external_withdrawal_pending")
                if advance:
                    db.execute("UPDATE state SET head=?,received=?,revision=?,stamp=? WHERE node=?",
                               (now["head"],now["received"],now["revision"],now["stamp"],node))
                    db.executemany("INSERT OR IGNORE INTO dead VALUES(?,?,?)",[(node,k,o) for k,o in dead-prior_dead])
                    db.executemany("""INSERT INTO denied VALUES(?,?,?) ON CONFLICT(node,source) DO UPDATE
                                   SET state=excluded.state""",[(node,key,state) for key,state in denied.items()])
                    db.execute("DELETE FROM intent WHERE node=?",(node,))
                return {"ok":True,"node":node,"revision":now["revision"],"recorded":advance,
                        "withdrawals":len(dead),"ineligible_sources":len(denied)}

    @staticmethod
    def _required(kind,op):
        return {("user",op),("assistant",op)} if kind=="turn" else {(kind,op)}

    def reserve_withdrawal(self,store,event_id,kind,operation):
        """Durable precommit intent. Only an already-authorized host may call."""
        try:
            valid=all(type(v) is str and str(UUID(v))==v for v in (event_id,operation))
        except (TypeError,ValueError,AttributeError):valid=False
        if (not valid or kind not in ("turn","user","assistant","agenda_subject","agenda","claim","summary")
                or not isinstance(store,ComponentStore) or store.pair!=self.pair):
            raise ValueError("invalid_external_withdrawal")
        with store._lock,self._lock:
            with closing(self._connect(False)) as db:
                pending=db.execute("SELECT event,kind,op FROM intent WHERE node=?",(store.node,)).fetchall()
            if pending:
                if pending==[(event_id,kind,operation)]:return
                raise ValueError("external_withdrawal_pending")
            # Refuse old or contradictory state before minting a new intent.
            self.assess(store)
            with closing(self._connect(True)) as db,db:
                db.execute("INSERT INTO intent VALUES(?,?,?,?)",(store.node,event_id,kind,operation))

    def withdraw(self,store,event_id,kind,operation):
        """Begin intent, commit same native op, then independently advance and acknowledge.

        Crash between either write leaves an unresolved intent. Repeat only the same
        authenticated operation; this method never manufactures a replacement ID.
        """
        with store._lock,self._lock:
            self.reserve_withdrawal(store,event_id,kind,operation)
            store.withdraw(event_id,kind,operation,mode="normal")
            return self.assess(store,advance=True)