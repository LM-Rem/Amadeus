"""Single-host, operator-provisioned request-count gate. No provider/network I/O."""
import argparse
from contextlib import closing
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import sqlite3

from .web_cloud_text import CloudTextBackend
from .web_cloud_tts import CloudTTSBackend

_ZONE = timezone(timedelta(hours=8))
_APP = 0x414D4231  # AMB1; distinct from application/replica/restore databases.
_MAX = 1_000_000


def _limits(daily, monthly):
    if (type(daily) is not int or type(monthly) is not int
            or not 1 <= daily <= monthly <= _MAX):
        raise ValueError("invalid_budget_limits")


def _location(path):
    if path is None:
        raise ValueError("invalid_budget_path")
    path = Path(path)
    if not path.is_absolute() or path.is_symlink() or not path.parent.is_dir():
        raise ValueError("invalid_budget_path")
    return path


class RequestBudget:
    """No auto-create/repair/reset. Use a private, durable local filesystem."""

    @classmethod
    def create(cls, path, *, daily, monthly):
        """One-time offline operator action; never opens an existing file to write."""
        _limits(daily, monthly)
        path = _location(path)
        try:
            fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            os.close(fd)
            with closing(cls._connect(path)) as db:
                db.execute("BEGIN IMMEDIATE")
                db.execute("PRAGMA application_id = %d" % _APP)
                db.execute("PRAGMA user_version = 1")
                db.execute("CREATE TABLE policy (id INTEGER PRIMARY KEY CHECK(id=1),"
                           " daily INTEGER NOT NULL, monthly INTEGER NOT NULL)")
                db.execute("INSERT INTO policy VALUES (1,?,?)", (daily, monthly))
                db.execute("CREATE TABLE usage (day TEXT PRIMARY KEY,"
                           " text_calls INTEGER NOT NULL CHECK(text_calls>=0),"
                           " tts_calls INTEGER NOT NULL CHECK(tts_calls>=0)) WITHOUT ROWID")
                db.commit()
        except (sqlite3.Error, OSError):
            # An interrupted initialisation leaves an unusable file, not fresh credit.
            raise ValueError("budget_create_failed") from None
        return cls(path)

    def __init__(self, path):
        self.path = _location(path)
        self.usage()  # Refuse wrong application ID, corrupt, uninitialised or missing ledger.

    @staticmethod
    def _connect(path):
        if path.is_symlink():
            raise ValueError("invalid_budget_path")
        db = sqlite3.connect(path.as_uri() + "?mode=rw", uri=True, isolation_level=None,
                             timeout=1.0)
        try:
            db.execute("PRAGMA trusted_schema=OFF")
            db.execute("PRAGMA synchronous=FULL")
            return db
        except BaseException:
            db.close()
            raise

    def _now(self):
        return datetime.now(_ZONE)

    def _run(self, kind=None):
        try:
            with closing(self._connect(self.path)) as db:
                db.execute("BEGIN" if kind is None else "BEGIN IMMEDIATE")
                if (db.execute("PRAGMA application_id").fetchone() != (_APP,) or
                        db.execute("PRAGMA user_version").fetchone() != (1,)):
                    raise ValueError("invalid_budget_ledger")
                policy = db.execute("SELECT daily,monthly FROM policy WHERE id=1").fetchone()
                if not policy:
                    raise ValueError("invalid_budget_ledger")
                daily, monthly = policy
                _limits(daily, monthly)
                # Sample after acquiring the transaction, not before waiting on another writer.
                day = self._now().astimezone(_ZONE).date().isoformat()
                latest = db.execute("SELECT max(day) FROM usage").fetchone()[0]
                if latest is not None and latest > day:
                    raise ValueError("budget_clock_rollback")
                day_text, day_tts, month_text, month_tts = db.execute(
                    "SELECT coalesce(sum(case when day=? then text_calls else 0 end),0),"
                    "coalesce(sum(case when day=? then tts_calls else 0 end),0),"
                    "coalesce(sum(text_calls),0),coalesce(sum(tts_calls),0) "
                    "FROM usage WHERE day>=? AND day<=?", (day, day, day[:7] + "-01", day)
                ).fetchone()
                counts = (day_text, day_tts, month_text, month_tts)
                if any(type(v) is not int or v < 0 for v in counts):
                    raise ValueError("invalid_budget_ledger")
                left = min(daily - day_text - day_tts, monthly - month_text - month_tts)
                if kind is None:
                    return {"unit": "reserved_attempts", "utc_offset": "+08:00", "day": day,
                            "daily_limit": daily, "monthly_limit": monthly,
                            "day_text": day_text, "day_tts": day_tts,
                            "month_text": month_text, "month_tts": month_tts,
                            "remaining": max(0, left)}
                if left <= 0:
                    raise ValueError("budget_exhausted")
                db.execute("INSERT INTO usage VALUES(?,?,?) ON CONFLICT(day) DO UPDATE SET "
                           "text_calls=text_calls+excluded.text_calls,tts_calls=tts_calls+excluded.tts_calls",
                           (day, int(kind == "text"), int(kind == "tts")))
                db.commit()  # Commit before handing control to the provider. Never refund.
        except (sqlite3.Error, OSError, OverflowError):
            raise ValueError("budget_unavailable") from None

    def usage(self):
        """Local operator status only; not a network probe or a billing statement."""
        return self._run()

    def reserve(self, kind):
        if kind not in ("text", "tts"):
            raise ValueError("invalid_budget_kind")
        self._run(kind)


class _Gated:
    def __init__(self, *, budget, **config):
        if not isinstance(budget, RequestBudget):
            raise ValueError("persistent_budget_required")
        self._budget = budget
        super().__init__(**config)


class TextBudgetGate(_Gated):
    def generate(self, model, prompt, cancel_event):
        if cancel_event.is_set():
            raise ValueError("cancelled")
        self._budget.reserve("text")
        return super().generate(model, prompt, cancel_event)


class SpeechBudgetGate(_Gated):
    def available(self):
        try:
            return super().available() and self._budget.usage()["remaining"] > 0
        except ValueError:
            return False

    def synthesize(self, ja, cancel_event):
        if cancel_event.is_set():
            raise ValueError("voice_cancelled")
        self._budget.reserve("tts")
        return super().synthesize(ja, cancel_event)


class BudgetedTextBackend(TextBudgetGate, CloudTextBackend):
    """Same API as the base + budget=. models() stays stable for in-flight jobs."""


class BudgetedTTSBackend(SpeechBudgetGate, CloudTTSBackend):
    """Per-utterance-segment admission; last audio still drains via existing ticket."""


class _TextDelegate(CloudTextBackend):
    def __init__(self, *, backend):
        self._inner = backend
        self.voice = backend.voice

    def models(self):
        return self._inner.models()

    def generate(self, model, prompt, cancel_event):
        return self._inner.generate(model, prompt, cancel_event)


class _SpeechDelegate(CloudTTSBackend):
    def __init__(self, *, backend):
        self._inner = backend

    def available(self):
        return self._inner.available()

    def synthesize(self, ja, cancel_event):
        return self._inner.synthesize(ja, cancel_event)


class _TextView(TextBudgetGate, _TextDelegate):
    def generate_for_job(self, job, model, prompt, cancel_event):
        tracked = getattr(self._inner, "generate_for_job", None)
        if not callable(tracked):
            return self.generate(model, prompt, cancel_event)
        if cancel_event.is_set():
            raise ValueError("cancelled")
        self._budget.reserve("text")
        return tracked(job, model, prompt, cancel_event)


class _SpeechView(SpeechBudgetGate, _SpeechDelegate):
    pass


def wrap_text_backend(backend, ledger):
    """Gate an existing instance, preserving its transport, slot and local cap."""
    if not isinstance(backend, CloudTextBackend) or isinstance(backend, _Gated):
        raise ValueError("invalid_budget_binding")
    return _TextView(backend=backend, budget=ledger)


def wrap_tts_backend(backend, ledger):
    """Preserve the configured provider subclass, including its audio mapping."""
    if not isinstance(backend, CloudTTSBackend) or isinstance(backend, _Gated):
        raise ValueError("invalid_budget_binding")
    return _SpeechView(backend=backend, budget=ledger)


def main(argv=None):
    p = argparse.ArgumentParser(description="本机请求次数账本。没有网络操作，不代表供应商金额上限。")
    commands = p.add_subparsers(dest="action", required=True)
    init = commands.add_parser("init", help="显式新建；拒绝覆盖文件")
    init.add_argument("--ledger", required=True)
    init.add_argument("--daily", type=int, required=True)
    init.add_argument("--monthly", type=int, required=True)
    commands.add_parser("status", help="只读当前 UTC+8 日/月计数").add_argument("--ledger", required=True)
    a = p.parse_args(argv)
    try:
        ledger = (RequestBudget.create(a.ledger, daily=a.daily, monthly=a.monthly)
                  if a.action == "init" else RequestBudget(a.ledger))
        print(json.dumps(ledger.usage(), ensure_ascii=False))
    except (OSError, ValueError):
        p.exit(2, "次数账本不可用。请检查独立绝对路径、初始化状态及日/月上限；不会自动重置。\n")


if __name__ == "__main__":
    main()
