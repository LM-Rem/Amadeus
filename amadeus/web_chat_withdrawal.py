"""Explicit new-directory AMF2/s3 candidate. No AMF1 adoption, service migration or public route."""
from contextlib import closing
from contextvars import ContextVar
from dataclasses import dataclass
import json
from pathlib import Path
import sqlite3

from . import web_live_context as memory, web_replica as journal, web_transport as wire
from .web_private_pair import PrivatePair

APP = 0x414D4632
_DB = "web-state.sqlite3"
_FLOOR = "chat-withdrawal-floor.sqlite3"
_FLOOR_ID = 0x41434632
_CAP = 32
_HELLO = "amadeus-private-chat-withdrawal-v2"
_frozen = ContextVar("amf2_internal_frozen", default=None)
_ID = lambda v: isinstance(v, str) and journal._uuid(v, "invalid_event") == v


def _event(raw, peer):
    if type(raw) is not dict:
        raise ValueError("invalid_event")
    act, body = raw.get("action"), raw.get("body")
    if act not in ("chat", "chat_withdraw"):
        return journal._event(raw, peer)
    if act == "chat_withdraw":
        journal._event({**raw, "action": "delete"}, peer)
        if raw["op_id"] == raw["id"] or raw["request_hash"] != journal._digest_json([act, {"id": raw["id"]}]):
            raise ValueError("invalid_event")
        return raw.copy()
    if raw.get("id") != raw.get("op_id"):
        raise ValueError("invalid_event")
    if body is None:
        # Only an authenticated s3 peer can supply this typed no-body proof.
        journal._event({**raw, "action": "agenda"}, peer)
        return raw.copy()
    if type(body) is not dict or set(body) != {"text","answer","sources","withdrawn","history","clipped_by"}:
        raise ValueError("invalid_event")
    history, clip = body["history"], body["clipped_by"]
    if (type(history) is not list or len(history)>_CAP or any(not _ID(x) for x in history)
            or sorted(set(history)) != history or raw["id"] in history
            or clip is not None and (clip not in history or body["answer"] is not None)):
        raise ValueError("invalid_event")
    legacy = {k:body[k] for k in ("text","answer","sources","withdrawn")}
    if clip is not None and not legacy["withdrawn"]:
        legacy["answer"] = "redacted"  # shape-only validation below, never stored or displayed
    journal._event({**raw, "body":legacy, "body_hash":journal._digest_json(legacy)}, peer)
    journal._hash(raw.get("body_hash"))
    if (clip is None and not body["withdrawn"] and raw["body_hash"] != journal._digest_json(body)
            or len(journal._dump(raw).encode("utf-8")) > journal._MAX_EVENT_BYTES):
        raise ValueError("invalid_event")
    return raw.copy()


class _Store(journal.ReplicaStore):
    _application_id = APP
    _schema_version = 3
    _parse_event = staticmethod(_event)
    _extra_tables = (
        "CREATE TABLE chat_dead (id TEXT PRIMARY KEY)",
        "CREATE TABLE chat_inputs (id TEXT,node TEXT,seq INTEGER,PRIMARY KEY(id,node,seq))",
    )

    @staticmethod
    def _forget(db,target):
        changed = db.execute("INSERT OR IGNORE INTO chat_dead VALUES(?)",(target,)).rowcount > 0
        # Clear *both* sides of the pair, including same-op duplicates and held events.
        db.execute("DELETE FROM source_refs WHERE (node,seq) IN (SELECT node,seq FROM events WHERE action='chat' AND id=?)",(target,))
        db.execute("DELETE FROM chat_inputs WHERE (node,seq) IN (SELECT node,seq FROM events WHERE action='chat' AND id=?)",(target,))
        db.execute("UPDATE events SET body=NULL WHERE action='chat' AND id=? AND body IS NOT NULL",(target,))
        for row in list(db.execute("SELECT e.node,e.seq,e.body FROM chat_inputs r JOIN events e ON (r.node,r.seq)=(e.node,e.seq) WHERE r.id=? AND e.body IS NOT NULL",(target,))):
            b=json.loads(row["body"])
            if b["clipped_by"] is None:
                b["clipped_by"],b["answer"]=target,None
                db.execute("UPDATE events SET body=? WHERE (node,seq)=(?,?)",(journal._dump(b),row["node"],row["seq"]))
        return changed

    def _on_replay(self, db, event):
        if event["action"]=="chat_withdraw" or event["action"]=="chat" and event["body"] is None:
            return self._forget(db,event["id"])
        if event["action"]=="chat" and event["body"]["clipped_by"] is not None:
            changed=self._forget(db,event["body"]["clipped_by"])
            return super()._on_replay(db,event) or changed
        return super()._on_replay(db,event)

    def _insert(self, db, event, limit):
        act,b,target=event["action"],event["body"],event["id"]
        if act not in ("chat","chat_withdraw"):
            return super()._insert(db,event,limit)
        held=int(event["unstable"] or event["modified_ms"]>limit)
        db.execute("INSERT INTO events VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                   (*[event[k] for k in journal._META_FIELDS],journal._dump(b) if b is not None else None,held))
        if not held:self._observe(db,event["modified_ms"],event["counter"])
        if act=="chat_withdraw" or b is None:
            self._forget(db,target)
            return
        node,seq=event["node"],event["seq"]
        db.executemany("INSERT INTO source_refs VALUES(?,?,?)",[(s[0],node,seq) for s in b["sources"]])
        db.executemany("INSERT INTO chat_inputs VALUES(?,?,?)",[(i,node,seq) for i in b["history"]])
        for aid in set(b["withdrawn"]) | {s[0] for s in b["sources"] if db.execute("SELECT 1 FROM tombstones WHERE id=?",(s[0],)).fetchone()}:
            self._retire(db,aid)
        for key in {target,*b["history"]}:
            if key==b["clipped_by"] or db.execute("SELECT 1 FROM chat_dead WHERE id=?",(key,)).fetchone():
                self._forget(db,key)

    @staticmethod
    def _closure(db, direct):
        ids=set()
        for op in direct:
            row=db.execute("SELECT e.body FROM events e WHERE "+memory._CHAT_VISIBLE+" AND e.op_id=?",(op,)).fetchone()
            if not row:raise ValueError("stale_input_sources")
            b=json.loads(row[0])
            if b["answer"] is None or b["withdrawn"] or b["clipped_by"]:raise ValueError("stale_input_sources")
            ids.update(b["history"]);ids.add(op)
        return sorted(ids)

    def _complete_chat_body(self, db, body):
        fixed=_frozen.get()
        if fixed is None or fixed[0] is not self:raise ValueError("candidate_frozen_context_required")
        ctx=fixed[1]
        if ctx.revision!=self._check(db)["revision"]:raise ValueError("stale_input_sources")
        ids=self._closure(db,ctx.input_turns)
        if len(ids)>_CAP:raise ValueError("history_scope_full")
        return {**body,"history":ids,"clipped_by":None}

    def apply(self, action, payload):
        if action=="chat_withdraw":return self._withdraw(payload)
        if action in ("chat","_computed_chat","_computed_chat_with_sources") and _frozen.get() is None:
            raise ValueError("candidate_frozen_context_required")
        return super().apply(action,payload)

    @staticmethod
    def _withdraw_target(db,target):
        return db.execute("SELECT 1 FROM events WHERE action='chat' AND id=? AND held=0",(target,)).fetchone()

    def _withdraw(self,payload):
        if type(payload) is not dict or set(payload)!={"op_id","id"} or not all(_ID(v) for v in payload.values()):
            raise ValueError("invalid_chat_withdrawal")
        op,target=payload["op_id"],payload["id"]
        if op==target:raise ValueError("invalid_chat_withdrawal")
        digest=journal._digest_json(["chat_withdraw",{"id":target}])
        with closing(self._open()) as db,db:
            db.execute("BEGIN IMMEDIATE");meta=self._check(db)
            old=db.execute("SELECT request_hash FROM operations WHERE op_id=?",(op,)).fetchone()
            if old:
                if old[0]!=digest:raise FileExistsError("op_conflict")
                return self._snapshot(db)
            if not self._withdraw_target(db,target):
                raise KeyError("ordinary_turn_not_found")
            now,limit=self._sample_clock()
            ms,counter=journal._logical_next(meta["clock_ms"],meta["counter"]) if now<=meta["clock_ms"] else (now,0)
            ev=_event({"node":self.node,"seq":meta["head"]+1,"op_id":op,"action":"chat_withdraw","id":target,
                       "modified_ms":ms,"counter":counter,"request_hash":digest,"body_hash":journal._digest_json({}),
                       "unstable":now>limit,"body":{}},self.node)
            db.execute("INSERT INTO operations VALUES(?,?)",(op,digest));self._insert(db,ev,limit)
            db.execute("UPDATE replica SET head=? WHERE one=1",(ev["seq"],));self._bump(db)
            return self._snapshot(db)

    def rebuild(self):
        with closing(self._open()) as db,db:
            db.execute("BEGIN IMMEDIATE");self._check(db)
            db.execute("DELETE FROM source_refs");db.execute("DELETE FROM chat_inputs")
            retired={r[0] for r in db.execute("SELECT id FROM tombstones")}
            dead={r[0] for r in db.execute("SELECT id FROM chat_dead")}
            for row in db.execute("SELECT * FROM events"):
                ev=_event(journal._wire(row),row["node"])
                a,b,node,seq=ev["action"],ev["body"],row["node"],row["seq"]
                if a=="chat_withdraw" or a=="chat" and b is None:
                    dead.add(ev["id"]);continue
                retired.update(self._proofs(ev))
                if a=="chat":
                    db.executemany("INSERT INTO source_refs VALUES(?,?,?)",[(s[0],node,seq) for s in b["sources"]])
                    db.executemany("INSERT INTO chat_inputs VALUES(?,?,?)",[(i,node,seq) for i in b["history"]])
                    if b["clipped_by"]:dead.add(b["clipped_by"])
            for target in retired:self._retire(db,target)
            for target in dead:self._forget(db,target)
            self._bump(db);return self._snapshot(db)

@dataclass(frozen=True)
class PendingTurn:
    session: object
    prompt: str
    context: memory.LiveContext


class ChatPairV2(PrivatePair):
    """Reopen only an explicitly initialized candidate. No automatic public route or migration."""
    _store_type=_Store
    _wire_version=2
    _hello=_HELLO
    _exchange_route="/_private/amf2/chat-withdrawal/exchange"

    def __init__(self,db_path,node,*,peer_port=None,tls=None):
        p=Path(db_path).absolute()
        if p.name!=_DB or p.resolve()!=p or any((a/"INSPECTION_ONLY").exists() for a in p.parents):
            raise ValueError("dedicated_candidate_required")
        for f in (p,p.with_name(p.name+".sync.sqlite3"),p.with_name(_FLOOR)):
            if not f.is_file() or f.is_symlink() or f.stat().st_nlink!=1:
                raise ValueError("candidate_floor_required")
        self._floor_path=p.with_name(_FLOOR)
        self._generation_owner=object()
        super().__init__(p,node,peer_port=peer_port,tls=tls)

    def _vector(self,*,remember=True):
        head,received=super()._vector(remember=remember)
        # Outside the restorable business DB: remember accepted typed withdrawals, even
        # when a redacted envelope is replayed WITHOUT advancing either sequence cursor.
        with closing(self.store._open()) as db, closing(sqlite3.connect(
                self._floor_path.as_uri()+"?mode=rw",uri=True)) as floor, floor:
            if floor.execute("PRAGMA application_id").fetchone()[0]!=_FLOOR_ID:
                raise wire.TransportError("snapshot_rollback")
            floor.execute("BEGIN IMMEDIATE")
            meta=self.store._check(db)
            row=floor.execute("SELECT identity,rev FROM checkpoint WHERE one=1").fetchone()
            if row is None or row[0]!=meta["identity"] or meta["revision"]<row[1]:
                raise wire.TransportError("snapshot_rollback")
            dead={r[0] for r in db.execute("SELECT id FROM chat_dead")}
            saved={r[0] for r in floor.execute("SELECT id FROM revoked")}
            if not saved<=dead:raise wire.TransportError("snapshot_rollback")
            if remember:
                if row[1]!=meta["revision"]:floor.execute("UPDATE checkpoint SET rev=? WHERE one=1",(meta["revision"],))
                floor.executemany("INSERT INTO revoked VALUES(?)",[(i,) for i in dead-saved])
        return head,received

    def prepare(self,prompt,*,max_turns=6,mode="normal",**options):
        if mode!="normal" or type(max_turns) is not int or not 0<=max_turns<=6:
            raise ValueError("ordinary_candidate_required")
        prompt=journal._text(prompt,2000,"text",multiline=True)
        with self.lock:
            self._vector()
            for n in range(max_turns,-1,-1):
                ctx=memory.build_live_context(self,prompt,max_turns=n,**options)
                if ctx.private or ctx.revision is None:raise ValueError("candidate_frozen_context_required")
                with closing(self.store._open()) as db:
                    if len(self.store._closure(db,ctx.input_turns))<=_CAP:
                        return PendingTurn(self._generation_owner,prompt,ctx)
        raise ValueError("history_scope_full")

    def finish(self,pending,op_id,answer,*,model="candidate"):
        if type(pending) is not PendingTurn or pending.session is not self._generation_owner:
            raise ValueError("candidate_frozen_context_required")
        with self.lock:
            mark=_frozen.set((self.store,pending.context))
            try:
                return self.state("_computed_chat_with_sources",(model,{"op_id":op_id,"text":pending.prompt},
                                  answer,pending.context.input_versions))
            finally:_frozen.reset(mark)

    def withdraw(self,op_id,target,*,mode="normal"):
        if mode!="normal":raise ValueError("ordinary_candidate_required")
        return self.state("chat_withdraw",{"op_id":op_id,"id":target})

    def rebuild_checked(self):
        with self.lock:
            self._vector();self.store.rebuild();self._vector()
            return self.state()

    def exchange(self,incoming):
        # Capability negotiation discloses no events or history. Pin identity again on exchange.
        if isinstance(incoming,dict) and set(incoming)=={"probe","identity","peer"} and incoming["probe"]==self._hello:
            with self.lock:
                self._vector();saved=self.ledger.current
                client=incoming["identity"]
                if (not wire._is_id(client) or client==saved.identity or saved.peer not in (None,client)
                        or incoming["peer"] not in (None,saved.identity)):raise wire.TransportError("wrong_replica")
                return {"ready":self._hello,"identity":saved.identity,"peer":client}
        return super().exchange(incoming)

    def _request(self,outgoing):
        h=self._post_peer({"probe":self._hello,"identity":outgoing["identity"],"peer":outgoing["peer"]})
        if (type(h) is not dict or set(h)!={"ready","identity","peer"} or h["ready"]!=self._hello
                or not wire._is_id(h["identity"]) or h["identity"]==outgoing["identity"]
                or h["peer"]!=outgoing["identity"] or outgoing["peer"] not in (None,h["identity"])):
            raise wire.TransportError("peer_invalid")
        # Body only to a pinned TLS endpoint which just proved it understands s3 and supplied its identity.
        # Target identity also binds the exchange if the server process changes after the probe.
        result=super()._request({**outgoing,"peer":h["identity"]})
        if result["identity"]!=h["identity"]:raise wire.TransportError("wrong_replica")
        return result


def init_candidate(directory,node):
    root=Path(directory).absolute()
    if node not in ("cloud","pc") or root.resolve()!=root or any((a/"INSPECTION_ONLY").exists() for a in root.parents):
        raise ValueError("dedicated_candidate_required")
    root.mkdir(mode=0o700)  # never adopt even an existing empty directory
    p=root/_DB
    # Explicitly initialize the legacy-watermark layout for this *new* store, not a v1 DB.
    store=_Store(p,node)
    wire._Ledger(p,node,store.identity(),0,0)
    with closing(sqlite3.connect(root/_FLOOR)) as floor,floor:
        floor.execute(f"PRAGMA application_id={_FLOOR_ID}")
        floor.execute("CREATE TABLE checkpoint(one INTEGER PRIMARY KEY CHECK(one=1), identity TEXT NOT NULL, rev INTEGER NOT NULL)")
        floor.execute("CREATE TABLE revoked(id TEXT PRIMARY KEY)")
        floor.execute("INSERT INTO checkpoint VALUES(1,?,0)",(store.identity(),))
    for f in root.iterdir():f.chmod(0o600)
    return ChatPairV2(p,node)
