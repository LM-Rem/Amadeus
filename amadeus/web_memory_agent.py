"""Local proposal index for bounded model-directed memory. No provider, scheduler or transcript copy.

Only a trusted ordinary-turn host can begin/authorize. Tools cannot confirm, delete, write facts,
or choose a source ID. Every displayed quote is reconstructed from the live verified ledger.
"""
from __future__ import annotations

from contextlib import closing, contextmanager
from hashlib import sha256
import json
import os
from pathlib import Path
import sqlite3
import stat
from threading import Lock
import time
from uuid import uuid4

from . import web_live_context as ctx
from .web_store import _uuid
from .web_memory_rag import LocalMemoryRAG

_APP = 0x4D413935
CATEGORIES = ("preference", "interest", "commitment", "fact")
STATES = ("pending", "approved", "rejected")
MAX_STEPS = 3
MAX_QUERIES = 2
MAX_RESULT_CHARS = 480
MAX_QUOTE = 160
_MAX_ROWS = 4096

def _permit(allowed, private):
    try:
        permitted = allowed() if callable(allowed) else allowed
        lane = private() if callable(private) else private
    except Exception:
        raise ValueError("memory_agent_disabled") from None
    if permitted is not True or lane is not False:
        raise ValueError("memory_agent_disabled")


def _text(value, limit):
    return (type(value) is str and 0 < len(value) <= limit and value == value.strip()
            and all(c.isprintable() for c in value))


def _path_ok(path, directory):
    st = path.lstat()
    good = stat.S_ISDIR(st.st_mode) if directory else stat.S_ISREG(st.st_mode) and st.st_nlink == 1
    if (not good or path != path.resolve(strict=True) or (os.name == "posix" and st.st_mode & 0o077)
            or getattr(st, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)):
        raise ValueError("unsafe_memory_agent_store")


def _verified(pair, reader):
    def checked(db, meta):
        # Same AMF1 schema contract as RAG. No implicit AMF2 migration.
        LocalMemoryRAG._guard(db)
        return reader(db, meta)
    return ctx._verify_and_read(pair,checked)


def _authority(db, op, latest_only=False):
    tail = "" if latest_only else " AND e.op_id=?"
    row = db.execute("""SELECT e.node,e.op_id,e.body,e.modified_ms,e.counter FROM events e WHERE """
                     + ctx._CHAT_VISIBLE + tail
                     + " ORDER BY e.modified_ms DESC,e.counter DESC,e.node DESC,e.op_id DESC LIMIT 1",
                     () if latest_only else (op,)).fetchone()
    if row is None or row["op_id"] != op:
        return None
    turn = ctx._live_turn(db, row, {})
    if turn is None:
        return None
    # Require the exact winning node AND operation, not just a date or a matching word.
    for target, origin, version in turn["input_versions"]:
        match = db.execute(ctx._CURRENT_AGENDA, (target,)).fetchone()
        if match is None or (match["node"],match["op_id"]) != (origin,version):
            return None
    turn["user_text"] = json.loads(row["body"])["text"]
    turn["_version"] = (row["node"],row["modified_ms"],row["counter"])
    return turn


def _fingerprint(value):
    return sha256(value.encode("utf-8")).digest()


def _unique(pairs):
    out={}
    for k,v in pairs:
        if k in out:
            raise ValueError("invalid_memory_tool_json")
        out[k]=v
    return out


class MemoryAgentStore:
    """One sidecar per node identity, in a private directory. Initialization is operator-only."""
    @classmethod
    def initialize(cls, path, pair):
        path=Path(path).absolute()
        _path_ok(path.parent,True)
        def create(db, meta):
            try:
                os.close(os.open(path, os.O_CREAT|os.O_EXCL|os.O_WRONLY, 0o600))
            except FileExistsError:
                raise ValueError("memory_agent_store_exists") from None
            with closing(sqlite3.connect(path.as_uri()+"?mode=rw",uri=True)) as s, s:
                s.execute("BEGIN IMMEDIATE")
                s.execute("PRAGMA application_id="+str(_APP))
                s.execute("PRAGMA user_version=1")
                s.execute("CREATE TABLE binding(k INTEGER PRIMARY KEY CHECK(k=1), identity TEXT NOT NULL)")
                s.execute("INSERT INTO binding VALUES(1,?)",(meta["identity"],))
                s.execute("""CREATE TABLE proposals(
                    id TEXT PRIMARY KEY, op TEXT UNIQUE NOT NULL, origin TEXT NOT NULL,
                    modified INTEGER NOT NULL, counter INTEGER NOT NULL, body_hash BLOB NOT NULL,
                    start INTEGER NOT NULL, length INTEGER NOT NULL, category TEXT NOT NULL,
                    state TEXT NOT NULL CHECK(state IN ('pending','approved','rejected','invalid')),
                    created INTEGER NOT NULL)""")
        _verified(pair,create)

    def __init__(self,path,pair):
        self.path=Path(path).absolute()
        self.pair=pair
        def check(db,meta):
            with self._side(meta): pass
        _verified(self.pair,check)

    @contextmanager
    def _side(self,meta):
        _path_ok(self.path.parent,True)
        _path_ok(self.path,False)
        with closing(sqlite3.connect(self.path.as_uri()+"?mode=rw",uri=True,timeout=3)) as s,s:
            s.row_factory=sqlite3.Row
            s.execute("PRAGMA trusted_schema=OFF")
            s.execute("BEGIN IMMEDIATE")
            if (s.execute("PRAGMA application_id").fetchone()[0]!=_APP
                    or s.execute("PRAGMA user_version").fetchone()[0]!=1):
                raise ValueError("invalid_memory_agent_store")
            binding=s.execute("SELECT identity FROM binding WHERE k=1").fetchone()
            if binding is None or binding[0]!=meta["identity"]:
                raise ValueError("wrong_memory_agent_identity")
            yield s

    def begin(self,current_op,*,allowed,private=False):
        _permit(allowed,private)
        op=_uuid(current_op,"invalid_current_turn")
        def begin(db,meta):
            with self._side(meta):
                t=_authority(db,op,latest_only=True)
                if t is None: raise ValueError("not_current_ordinary_turn")
                return MemoryAgentTurn(self,op,t["_version"],allowed,private)
        return _verified(self.pair,begin)

    @staticmethod
    def _view(db,row):
        t=_authority(db,row["op"])
        if (t is None or t["_version"]!=(row["origin"],row["modified"],row["counter"])
                or _fingerprint(t["user_text"])!=row["body_hash"]):
            return None
        start,n=row["start"],row["length"]
        if not (0<=start and 0<n<=MAX_QUOTE and start+n<=len(t["user_text"])):
            return None
        return {"id":row["id"],"state":row["state"],"category":row["category"],
                "quote":t["user_text"][start:start+n],"created_at":row["created"],
                "source":{"op_id":t["op_id"],"origin":t["origin"],"user_message_id":t["id"]}}

    def list(self,state="pending",*,allowed,private=False,limit=40):
        _permit(allowed,private)
        if state not in STATES or type(limit) is not int or not 1<=limit<=40:
            raise ValueError("invalid_memory_state")
        def read(db,meta):
            items=[]
            with self._side(meta) as s:
                for row in s.execute("SELECT * FROM proposals WHERE state=? ORDER BY created DESC,rowid DESC LIMIT 160",
                                     (state,)).fetchall():
                    item=self._view(db,row)
                    if item is None:
                        s.execute("UPDATE proposals SET state='invalid' WHERE id=?",(row["id"],))
                        continue
                    items.append(item)
                    if len(items)==limit: break
                _permit(allowed,private)
            return items
        return _verified(self.pair,read)

    def review(self,item_id,decision,*,allowed,private=False):
        """Operator action only; never reachable by a tool proposal."""
        _permit(allowed,private)
        item_id=_uuid(item_id,"invalid_memory_item")
        if decision not in ("approve","reject"):
            raise ValueError("invalid_memory_review")
        target="approved" if decision=="approve" else "rejected"
        def update(db,meta):
            with self._side(meta) as s:
                row=s.execute("SELECT * FROM proposals WHERE id=? AND state!='invalid'",(item_id,)).fetchone()
                if row is None: return None
                item=self._view(db,row)
                if item is None:
                    s.execute("UPDATE proposals SET state='invalid' WHERE id=?",(item_id,))
                    return None
                if row["state"]=="rejected" and target!="rejected":
                    raise ValueError("rejected_memory_item")
                _permit(allowed,private)
                s.execute("UPDATE proposals SET state=? WHERE id=?",(target,item_id))
                return dict(item,state=target)
        item=_verified(self.pair,update)
        if item is None: raise ValueError("memory_source_unavailable")
        return item


class MemoryAgentTurn:
    """One local host-created tool session. No callable provided by a model."""
    def __init__(self,store,op,version,allowed,private):
        self._store,self._op,self._version=store,op,version
        self._allowed,self._private=allowed,private
        self._steps=self._queries=0
        self._done=False
        self._lock=Lock()

    def _current(self,db):
        _permit(self._allowed,self._private)
        t=_authority(db,self._op,latest_only=True)
        if t is None or t["_version"]!=self._version:
            raise ValueError("stale_memory_turn")
        return t

    def step(self,raw_json):
        """Strict local JSON: search/query | remember/category/quote | done. Max three steps."""
        with self._lock:
            _permit(self._allowed,self._private)
            if self._done or self._steps==MAX_STEPS:
                raise ValueError("memory_round_limit")
            self._steps+=1
            if type(raw_json) is not str or not 0<len(raw_json)<=512:
                raise ValueError("invalid_memory_tool_json")
            try:
                cmd=json.loads(raw_json,object_pairs_hook=_unique)
            except (ValueError,RecursionError):
                raise ValueError("invalid_memory_tool_json") from None
            if type(cmd) is not dict: raise ValueError("invalid_memory_tool")
            action=cmd.get("action")
            if action=="done" and set(cmd)=={"action"}:
                self._done=True
                return {"action":"done"}
            if action=="search" and set(cmd)=={"action","query"} and _text(cmd["query"],64):
                if self._queries==MAX_QUERIES: raise ValueError("memory_query_limit")
                self._queries+=1
                return self._search(cmd["query"])
            if action=="remember" and set(cmd)=={"action","quote","category"} and _text(cmd["quote"],MAX_QUOTE) and cmd["category"] in CATEGORIES:
                return self._remember(cmd["category"],cmd["quote"])
            raise ValueError("invalid_memory_tool")

    def _remember(self,category,quote):
        def enqueue(db,meta):
            t=self._current(db)
            start=t["user_text"].find(quote)
            if start<0: raise ValueError("quote_not_in_current_user_turn")
            with self._store._side(meta) as s:
                old=s.execute("SELECT id FROM proposals WHERE op=?",(self._op,)).fetchone()
                if old:
                    return {"action":"remember","status":"already_considered"}
                if s.execute("SELECT count(*) FROM proposals").fetchone()[0]>=_MAX_ROWS:
                    raise ValueError("memory_index_full")
                ident=str(uuid4())
                _permit(self._allowed,self._private)
                s.execute("INSERT INTO proposals VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                          (ident,self._op,*t["_version"],_fingerprint(t["user_text"]),start,
                           len(quote),category,"pending",int(time.time())))
                return {"action":"remember","status":"pending","id":ident}
        result=_verified(self._store.pair,enqueue)
        self._done=True
        return result

    def _search(self,query):
        # Model may ask a question, never choose node IDs, route, a private lane or path.
        # AMF1 cannot record dependencies on another chat as input: old chat quotes are
        # NOT copied to tool output. Only revalidated current agenda revisions are eligible.
        def pre(db,meta):
            self._current(db)
            with self._store._side(meta): pass
        _verified(self._store.pair,pre)
        rag=LocalMemoryRAG(self._store.pair)
        report=rag.search([query],mode="normal",limit=3,char_budget=MAX_RESULT_CHARS)
        evidence=rag.generation_context(report,mode="normal",byte_budget=1200)
        def finish(db,meta):
            self._current(db)
            with self._store._side(meta): pass
            if meta["revision"]!=report.revision: raise ValueError("stale_memory_search")
            _permit(self._allowed,self._private)
            return {"action":"search","evidence":evidence.text,
                    "input_versions":[list(v) for v in evidence.input_versions],
                    "local_review_hits":len(report.hits),"revision":report.revision,
                    "usage":"ordinary_local_preview_only"}
        return _verified(self._store.pair,finish)

