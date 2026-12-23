"""Isolated two-node W5/W6 event store. No sockets, real data or production migration."""

import hashlib
import json
import sqlite3
import time
from contextlib import closing
from pathlib import Path
from uuid import NAMESPACE_URL, uuid4, uuid5

from .web_store import _WITHDRAWN, _calendar_answer, _date, _mock_answer, _request, _text, _uuid


_APP_ID = 0x414D5736  # AMW6, intentionally separate from W1 and all desktop databases.
_SCHEMA = 2
_NODES = ("cloud", "pc")
_MAX_BATCH = 50
_MAX_EVENT_BYTES = 16 * 1024
_MAX_INT = (1 << 63) - 1
_MAX_WALL = 253402300799999
_MAX_COUNTER = (1 << 31) - 1
_CLOCK_SLACK = 5 * 60 * 1000
_HEX = frozenset("0123456789abcdef")
_PENDING = "【离线模拟】等待核对答复所引用的日程。"
_FIELDS = ("node", "seq", "op_id", "action", "id", "modified_ms", "counter",
           "request_hash", "body_hash", "unstable", "body")
_META_FIELDS = _FIELDS[:-1]
_TABLES = (
    """CREATE TABLE replica (
        one INTEGER PRIMARY KEY CHECK(one=1), identity TEXT NOT NULL, node TEXT NOT NULL,
        head INTEGER NOT NULL, received INTEGER NOT NULL, revision INTEGER NOT NULL,
        clock_ms INTEGER NOT NULL, counter INTEGER NOT NULL
    )""",
    "CREATE TABLE operations (op_id TEXT PRIMARY KEY, request_hash TEXT NOT NULL)",
    """CREATE TABLE events (
        node TEXT NOT NULL, seq INTEGER NOT NULL, op_id TEXT NOT NULL,
        action TEXT NOT NULL, id TEXT NOT NULL, modified_ms INTEGER NOT NULL,
        counter INTEGER NOT NULL, request_hash TEXT NOT NULL, body_hash TEXT NOT NULL,
        unstable INTEGER NOT NULL CHECK(unstable IN (0,1)), body TEXT, held INTEGER NOT NULL CHECK(held IN (0,1)),
        PRIMARY KEY(node,seq), UNIQUE(node,op_id)
    )""",
    "CREATE INDEX event_subject ON events(id,action,held,modified_ms,counter,node,op_id)",
    "CREATE INDEX event_kind ON events(action,held,modified_ms,counter,node,op_id)",
    "CREATE INDEX event_clock ON events(held,unstable,modified_ms,counter)",
    """CREATE TABLE source_refs (
        source_id TEXT NOT NULL, node TEXT NOT NULL, seq INTEGER NOT NULL,
        PRIMARY KEY(source_id,node,seq), FOREIGN KEY(node,seq) REFERENCES events(node,seq)
    )""",
    "CREATE TABLE tombstones (id TEXT PRIMARY KEY)",
)


def _integer(value, error, limit=_MAX_INT, minimum=0):
    if type(value) is not int or not minimum <= value <= limit:
        raise ValueError(error)
    return value


def _digest_json(data):
    return hashlib.sha256(json.dumps(data, ensure_ascii=True, sort_keys=True,
                                     separators=(",", ":")).encode("ascii")).hexdigest()


def _hash(value):
    if type(value) is not str or len(value) != 64 or not set(value) <= _HEX:
        raise ValueError("invalid_event")
    return value


def _string(value, length, key, *, multiline=False):
    normalized = _text(value, length, key, multiline=multiline)
    if normalized != value:
        raise ValueError("invalid_event")
    return normalized


def _event(raw, peer):
    """Revalidate at the storage boundary even when authenticated by transport."""
    if type(raw) is not dict or raw.keys() != set(_FIELDS) or raw["node"] != peer:
        raise ValueError("invalid_event")
    event = raw.copy()
    _integer(event["seq"], "invalid_event", minimum=1)
    _integer(event["modified_ms"], "invalid_event", _MAX_WALL)
    _integer(event["counter"], "invalid_event", _MAX_COUNTER)
    if type(event["unstable"]) is not bool:
        raise ValueError("invalid_event")
    for key in ("op_id", "id"):
        if _uuid(event[key], "invalid_event") != event[key]:
            raise ValueError("invalid_event")
    for key in ("request_hash", "body_hash"):
        _hash(event[key])
    action, body = event["action"], event["body"]
    redacted = False
    if action == "agenda":
        if body is None:
            redacted = True
        else:
            if type(body) is not dict or body.keys() != {"title", "date"}:
                raise ValueError("invalid_event")
            _string(body["title"], 120, "event")
            _date(body["date"])
    elif action == "delete":
        if type(body) is not dict or body:
            raise ValueError("invalid_event")
    elif action == "chat":
        if event["id"] != event["op_id"] or type(body) is not dict or body.keys() != {
                "text", "answer", "sources", "withdrawn"}:
            raise ValueError("invalid_event")
        _text(body["text"], 2000, "event", multiline=True)
        sources, withdrawn = body["sources"], body["withdrawn"]
        if type(sources) is not list or len(sources) > 8 or type(withdrawn) is not list:
            raise ValueError("invalid_event")
        if len(withdrawn) > len(sources):
            raise ValueError("invalid_event")
        ids = set()
        for source in sources:
            if (type(source) is not list or len(source) != 3 or source[1] not in _NODES
                    or _uuid(source[0], "invalid_event") != source[0]
                    or _uuid(source[2], "invalid_event") != source[2] or source[0] in ids):
                raise ValueError("invalid_event")
            ids.add(source[0])
        if any(type(value) is not str or value not in ids for value in withdrawn):
            raise ValueError("invalid_event")
        if sorted(set(withdrawn)) != withdrawn:
            raise ValueError("invalid_event")
        if withdrawn:
            if body["answer"] is not None:
                raise ValueError("invalid_event")
            redacted = True
        else:
            _string(body["answer"], 3000, "event", multiline=True)
        if event["request_hash"] != _digest_json([action, {"text": body["text"]}]):
            raise ValueError("invalid_event")
    else:
        raise ValueError("invalid_event")
    if not redacted and _digest_json(body) != event["body_hash"]:
        raise ValueError("invalid_event")
    if len(_dump(event).encode("utf-8")) > _MAX_EVENT_BYTES:
        raise ValueError("invalid_event")
    return event


def _dump(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _wire(row):
    event = {key: row[key] for key in _FIELDS}
    event["unstable"] = bool(event["unstable"])
    event["body"] = json.loads(event["body"]) if event["body"] is not None else None
    return event


def _version(event):
    return event["modified_ms"], event["counter"], event["node"], event["op_id"]


def _logical_next(ms, counter):
    if counter == _MAX_COUNTER:
        if ms == _MAX_WALL:
            raise ValueError("clock_exhausted")
        return ms + 1, 0
    return ms, counter + 1


class ReplicaStore:
    _schema_version = _SCHEMA
    _extra_tables = ()
    _parse_event = staticmethod(_event)
    _application_id = _APP_ID
    """One isolated replica per file, short SQLite transactions, no implicit peer I/O.

    Cursor validation and conflict checks are atomic. clock_ms injection is for
    deterministic tests; the normal clock watches in-process UTC jumps.
    """

    def __init__(self, db_path, node, *, clock_ms=None):
        if node not in _NODES:
            raise ValueError("invalid_node")
        if str(db_path) == ":memory:":
            raise ValueError("isolated_file_required")
        self.path, self.node = Path(db_path).absolute(), node
        self.peer = "pc" if node == "cloud" else "cloud"
        self._clock = clock_ms or (lambda: time.time_ns() // 1_000_000)
        self._anchor = None if clock_ms is not None else (self._clock(), time.monotonic_ns())
        with closing(self._open(create=True)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            app = db.execute("PRAGMA application_id").fetchone()[0]
            if app == self._application_id:
                self._check(db)
            elif app or db.execute("PRAGMA user_version").fetchone()[0] or db.execute(
                    "SELECT 1 FROM sqlite_schema LIMIT 1").fetchone():
                raise ValueError("not_replica_database")
            else:
                for sql in (*_TABLES, *self._extra_tables):
                    db.execute(sql)
                db.execute("INSERT INTO replica VALUES(1,?,?,0,0,0,0,0)", (str(uuid4()), node))
                db.execute(f"PRAGMA application_id={self._application_id}")
                db.execute(f"PRAGMA user_version={self._schema_version}")

    def _open(self, *, create=False):
        mode = "rwc" if create else "rw"
        db = sqlite3.connect(self.path.as_uri() + "?mode=" + mode, uri=True, timeout=8)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("PRAGMA secure_delete=ON")
        return db

    def _check(self, db):
        if db.execute("PRAGMA application_id").fetchone()[0] != self._application_id:
            raise ValueError("not_replica_database")
        if db.execute("PRAGMA user_version").fetchone()[0] != self._schema_version:
            raise ValueError("unsupported_replica_schema")
        meta = db.execute("SELECT * FROM replica WHERE one=1").fetchone()
        if meta is None or meta["node"] != self.node:
            raise ValueError("wrong_replica_node")
        return meta

    def identity(self):
        with closing(self._open()) as db, db:
            return self._check(db)["identity"]

    def head(self):
        with closing(self._open()) as db, db:
            return self._check(db)["head"]

    def received(self):
        with closing(self._open()) as db, db:
            return self._check(db)["received"]

    def _sample_clock(self):
        now = _integer(self._clock(), "invalid_clock", _MAX_WALL)
        if self._anchor is None:
            return now, now + _CLOCK_SLACK
        wall, monotonic = self._anchor
        elapsed = max(0, (time.monotonic_ns() - monotonic) // 1_000_000)
        return now, min(now, wall + elapsed) + _CLOCK_SLACK

    @staticmethod
    def _bump(db):
        db.execute("UPDATE replica SET revision=revision+1 WHERE one=1")

    @staticmethod
    def _observe(db, ms, counter):
        db.execute("UPDATE replica SET clock_ms=?,counter=? WHERE one=1 "
                   "AND (clock_ms,counter)<(?,?)", (ms, counter, ms, counter))

    def _admit(self, db, limit):
        best = db.execute("SELECT modified_ms,counter FROM events WHERE held=1 AND unstable=0 AND modified_ms<=? "
                          "ORDER BY modified_ms DESC,counter DESC LIMIT 1", (limit,)).fetchone()
        if best is not None:
            db.execute("UPDATE events SET held=0 WHERE held=1 AND unstable=0 AND modified_ms<=?", (limit,))
            self._observe(db, *best)
            self._bump(db)

    @staticmethod
    def _retire(db, target):
        db.execute("INSERT OR IGNORE INTO tombstones VALUES(?)", (target,))
        db.execute("UPDATE events SET body=NULL WHERE id=? AND action='agenda' AND body IS NOT NULL",
                   (target,))
        for row in db.execute("SELECT e.node,e.seq,e.body FROM source_refs r JOIN events e "
                              "ON (r.node,r.seq)=(e.node,e.seq) WHERE r.source_id=?", (target,)):
            body = json.loads(row["body"])
            if target not in body["withdrawn"]:
                body["withdrawn"] = sorted((*body["withdrawn"], target))
                body["answer"] = None
                db.execute("UPDATE events SET body=? WHERE (node,seq)=(?,?)",
                           (_dump(body), row["node"], row["seq"]))

    @staticmethod
    def _proofs(event):
        action, body, target = event["action"], event["body"], event["id"]
        if action == "delete" or (action == "agenda" and body is None):
            return (target,)
        return body["withdrawn"] if action == "chat" else ()

    @staticmethod
    def _complete_chat_body(db, body):
        return body

    def _on_replay(self, db, event):
        changed = False
        for target in self._proofs(event):
            if db.execute("SELECT 1 FROM tombstones WHERE id=?", (target,)).fetchone() is None:
                self._retire(db, target)
                changed = True
        return changed

    def _insert(self, db, event, limit):
        body = event["body"]
        held = int(event["unstable"] or event["modified_ms"] > limit)
        db.execute("INSERT INTO events VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                   (event["node"], event["seq"], event["op_id"], event["action"], event["id"],
                    event["modified_ms"], event["counter"], event["request_hash"], event["body_hash"], event["unstable"],
                    None if body is None else _dump(body), held))
        if not held:
            self._observe(db, event["modified_ms"], event["counter"])
        if event["action"] == "chat":
            db.executemany("INSERT INTO source_refs VALUES(?,?,?)",
                           ((src[0], event["node"], event["seq"]) for src in body["sources"]))
        subjects = set(self._proofs(event))
        candidates = ([src[0] for src in body["sources"]] if event["action"] == "chat" else [event["id"]])
        for target in candidates:
            if db.execute("SELECT 1 FROM tombstones WHERE id=?", (target,)).fetchone():
                subjects.add(target)
        # A late full body for a deleted item is overwritten in the same transaction.
        for target in subjects:
            self._retire(db, target)

    @staticmethod
    def _agendas(db, target=None):
        sql = ("SELECT * FROM events WHERE action='agenda' AND held=0 AND body IS NOT NULL "
               "AND id NOT IN (SELECT id FROM tombstones)")
        cursor = db.execute(sql if target is None else sql + " AND id=?", () if target is None else (target,))
        latest_op = {}
        for row in cursor:
            previous = latest_op.get(row["op_id"])
            if previous is None or _version(row) > _version(previous):
                latest_op[row["op_id"]] = row
        return sorted(latest_op.values(), key=_version)

    def _view(self, db):
        agenda = {}
        for row in self._agendas(db):
            agenda[row["id"]] = row
        return agenda

    @staticmethod
    def _display_agenda(agenda):
        items = [{"id": key, **json.loads(row["body"])} for key, row in agenda.items()]
        return sorted(items, key=lambda item: (item["date"], item["id"]))

    def _messages(self, db, agenda):
        rows = db.execute("SELECT * FROM events WHERE action='chat' AND held=0 AND body IS NOT NULL "
                          "ORDER BY modified_ms,counter,node,op_id")
        selected = {}
        for row in rows:
            selected[row["op_id"]] = row
        messages = []
        for row in sorted(selected.values(), key=_version):
            body = json.loads(row["body"])
            answer = body["answer"]
            if answer is None:
                answer = _WITHDRAWN
            else:
                for target, _source_node, source_op in body["sources"]:
                    current = agenda.get(target)
                    if current is None:
                        answer = _PENDING
                        break
                    # A duplicated identical request on both nodes is one revision.
                    if current["op_id"] != source_op:
                        answer = _WITHDRAWN
                        break
            for role, text in (("user", body["text"].strip()), ("assistant", answer)):
                mid = str(uuid5(NAMESPACE_URL, "amadeus:w6:" + row["op_id"] + ":" + role))
                messages.append({"id": mid, "role": role, "text": text})
        return messages

    def _snapshot(self, db):
        view = self._view(db)
        return {"revision": self._check(db)["revision"], "agenda": self._display_agenda(view),
                "messages": self._messages(db, view)}

    def state(self):
        with closing(self._open()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            self._check(db)
            self._admit(db, self._sample_clock()[1])
            return self._snapshot(db)

    def quarantined(self):
        with closing(self._open()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            self._check(db)
            self._admit(db, self._sample_clock()[1])
            return db.execute("SELECT COUNT(*) FROM events WHERE held=1").fetchone()[0]

    @staticmethod
    def compute_key(model, text):
        # A local receipt binds the caller's selected model, not the sampled output.
        # The exported event stays compatible with W5/W6 peers (ordinary text chat).
        return _digest_json(["computed-chat-v1", {"model": model, "text": text}])

    @staticmethod
    def _compute_receipt(db, op_id):
        if not db.execute("SELECT 1 FROM sqlite_schema WHERE type='table' AND name='compute_receipts'").fetchone():
            return None
        row = db.execute("SELECT request_hash FROM compute_receipts WHERE op_id=?", (op_id,)).fetchone()
        return row[0] if row else None

    def compute_committed(self, op_id, request_hash):
        with closing(self._open()) as db:
            self._check(db)
            row = db.execute("SELECT request_hash FROM operations WHERE op_id=?", (op_id,)).fetchone()
            if row and self._compute_receipt(db, op_id) != request_hash:
                raise FileExistsError("op_conflict")
            return row is not None

    def apply(self, action, payload):
        generated = None
        frozen = None
        if action in ("_computed_chat", "_computed_chat_with_sources"):
            # Internal-only: the browser cannot submit an answer, route or source record.
            if action == "_computed_chat_with_sources":
                model, request, answer, frozen = payload
                if (type(frozen) is not tuple or len(frozen) > 8
                        or any(type(ref) is not tuple or len(ref) != 3 for ref in frozen)):
                    raise ValueError("invalid_frozen_sources")
                ids = set()
                for target, node, source_op in frozen:
                    if (_uuid(target, "invalid_frozen_sources") != target or node not in _NODES
                            or _uuid(source_op, "invalid_frozen_sources") != source_op or target in ids):
                        raise ValueError("invalid_frozen_sources")
                    ids.add(target)
            else:
                model, request, answer = payload
            generated = _text(answer, 2000, "answer", multiline=True)
            action, payload = "chat", request
        op_id, data, wire_hash = _request(action, payload)
        wire_hash = wire_hash.hex()
        routing_key = self.compute_key(model, payload["text"]) if generated is not None else None
        with closing(self._open()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            self._check(db)
            now, limit = self._sample_clock()
            self._admit(db, limit)
            receipt = db.execute("SELECT request_hash FROM operations WHERE op_id=?", (op_id,)).fetchone()
            if receipt is not None:
                if receipt[0] != wire_hash or self._compute_receipt(db, op_id) != routing_key:
                    raise FileExistsError("op_conflict")
                return self._snapshot(db)
            target = data.get("id", op_id)
            if action == "chat":
                agenda = self._view(db)
                revision = self._check(db)["revision"]
                if frozen is not None:
                    # Validate in the SAME transaction that records the answer/receipt. A stale
                    # or withdrawn source never becomes an unattributed ordinary answer.
                    for source_id, source_node, source_op in frozen:
                        current = agenda.get(source_id)
                        if current is None or current["node"] != source_node or current["op_id"] != source_op:
                            raise ValueError("stale_input_sources")
                result = ((generated, tuple(ref[0] for ref in frozen or ())) if generated is not None else
                          _calendar_answer(self._display_agenda(agenda), revision, data["text"]))
                if result is None:
                    recent = [{"role": row["role"], "text": row["text"][:500]}
                              for row in self._messages(db, agenda)[-4:]]
                    result = _mock_answer(recent, data["text"]), ()
                answer, sources = result
                body = {"text": payload["text"], "answer": answer.strip(), "withdrawn": [],
                        "sources": [[sid, agenda[sid]["node"], agenda[sid]["op_id"]] for sid in sources]}
                body = self._complete_chat_body(db, body)
            elif action == "agenda":
                body = {"title": data["title"], "date": data["date"]}
            else:
                body = {}
            if "id" in data:
                versions = self._agendas(db, target)
                if not versions:
                    raise KeyError("not_found")
                if action == "agenda" and json.loads(versions[-1]["body"]) == body:
                    db.execute("INSERT INTO operations VALUES(?,?)", (op_id, wire_hash))
                    return self._snapshot(db)
            meta = self._check(db)
            if now > limit:
                previous = db.execute("SELECT MAX(counter) FROM events WHERE node=? AND modified_ms=?",
                                      (self.node, now)).fetchone()[0]
                modified, counter = (now, 0) if previous is None else _logical_next(now, previous)
            elif now > meta["clock_ms"]:
                modified, counter = now, 0
            else:
                modified, counter = _logical_next(meta["clock_ms"], meta["counter"])
            event = self._parse_event({"node": self.node, "seq": meta["head"] + 1, "op_id": op_id,
                            "action": action, "id": target, "modified_ms": modified, "counter": counter,
                            "request_hash": wire_hash, "body_hash": _digest_json(body),
                            "unstable": now > limit, "body": body}, self.node)
            db.execute("INSERT INTO operations VALUES(?,?)", (op_id, wire_hash))
            if routing_key is not None:
                # Additive and local-only; older W5 readers still verify the original wire hash.
                db.execute("CREATE TABLE IF NOT EXISTS compute_receipts (op_id TEXT PRIMARY KEY, request_hash TEXT NOT NULL)")
                db.execute("INSERT INTO compute_receipts VALUES(?,?)", (op_id, routing_key))
            self._insert(db, event, limit)
            db.execute("UPDATE replica SET head=? WHERE one=1", (event["seq"],))
            self._bump(db)
            return self._snapshot(db)

    def export(self, after, limit=_MAX_BATCH):
        _integer(after, "invalid_cursor")
        _integer(limit, "invalid_limit", _MAX_BATCH, 1)
        with closing(self._open()) as db, db:
            db.execute("BEGIN")
            if after > self._check(db)["head"]:
                raise ValueError("invalid_cursor")
            return [_wire(row) for row in db.execute(
                "SELECT * FROM events WHERE node=? AND seq>? ORDER BY seq LIMIT ?", (self.node, after, limit))]

    def ingest(self, events):
        if type(events) is not list or len(events) > _MAX_BATCH:
            raise ValueError("invalid_batch")
        batch = sorted((self._parse_event(event, self.peer) for event in events), key=lambda ev: ev["seq"])
        with closing(self._open()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            received = start = self._check(db)["received"]
            limit = self._sample_clock()[1]
            self._admit(db, limit)
            changed = False
            for event in batch:
                seq = event["seq"]
                if seq <= received:
                    old = db.execute("SELECT * FROM events WHERE (node,seq)=(?,?)", (self.peer, seq)).fetchone()
                    if old is None or any(old[key] != event[key] for key in _META_FIELDS):
                        raise ValueError("event_conflict")
                    # Same envelope with new withdrawal proof is safe to replay.
                    # Replaying full bodies cannot restore purged text.
                    changed = self._on_replay(db, event) or changed
                    continue
                if seq != received + 1:
                    raise ValueError("cursor_gap")
                op_id, digest = event["op_id"], event["request_hash"]
                if db.execute("SELECT 1 FROM events WHERE node=? AND op_id=?", (self.peer, op_id)).fetchone():
                    raise ValueError("event_conflict")
                old = db.execute("SELECT request_hash FROM operations WHERE op_id=?", (op_id,)).fetchone()
                if old is not None and old[0] != digest:
                    raise ValueError("op_conflict")
                db.execute("INSERT OR IGNORE INTO operations VALUES(?,?)", (op_id, digest))
                self._insert(db, event, limit)
                received = seq
            if received != start:
                db.execute("UPDATE replica SET received=? WHERE one=1", (received,))
                changed = True
            if changed:
                self._bump(db)
            return received

    def history(self, target):
        target = _uuid(target, "invalid_id")
        with closing(self._open()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            self._check(db)
            self._admit(db, self._sample_clock()[1])
            versions = self._agendas(db, target)
            return [{**json.loads(v["body"]), "node": v["node"], "modified_ms": v["modified_ms"],
                     "current": index == len(versions) - 1} for index, v in enumerate(versions)]

    def rebuild(self):
        """Rebuild derived refs from the current journal and enforce its deletions.

        This is not permission to open a rolled-back database: it retains only
        withdrawal evidence present locally or reconciled from the trusted peer.
        """
        with closing(self._open()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            self._check(db)
            self._admit(db, self._sample_clock()[1])
            db.execute("DELETE FROM source_refs")
            retired = {row[0] for row in db.execute("SELECT id FROM tombstones")}
            for row in db.execute("SELECT * FROM events"):
                event = _wire(row)
                retired.update(self._proofs(event))
                if event["action"] == "chat":
                    db.executemany("INSERT INTO source_refs VALUES(?,?,?)",
                                   ((src[0], row["node"], row["seq"]) for src in event["body"]["sources"]))
            for target in retired:
                self._retire(db, target)
            self._bump(db)
            return self._snapshot(db)

