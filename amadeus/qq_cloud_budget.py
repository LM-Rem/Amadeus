"""Local pre-dispatch budget for an owner's optionally enabled QQ cloud text route.

Operator initialization only. A durable debit is required before any model request (including
proactive decisions). Never refund uncertain results, retry with a fresh key, or use an older
copy of this file to resume service. SQLite persists only a stable request digest and local day.
"""
from contextlib import closing, contextmanager
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import math
import os
from pathlib import Path
import re
import sqlite3
import stat
import time

_APP = 0x51514231
_TZ = timezone(timedelta(hours=8))
_ENDPOINT = "/compatible-mode/v1/chat/completions"
_SUFFIX = ".cn-beijing.maas.aliyuncs.com"
_MODELS = frozenset(("qwen-flash", "qwen3.8-flash"))
_WORKSPACE = re.compile(r"(?:llm|ws)-[a-z0-9]+(?:-[a-z0-9]+)*\Z", re.ASCII)
_REQUEST = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9._:-]{0,191}\Z", re.ASCII)
MAX_CAP = 16


def _owner_digest(value):
    if (type(value) is not str or not 1 <= len(value) <= 512 or not value.isascii()
            or any(not 33 <= ord(ch) <= 126 for ch in value)):
        raise ValueError("invalid_owner")
    return sha256(b"amadeus:qq-owner:v1:" + value.encode("ascii")).digest()


def _valid_route(model, host, path):
    return (type(model) is str and model in _MODELS and type(host) is str and host.endswith(_SUFFIX)
            and 1 <= len(host) - len(_SUFFIX) <= 63 and _WORKSPACE.fullmatch(host[:-len(_SUFFIX)])
            and type(path) is str and path == _ENDPOINT)


def _private_path(path, directory):
    st = path.lstat()
    kind_ok = stat.S_ISDIR(st.st_mode) if directory else stat.S_ISREG(st.st_mode) and st.st_nlink == 1
    if (not kind_ok or path.resolve(strict=True) != path or (os.name == "posix" and st.st_mode & 0o077)
            or getattr(st, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)):
        raise ValueError("cloud_budget_unavailable")


def _connect(path):
    _private_path(path.parent, True)
    _private_path(path, False)
    db = sqlite3.connect(path.as_uri() + "?mode=rw", uri=True, timeout=5, isolation_level=None)
    try:
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("PRAGMA synchronous=FULL")
        return db
    except BaseException:
        db.close()
        raise


def _clock_day(clock):
    try:
        v = clock()
        if type(v) not in (int, float) or not math.isfinite(v):
            raise ValueError
        return datetime.fromtimestamp(v, _TZ).date().isoformat()
    except (TypeError, ValueError, OSError, OverflowError):
        raise ValueError("cloud_clock_invalid") from None


class DailyQQCloudBudget:
    """One owner, one operator-approved model route, one shared quota across QQ uses."""

    @classmethod
    def initialize(cls, path, owner_id, model, workspace, cap=MAX_CAP):
        digest = _owner_digest(owner_id)
        if (type(workspace) is not str or len(workspace) > 63 or not _WORKSPACE.fullmatch(workspace)
                or not _valid_route(model, workspace + _SUFFIX, _ENDPOINT)
                or type(cap) is not int or not 1 <= cap <= MAX_CAP):
            raise ValueError("invalid_cloud_authorization")
        target = Path(path).absolute()
        try:
            _private_path(target.parent, True)
            # Never truncate, replace, amend an existing grant or fabricate missing state.
            os.close(os.open(target, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
            with closing(_connect(target)) as db, db:
                db.execute("BEGIN IMMEDIATE")
                db.execute("PRAGMA application_id=" + str(_APP))
                db.execute("PRAGMA user_version=1")
                db.execute("""CREATE TABLE policy(
                    k INTEGER PRIMARY KEY CHECK(k=1), owner BLOB NOT NULL, model TEXT NOT NULL,
                    host TEXT NOT NULL, endpoint TEXT NOT NULL,
                    cap INTEGER NOT NULL CHECK(cap BETWEEN 1 AND 16),
                    live INTEGER NOT NULL CHECK(live IN(0,1)))""")
                db.execute("INSERT INTO policy VALUES(1,?,?,?,?,?,1)",
                           (digest, model, workspace + _SUFFIX, _ENDPOINT, cap))
                db.execute("""CREATE TABLE spent(
                    id BLOB PRIMARY KEY CHECK(length(id)=32), day TEXT NOT NULL,
                    slot INTEGER NOT NULL CHECK(slot BETWEEN 1 AND 16), UNIQUE(day,slot))
                    WITHOUT ROWID""")
        except FileExistsError:
            raise ValueError("cloud_budget_exists") from None
        except (sqlite3.Error, OSError, RuntimeError):
            raise ValueError("cloud_budget_unavailable") from None

    def __init__(self, path, owner_id, clock=time.time):
        self._path = Path(path).absolute()
        self._owner = _owner_digest(owner_id)
        self._clock = clock
        with self._tx():
            pass

    @contextmanager
    def _tx(self, *, write=False):
        try:
            with closing(_connect(self._path)) as db, db:
                db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
                if (db.execute("PRAGMA application_id").fetchone() != (_APP,)
                        or db.execute("PRAGMA user_version").fetchone() != (1,)):
                    raise ValueError("cloud_budget_unavailable")
                row = db.execute("SELECT owner, model, host, endpoint, cap, live FROM policy WHERE k=1").fetchone()
                if (not row or row[0] != self._owner or not _valid_route(*row[1:4])
                        or type(row[4]) is not int or not 1 <= row[4] <= MAX_CAP or row[5] not in (0, 1)):
                    raise ValueError("cloud_budget_unavailable")
                yield db, row
        except (sqlite3.Error, OSError, RuntimeError):
            raise ValueError("cloud_budget_unavailable") from None

    def _usage(self, db):
        today = _clock_day(self._clock)
        latest = db.execute("SELECT MAX(day) FROM spent").fetchone()[0]
        used = db.execute("SELECT COUNT(*) FROM spent WHERE day=?", (today,)).fetchone()[0]
        return today, used, latest is not None and latest > today

    def debit(self, request_id, model, host, path):
        """Reserve exactly once before dispatch. On any exception, do NOT contact the provider."""
        if type(request_id) is not str or not _REQUEST.fullmatch(request_id):
            raise ValueError("invalid_cloud_request")
        if not _valid_route(model, host, path):
            raise ValueError("cloud_route_mismatch")
        digest = sha256(b"amadeus:qq-cloud-request:v1:" + request_id.encode("ascii")).digest()
        with self._tx(write=True) as (db, rule):
            if not rule[5]:
                raise ValueError("cloud_not_authorized")
            if (model, host, path) != rule[1:4]:
                raise ValueError("cloud_route_mismatch")
            if db.execute("SELECT 1 FROM spent WHERE id=?", (digest,)).fetchone():
                raise ValueError("cloud_request_already_spent")
            day, used, backwards = self._usage(db)
            if backwards:
                raise ValueError("cloud_clock_rollback")
            if used >= rule[4]:
                raise ValueError("cloud_quota_exhausted")
            db.execute("INSERT INTO spent VALUES(?,?,?)", (digest, day, used + 1))
        # The transaction is committed and the connection is closed before control returns.

    def status(self):
        with self._tx() as (db, rule):
            day, used, backwards = self._usage(db)
            enabled = bool(rule[5]) and not backwards
            return {"enabled": enabled, "cap": rule[4], "used": used,
                    "remaining": max(0, rule[4] - used) if enabled else 0,
                    "day": day, "model": rule[1], "host": rule[2], "path": rule[3]}

    def revoke(self):
        """Permanent for this grant. Does not clear spent requests or refund any slot."""
        with self._tx(write=True) as (db, rule):
            db.execute("UPDATE policy SET live=0 WHERE k=1")
