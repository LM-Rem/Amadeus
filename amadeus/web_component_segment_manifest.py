"""Metadata-only segment checkpoints for the native s5 ledger.

Not a physical archive or a new read/restore route. Native ledger, withdrawal
markers, witness and all original data remain authoritative. This prepares
verification boundaries for a future partitioned schema without authorizing
any deletion, content copy or resurrection from a historical segment.
"""
from contextlib import closing, contextmanager
from dataclasses import dataclass
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
from threading import RLock

from . import web_memory_component_store as native
from .web_component_capacity import _permit

APP=0x41435334  # independent capacity-segment checkpoint; not native/floor/index
VERSION=1
DEFAULT_SEGMENT_EVENTS=1024


def _digest(value):
    return sha256(json.dumps(value,ensure_ascii=True,sort_keys=True,separators=(",",":")).encode("ascii")).hexdigest()


def _id(path):
    st=path.lstat()
    if path.is_symlink() or not path.is_file() or st.st_nlink!=1:
        raise ValueError("independent_segment_anchor_required")
    return (st.st_dev,st.st_ino)


@dataclass(frozen=True)
class Segment:
    writer: str
    first: int
    last: int
    count: int
    available_bodies: int
    fingerprint: str


@dataclass(frozen=True)
class SegmentManifest:
    revision: int
    head: int
    received: int
    events: int
    segments: tuple[Segment,...]
    root: str


class ComponentSegmentManifest:
    """Anchor must be kept separately from any replaceable archive/backup.

    A freshly admitted checkpoint may only advance, never rewind the trusted
    native witness. Old snapshots have no independent authority to read.
    An attacker rolling back *all* stores including this anchor is outside
    this prototype; production must have an external/independent witness.
    """
    @classmethod
    def initialize(cls,path,store,*,mode,allowed,segment_events=DEFAULT_SEGMENT_EVENTS):
        _permit(mode,allowed)
        p=Path(path).absolute()
        if (not isinstance(store,native.ComponentStore) or p.resolve()!=p or
                p in (store.path,store.floor) or not p.parent.is_dir() or
                type(segment_events) is not int or not 1<=segment_events<=4096):
            raise ValueError("independent_segment_anchor_required")
        with p.open("xb"):pass
        p.chmod(0o600)
        with closing(sqlite3.connect(native._open_uri(p,"rw"),uri=True)) as db,db:
            db.execute("PRAGMA application_id="+str(APP))
            db.execute("PRAGMA user_version="+str(VERSION))
            db.execute("""CREATE TABLE checkpoint(one INTEGER PRIMARY KEY CHECK(one=1),
                       pair TEXT NOT NULL,node TEXT NOT NULL,segment_events INTEGER NOT NULL,
                       revision INTEGER NOT NULL,head INTEGER NOT NULL,received INTEGER NOT NULL,
                       root TEXT)""")
            db.execute("INSERT INTO checkpoint VALUES(1,?,?,?,-1,0,0,NULL)",(store.pair,store.node,segment_events))
        obj=cls(p,store)
        obj.checkpoint(mode=mode,allowed=allowed)
        return obj

    def __init__(self,path,store):
        p=Path(path).absolute()
        if not isinstance(store,native.ComponentStore) or p.resolve()!=p or p in (store.path,store.floor):
            raise ValueError("independent_segment_anchor_required")
        self.path,self.store=p,store
        self._file=_id(p);self._lock=RLock()
        with self._db() as db:
            row=self._row(db)
            self.segment_events=row["segment_events"]

    @contextmanager
    def _db(self,write=False):
        with closing(sqlite3.connect(native._open_uri(self.path,"rw" if write else "ro"),uri=True)) as db:
            db.row_factory=sqlite3.Row
            if (_id(self.path)!=self._file or db.execute("PRAGMA application_id").fetchone()[0]!=APP
                    or db.execute("PRAGMA user_version").fetchone()[0]!=VERSION):
                raise ValueError("segment_anchor_changed")
            db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            try:
                yield db
                db.execute("COMMIT")
            except BaseException:
                db.execute("ROLLBACK");raise

    def _row(self,db):
        r=db.execute("SELECT * FROM checkpoint WHERE one=1").fetchone()
        if (r is None or (r["pair"],r["node"])!=(self.store.pair,self.store.node)
                or type(r["segment_events"]) is not int or not 1<=r["segment_events"]<=4096
                or (hasattr(self,"segment_events") and r["segment_events"]!=self.segment_events)
                or type(r["revision"]) is not int or r["revision"] < -1
                or type(r["head"]) is not int or type(r["received"]) is not int
                or not 0<=r["head"]<=native.MAX_EVENTS or not 0<=r["received"]<=native.MAX_EVENTS
                or (r["revision"]>=0 and (type(r["root"]) is not str or len(r["root"])!=64
                    or not set(r["root"])<=set("0123456789abcdef")))
            ):
            raise ValueError("segment_anchor_identity")
        return r

    def _manifest(self,db,m):
        # Keep only bounded segment metadata; no body content is selected.
        parts=[]
        seen={n:0 for n in native.NODES}
        cursor=db.execute("""SELECT node,seq,id,wire,body IS NOT NULL AS available
                            FROM events ORDER BY node,seq""")
        stamp=None;writer=None;first=last=count=present=0
        def close_part():
            if stamp is not None:
                parts.append(Segment(writer,first,last,count,present,stamp.hexdigest()))
        while batch:=cursor.fetchmany(256):
            for r in batch:
                n,seq,event_id,wire,available=r
                envelope=native._wire({**json.loads(wire),"body":None},self.store.pair,n)
                if envelope["seq"]!=seq or envelope["id"]!=event_id:
                    raise ValueError("segment_envelope_mismatch")
                seal=envelope["seal"]
                if (n not in seen or type(seq) is not int or seq!=seen[n]+1 or
                        type(seal) is not str or len(seal)!=64 or not set(seal)<=set("0123456789abcdef")
                        or available not in (0,1)):
                    raise ValueError("segment_sequence_mismatch")
                seen[n]=seq
                if writer!=n or count==self.segment_events:
                    close_part()
                    writer=n;first=seq;count=present=0;stamp=sha256()
                # Native seal binds immutable envelope; body-presence records
                # source withdrawal/redaction state without retaining body/hash
                # separately as another model-visible raw record.
                stamp.update((str(seq)+":"+seal+":"+str(available)+"\n").encode("ascii"))
                count+=1;present+=available;last=seq
        close_part()
        if (sum(seen.values())!=m["events"] or seen[self.store.node]!=m["head"]
                or seen[self.store.peer]!=m["received"]):
            raise ValueError("segment_count_mismatch")
        root=_digest({"revision":m["revision"],"head":m["head"],"received":m["received"],
                      "stamp":m["stamp"],"segment_events":self.segment_events,
                      "segments":[[s.writer,s.first,s.last,s.count,s.available_bodies,s.fingerprint] for s in parts]})
        return SegmentManifest(m["revision"],m["head"],m["received"],m["events"],tuple(parts),root)

    @staticmethod
    def _not_older(manifest,anchor):
        if (manifest.revision<anchor["revision"] or manifest.head<anchor["head"]
                or manifest.received<anchor["received"] or
                manifest.revision==anchor["revision"] and manifest.root!=anchor["root"]):
            raise ValueError("segment_snapshot_older_than_anchor")

    def checkpoint(self,*,mode,allowed):
        """Explicit maintenance step: advance the independent metadata floor."""
        _permit(mode,allowed)
        with self.store._lock,self._lock,self.store._tx() as (db,m),self._db(write=True) as w:
            current=self._manifest(db,m)
            anchor=self._row(w)
            self._not_older(current,anchor)
            _permit(mode,allowed)
            w.execute("UPDATE checkpoint SET revision=?,head=?,received=?,root=? WHERE one=1",
                      (current.revision,current.head,current.received,current.root))
            return current

    def verify(self,manifest,*,mode,allowed):
        """Prove the checkpoint still names precisely the live native snapshot.

        Never route reads through archived content or a prior manifest. A changed
        receipt means stop and checkpoint anew, not reconstruct missing data.
        """
        _permit(mode,allowed)
        if type(manifest) is not SegmentManifest:raise ValueError("segment_manifest_required")
        with self.store._lock,self._lock,self.store._tx() as (db,m),self._db() as w:
            return self._verified(db,m,w,manifest,mode,allowed)

    def _verified(self,db,m,w,manifest,mode,allowed):
        current=self._manifest(db,m);anchor=self._row(w)
        self._not_older(current,anchor)
        if (current!=manifest or current.revision!=anchor["revision"]
                or current.root!=anchor["root"]):
            raise ValueError("stale_segment_checkpoint")
        _permit(mode,allowed)
        return current

    def source_status(self,manifest,ref,*,mode,allowed):
        """Only metadata eligibility under the same verified snapshot.

        Still not an answer, source grant or read entitlement. Native runtime and
        index must re-prove all direct dependencies before a real generation.
        """
        _permit(mode,allowed)
        if type(manifest) is not SegmentManifest or type(ref) is not native.Ref:
            raise ValueError("segment_manifest_required")
        with self.store._lock,self._lock,self.store._tx() as (db,m),self._db() as w:
            self._verified(db,m,w,manifest,mode,allowed)
            return self._status(db,ref)

    @staticmethod
    def _status(db,ref):
        row=db.execute("SELECT state FROM refs WHERE key=?",(ref.key,)).fetchone()
        if row:return row[0]
        return "invalid" if db.execute("SELECT 1 FROM dead WHERE kind=? AND op=?",
                                       (ref.kind,ref.operation)).fetchone() else "unknown"
