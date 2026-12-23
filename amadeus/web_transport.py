"""Private loopback replication for W5–W6 preview nodes. Not a cloud deployment."""
from contextlib import closing
from dataclasses import astuple, dataclass, replace
from datetime import datetime, UTC
from http.client import HTTPConnection, HTTPException
import json
from pathlib import Path
import re
import sqlite3
from threading import Event, RLock, Thread
import time


ROUTE = "/_sync/exchange"
WIRE_LIMIT = 1024 * 1024
_PAGE = 50
_MAX_INT = (1 << 63) - 1
_ID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\Z")
_PEER = re.compile(r"http://127\.0\.0\.1:([1-9][0-9]{0,4})\Z")
_KEY = re.compile(r"[!-~]{32,256}\Z")
_APP_ID = 0x41575331
_INTERVAL = 0.45
_OFFLINE_AFTER = 2.5
_NETWORK_TIMEOUT = 1.25
_DENIED = {"wrong_replica", "snapshot_rollback", "peer_invalid"}


class TransportError(ValueError):
    """A stable public error code, without credentials, raw responses or data."""


def port_for(peer):
    m = _PEER.fullmatch(peer) if isinstance(peer, str) else None
    if not m or int(m[1]) > 65535:
        raise ValueError("invalid_peer")
    return int(m[1])


def validated_key(token, password):
    if not isinstance(token, str) or not _KEY.fullmatch(token) or token == password:
        raise ValueError("invalid_sync_token")
    return token


def _object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate_field")
        result[key] = value
    return result


def _no_constant(_):
    raise ValueError("invalid_json")


def dumps(value):
    # Match the replica event limit measured on compact UTF-8 JSON.
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode("utf-8")


def _loads(raw):
    return json.loads(raw.decode("utf-8"), object_pairs_hook=_object, parse_constant=_no_constant)


def _is_int(value):
    return type(value) is int and 0 <= value <= _MAX_INT


def _is_id(value):
    return isinstance(value, str) and _ID.fullmatch(value) is not None


_FIELDS = {"version", "node", "identity", "peer", "head", "received", "ack", "quarantine", "events"}


def _validate(value, role, *, version=1):
    if (not isinstance(value, dict) or set(value) != _FIELDS or
            type(value["version"]) is not int or value["version"] != version or value["node"] != role or
            not _is_id(value["identity"]) or (value["peer"] is not None and not _is_id(value["peer"])) or
            not _is_int(value["head"]) or not _is_int(value["received"]) or
            not _is_int(value["ack"]) or value["ack"] > value["head"] or
            type(value["quarantine"]) is not bool or
            not isinstance(value["events"], list) or len(value["events"]) > _PAGE):
        raise TransportError("peer_invalid")
    previous = None
    for item in value["events"]:
        seq = item.get("seq") if isinstance(item, dict) else None
        if (not _is_int(seq) or not 1 <= seq <= value["head"] or
                previous is not None and seq != previous + 1):
            raise TransportError("peer_invalid")
        previous = seq
    return value


@dataclass(frozen=True)
class _Saved:
    node: str
    identity: str
    peer: str | None = None
    head_floor: int = 0
    in_floor: int = 0
    remote_head: int = 0
    confirmed: int = 0
    paused: bool = False
    last_sync: str | None = None


_COLS = "node, identity, peer, head_floor, in_floor, remote_head, confirmed, paused, last_sync"


class _Ledger:
    """Keep rollback detection out of the data file that an operator might restore."""

    def __init__(self, db_path, node, identity, head, received):
        db_path = Path(db_path).resolve()
        self.path = db_path.with_name(db_path.name + ".sync.sqlite3")
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            tag = db.execute("PRAGMA application_id").fetchone()[0]
            if tag == 0:
                if db.execute("SELECT 1 FROM sqlite_master LIMIT 1").fetchone() or head or received:
                    raise TransportError("missing_replica_ledger")
                db.execute(f"PRAGMA application_id = {_APP_ID}")
                db.execute("""CREATE TABLE sync_receipt (
                    singleton INTEGER PRIMARY KEY CHECK(singleton=1),
                    node TEXT NOT NULL, identity TEXT NOT NULL, peer TEXT,
                    head_floor INTEGER NOT NULL, in_floor INTEGER NOT NULL,
                    remote_head INTEGER NOT NULL, confirmed INTEGER NOT NULL,
                    paused INTEGER NOT NULL, last_sync TEXT
                )""")
                self.current = _Saved(node, identity)
                db.execute(f"INSERT INTO sync_receipt (singleton, {_COLS}) VALUES (1, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                           astuple(self.current))
            elif tag == _APP_ID:
                row = db.execute(f"SELECT {_COLS} FROM sync_receipt WHERE singleton=1").fetchone()
                if row is None:
                    raise TransportError("missing_replica_ledger")
                self.current = _Saved(*row)
            else:
                raise TransportError("wrong_replica_ledger")

    def connect(self):
        return sqlite3.connect(self.path, timeout=1.0)

    def update(self, value):
        if self.current == value:
            return
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            actual = db.execute(f"SELECT {_COLS} FROM sync_receipt WHERE singleton=1").fetchone()
            if actual != astuple(self.current):
                raise TransportError("replica_ledger_changed")
            db.execute("""UPDATE sync_receipt SET node=?, identity=?, peer=?, head_floor=?, in_floor=?,
                       remote_head=?, confirmed=?, paused=?, last_sync=? WHERE singleton=1""", astuple(value))
        self.current = value


class ReplicaTransport:
    """Store access and acknowledgements are serialized locally, never across HTTP."""

    _wire_version = 1

    def __init__(self, store, db_path, node, token, peer_port=None):
        self.store = store
        self.node, self.token, self.peer_port = node, token, peer_port
        self.lock = RLock()
        self.wake, self.done = Event(), Event()
        self.worker = None
        self.generation = 0
        self.contact = 0.0
        self.reported = -1
        self.was_settled = False
        self.active = "offline"
        self.error = None
        self.ledger = _Ledger(db_path, node, store.identity(), store.head(), store.received())

    def start(self):
        if self.node == "pc" and self.worker is None:
            self.worker = Thread(target=self._loop, name="amadeus-web-sync", daemon=True)
            self.worker.start()

    def stop(self):
        self.done.set()
        self.wake.set()
        if self.worker is not None and self.worker.is_alive():
            self.worker.join(_NETWORK_TIMEOUT + 0.5)

    def _vector(self, *, remember=True):
        s = self.ledger.current
        head, received = self.store.head(), self.store.received()
        if s.node != self.node or s.identity != self.store.identity():
            raise TransportError("wrong_replica")
        if head < max(s.head_floor, s.confirmed) or received < s.in_floor:
            raise TransportError("snapshot_rollback")
        if remember:
            self.ledger.update(replace(s, head_floor=head, in_floor=received))
        return head, received

    def _summary(self, head, received):
        s = self.ledger.current
        error = self.error
        if s.paused:
            status, error = "paused", None
        elif error and error != "peer_unreachable":
            status = "error"
        elif self.active in ("connecting", "syncing"):
            status = self.active
        elif not self.contact or time.monotonic() - self.contact > getattr(self, "contact_ttl", _OFFLINE_AFTER):
            status = "offline"
        elif self._settled(s, head, received):
            status, error = "synced", None
        else:
            status = "syncing"
        return {"node": self.node, "status": status, "pending": head - s.confirmed,
                "last_sync": s.last_sync, "error": error}

    def _settled(self, saved, head, received):
        return head == saved.confirmed and received == saved.remote_head and self.reported == received

    def _quarantined(self):
        check = getattr(self.store, "quarantined", None)
        return bool(check and check())

    def state(self, action=None, payload=None):
        with self.lock:
            self._vector()
            result = self.store.state() if action is None else self.store.apply(action, payload)
            head, received = self._vector()
            if action is not None and head != self.ledger.current.confirmed:
                self.was_settled = False
                self.wake.set()
            return {**result, "sync": self._summary(head, received)}

    def history(self, item_id):
        with self.lock:
            self._vector()
            try:
                return self.store.history(item_id)
            except KeyError:
                return []

    def control(self, action):
        with self.lock:
            head, received = self._vector()
            s = self.ledger.current
            if action != "now":
                paused = action == "pause"
                self.ledger.update(replace(s, paused=paused))
                self.generation += 1
                if not paused:
                    self.was_settled = False
                    self.contact = 0.0
                    self.active, self.error = "connecting", None
            self.wake.set()
            return self._summary(head, received)

    def _envelope(self, head, received, after):
        s = self.ledger.current
        return {"version": self._wire_version, "node": self.node, "identity": s.identity, "peer": s.peer,
                "head": head, "received": received, "ack": s.confirmed,
                "quarantine": self._quarantined(), "events": self.store.export(after, limit=_PAGE)}

    def _against(self, incoming, head, received):
        s = self.ledger.current
        if (incoming["identity"] == s.identity or s.peer and incoming["identity"] != s.peer or
                incoming["peer"] not in (None, s.identity) or
                incoming["peer"] is None and (incoming["ack"] or incoming["received"])):
            raise TransportError("wrong_replica")
        if (incoming["head"] < max(s.remote_head, received) or incoming["received"] < s.confirmed or
                incoming["received"] > head or incoming["ack"] > received):
            raise TransportError("snapshot_rollback")
        if received < incoming["head"] and not incoming["events"]:
            raise TransportError("peer_invalid")

    def _ingest(self, incoming, before):
        events = incoming["events"]
        if events and events[0]["seq"] > before + 1:
            raise TransportError("peer_invalid")
        saved = self.ledger.current
        if saved.peer is None:
            # Pin the authenticated replica before any foreign event commits.
            self.ledger.update(replace(saved, peer=incoming["identity"]))
        try:
            received = self.store.ingest(events) if events else before
        except ValueError:
            raise TransportError("peer_invalid") from None
        expected = max(before, events[-1]["seq"]) if events else before
        if received != expected:
            raise TransportError("peer_invalid")

    def _confirm(self, incoming):
        head, received = self._vector(remember=False)
        s = self.ledger.current
        value = replace(s, peer=incoming["identity"], head_floor=head, in_floor=received,
                        remote_head=incoming["head"], confirmed=incoming["received"])
        self.error = "clock_quarantine" if incoming["quarantine"] or self._quarantined() else None
        settled = not self.error and self._settled(value, head, received)
        if settled and (not self.was_settled or not self.contact or
                        self.contact + _OFFLINE_AFTER < time.monotonic() or
                        (s.remote_head, s.confirmed, s.in_floor) != (value.remote_head, value.confirmed, value.in_floor)):
            value = replace(value, last_sync=datetime.now(UTC).isoformat(timespec="seconds"))
        self.ledger.update(value)
        self.was_settled = settled
        self.contact = time.monotonic()
        return head, received

    def exchange(self, incoming):
        incoming = _validate(incoming, "pc", version=self._wire_version)
        with self.lock:
            head, received = self._vector()
            self._against(incoming, head, received)
            self._ingest(incoming, received)
            # The response discloses the receiver's durable contiguous cursor. It
            # will not go to a different database after an interrupted response.
            self.reported = incoming["ack"]
            head, received = self._confirm(incoming)
            return self._envelope(head, received, incoming["received"])

    def _round(self):
        with self.lock:
            if self.done.is_set() or self.ledger.current.paused:
                return
            generation = self.generation
            self.active = "connecting" if not self.contact else "syncing"
            head, received = self._vector()
            outgoing = self._envelope(head, received, self.ledger.current.confirmed)
        try:
            incoming = self._request(outgoing)
        except TransportError:
            with self.lock:
                if generation != self.generation or self.ledger.current.paused or self.done.is_set():
                    return
            raise
        with self.lock:
            if self.done.is_set() or generation != self.generation or self.ledger.current.paused:
                return
            head, current = self._vector()
            if (incoming["peer"] != outgoing["identity"] or incoming["received"] > outgoing["head"] or
                    incoming["ack"] != outgoing["received"]):
                raise TransportError("peer_invalid")
            self._against(incoming, head, current)
            self._ingest(incoming, current)
            self.reported = outgoing["received"]
            self._confirm(incoming)
            self.active = "idle"

    def _request(self, outgoing):
        raw = dumps(outgoing)
        if len(raw) > WIRE_LIMIT:
            raise TransportError("peer_invalid")
        try:
            with closing(HTTPConnection("127.0.0.1", self.peer_port, timeout=_NETWORK_TIMEOUT)) as connection:
                connection.request("POST", ROUTE, raw, {"Content-Type": "application/json",
                                   "Authorization": "Bearer " + self.token, "Connection": "close"})
                response = connection.getresponse()
                with closing(response):
                    if response.status in (401, 403):
                        raise TransportError("peer_denied")
                    frames = response.headers.get_all("Content-Length", [])
                    if (len(frames) != 1 or not re.fullmatch(r"[0-9]{1,9}", frames[0]) or
                            not 1 <= int(frames[0]) <= WIRE_LIMIT or
                            len(response.headers.get_all("Content-Type", [])) != 1 or
                            response.headers.get_content_type() != "application/json" or
                            response.headers.get_all("Transfer-Encoding") or response.headers.get_all("Content-Encoding")):
                        raise TransportError("peer_invalid")
                    raw = response.read(int(frames[0]))
                    if len(raw) != int(frames[0]):
                        raise TransportError("peer_invalid")
                    value = _loads(raw)
                    if response.status != 200:
                        code = value.get("error") if isinstance(value, dict) else None
                        raise TransportError(code if isinstance(code, str) and code in _DENIED else "peer_invalid")
                    return _validate(value, "cloud")
        except (OSError, TimeoutError):
            raise TransportError("peer_unreachable") from None
        except TransportError:
            raise
        except (ValueError, RecursionError, HTTPException):
            raise TransportError("peer_invalid") from None

    def _loop(self):
        while not self.done.is_set():
            try:
                self._round()
            except (TransportError, sqlite3.Error, ValueError, OSError) as error:
                with self.lock:
                    self.active = "offline"
                    self.contact = 0.0
                    self.was_settled = False
                    self.error = error.args[0] if isinstance(error, TransportError) else "transport_unavailable"
            self.wake.wait(_INTERVAL)
            self.wake.clear()

