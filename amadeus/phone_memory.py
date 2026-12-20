"""Explicit foreground Pocket sync over the already trusted USB loopback."""
from collections import OrderedDict
from hashlib import sha256
import json
import re
import secrets
from threading import Event
from time import time
from datetime import datetime
from dataclasses import dataclass

from . import mobile_agenda, pocket_import

OPS = frozenset(("pocket_view","pocket_put","pocket_plan","pocket_result","pocket_check","pocket_cache",
                 "pocket_history","pocket_add"))
VERSIONED = ("pocket_cache","pocket_history","pocket_add")


@dataclass(frozen=True)
class HistoryReport:
    version: int
    client: str
    rows: tuple


@dataclass(frozen=True)
class Addition:
    version: int
    turns: tuple


@dataclass(frozen=True)
class CacheReport:
    version: int
    client: str
    state: str


def history_summary(db):
    counts = dict(db.execute("SELECT state,count(*) FROM pocket_cache WHERE scope='pocket' GROUP BY state"))
    return (f"手机原文 · 共登记 {sum(counts.values())} 个安装 · 待复查 {counts.get('pending',0)}    "
            f"仍有撤回项 {counts.get('matches',0)}    上次未命中 {counts.get('clear',0)}")


def cache_summary(db,scope):
    counts = dict(db.execute("SELECT state,count(*) FROM pocket_cache WHERE scope=? GROUP BY state",(scope,)))
    oldest, = db.execute("SELECT min(checked) FROM pocket_cache WHERE scope=? AND checked>0",(scope,)).fetchone()
    stamp = datetime.fromtimestamp(oldest).strftime(" · 最早回报 %Y-%m-%d %H:%M") if oldest else ""
    return (f"本模式 Pocket 改期草稿 · 已登记 {sum(counts.values())} 个安装{stamp}\n"
            f"待核对 {counts.get('pending',0)}    仍有草稿 {counts.get('held',0)}    "
            f"无法读取 {counts.get('unreadable',0)}    上次报告为空 {counts.get('empty',0)}")


class PocketChannel:
    """Caller holds the Link lock. Credentials and UI projection are never persisted."""
    def __init__(self):
        self.code = None
        self.backup = False
        self.version = 0
        self.state = ""
        self.pending = None
        self.seen = OrderedDict()
        self.client = None
        self.requested = set()

    def gate(self, allowed):
        if not allowed:
            self.revoke()
            return None
        self.revoke()
        self.code = secrets.token_hex(8)
        return self.code

    def revoke(self):
        if self.pending:
            self.pending[1].set()
        self.code = None
        self.pending = None
        self.seen.clear()
        self.requested.clear()
        self.client = None

    def reset(self, revoke=True):
        self.requested.clear()
        if revoke:
            self.revoke()
        elif self.pending:
            key, ticket = self.pending
            ticket.set()
            self.seen[key] = self.seen[key][0],"revoked"
            self.pending = None
        self.state = ""
        self.version += 1
        self.backup = False

    def refresh(self, generation, scope, agenda, sources):
        self.backup = bool(generation)
        # Limited read-only projection, not the ordinary conversation snapshot.
        filtered = []
        for p in agenda[:12]:
            if generation and sources.get(p.revision):
                source = mobile_agenda.marker(sources[p.revision])
                filtered.append({"due":p.due, "key":p.key, "revision":p.revision, "source":source,
                                 "binding":mobile_agenda.binding(generation, scope, p.revision, source)})
        state = json.dumps({"agenda":filtered},ensure_ascii=False,separators=(",",":"))
        if state != self.state:
            self.version += 1
            self.state = state
            self.requested.clear()

    def receive(self, link, respond, code, op, version, key, text):
        if not self.code or not secrets.compare_digest(self.code.encode(),code.encode()):
            return respond("denied")
        if link.disabled.is_set() or link.private or link.closed:
            return respond("busy" if not link.closed else "locked")
        if not self.backup:
            return respond("backup")
        if op == "pocket_view":
            if key or text or version < 0:
                return respond("invalid")
            if version and version == self.version:
                return respond("same",self.version)
            return respond("pocket_state",self.version,self.state)
        if op in VERSIONED and (version <= 0 or version != self.version):
            return respond("stale")
        if (version and op not in VERSIONED) or not re.fullmatch("[0-9a-f]{32}",key):
            return respond("invalid")
        if op == "pocket_result":
            return respond("invalid" if text else self.seen.get(key,(None,"unknown"))[1])
        data = text.encode()
        if not data or len(data)>11000:
            return respond("invalid")
        digest = sha256(f"{op}:{version}".encode()+b"\x00"+data).digest()
        previous = self.seen.get(key)
        if previous:
            return respond(previous[1] if digest==previous[0] else "conflict")
        if self.pending:
            return respond("busy")
        try:
            if op == "pocket_history":
                obj = json.loads(text,object_pairs_hook=pocket_import.unique)
                if (not isinstance(obj,dict) or obj.keys() != {"client","rows"}
                        or not isinstance(obj["client"],str) or not re.fullmatch("[0-9a-f]{32}",obj["client"])
                        or not isinstance(obj["rows"],list) or len(obj["rows"])>30
                        or not all(isinstance(row,list) and len(row)==2 and
                                   all(isinstance(v,str) and re.fullmatch("[0-9a-f]{64}",v) for v in row)
                                   for row in obj["rows"])):
                    return respond("invalid")
                turns = HistoryReport(version,obj["client"],tuple(map(tuple,obj["rows"])))
            elif op == "pocket_cache":
                obj = json.loads(text,object_pairs_hook=pocket_import.unique)
                if (len(data)>128 or not isinstance(obj,dict) or obj.keys() != {"client","state"}
                        or not isinstance(obj["client"],str) or not re.fullmatch("[0-9a-f]{32}",obj["client"])
                        or obj["state"] not in ("enroll","held","unreadable","empty")):
                    return respond("invalid")
                turns = CacheReport(version,obj["client"],obj["state"])
            elif op == "pocket_check":
                turns = mobile_agenda.parse_probe(text)
            elif op == "pocket_plan":
                turns = mobile_agenda.parse(text)
            else:
                turns = pocket_import.parse(b'{"format":"amadeus-pocket-history-v1","turns":['+data+b']}')
                if len(turns) != 1:
                    return respond("invalid")
                if op == "pocket_add":
                    turn, = turns
                    pair = pocket_import.key(turn.at,turn.q), pocket_import.key(turn.at,turn.q,turn.a)
                    if pair not in self.requested:
                        return respond("denied")
                    turns = Addition(version,turns)
        except (ValueError,RecursionError):
            return respond("invalid")
        if len(self.seen)>=64:
            self.seen.popitem(last=False)
        self.seen[key] = (digest,"pending")
        ticket = Event()
        self.pending = key,ticket
        link.session.request("phone_pocket",(key,ticket,turns))
        return respond("pending")

    def record_cache(self,chat,report):
        scope, store = chat.provider.name, chat.store
        if report.version != self.version or scope not in ("mock","ollama"):
            return "stale"
        identity = sha256(f"{scope}:{report.client}".encode()).hexdigest()
        enroll = report.state == "enroll"
        if self.client != identity and (self.client or not enroll):
            return "denied"
        store.archive.check()
        with store.db:
            if enroll:
                store.db.execute("""INSERT INTO pocket_cache VALUES(?,?,'pending',0)
                    ON CONFLICT(identity) DO UPDATE SET state='pending',checked=0
                    WHERE state!='pending'""",(identity,scope))
            else:
                store.db.execute("UPDATE pocket_cache SET state=?,checked=? WHERE identity=?",
                                 (report.state,int(time()),identity))
        self.client = identity
        return "recorded"

    def check_history(self,chat,report):
        scope, store = chat.provider.name, chat.store
        if report.version != self.version:
            return "stale"
        if self.client != sha256(f"{scope}:{report.client}".encode()).hexdigest():
            return "denied"
        store.archive.check()
        # Phone history is shared across ordinary providers, unlike agenda drafts.
        identity = sha256(f"pocket:{report.client}".encode()).hexdigest()
        flags = []
        with store.db:
            store.db.execute("BEGIN IMMEDIATE")
            for ident,digest in report.rows:
                row = store.db.execute("SELECT digest,removed FROM pocket_receipts WHERE identity=?",
                                       (ident,)).fetchone()
                flags.append("N" if not row else "R" if row[1] else "D" if row[0]==digest else "C")
            state = "matches" if "R" in flags else "clear"
            store.db.execute("""INSERT INTO pocket_cache VALUES(?,'pocket',?,?)
                ON CONFLICT(identity) DO UPDATE SET state=excluded.state,checked=excluded.checked""",
                (identity,state,int(time())))
        self.requested = {pair for pair,flag in zip(report.rows,flags) if flag=="N"}
        return "history_" + "".join(flags)

    def apply(self, link, chat, request):
        key,ticket,turns = request
        # The same lock is used for the consent control and the transaction gate.
        # The UI's synchronous privacy barrier sets disabled before queueing a switch.
        with link.lock:
            if not self.pending or self.pending != (key,ticket):
                return
            outcome = "failed"
            try:
                if ticket.is_set() or link.disabled.is_set() or link.closed or link.private or not self.code:
                    outcome = "revoked"
                elif chat.private is not None:
                    outcome = "locked"
                elif not chat.store.archive.active:
                    outcome = "backup"
                elif isinstance(turns,HistoryReport):
                    outcome = self.check_history(chat,turns)
                elif isinstance(turns,Addition) and turns.version != self.version:
                    outcome = "stale"
                elif isinstance(turns,CacheReport):
                    outcome = self.record_cache(chat,turns)
                elif isinstance(turns,mobile_agenda.Probe):
                    outcome = mobile_agenda.check(chat, turns)
                elif isinstance(turns,mobile_agenda.Proposal):
                    outcome = mobile_agenda.apply(chat,key,turns)
                else:
                    if isinstance(turns,Addition):
                        turns = turns.turns
                    plan = pocket_import.prepare(chat.store,turns)
                    outcome = plan.entries[0].state
                    if outcome == "new":
                        pocket_import.apply(chat.store,plan)
            except Exception:
                outcome = "failed"
            finally:
                self.seen[key] = self.seen[key][0],outcome
                self.pending = None
        if outcome == "applied":
            link.publish(chat)
            self_event = link.session.events
            self_event.put(("history",chat.history()))
            self_event.put(("phone_plan", "已接续一条手机改期；未设提醒"))

