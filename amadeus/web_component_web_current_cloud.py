"""Fixture-only, independent Web current-round API boundary.

A Web authorization is NOT the QQ 16/day grant. The old live service's
_UnlimitedBudget is a no-op, not a durable request cap. This adapter refuses
both, accepts an existing exact RequestBudget only, and requires an explicit
same-round review at the real POST boundary. No production transport, new
provider credentials, history assembly, or automatic PC-error fallback.
"""
from contextlib import closing, contextmanager
from dataclasses import dataclass, field
from hashlib import sha256
import json
from http.client import HTTPSConnection
import ssl
import os
from pathlib import Path
import sqlite3
import stat
from threading import Event, Lock, RLock
from time import monotonic
from uuid import uuid4

from . import web_dashscope_tts as legacy_voice, web_qwen_audio31 as successor_voice, web_voice
from .web_cloud_budget import RequestBudget
from .web_component_capacity_gate import ComponentCapacityGate
from .web_component_current_cloud import _request, _decode
from .web_memory_component_store import ComponentStore, Ref
from .web_store import _text, _uuid
from .qq_cloud_budget import _valid_route

_APP = 0x41574331
_PATH = "/compatible-mode/v1/chat/completions"
_SUFFIX = ".cn-beijing.maas.aliyuncs.com"
TTL = 90.0
TURN_TTL = 180.0
_MAX_ATTEMPTS = 100_000


def _need(ok, code):
    if not ok:
        raise ValueError(code)


def _json(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode("utf8")


def _file(path):
    p = Path(path)
    _need(p.is_absolute() and p.resolve(strict=True) == p, "web_cloud_private_path_required")
    st = p.lstat()
    _need(stat.S_ISREG(st.st_mode) and st.st_nlink == 1
          and not getattr(st, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)
          and (os.name != "posix" or (st.st_mode & 0o077 == 0 and p.parent.stat().st_mode & 0o077 == 0)),
          "web_cloud_private_path_required")
    return (st.st_dev, st.st_ino)


def _budget_state(budget):
    _need(type(budget) is RequestBudget, "web_cloud_existing_count_budget_required")
    # No _UnlimitedBudget subclass, QQ ledger or duck-typed fake.
    identity = _file(budget.path)
    x = budget.usage()
    return identity, (x["daily_limit"], x["monthly_limit"]), (
        x["day"], x["day_text"], x["day_tts"], x["month_text"], x["month_tts"])


def _at_least(now, floor):
    # UTC+8 day/month count floors, never assume a rolled-back day is fresh credit.
    return (now[0] >= floor[0]
            and (now[0] != floor[0] or all(a >= b for a, b in zip(now[1:3], floor[1:3])))
            and (now[0][:7] != floor[0][:7] or all(a >= b for a, b in zip(now[3:5], floor[3:5]))))


@dataclass(frozen=True)
class WebRoute:
    model: str
    host: str

    def __post_init__(self):
        _need(_valid_route(self.model, self.host, _PATH), "web_cloud_fixed_route_required")

    @property
    def tts_model(self):
        return legacy_voice.MODEL if self.model == "qwen-flash" else successor_voice.MODEL

    @property
    def voice(self):
        return "Maia" if self.model == "qwen-flash" else successor_voice.VOICE

    def text_body(self, words):
        return _request(self.model, self.host, _PATH, words)

    def speech_body(self, ja):
        if self.model == "qwen3.8-flash":
            req = successor_voice.build_request(self.host.removesuffix(_SUFFIX), ja)
            _need(req.host == self.host, "web_cloud_route_changed")
            return req.path, req.body
        return legacy_voice._ROUTE, _json({"model": self.tts_model, "input": {
            "text": ja, "voice": self.voice, "language_type": "Japanese"}})


class WebAttemptJournal:
    """Synthetic-only, separate from existing budget. Never creates credit.

    Mark an operation before reserving the existing shared text/TTS count.
    Interrupted/uncertain attempts remain terminal even across restart/day
    change. A count failure is also terminal; no refund or auto retry.
    Independent rollback of the journal + count ledger together is NOT proven.
    """
    @staticmethod
    def _binding(store, budget, route, owner):
        ident, limits, floor = _budget_state(budget)
        data = (store.pair, store.node, str(budget.path), ident, limits, route.model, route.host, owner)
        return sha256(_json(data)).hexdigest(), floor

    @classmethod
    def initialize(cls, path, store, budget, route, owner, *, synthetic_fixture=False):
        _need(synthetic_fixture is True, "web_cloud_fixture_only")
        p = Path(path)
        _need(p.is_absolute() and p.parent.resolve(strict=True) == p.parent and not p.exists(),
              "web_cloud_existing_journal_forbidden")
        binding, floor = cls._binding(store, budget, route, owner)
        fd = os.open(p, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        os.close(fd)
        with closing(sqlite3.connect(p)) as db, db:
            db.execute(f"PRAGMA application_id={_APP}")
            db.execute("PRAGMA user_version=1")
            db.execute("CREATE TABLE policy(binding TEXT NOT NULL,floor TEXT NOT NULL)")
            db.execute("INSERT INTO policy VALUES(?,?)", (binding, _json(floor).decode()))
            db.execute("CREATE TABLE attempts(id TEXT PRIMARY KEY, state TEXT NOT NULL CHECK(state IN ('spent','reserved'))) WITHOUT ROWID")
        return cls(p, store, budget, route, owner, synthetic_fixture=True)

    def __init__(self, path, store, budget, route, owner, *, synthetic_fixture=False):
        _need(synthetic_fixture is True, "web_cloud_fixture_only")
        self.path = Path(path)
        self._identity = _file(self.path)
        self._binding_value, _ = self._binding(store, budget, route, owner)
        self.store, self.budget, self.route, self.owner = store, budget, route, owner
        with self._tx():
            pass

    @contextmanager
    def _tx(self, write=False):
        try:
            _need(_file(self.path) == self._identity, "web_cloud_journal_replaced")
            with closing(sqlite3.connect(self.path.as_uri()+"?mode=rw", uri=True, isolation_level=None, timeout=2)) as db:
                db.execute("PRAGMA trusted_schema=OFF")
                db.execute("PRAGMA synchronous=FULL")
                db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
                _need(db.execute("PRAGMA application_id").fetchone() == (_APP,)
                      and db.execute("PRAGMA user_version").fetchone() == (1,), "web_cloud_foreign_journal")
                rows = db.execute("SELECT binding,floor FROM policy").fetchall()
                binding, floor = self._binding(self.store, self.budget, self.route, self.owner)
                _need(len(rows) == 1 and rows[0][0] == binding == self._binding_value,
                      "web_cloud_budget_identity_changed")
                old = json.loads(rows[0][1])
                _need(type(old) is list and len(old) == 5 and type(old[0]) is str
                      and all(type(x) is int and x >= 0 for x in old[1:])
                      and _at_least(floor, old), "web_cloud_budget_rollback")
                yield db, floor
                db.commit()
        except (OSError, sqlite3.Error, TypeError, IndexError, OverflowError) as exc:
            raise ValueError("web_cloud_budget_unavailable") from None

    def reserve(self, key, kind):
        # Write-only opaque operation digest, never request text/answer.
        with self._tx(write=True) as (db, before):
            _need(db.execute("SELECT 1 FROM attempts WHERE id=?", (key,)).fetchone() is None,
                  "web_cloud_attempt_already_spent")
            _need(db.execute("SELECT count(*) FROM attempts").fetchone()[0] < _MAX_ATTEMPTS,
                  "web_cloud_attempt_journal_full")
            db.execute("INSERT INTO attempts VALUES(?,'spent')", (key,))
        self.budget.reserve(kind)
        # The committed count is not refundable, including if this final
        # journal update, source verification, or wire response subsequently fails.
        with self._tx(write=True) as (db, floor):
            offset = 1 if kind == "text" else 2
            _need(floor[0] == before[0] and floor[offset] > before[offset]
                  and floor[offset+2] > before[offset+2], "web_cloud_reservation_lost")
            db.execute("UPDATE attempts SET state='reserved' WHERE id=?", (key,))
            db.execute("UPDATE policy SET floor=?", (_json(floor).decode(),))
        return floor

    def check(self, key, reserved):
        with self._tx() as (db, floor):
            _need(db.execute("SELECT state FROM attempts WHERE id=?", (key,)).fetchone() == ("reserved",)
                  and floor[0] == reserved[0] and _at_least(floor, reserved),
                  "web_cloud_reservation_lost")


@dataclass(frozen=True, repr=False)
class WebCurrentAccess:
    # All host-owned, never constructed from a browser's raw fields.
    owner: str
    session: str
    guard: object
    permission_stamp: object
    pc_online: object
    confirmed: object
    channel: str = "web"
    mode: str = "normal"
    reason: str = "explicit_pc_offline"


@dataclass(frozen=True, repr=False)
class WebReview:
    ticket: str
    kind: str
    operation: str
    route: WebRoute
    exact_text: str = field(repr=False)
    request_sha256: str
    index: int | None = None


@dataclass(frozen=True, repr=False)
class _Pending:
    review: WebReview
    stamp: tuple
    revision: int
    path: str
    body: bytes
    expires: float
    source: Ref | None = None


@dataclass(frozen=True, repr=False)
class _Turn:
    ref: Ref
    stamp: tuple
    revision: int
    expires: float


class FixtureHTTPSProvider:
    """Only a pinned test CA and 127.0.0.1 TLS endpoint. No production target,
    credential, proxy, automatic redirect or retry. A future live transport
    needs a separately reviewed implementation and actual authorization.
    """
    def __init__(self, route, *, port, ca):
        _need(type(route) is WebRoute and type(port) is int and 1 <= port <= 65535,
              "web_cloud_fixture_transport_required")
        self.route, self.port = route, port
        self._tls = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        self._tls.load_verify_locations(cafile=str(ca))

    def __call__(self, host, path, body, event, before_post):
        voice_path = legacy_voice._ROUTE if self.route.model == "qwen-flash" else successor_voice.PATH
        _need(host == self.route.host and path in (_PATH, voice_path)
              and type(body) is bytes and 0 < len(body) <= 16384,
              "web_cloud_fixture_transport_required")
        limit = 65536 if path == _PATH else max(1536*1024, successor_voice.MAX_BODY)
        with closing(HTTPSConnection("127.0.0.1", self.port, context=self._tls, timeout=5)) as c:
            c.set_debuglevel(0)
            c.connect()
            before_post()
            _need(not event.is_set(), "web_cloud_disabled")
            c.request("POST", path, body=body, headers={"Content-Type": "application/json",
                       "Accept": "application/json" if path == _PATH else "text/event-stream"})
            with c.getresponse() as r:
                mime = r.getheader("Content-Type", "")
                _need(r.status == 200 and r.getheader("Content-Encoding", "identity") == "identity",
                      "web_cloud_invalid_response")
                data = r.read(limit+1)
                _need(len(data) <= limit and not event.is_set(), "web_cloud_invalid_response")
                return r.status, mime, data


class ComponentWebCurrentCloud:
    """Trusted host, single active current-only attempt. Fixture mode only.

    The exact FixtureHTTPSProvider type can only POST to fixed local TLS
    fixture and runs before_post exactly once just before POST. No live
    network driver or credentials. No provider result URL or arbitrary speech input.
    """
    def __init__(self, store, journal, *, owner, route, provider, text_enabled=False,
                 tts_enabled=False, synthetic_fixture=False, clock=monotonic):
        _need(synthetic_fixture is True, "web_cloud_fixture_only")
        _need(isinstance(store, ComponentStore) and store.node == "cloud"
              and type(journal) is WebAttemptJournal and journal.store is store
              and type(owner) is str and 0 < len(owner) <= 128
              and journal.owner == owner and journal.route == route and type(route) is WebRoute
              and type(provider) is FixtureHTTPSProvider and provider.route == route and callable(clock)
              and type(text_enabled) is bool and type(tts_enabled) is bool, "web_cloud_host_required")
        self.store, self.journal, self.owner, self.route = store, journal, owner, route
        self.provider, self.clock = provider, clock
        self.capacity = ComponentCapacityGate(store)
        self._gate = RLock()
        self._slot = Lock()
        self._epoch = 0
        self._enabled = (text_enabled, tts_enabled)
        self._pending = None
        self._turn = None
        self._active = None

    def invalidate(self, *, disable=False):
        _need(type(disable) is bool, "web_cloud_invalid_setting")
        with self._gate:
            self._epoch += 1
            self._pending = self._turn = None
            if disable:
                self._enabled = (False, False)
            if self._active is not None:
                self._active.set()

    def configure(self, *, text_enabled, tts_enabled):
        _need(type(text_enabled) is bool and type(tts_enabled) is bool, "web_cloud_invalid_setting")
        with self._gate:
            if self._enabled != (text_enabled, tts_enabled):
                self.invalidate()
                self._enabled = (text_enabled, tts_enabled)

    @contextmanager
    def _authorized(self, access, kind, *, event=None, stamp=None):
        _need(type(access) is WebCurrentAccess and access.owner == self.owner
              and type(access.session) is str and 1 <= len(access.session) <= 128
              and access.channel == "web" and access.mode == "normal"
              and access.reason == "explicit_pc_offline"
              and all(callable(f) for f in (access.guard, access.permission_stamp, access.pc_online, access.confirmed)),
              "web_cloud_ordinary_explicit_only")
        with access.guard(), self._gate:
            _need(self._enabled[0 if kind == "text" else 1] and not (event and event.is_set()),
                  "web_cloud_disabled")
            epoch = access.permission_stamp(access.owner)
            _need((type(epoch) is str and 0 < len(epoch) <= 128 or type(epoch) is int and epoch >= 0),
                  "web_cloud_not_authorized")
            # Unknown, model error, timeout, or reconnect is not offline proof.
            _need(access.pc_online() is False, "web_cloud_offline_unproven")
            current = (self._epoch, access.session, epoch)
            _need(stamp is None or stamp == current, "web_cloud_not_authorized")
            yield current

    def _revision(self, *, op=None, revision=None):
        with self.store._tx() as (db, state):
            _need(revision is None or revision == state["revision"], "stale_component_context")
            if op is not None:
                _need(db.execute("SELECT 1 FROM components WHERE op=? LIMIT 1", (op,)).fetchone() is None
                      and db.execute("SELECT 1 FROM dead WHERE op=? LIMIT 1", (op,)).fetchone() is None,
                      "component_op_used")
            return state["revision"]

    def _review(self, kind, op, words, stamp, rev, path, body, *, source=None, index=None):
        review = WebReview(uuid4().hex, kind, op, self.route, words, sha256(body).hexdigest(), index)
        self._pending = _Pending(review, stamp, rev, path, body, self.clock()+TTL, source)
        return review

    def review_text(self, access, *, op_id, prompt):
        op = _uuid(op_id, "invalid_op_id")
        words = _text(prompt, 2000, "text", multiline=True)
        with self._authorized(access, "text") as stamp, self.store._lock:
            _need(not self._slot.locked(), "web_cloud_busy")
            self._pending = self._turn = None
            body = self.route.text_body(words)
            self.capacity.preflight(allowed=True, edges=1)
            revision = self._revision(op=op)
            return self._review("text", op, words, stamp, revision, _PATH, body)

    def _segment(self, source, index):
        _need(type(source) is Ref and source.kind == "assistant" and type(index) is int,
              "web_cloud_current_source_required")
        value = self.store.describe(source, mode="normal")
        parts = web_voice.prepare(value.text)
        _need(0 <= index < len(parts), "web_cloud_segment_required")
        # Only corresponding current assistant Japanese segment, not subtitle/user/history.
        return parts[index].ja

    def review_speech(self, access, *, index):
        with self._authorized(access, "tts") as stamp, self.store._lock:
            _need(not self._slot.locked(), "web_cloud_busy")
            turn = self._turn
            _need(turn is not None and turn.stamp == stamp and self.clock() < turn.expires,
                  "web_cloud_current_source_required")
            ja = self._segment(turn.ref, index)
            path, body = self.route.speech_body(ja)
            return self._review("tts", turn.ref.operation, ja, stamp, self._revision(revision=turn.revision), path, body,
                                source=turn.ref, index=index)

    def _check_review(self, access, pending, event):
        r = pending.review
        _need(self.clock() < pending.expires and access.confirmed(r) is True
              and not event.is_set(), "web_cloud_review_required")
        self._revision(op=r.operation if r.kind == "text" else None, revision=pending.revision)
        if r.kind == "text":
            self.capacity.preflight(allowed=True, edges=1)
        else:
            turn = self._turn
            _need(turn is not None and turn.ref == pending.source and turn.stamp == pending.stamp
                  and self.clock() < turn.expires and self._segment(pending.source, r.index) == r.exact_text,
                  "web_cloud_current_source_required")

    def execute(self, access, review, *, cancel=None):
        _need(type(review) is WebReview and review.kind in ("text", "tts"), "web_cloud_review_required")
        _need(self._slot.acquire(False), "web_cloud_busy")
        event = cancel if cancel is not None else Event()
        snap = None
        try:
            with self._authorized(access, review.kind, event=event) as stamp, self.store._lock:
                pending = self._pending
                _need(pending is not None and review is pending.review and stamp == pending.stamp,
                      "web_cloud_review_required")
                self._pending = None  # consumed even if rejected or transport uncertain
                self._active = event
                self._check_review(access, pending, event)
                if review.kind == "text":
                    snap = self.store.freeze([], mode="normal", revision=pending.revision)
                key = sha256(_json((self.store.pair, review.operation, review.kind, review.index))).hexdigest()
                reserved = self.journal.reserve(key, review.kind)
            posted = False
            boundary = Lock()

            def check():
                with self._authorized(access, review.kind, event=event, stamp=stamp), self.store._lock:
                    self._check_review(access, pending, event)
                    self.journal.check(key, reserved)

            def before_post():
                nonlocal posted
                with boundary:
                    _need(not posted, "web_cloud_duplicate_transport")
                    check()
                    posted = True

            check()
            _need(type(self.provider) is FixtureHTTPSProvider and self.provider.route == self.route,
                  "web_cloud_fixture_transport_required")
            status, mime, raw = self.provider(self.route.host, pending.path, pending.body, event, before_post)
            _need(posted, "web_cloud_transport_guard_missing")
            _need(type(status) is int and status == 200 and type(mime) is str
                  and type(raw) is bytes, "web_cloud_invalid_response")
            kind = mime.partition(";")[0].strip().lower()
            if review.kind == "text":
                _need(kind == "application/json", "web_cloud_invalid_response")
                answer = _decode(self.route.model, raw)
            else:
                _need(kind == "text/event-stream", "web_cloud_invalid_response")
                answer = (legacy_voice._sse_wav(raw) if self.route.model == "qwen-flash"
                          else successor_voice.decode_response(status, mime, raw, cancelled=event).wav)
                answer = web_voice._checked_wav(answer)
            with self._authorized(access, review.kind, event=event, stamp=stamp), self.store._lock:
                self._check_review(access, pending, event)
                self.journal.check(key, reserved)
                if review.kind == "tts":
                    return answer
                with self.capacity.commit(allowed=True, events=2, refs=2, edges=1):
                    u, a = self.store.append_turn(review.operation, review.exact_text, answer, context=snap, mode="normal")
                    snap = None
                self._turn = _Turn(a, stamp, self._revision(), self.clock()+TURN_TTL)
                return {"user": u, "answer": a, "route": "web_cloud_current_only", "history": 0}
        finally:
            with self._gate:
                self._active = None
                if snap is not None:
                    with self.store._lock:
                        self.store._tickets.pop(snap.ticket, None)
            self._slot.release()
