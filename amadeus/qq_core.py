"""In-process QQ owner C2C adapter. No QQ network, browser session, alternate persona or transcript.

Only authenticated transport dispatches should call handle(). An operator initializes a private
receipt file once, separate from the AMF1 business DB. Receipt rows contain no message text or
platform IDs and deliberately survive restart. A crash after admission burns that event rather
than repeating model invocation, memory writes or a possible outbound delivery.
"""
from contextlib import closing, nullcontext
from datetime import datetime
from hashlib import sha256
import json
import math
import os
import re
from pathlib import Path
import sqlite3
import stat
from threading import Event, Lock
import time
from uuid import NAMESPACE_URL, uuid4, uuid5

from . import web_live_context as context
from .web_store import _text

_APP = 0x41515131
_MAX_AGE = 240
_MAX_CLOCK_LEAD = 30
_CLOUD_MODELS = {"qwen-flash", "qwen3.8-flash"}
_CLOUD_SUFFIX = ".cn-beijing.maas.aliyuncs.com"
_CLOUD_PATH = "/compatible-mode/v1/chat/completions"


def _platform_id(value):
    return type(value) is str and 0 < len(value) <= 512 and value.isascii() and all(
        33 <= ord(c) <= 126 for c in value)


def _binding(owner):
    if not _platform_id(owner):
        raise ValueError("invalid_owner")
    return sha256(b"amadeus:qq-owner:v1:" + owner.encode("ascii")).hexdigest()


def _event_op(sender, message):
    key = json.dumps([sender, message], separators=(",", ":"))
    return str(uuid5(NAMESPACE_URL, "amadeus:qq-c2c:v1:" + key))


def _seconds(stamp):
    if type(stamp) in (int, float):
        return float(stamp)
    if type(stamp) is str and 0 < len(stamp) <= 64:
        dt = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
        if dt.tzinfo is not None:
            return dt.timestamp()
    raise ValueError("invalid_timestamp")


def _fresh(now, sent):
    return math.isfinite(sent) and -_MAX_CLOCK_LEAD <= now - sent < _MAX_AGE


class _QQJobMedia:
    """Stack-local sidecar for one admitted ordinary turn; never part of Web meta or an AMF1 event."""

    def __init__(self, job, options):
        self.job = job
        self._options = options
        self._pending = None

    def options(self):
        # The executor cannot change the original allowlist by editing its argument.
        from .qq_intent import normalize_options
        return normalize_options(self._options)

    def attach(self, job, answer, raw):
        if job == self.job and self._pending is None:
            from .qq_intent import parse_action
            action = parse_action(raw, self._options)
            if action["voice"] or action["sticker_id"] is not None:
                self._pending = (answer, action)

    def take(self, job, answer):
        pending, self._pending = self._pending, None
        if job == self.job and pending is not None and pending[0] == answer:
            return pending[1]
        return None


def qq_cloud_route_needed(server):
    """Select remote only before dispatch, on confirmed offline PC.
    Never interpret a timeout, unknown catalogue, or missing model on a live PC as cloud permission.
    """
    try:
        cfg = server.live_settings.get()["llm"]
        if cfg.get("provider") in ("server_default","pc_local"):
            return server.pc_bridge.catalog().get("online") is False
    except Exception:
        pass
    return False


class QQConversation:
    """One process-bound ordinary-memory channel with an order-independent durable admission gate."""

    @staticmethod
    def initialize(receipt_db, *, owner_id):
        """Operator-only. Never initialize in response to a message or on missing/damaged files."""
        binding = _binding(owner_id)
        path = Path(receipt_db).absolute()
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        os.close(fd)
        # A failed initialization leaves the unusable file in place (no silent repair).
        with closing(sqlite3.connect(path.as_uri() + "?mode=rw", uri=True)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("PRAGMA application_id=" + str(_APP))
            db.execute("PRAGMA user_version=1")
            db.execute("CREATE TABLE owner (k INTEGER PRIMARY KEY CHECK(k=1), digest TEXT NOT NULL)")
            db.execute("INSERT INTO owner VALUES(1,?)", (binding,))
            db.execute("CREATE TABLE receipt (op TEXT PRIMARY KEY NOT NULL, state TEXT NOT NULL "
                       "CHECK(state IN ('reserved','held','done'))) WITHOUT ROWID")

    @classmethod
    def authorize_cloud(cls, receipt_db, *, owner_id, workspace, model, max_calls,
                        allow_ordinary_context=False):
        """One-time operator setup, not a QQ command. Stores no API key. No rollover or refill."""
        if (allow_ordinary_context is not True or type(model) is not str or model not in _CLOUD_MODELS
                or type(workspace) is not str or len(workspace) > 63
                or not re.fullmatch(r"(?:llm|ws)-[a-z0-9]+(?:-[a-z0-9]+)*", workspace)
                or type(max_calls) is not int or not 1 <= max_calls <= 32):
            raise ValueError("invalid_cloud_authorization")
        owner = cls(None, receipt_db, owner_id=owner_id)
        with closing(owner._open()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            if db.execute("SELECT 1 FROM sqlite_schema WHERE name='cloud_policy'").fetchone():
                raise ValueError("cloud_policy_already_set")
            db.execute("CREATE TABLE cloud_policy (k INTEGER PRIMARY KEY CHECK(k=1), "
                       "model TEXT NOT NULL, host TEXT NOT NULL, cap INTEGER NOT NULL CHECK(cap BETWEEN 1 AND 32), "
                       "used INTEGER NOT NULL CHECK(used BETWEEN 0 AND cap), live INTEGER NOT NULL CHECK(live IN (0,1)))")
            db.execute("INSERT INTO cloud_policy VALUES(1,?,?,?,0,1)", (model,workspace + _CLOUD_SUFFIX,max_calls))

    @classmethod
    def revoke_cloud(cls, receipt_db, *, owner_id):
        """Deny new requests. Earlier requests may already have left; never free any reservations."""
        owner = cls(None, receipt_db, owner_id=owner_id)
        with closing(owner._open()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            if db.execute("SELECT 1 FROM sqlite_schema WHERE name='cloud_policy'").fetchone():
                db.execute("UPDATE cloud_policy SET live=0 WHERE k=1")

    def _debit_cloud(self, op, sent, model, host, path):
        if (self._stop.is_set() or not self._cloud_enabled or not _fresh(self._now(),sent)
                or model not in _CLOUD_MODELS or path != _CLOUD_PATH):
            raise ValueError("cloud_not_authorized")
        with closing(self._open()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            if not db.execute("SELECT 1 FROM sqlite_schema WHERE type='table' AND name='cloud_policy'").fetchone():
                raise ValueError("cloud_not_authorized")
            policy = db.execute("SELECT model,host,cap,used,live FROM cloud_policy WHERE k=1").fetchone()
            if not policy or policy[4] != 1:
                raise ValueError("cloud_not_authorized")
            if policy[:2] != (model, host):
                raise ValueError("cloud_route_mismatch")
            if policy[3] >= policy[2]:
                raise ValueError("cloud_quota_exhausted")
            if db.execute("SELECT state FROM receipt WHERE op=?",(op,)).fetchone() != ("reserved",):
                raise ValueError("lost_receipt")
            if self._cloud_grant is not None:
                # Trusted mount supplies a fast read-only grant check; uncertain always means no.
                try:
                    allowed = self._cloud_grant() is True
                except Exception:
                    allowed = False
                if not allowed:
                    raise ValueError("cloud_not_authorized")
            db.execute("UPDATE cloud_policy SET used=used+1 WHERE k=1")
        # No refund on uncertain/failing providers, no true API request in tests.

    def __init__(self, server, receipt_db, *, owner_id, enabled=False, cloud_enabled=False,
                 cloud_grant=None, clock=time.time, qq_options=None, daily_cloud_budget=None):
        self._owner = _binding(owner_id)
        self._file = Path(receipt_db).absolute()
        self._server = server
        self._now = clock
        self._cloud_enabled = cloud_enabled is True
        self._cloud_grant = cloud_grant
        self._daily_cloud_budget = daily_cloud_budget
        if daily_cloud_budget is not None and self._cloud_enabled:
            raise ValueError("ambiguous_cloud_policy")
        opts = None
        if qq_options is not None:
            from .qq_intent import normalize_options
            opts = normalize_options(qq_options)
        self._qq_options = opts if opts and (opts["allow_voice"] or opts["sticker_ids"]) else None
        self._admission = Lock()
        self._stop = Event()
        if enabled is not True:
            self._stop.set()
        with closing(self._open()):
            pass

    def _open(self):
        info = self._file.lstat()
        if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
                or (os.name == "posix" and info.st_mode & 0o077)
                or getattr(info, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)):
            raise ValueError("invalid_receipt_store")
        db = sqlite3.connect(self._file.as_uri() + "?mode=rw", uri=True, timeout=3)
        try:
            db.execute("PRAGMA trusted_schema=OFF")
            db.execute("PRAGMA synchronous=FULL")
            if (db.execute("PRAGMA application_id").fetchone() != (_APP,)
                    or db.execute("PRAGMA user_version").fetchone() != (1,)
                    or db.execute("SELECT digest FROM owner WHERE k=1").fetchone() != (self._owner,)):
                raise ValueError("invalid_receipt_store")
            return db
        except BaseException:
            db.close()
            raise

    def disable(self):
        """Cancel in-flight generation and prevent new turns in this instance."""
        with self._admission:
            self._stop.set()

    def _reserve(self, op):
        with closing(self._open()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT state FROM receipt WHERE op=?", (op,)).fetchone()
            if row is not None:
                return "duplicate" if row[0] == "done" else "held"
            db.execute("INSERT INTO receipt VALUES(?, 'reserved')", (op,))
        return "new"

    def _mark(self, op, state):
        with closing(self._open()) as db, db:
            changed = db.execute("UPDATE receipt SET state=? WHERE op=? AND state='reserved'", (state, op))
            if changed.rowcount != 1:
                raise ValueError("lost_receipt")

    def _hold(self, op, code):
        try:
            self._mark(op, "held")
        except (ValueError, OSError, sqlite3.Error):
            pass  # 'reserved' is also non-retryable, including across restarts.
        return {"status": code}

    @staticmethod
    def _current(snap, op):
        mid = str(uuid5(NAMESPACE_URL, "amadeus:w6:" + op + ":assistant"))
        return next((m["text"] for m in reversed(snap["messages"])
                     if m["role"] == "assistant" and m["id"] == mid), None)

    def is_visible(self, op_id):
        """Check again immediately before sending; withdrawals forbid using a cached reply."""
        if self._stop.is_set() or type(op_id) is not str or len(op_id) != 36:
            return False
        try:
            with closing(self._open()) as db:
                if db.execute("SELECT state FROM receipt WHERE op=?", (op_id,)).fetchone() != ("done",):
                    return False
            text = self._current(self._server.replica.state(), op_id)
            ja, zh = context._split_bilingual_for_history(text, max_chars=2000)
            return bool(ja and zh) and not self._stop.is_set()
        except (ValueError, OSError, RuntimeError, sqlite3.Error):
            return False

    def handle(self, message_id, sender_id, text, timestamp, *, event_type="C2C_MESSAGE_CREATE", private=False,
               cloud_requested=False):
        """Return one committed reply, optionally with a bound local QQ hint; other statuses never authorize send."""
        if self._stop.is_set():
            return {"status": "disabled"}
        if (event_type != "C2C_MESSAGE_CREATE" or private is not False or not _platform_id(sender_id)
                or _binding(sender_id) != self._owner or not _platform_id(message_id)):
            return {"status": "ignored"}
        if type(cloud_requested) is not bool:
            return {"status": "invalid_event"}
        try:
            sent = _seconds(timestamp)
            words = _text(text, 2000, "text")
            if not _fresh(self._now(), sent):
                return {"status": "stale_event"}
        except (TypeError, OverflowError, OSError, ValueError):
            return {"status": "invalid_event"}
        op = _event_op(sender_id, message_id)
        try:
            admission = self._reserve(op)
        except (ValueError, OSError, sqlite3.Error):
            return {"status": "receipt_unavailable"}
        if admission != "new":
            return {"status": admission}
        try:
            s = self._server
            model = s.live_policy.text_model
            # Never create a worker/session authorized to impersonate the browser.
            with s.replica.lock:
                s.replica._vector()
                if s.store.compute_committed(op, s.store.compute_key(model, words)):
                    return self._hold(op, "held")
            if self._stop.is_set():
                return self._hold(op, "disabled")
            jobs = s.frozen_input_jobs
            if jobs is None or jobs is not s.live_text.input_jobs:
                return self._hold(op, "missing_frozen_context")
            job = str(uuid4())
            # Decide once before generation. No retry/fallback after a local/cloud request.
            daily = self._daily_cloud_budget
            force_cloud = daily is not None and (cloud_requested or qq_cloud_route_needed(s))
            use_cloud = cloud_requested or force_cloud
            if cloud_requested and daily is None and not self._cloud_enabled:
                return self._hold(op, "cloud_not_authorized")
            def daily_guard(m, h, p):
                if self._stop.is_set() or not _fresh(self._now(), sent) or self._cloud_grant is None or self._cloud_grant() is not True:
                    raise ValueError("cloud_not_authorized")
                if not cloud_requested and not qq_cloud_route_needed(s):
                    raise ValueError("cloud_not_authorized")
                daily.debit("reply:"+op, m, h, p)
            guard = daily_guard if force_cloud else ((lambda m,h,p: self._debit_cloud(op,sent,m,h,p)) if cloud_requested else None)
            media = _QQJobMedia(job, self._qq_options) if self._qq_options and not use_cloud else None
            extra = {"qq_job": media} if media is not None else {}
            if force_cloud:
                extra["qq_force_server_default"] = True
            answer = jobs.generate(job, model, words, self._stop,
                                   lambda m,p,c: s.live_text.generate(m,p,c,job=job,pc_only=not use_cloud,
                                                                      server_default_guard=guard, **extra))
            ja, zh = context._split_bilingual_for_history(answer, max_chars=2000)
            if not (ja and zh):
                return self._hold(op, "invalid_reply")
            with (getattr(s,"gate",None) or nullcontext()), self._admission:
                if self._stop.is_set() or not _fresh(self._now(), sent):
                    return self._hold(op, "cancelled")
                refs = jobs.take(job, model, words, answer)
                snap = s.replica.state("_computed_chat_with_sources",
                                       (model, {"op_id": op, "text": words}, answer, refs))
                if self._current(snap, op) != answer.strip():
                    return self._hold(op, "not_visible")
                s.live_meta.promote_job(job, op, answer)
                meta = s.live_meta.get_completed(op, answer) or {}
                self._mark(op, "done")
                finalize=getattr(s,"memory_flow_finalize",None)
                if callable(finalize):
                    try:finalize(job,op,words)
                    except Exception:pass
                reply = {"status": "reply", "op_id": op, "ja": ja, "zh": zh,
                         "face": context.parse_face(meta.get("face")), "motion": context.parse_motion(meta.get("motion"))}
                if media is not None:
                    action = media.take(job, answer)
                    if action is not None:
                        reply["qq"] = action
                return reply
        except Exception as err:
            code = str(err) if type(err) is ValueError else ""
            if code not in ("local_route_required", "pc_offline", "stale_input_sources", "cancelled",
                            "cloud_not_authorized", "cloud_route_mismatch", "cloud_quota_exhausted",
                            "cloud_request_already_spent", "cloud_clock_rollback", "cloud_budget_unavailable",
                            "memory_plan_stale", "persona_revision_conflict"):
                code = "held"
            return self._hold(op, code)
