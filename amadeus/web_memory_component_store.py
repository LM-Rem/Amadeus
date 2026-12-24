"""Isolated direct-component native ledger, proposed AMF2/s5 boundary.

Trusted host only: no user-data discovery, transport, authentication, provider or
migration. The caller MUST establish ordinary mode, owner/peer authentication,
the actual model input and write permission. No legacy DB is opened for writing.
"""
from __future__ import annotations

from collections import OrderedDict, deque
from contextlib import contextmanager
from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import sqlite3
from threading import RLock
from time import monotonic, time_ns
from uuid import UUID, uuid4

from .web_memory_source_graph import KINDS, MAX_DIRECT, MAX_EDGES, MAX_NODES

APP = 0x414D4635
VERSION = 1
FLOOR = 0x41434635
NODES = ("cloud", "pc")
PROTOCOL = "amadeus-component-v1"
MAX_EVENTS = 125_000
MAX_BATCH = 64
MAX_BODY = 12 * 1024
MAX_PACKET = 24 * 1024
MAX_WALL = 253402300799999
MAX_FROZEN = 8
_FIELDS = {"protocol", "pair", "node", "seq", "id", "action", "component",
           "parents", "agenda", "target", "seal", "body", "recorded_ms", "written_ms"}
_META = ("pair", "node", "head", "received", "revision", "stamp", "events", "refs", "edges")
_META_SQL = ",".join(_META)
_META_TABLE = """CREATE TABLE state(one INTEGER PRIMARY KEY CHECK(one=1),
 pair TEXT NOT NULL, node TEXT NOT NULL, head INTEGER NOT NULL, received INTEGER NOT NULL,
 revision INTEGER NOT NULL, stamp TEXT NOT NULL, events INTEGER NOT NULL,
 refs INTEGER NOT NULL, edges INTEGER NOT NULL)"""
_LOG = """CREATE TABLE events(node TEXT NOT NULL,seq INTEGER NOT NULL,id TEXT UNIQUE NOT NULL,
 wire TEXT NOT NULL,body TEXT,PRIMARY KEY(node,seq))"""
_PROJECTION = (
    """CREATE TABLE refs(key TEXT PRIMARY KEY,kind TEXT NOT NULL,op TEXT NOT NULL,state TEXT NOT NULL
        CHECK(state IN ('unknown','pending','eligible','retired','invalid')))""",
    "CREATE INDEX ref_op ON refs(kind,op)",
    "CREATE INDEX ref_page ON refs(kind,state,key)",
    """CREATE TABLE components(kind TEXT NOT NULL,op TEXT NOT NULL,key TEXT UNIQUE NOT NULL,
       event TEXT UNIQUE NOT NULL,subject TEXT,epoch INTEGER,origin TEXT NOT NULL,seq INTEGER NOT NULL,
       held INTEGER NOT NULL CHECK(held IN (0,1)), recorded_ms INTEGER NOT NULL,written_ms INTEGER NOT NULL,
       PRIMARY KEY(kind,op),FOREIGN KEY(key) REFERENCES refs(key),FOREIGN KEY(event) REFERENCES events(id))""",
    "CREATE INDEX component_agenda ON components(subject,epoch,op)",
    "CREATE INDEX component_held ON components(origin,held,seq)",
    "CREATE INDEX component_recent ON components(kind,recorded_ms DESC,written_ms DESC,origin DESC,seq DESC)",
    """CREATE TABLE edges(child TEXT NOT NULL,parent TEXT NOT NULL,PRIMARY KEY(child,parent),
       FOREIGN KEY(child) REFERENCES refs(key), FOREIGN KEY(parent) REFERENCES refs(key)) WITHOUT ROWID""",
    "CREATE INDEX edge_parent ON edges(parent,child)",
    "CREATE TABLE dead(kind TEXT NOT NULL,op TEXT NOT NULL,PRIMARY KEY(kind,op)) WITHOUT ROWID",
)


def ordinary_event_reserve(cap=None):
    """Local non-withdrawal writes cannot consume this proposed safety margin.

    It isn't a distributed reservation. Remote authenticated replay keeps its
    original native hard-cap semantics, including withdrawals; disjoint offline
    writer allocations require a later protocol.
    """
    cap=MAX_EVENTS if cap is None else cap
    return min(max(1,cap//4),max(256,(cap*2+99)//100))


def _ordinary_capacity(meta,*,events,refs,edges):
    if (meta["events"]+events>MAX_EVENTS-ordinary_event_reserve() or
            meta["refs"]+refs>MAX_NODES or meta["edges"]+edges>MAX_EDGES):
        raise ValueError("component_ordinary_capacity_reserved")


def _uuid(x):
    try:
        if type(x) is str and str(UUID(x)) == x:
            return x
    except (TypeError, ValueError, AttributeError):
        pass
    raise ValueError("invalid_component_uuid")


def _node(x):
    if type(x) is not str or x not in NODES:
        raise ValueError("invalid_component_node")
    return x


def _digest(x):
    return hashlib.sha256(_json(x).encode("ascii")).hexdigest()


def _json(x):
    return json.dumps(x, ensure_ascii=True, sort_keys=True, separators=(",", ":"))


def _hash(x):
    if type(x) is not str or len(x) != 64 or not set(x) <= set("0123456789abcdef"):
        raise ValueError("invalid_component_digest")
    return x


def _text(x):
    if (type(x) is not str or not x.strip() or
            any(ord(c)<32 and c not in "\n\t" or 0xD800 <= ord(c) <= 0xDFFF for c in x) or
            len(x.encode("utf8")) > MAX_BODY):
        raise ValueError("invalid_component_body")
    return x


def _integer(x, maximum=MAX_EVENTS):
    if type(x) is not int or not 1 <= x <= maximum:
        raise ValueError("invalid_component_counter")
    return x


@dataclass(frozen=True, order=True)
class Ref:
    kind: str
    operation: str
    origin: str
    digest: str

    def __post_init__(self):
        if type(self.kind) is not str or self.kind not in KINDS:
            raise ValueError("invalid_component_kind")
        _uuid(self.operation)
        _node(self.origin)
        _hash(self.digest)

    @property
    def key(self):
        return "|".join(self.wire())

    def wire(self):
        return [self.kind,self.operation,self.origin,self.digest]

    @classmethod
    def from_wire(cls, value):
        if type(value) is not list or len(value) != 4:
            raise ValueError("invalid_component_ref")
        return cls(*value)


@dataclass(frozen=True, repr=False)
class Component:
    ref: Ref
    text: str
    parents: tuple[Ref,...]
    agenda: tuple[str,int] | None
    recorded_ms: int
    written_ms: int
    state: str


@dataclass(frozen=True, repr=False)
class Frozen:
    """Ephemeral snapshot; only the issued object is accepted at commit."""
    ticket: str
    revision: int
    records: tuple[tuple[Ref, str], ...]


def _clock():
    return time_ns()//1_000_000


def _body_digest(kind, op, node, body, parents, agenda, recorded_ms, written_ms):
    return _digest([kind,op,node,body,parents,agenda,recorded_ms,written_ms])


def _wire(raw, pair, node):
    """Validate complete envelope before mutation; None body is an authenticated
    monotone erasure marker, never a source of evidence or restored content."""
    if type(raw) is not dict or raw.keys()!=_FIELDS:
        raise ValueError("invalid_component_event")
    e=raw
    if (e["protocol"] != PROTOCOL or e["pair"] != pair or e["node"] != node):
        raise ValueError("component_peer_or_protocol")
    _uuid(e["id"]); _integer(e["seq"]); _hash(e["seal"])
    _integer(e["recorded_ms"],MAX_WALL);_integer(e["written_ms"],MAX_WALL)
    if e["seal"] != _digest({k:v for k,v in e.items() if k not in ("seal","body")}):
        raise ValueError("component_event_seal")
    if type(e["parents"]) is not list or len(e["parents"])>MAX_DIRECT:
        raise ValueError("invalid_component_edges")
    parents=tuple(Ref.from_wire(p) for p in e["parents"])
    if tuple(sorted(set(parents))) != parents:
        raise ValueError("invalid_component_edges")
    if e["action"]=="add":
        r=Ref.from_wire(e["component"])
        if r.origin!=node or r in parents or any((p.kind,p.operation)==(r.kind,r.operation) for p in parents) or e["target"] is not None:
            raise ValueError("invalid_component_source")
        if r.kind=="agenda":
            a=e["agenda"]
            if type(a) is not list or len(a)!=2:
                raise ValueError("invalid_component_agenda")
            _uuid(a[0]); _integer(a[1],(1<<31)-1)
        elif e["agenda"] is not None:
            raise ValueError("invalid_component_agenda")
        if r.kind in ("user","agenda") and parents:
            raise ValueError("component_leaf_has_edges")
        if r.kind=="assistant" and not any(p.kind=="user" and p.operation==r.operation and p.origin==r.origin for p in parents):
            raise ValueError("assistant_input_required")
        if r.kind in ("claim","summary") and not parents:
            raise ValueError("derived_input_required")
        if e["body"] is not None:
            _text(e["body"])
            if r.digest!=_body_digest(r.kind,r.operation,r.origin,e["body"],e["parents"],e["agenda"],e["recorded_ms"],e["written_ms"]):
                raise ValueError("component_body_digest")
    elif e["action"]=="withdraw":
        t=e["target"]
        if (e["component"] is not None or e["body"] is not None or parents or e["agenda"] is not None or
                type(t) is not list or len(t)!=2 or t[0] not in (*KINDS,"turn","agenda_subject")):
            raise ValueError("invalid_component_withdraw")
        _uuid(t[1])
    else:
        raise ValueError("invalid_component_action")
    if len(_json(e).encode("ascii"))>MAX_PACKET:
        raise ValueError("component_packet_cap")
    return e


def _event(pair,node,seq,event_id,action,component=None,parents=(),agenda=None,target=None,body=None,*,recorded_ms=None,written_ms=None):
    written_ms=_clock() if written_ms is None else written_ms
    recorded_ms=written_ms if recorded_ms is None else recorded_ms
    e={"protocol":PROTOCOL,"pair":pair,"node":node,"seq":seq,"id":event_id,"action":action,
       "component":component,"parents":list(parents),"agenda":agenda,"target":target,"body":body,
       "recorded_ms":recorded_ms,"written_ms":written_ms}
    e["seal"]=_digest({k:v for k,v in e.items() if k!="body"})
    return _wire(e,pair,node)


def _new_add(pair,node,seq,kind,op,text,parents=(),agenda=None,event_id=None,*,recorded_ms=None,written_ms=None):
    # Only a native migration fixture may supply historical timestamps; the
    # ordinary public append helpers always record trusted local time.
    written_ms=_clock() if written_ms is None else written_ms
    recorded_ms=written_ms if recorded_ms is None else recorded_ms
    parents=[p.wire() for p in sorted(parents)]
    r=Ref(kind,op,node,_body_digest(kind,op,node,_text(text),parents,agenda,recorded_ms,written_ms))
    return r,_event(pair,node,seq,event_id or str(uuid4()),"add",r.wire(),parents,agenda,body=text,
                    recorded_ms=recorded_ms,written_ms=written_ms)


def _open_uri(path,mode):
    return path.resolve().as_uri()+"?mode="+mode


def _file_id(path):
    s=path.stat()
    return (s.st_dev,s.st_ino)


class ComponentStore:
    """Single authoritative writer per node. Main and independent floor use
    SQLite rollback journals and one ATTACH transaction (not WAL). Keep the
    witness outside business backups. Restoring BOTH needs external witnessing.
    """

    @classmethod
    def initialize(cls,path,floor,*,pair,node):
        _uuid(pair);_node(node)
        path,floor=Path(path).resolve(),Path(floor).resolve()
        if path==floor or path.exists() or floor.exists():
            raise ValueError("component_new_files_required")
        if not path.parent.is_dir() or not floor.parent.is_dir():
            raise ValueError("component_parent_required")
        # Reserve names atomically; no detach/recreate on any error.
        with path.open("xb"): pass
        with floor.open("xb"): pass
        db=sqlite3.connect(_open_uri(path,"rw"),uri=True)
        try:
            db.execute("ATTACH DATABASE ? AS witness",(_open_uri(floor,"rw"),))
            db.execute("PRAGMA main.application_id="+str(APP))
            db.execute("PRAGMA main.user_version="+str(VERSION))
            db.execute("PRAGMA witness.application_id="+str(FLOOR))
            db.execute("PRAGMA witness.user_version="+str(VERSION))
            db.execute(_META_TABLE)
            db.execute(_META_TABLE.replace("CREATE TABLE state","CREATE TABLE witness.state"))
            db.execute(_LOG)
            for sql in _PROJECTION:db.execute(sql)
            stamp=(pair,node,0,0,0,_digest([pair,node,str(uuid4())]),0,0,0)
            for name in ("main","witness"):
                db.execute(f"INSERT INTO {name}.state VALUES(1,?,?,?,?,?,?,?,?,?)",stamp)
            db.commit()
        finally:db.close()
        return cls(path,floor,pair=pair,node=node)

    def __init__(self,path,floor,*,pair,node):
        self.path,self.floor=Path(path).resolve(),Path(floor).resolve()
        self.pair,self.node=_uuid(pair),_node(node)
        self.peer=NODES[1-NODES.index(node)]
        if self.path==self.floor:
            raise ValueError("component_distinct_witness_required")
        # Read-only schema/id probe ensures old business stores remain untouched.
        for p,app in ((self.path,APP),(self.floor,FLOOR)):
            if not p.is_file():
                raise ValueError("component_store_missing")
            db=sqlite3.connect(_open_uri(p,"ro"),uri=True)
            try:
                if (db.execute("PRAGMA application_id").fetchone()[0]!=app or
                    db.execute("PRAGMA user_version").fetchone()[0]!=VERSION):
                    raise ValueError("component_schema_refused")
                if db.execute("SELECT pair,node FROM state WHERE one=1").fetchone()!=(pair,node):
                    raise ValueError("component_identity_refused")
            finally:db.close()
        self._files=(_file_id(self.path),_file_id(self.floor))
        self._lock=RLock();self._tickets=OrderedDict();self._db=None
        db=sqlite3.connect(_open_uri(self.path,"rw"),uri=True,isolation_level=None,check_same_thread=False)
        try:
            db.row_factory=sqlite3.Row
            db.execute("ATTACH DATABASE ? AS witness",(_open_uri(self.floor,"rw"),))
            for name in ("main","witness"):
                if db.execute(f"PRAGMA {name}.journal_mode").fetchone()[0]!="delete":
                    raise ValueError("component_requires_rollback_journal")
                db.execute(f"PRAGMA {name}.synchronous=FULL")
                db.execute(f"PRAGMA {name}.secure_delete=ON")
            db.execute("PRAGMA foreign_keys=ON")
            self._db=db
            with self._tx() as (_,m):pass
        except BaseException:
            db.close();self._db=None;raise

    def close(self):
        with self._lock:
            self._tickets.clear()
            if self._db is not None:
                self._db.close();self._db=None

    def clear(self):
        with self._lock:self._tickets.clear()

    def _normal(self,mode):
        if mode!="normal":
            self.clear();raise ValueError("ordinary_component_only")

    @contextmanager
    def _tx(self,write=False):
        with self._lock:
            db=self._db
            if db is None:
                raise ValueError("component_closed")
            if (_file_id(self.path),_file_id(self.floor))!=self._files:
                self.clear();raise ValueError("component_file_replaced")
            db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            try:
                m=db.execute(f"SELECT {_META_SQL} FROM main.state WHERE one=1").fetchone()
                w=db.execute(f"SELECT {_META_SQL} FROM witness.state WHERE one=1").fetchone()
                if not m or not w or tuple(m)!=tuple(w) or tuple(m)[:2]!=(self.pair,self.node):
                    self.clear();raise ValueError("component_floor_mismatch")
                meta=dict(m)
                yield db,meta
                db.execute("COMMIT")
            except BaseException:
                db.execute("ROLLBACK")
                raise

    def _bump(self,db,m):
        if m["events"]>MAX_EVENTS or m["refs"]>MAX_NODES or m["edges"]>MAX_EDGES:
            raise ValueError("component_capacity")
        m["revision"]+=1
        m["stamp"]=_digest([m["stamp"],m["revision"],m["head"],m["received"],str(uuid4())])
        for name in ("main","witness"):
            db.execute(f"UPDATE {name}.state SET "+",".join(k+"=?" for k in _META)+" WHERE one=1",
                       tuple(m[k] for k in _META))

    def _ref(self,db,m,r):
        row=db.execute("SELECT state FROM refs WHERE key=?",(r.key,)).fetchone()
        if row:return row[0]
        existing=db.execute("SELECT key FROM components WHERE kind=? AND op=?",(r.kind,r.operation)).fetchone()
        state="invalid" if ((existing and existing[0]!=r.key) or db.execute(
            "SELECT 1 FROM dead WHERE kind=? AND op=?",(r.kind,r.operation)).fetchone()) else "unknown"
        db.execute("INSERT INTO refs VALUES(?,?,?,?)",(r.key,r.kind,r.operation,state));m["refs"]+=1
        if m["refs"]>MAX_NODES:raise ValueError("component_capacity")
        return state

    def _block(self,db,roots):
        q=deque(roots)
        while q:
            k=q.popleft()
            # A newly inserted event at a preblocked reference must be scrubbed,
            # even when its children have already been invalidated.
            db.execute("UPDATE events SET body=NULL WHERE id=(SELECT event FROM components WHERE key=?) AND body IS NOT NULL",(k,))
            changed=db.execute("UPDATE refs SET state='invalid' WHERE key=? AND state!='invalid'",(k,)).rowcount
            if changed:q.extend(row[0] for row in db.execute("SELECT child FROM edges WHERE parent=?",(k,)))

    def _retire(self,db,roots):
        """Superseded agenda versions remain owner-inspectable, not current.
        All outputs based on a now-stale current version are revoked."""
        for k in roots:
            changed=db.execute("UPDATE refs SET state='retired' WHERE key=? AND state NOT IN ('retired','invalid')",(k,)).rowcount
            if changed:self._block(db,[x[0] for x in db.execute("SELECT child FROM edges WHERE parent=?",(k,))])

    def _ready(self,db,roots):
        q=deque(roots)
        while q:
            k=q.popleft()
            changed=db.execute("""UPDATE refs SET state='eligible' WHERE key=? AND state='pending'
                AND EXISTS(SELECT 1 FROM components WHERE key=? AND held=0)
                AND NOT EXISTS(SELECT 1 FROM edges e JOIN refs r ON r.key=e.parent
                    WHERE e.child=? AND r.state!='eligible')""",(k,k,k)).rowcount
            if changed:q.extend(row[0] for row in db.execute("SELECT child FROM edges WHERE parent=?",(k,)))

    def _dead(self,db,kind,op):
        db.execute("INSERT OR IGNORE INTO dead VALUES(?,?)",(kind,op))
        sql="SELECT key FROM components WHERE subject=?" if kind=="agenda_subject" else "SELECT key FROM refs WHERE kind=? AND op=?"
        args=(op,) if kind=="agenda_subject" else (kind,op)
        self._block(db,[r[0] for r in db.execute(sql,args)])

    def _project(self,db,m,e):
        if e["action"]=="withdraw":
            kind,op=e["target"]
            for k in ("user","assistant") if kind=="turn" else (kind,):
                self._dead(db,k,op)
            return
        r=Ref.from_wire(e["component"]);parents=tuple(map(Ref.from_wire,e["parents"]))
        if db.execute("SELECT 1 FROM components WHERE kind=? AND op=?",(r.kind,r.operation)).fetchone():
            raise ValueError("component_operation_conflict")
        s=self._ref(db,m,r)
        states=[self._ref(db,m,p) for p in parents]
        subject,epoch=e["agenda"] if e["agenda"] is not None else (None,None)
        held=int(r.origin!=self.node and e["seq"]>m["received"])
        db.execute("INSERT INTO components VALUES(?,?,?,?,?,?,?,?,?,?,?)",(r.kind,r.operation,r.key,e["id"],subject,epoch,r.origin,e["seq"],held,e["recorded_ms"],e["written_ms"]))
        db.executemany("INSERT INTO edges VALUES(?,?)",((r.key,p.key) for p in parents));m["edges"]+=len(parents)
        if m["edges"]>MAX_EDGES:raise ValueError("component_capacity")
        # Exact ref mismatches are permanently unusable, not another version of
        # the immutable logical operation.
        self._block(db,[x[0] for x in db.execute("SELECT key FROM refs WHERE kind=? AND op=? AND key!=?",(r.kind,r.operation,r.key))])
        retired=False
        if subject is not None:
            # Winner is immutable version order, independent of arrival order.
            # Deleting the winner must never re-enable a retired version.
            winner=db.execute("SELECT key FROM components WHERE subject=? ORDER BY epoch DESC,key DESC LIMIT 1",(subject,)).fetchone()[0]
            self._retire(db,[x[0] for x in db.execute("SELECT key FROM components WHERE subject=? AND key!=?",(subject,winner))])
            agenda_dead=db.execute("SELECT 1 FROM dead WHERE kind='agenda_subject' AND op=?",(subject,)).fetchone()
            if agenda_dead:s="invalid"
            retired=r.key!=winner
        if s=="invalid" or e["body"] is None or any(x in ("invalid","retired") for x in states):
            # Previously unknown blocked parents must propagate to new children.
            self._block(db,(r.key,))
        elif not retired:
            db.execute("UPDATE refs SET state='pending' WHERE key=? AND state='unknown'",(r.key,))
            self._ready(db,(r.key,))

    def _admit(self,db,m,e):
        row=db.execute("SELECT wire,body FROM events WHERE node=? AND seq=?",(e["node"],e["seq"])).fetchone()
        wire=_json({k:v for k,v in e.items() if k!="body"})
        if row:
            if wire!=row[0]:raise ValueError("component_sequence_conflict")
            if row[1] is None:return False  # monotone erasure, ignore old full replay
            if e["body"] is None:
                if e["action"]=="add":self._block(db,(Ref.from_wire(e["component"]).key,))
                return True
            if row[1]!=e["body"]:raise ValueError("component_body_conflict")
            return False
        if m["events"]>=MAX_EVENTS:raise ValueError("component_capacity")
        if db.execute("SELECT 1 FROM events WHERE id=?",(e["id"],)).fetchone():
            raise ValueError("component_event_conflict")
        if e["node"]==self.node:
            if e["seq"]!=m["head"]+1:raise ValueError("component_local_gap")
            m["head"]=e["seq"]
        db.execute("INSERT INTO events VALUES(?,?,?,?,?)",(e["node"],e["seq"],e["id"],wire,e["body"]))
        m["events"]+=1
        self._project(db,m,e)
        return True

    def _describe(self,db,r,*,agenda_history=False):
        if type(r) is not Ref:raise ValueError("invalid_component_ref")
        row=db.execute("""SELECT e.body,e.wire,r.state,c.held FROM refs r JOIN components c ON c.key=r.key
             JOIN events e ON e.id=c.event WHERE r.key=?""",(r.key,)).fetchone()
        if row and (row[3] or not (row[2]=="eligible" or
                agenda_history and r.kind=="agenda" and row[2]=="retired")):
            raise ValueError("component_source_unavailable")
        if not row or row[0] is None:raise ValueError("component_source_unavailable")
        e=_wire({**json.loads(row[1]),"body":row[0]},self.pair,r.origin)
        if Ref.from_wire(e["component"])!=r:
            raise ValueError("component_source_mismatch")
        parents=tuple(map(Ref.from_wire,e["parents"]))
        indexed=tuple(x[0] for x in db.execute("SELECT parent FROM edges WHERE child=? ORDER BY parent",(r.key,)))
        if indexed!=tuple(p.key for p in parents):
            raise ValueError("component_projection_mismatch")
        if db.execute("SELECT 1 FROM dead WHERE kind=? AND op=?",(r.kind,r.operation)).fetchone():
            raise ValueError("component_source_unavailable")
        if e["agenda"] and db.execute("SELECT 1 FROM dead WHERE kind='agenda_subject' AND op=?",(e["agenda"][0],)).fetchone():
            raise ValueError("component_source_unavailable")
        if row[2]=="eligible" and any(not db.execute("""SELECT 1 FROM refs p JOIN components c ON c.key=p.key
                JOIN events e ON e.id=c.event WHERE p.key=? AND p.state='eligible' AND c.held=0 AND e.body IS NOT NULL""",
                (p.key,)).fetchone() for p in parents):
            raise ValueError("component_source_unavailable")
        return Component(r,row[0],parents,
                         tuple(e["agenda"]) if e["agenda"] else None,e["recorded_ms"],e["written_ms"],row[2])

    def _read(self,db,r):
        return self._describe(db,r).text

    def describe(self,ref,*,mode):
        self._normal(mode)
        with self._tx() as (db,_):return self._describe(db,ref)

    def inspect_agenda_version(self,ref,*,mode):
        """Trusted owner inspection only, NOT a generated input or active date."""
        self._normal(mode)
        if type(ref) is not Ref or ref.kind!="agenda":raise ValueError("invalid_component_agenda")
        with self._tx() as (db,_):return self._describe(db,ref,agenda_history=True)

    def agenda_versions(self,subject,*,mode,after=None,limit=32,revision=None):
        """Current and retired versions for explicit trusted-owner inspection.
        Never eligible for active follow-up merely because they appear here."""
        self._normal(mode);_uuid(subject)
        if (type(limit) is not int or not 1<=limit<=64 or after is not None and
            (type(after) is not tuple or len(after)!=2 or type(after[0]) is not int or
             type(after[1]) is not str or len(after[1])>160)):
            raise ValueError("invalid_component_page")
        with self._tx() as (db,m):
            if revision is not None and (type(revision) is not int or revision!=m["revision"]):
                raise ValueError("stale_component_page")
            sql="""SELECT c.epoch,c.key FROM components c JOIN refs r ON r.key=c.key
                   WHERE c.subject=? AND r.state IN ('eligible','retired') AND c.held=0"""
            args=[subject]
            if after is not None:
                sql+=" AND (c.epoch,c.key)<(?,?)";args.extend(after)
            sql+=" ORDER BY c.epoch DESC,c.key DESC LIMIT ?";args.append(limit+1)
            rows=db.execute(sql,args).fetchall()
            found=tuple(self._describe(db,Ref(*row[1].split("|")),agenda_history=True) for row in rows[:limit])
            return m["revision"],found,(tuple(rows[limit-1]) if len(rows)>limit else None)

    def recent_turns(self,*,mode,limit=32,revision=None):
        """Newest complete ordinary turns only; no partial, private, or retired
        data. Each pair is (user Component, assistant Component). Caller freezes
        the exact selected refs and compares the snapshot revision before use."""
        self._normal(mode)
        if type(limit) is not int or not 0<=limit<=32:raise ValueError("invalid_component_recent_limit")
        with self._tx() as (db,m):
            if revision is not None and (type(revision) is not int or revision!=m["revision"]):
                raise ValueError("stale_component_page")
            rows=db.execute("""SELECT u.key,a.key FROM components a INDEXED BY component_recent
                JOIN refs ar ON ar.key=a.key JOIN components u ON u.kind='user' AND u.op=a.op AND u.origin=a.origin
                JOIN refs ur ON ur.key=u.key
                WHERE a.kind='assistant' AND a.held=0 AND u.held=0 AND ar.state='eligible' AND ur.state='eligible'
                ORDER BY a.recorded_ms DESC,a.written_ms DESC,a.origin DESC,a.seq DESC LIMIT ?""",(limit,)).fetchall()
            return m["revision"],tuple((self._describe(db,Ref(*r[0].split("|"))),
                                        self._describe(db,Ref(*r[1].split("|")))) for r in rows)

    def references(self,kind,*,mode,after="",limit=64,revision=None):
        """Bounded exact-revision metadata enumeration of eligible sources only."""
        self._normal(mode)
        if (kind not in KINDS or type(after) is not str or len(after)>160 or
            type(limit) is not int or not 1<=limit<=128):
            raise ValueError("invalid_component_page")
        with self._tx() as (db,m):
            if revision is not None and (type(revision) is not int or revision!=m["revision"]):
                raise ValueError("stale_component_page")
            rows=db.execute("SELECT key FROM refs WHERE kind=? AND key>? AND state='eligible' ORDER BY key LIMIT ?",
                            (kind,after,limit+1)).fetchall()
            keys=[x[0] for x in rows[:limit]]
            return m["revision"],tuple(Ref(*key.split("|")) for key in keys),(keys[-1] if len(rows)>limit else None)

    def status(self,ref,*,mode):
        self._normal(mode)
        if type(ref) is not Ref:raise ValueError("invalid_component_ref")
        with self._tx() as (db,_):
            row=db.execute("SELECT state FROM refs WHERE key=?",(ref.key,)).fetchone()
            if row:return row[0]
            if db.execute("SELECT 1 FROM dead WHERE kind=? AND op=?",(ref.kind,ref.operation)).fetchone():
                return "invalid"
            return "unknown"

    def read(self,ref,*,mode):
        self._normal(mode)
        with self._tx() as (db,_):return self._read(db,ref)

    def freeze(self,refs,*,mode,revision=None):
        self._normal(mode)
        if type(refs) not in (tuple,list) or len(refs)>MAX_DIRECT or any(type(r) is not Ref for r in refs) or len(set(refs))!=len(refs):
            raise ValueError("invalid_frozen_sources")
        with self._tx() as (db,m):
            if revision is not None and (type(revision) is not int or revision!=m["revision"]):
                raise ValueError("stale_component_context")
            f=Frozen(str(uuid4()),m["revision"],tuple((r,self._read(db,r)) for r in refs))
            expired=[k for k,(_,t) in self._tickets.items() if monotonic()-t>180]
            for k in expired:self._tickets.pop(k)
            while len(self._tickets)>=MAX_FROZEN:self._tickets.popitem(last=False)
            self._tickets[f.ticket]=(f,monotonic())
            return f

    def _consume(self,db,m,ctx):
        if type(ctx) is not Frozen:raise ValueError("frozen_component_required")
        saved=self._tickets.pop(ctx.ticket,None)
        if saved is None or saved[0] is not ctx or monotonic()-saved[1]>180 or ctx.revision!=m["revision"]:
            raise ValueError("stale_component_context")
        for r,text in ctx.records:
            if self._read(db,r)!=text:raise ValueError("stale_component_context")
        return tuple(r for r,_ in ctx.records)

    def append_turn(self,operation,user,answer,*,context,mode):
        """Trusted host binds its actually used source list via context. Each
        component has independent data; one atomic transaction for this turn."""
        self._normal(mode);_uuid(operation)
        with self._tx(True) as (db,m):
            parents=self._consume(db,m,context)
            if len(parents)>=MAX_DIRECT:raise ValueError("assistant_direct_cap")
            _ordinary_capacity(m,events=2,refs=2,edges=len(parents)+1)
            u,e=_new_add(self.pair,self.node,m["head"]+1,"user",operation,user)
            self._admit(db,m,e)
            a,e=_new_add(self.pair,self.node,m["head"]+1,"assistant",operation,answer,(*parents,u))
            self._admit(db,m,e);self._bump(db,m)
            if any(db.execute("SELECT state FROM refs WHERE key=?",(r.key,)).fetchone()[0]!="eligible" for r in (u,a)):
                raise ValueError("component_turn_not_eligible")
            return u,a

    def append_derived(self,kind,operation,text,*,context,mode):
        self._normal(mode);_uuid(operation)
        if kind not in ("claim","summary"):raise ValueError("invalid_derived_kind")
        with self._tx(True) as (db,m):
            parents=self._consume(db,m,context)
            _ordinary_capacity(m,events=1,refs=1,edges=len(parents))
            r,e=_new_add(self.pair,self.node,m["head"]+1,kind,operation,text,parents)
            self._admit(db,m,e);self._bump(db,m)
            if db.execute("SELECT state FROM refs WHERE key=?",(r.key,)).fetchone()[0]!="eligible":
                raise ValueError("component_derived_not_eligible")
            return r

    def append_agenda(self,subject,operation,text,*,mode):
        self._normal(mode);_uuid(subject);_uuid(operation)
        with self._tx(True) as (db,m):
            _ordinary_capacity(m,events=1,refs=1,edges=0)
            prev=db.execute("SELECT max(epoch) FROM components WHERE subject=?",(subject,)).fetchone()[0]
            r,e=_new_add(self.pair,self.node,m["head"]+1,"agenda",operation,text,agenda=[subject,(prev or 0)+1])
            self._admit(db,m,e);self._bump(db,m)
            if db.execute("SELECT state FROM refs WHERE key=?",(r.key,)).fetchone()[0]!="eligible":
                raise ValueError("component_agenda_not_eligible")
            return r

    def withdraw(self,event_id,kind,operation,*,mode):
        """Owner-authorized withdrawal; 'turn' erases both independent sides.
        'agenda_subject' deletes all existing/future versions of that subject."""
        self._normal(mode);_uuid(event_id);_uuid(operation)
        with self._tx(True) as (db,m):
            row=db.execute("SELECT wire FROM events WHERE id=?",(event_id,)).fetchone()
            if row:
                e=json.loads(row[0])
                if e["node"]!=self.node or e["action"]!="withdraw" or e["target"]!=[kind,operation]:
                    raise ValueError("component_event_conflict")
                return
            e=_event(self.pair,self.node,m["head"]+1,event_id,"withdraw",target=[kind,operation])
            self._admit(db,m,e);self._bump(db,m)

    def export(self,after=0,*,limit=MAX_BATCH,mode):
        self._normal(mode)
        if type(after) is not int or after<0 or type(limit) is not int or not 1<=limit<=MAX_BATCH:
            raise ValueError("invalid_component_batch")
        with self._tx() as (db,m):
            if after>m["head"]:raise ValueError("component_cursor_ahead")
            return tuple(_wire({**json.loads(r[0]),"body":r[1]},self.pair,self.node) for r in db.execute(
                "SELECT wire,body FROM events WHERE node=? AND seq>? ORDER BY seq LIMIT ?",(self.node,after,limit)))

    def ingest(self,events,*,authenticated_peer,mode):
        self._normal(mode)
        if authenticated_peer!=self.peer:raise ValueError("component_peer_or_protocol")
        if type(events) not in (tuple,list) or not 1<=len(events)<=MAX_BATCH:
            raise ValueError("invalid_component_batch")
        # Copy canonical packets; the peer has already been authenticated by the
        # caller. It must not set this field from unauthenticated wire data.
        batch=[_wire(json.loads(_json(e)),self.pair,self.peer) for e in events]
        with self._tx(True) as (db,m):
            changed=False
            for e in batch:changed=self._admit(db,m,e) or changed
            while db.execute("SELECT 1 FROM events WHERE node=? AND seq=?",(self.peer,m["received"]+1)).fetchone():
                m["received"]+=1
            # A remote add after an unknown sequence gap cannot become eligible.
            # Withdrawals/erasure markers above the gap are honored immediately.
            released=[x[0] for x in db.execute("SELECT key FROM components WHERE origin=? AND held=1 AND seq<=?",
                                               (self.peer,m["received"]))]
            db.execute("UPDATE components SET held=0 WHERE origin=? AND held=1 AND seq<=?",
                       (self.peer,m["received"]))
            self._ready(db,released)
            if changed:self._bump(db,m)
            return m["received"]

    def stats(self,*,mode):
        self._normal(mode)
        with self._tx() as (db,m):
            counts=dict(db.execute("SELECT state,count(*) FROM refs GROUP BY state").fetchall())
            return {**m,"states":counts,"components":db.execute("SELECT count(*) FROM components").fetchone()[0]}

    def rebuild(self,*,mode):
        """Rebuild metadata projection from native ledger after checking floor.
        Body-free events remain body-free; old protocol cannot be imported here."""
        self._normal(mode)
        with self._tx(True) as (db,m):
            for table in ("edges","components","refs","dead"):db.execute("DELETE FROM "+table)
            m["refs"]=m["edges"]=0
            last=count=local=0;remote=set()
            while True:
                rows=db.execute("SELECT rowid,node,seq,wire,body,id FROM events WHERE rowid>? ORDER BY rowid LIMIT 128",(last,)).fetchall()
                if not rows:break
                for row in rows:
                    e=_wire({**json.loads(row[3]),"body":row[4]},self.pair,row[1])
                    if e["seq"]!=row[2] or e["id"]!=row[5] or e["node"] not in NODES:
                        raise ValueError("component_replay_mismatch")
                    if row[1]==self.node:
                        local+=1
                        if local!=row[2]:raise ValueError("component_replay_gap")
                    else:remote.add(row[2])
                    self._project(db,m,e);count+=1;last=row[0]
            received=0
            while received+1 in remote:received+=1
            if (count,local,received)!=(m["events"],m["head"],m["received"]):
                raise ValueError("component_replay_mismatch")
            self._bump(db,m);self.clear()

