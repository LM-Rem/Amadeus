"""Opt-in, foreground-only agenda follow-ups for a single-user live Web node.

The agenda remains authoritative. Only source identifiers and a delivery date can
reach the suppression file; no private turns, role prompts or card bodies do.
"""
from __future__ import annotations

from contextlib import suppress
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
import json
import os
from pathlib import Path
import secrets
import stat
import tempfile
from threading import RLock
import time
from uuid import UUID

from .web_live_context import _verify_and_read


STATE_NAME = "live_proactive117.json"
_TZ = timezone(timedelta(hours=8))
_TTL = 15 * 60
_MAX_MARKS = 1000
_LIMIT = 24
_KEYS = {"v", "last_day", "paused", "dismissed"}
# Scope to current winners FIRST. Filtering by date before ranking would revive an old date.
_ACTIVE = """
 WITH ranked AS (
   SELECT id, op_id, node, modified_ms, body, 
          row_number() OVER (PARTITION BY id ORDER BY modified_ms DESC,counter DESC,node DESC,op_id DESC) AS n
     FROM events e WHERE action='agenda' AND held=0 AND body IS NOT NULL
       AND NOT EXISTS (SELECT 1 FROM tombstones t WHERE t.id=e.id)
 )
 SELECT id,op_id,node,modified_ms,json_extract(body,'$.title') AS title,
        json_extract(body,'$.date') AS current_date
 FROM ranked WHERE n=1
"""
_ORIGIN = """SELECT json_extract(body,'$.date') FROM events e WHERE id=? AND op_id=?
  AND action='agenda' AND held=0 AND body IS NOT NULL
  ORDER BY modified_ms DESC,counter DESC,node DESC,op_id DESC LIMIT 1"""


def _uuid(text):
    try:
        return isinstance(text, str) and str(UUID(text)) == text
    except (ValueError, AttributeError):
        return False


def _fresh():
    return {"v": 1, "last_day": "", "paused": [], "dismissed": {}}


def _validate(value):
    if type(value) is not dict or value.keys() != _KEYS or type(value["v"]) is not int or value["v"] != 1:
        raise ValueError
    day, paused, dismissed = value["last_day"], value["paused"], value["dismissed"]
    if type(day) is not str or (day and date.fromisoformat(day).isoformat() != day):
        raise ValueError
    if (type(paused) is not list or len(paused) > _MAX_MARKS or not all(_uuid(i) for i in paused)
            or len(set(paused)) != len(paused) or type(dismissed) is not dict or len(dismissed) > _MAX_MARKS
            or not all(_uuid(i) and _uuid(op) for i, op in dismissed.items())):
        raise ValueError


@dataclass(frozen=True)
class _Card:
    token: str
    id: str
    op_id: str
    day: str
    deadline: float


class LiveProactive:
    """Single-service owner; no threads, timers, outgoing requests or auto-enabled state."""

    def __init__(self, pair, state_dir, *, now_fn=None, clock=time.monotonic):
        self.pair = pair
        self._path = Path(state_dir) / STATE_NAME
        self._now = now_fn or (lambda: datetime.now(_TZ))
        self._clock = clock
        self._sessions = {}  # session id -> eligible, or pointer to the single live claim
        self._lock = RLock()

    def drop_session(self, owner):
        with self._lock:
            self._sessions.pop(owner, None)

    def sweep(self, alive_owners):
        alive = set(alive_owners)
        with self._lock:
            for owner in self._sessions.keys() - alive:
                del self._sessions[owner]

    def _load(self):
        try:
            try:
                info = self._path.lstat()
            except FileNotFoundError:
                return _fresh()
            if not stat.S_ISREG(info.st_mode) or info.st_size > 140_000:
                raise ValueError
            if os.name == "posix" and (stat.S_IMODE(info.st_mode) & 0o077):
                raise ValueError
            value = json.loads(self._path.read_text(encoding="utf-8"))
            _validate(value)
            return value
        except (OSError, ValueError, UnicodeError):
            raise ValueError("state_unavailable") from None

    def _save(self, state):
        temp = None
        try:
            _validate(state)
            with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=self._path.parent,
                                             prefix=".proactive117-", delete=False) as handle:
                temp = Path(handle.name)
                json.dump(state, handle, ensure_ascii=True, separators=(",", ":"))
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temp, self._path)
            temp = None
            if os.name == "posix":
                fd = os.open(self._path.parent, os.O_RDONLY)
                try:
                    os.fsync(fd)
                finally:
                    os.close(fd)
        except (OSError, ValueError):
            raise ValueError("state_unavailable") from None
        finally:
            if temp is not None:
                with suppress(OSError):
                    temp.unlink()

    @staticmethod
    def _out(enabled, reason, *, card=None, entries=None):
        return {"enabled": enabled, "reason": reason, "card": card, "entries": entries or []}

    @staticmethod
    def _item(db, row, kind):
        origin = db.execute(_ORIGIN, (row["id"], row["id"])).fetchone()
        return {"id": row["id"], "op_id": row["op_id"], "title": row["title"],
                "original_date": origin[0] if origin else row["current_date"],
                "current_date": row["current_date"], "kind": kind}

    def handle(self, owner, data):
        if (type(owner) is not str or not owner or type(data) is not dict or type(data.get("action")) is not str
                or data.get("mode") not in ("normal", "private")):
            raise ValueError("invalid_payload")
        action = data["action"]
        if action not in ("status", "enable", "disable", "next", "diary", "pause", "dismiss", "paused", "resume"):
            raise ValueError("invalid_payload")
        keys = {"action", "mode"} | ({"card"} if action in ("pause", "dismiss") else {"id", "op_id"} if action == "resume" else set())
        if (data.keys() != keys or ("card" in keys and (type(data["card"]) is not str or not data["card"].isascii() or len(data["card"]) > 96))
                or ("id" in keys and not all(_uuid(data[k]) for k in ("id", "op_id")))):
            raise ValueError("invalid_payload")
        with self._lock:
            if data["mode"] == "private" or action == "disable":
                self.drop_session(owner)
                return self._out(False, "private" if data["mode"] == "private" else "off")
            if action == "enable":
                self._sessions.setdefault(owner, None)
                return self._out(True, "ready")
            enabled = owner in self._sessions
            if action == "status":
                return self._out(enabled, "ready" if enabled else "off")
            # Diary is a manual read, independent of permission for offering suggestions.
            if not enabled and action != "diary":
                if action == "next":
                    return self._out(False, "off")
                raise ValueError("not_enabled")
            now = self._now().astimezone(_TZ)
            return _verify_and_read(self.pair, lambda db, _: self._run(db, owner, data, now, enabled))

    def _run(self, db, owner, data, now, enabled):
        today = now.date()
        day = today.isoformat()
        action = data["action"]
        if action == "diary":
            start = now.replace(hour=0, minute=0, second=0, microsecond=0)
            rows = db.execute(_ACTIVE + " AND modified_ms>=? AND modified_ms<? AND modified_ms<=?"
                              " ORDER BY modified_ms DESC,id LIMIT ?", (
                int(start.timestamp()*1000), int((start+timedelta(days=1)).timestamp()*1000),
                int(now.timestamp()*1000), _LIMIT))
            return self._out(enabled, "diary", entries=[self._item(db, row, "created" if row["op_id"] == row["id"] else "revised")
                                                       for row in rows])
        state = self._load()
        # No user titles, summaries or snapshots stored. Withdrawn sources and obsolete
        # dismissals are forgotten on the next ordinary inquiry, never on a private query.
        marks = set(state["paused"]) | set(state["dismissed"])
        if marks:
            versions = {}
            keys = list(marks)
            for i in range(0, len(keys), 200):
                batch = keys[i:i+200]
                rows = db.execute(_ACTIVE + " AND id IN (" + ",".join("?" * len(batch)) + ")", batch)
                versions.update((row["id"], row["op_id"]) for row in rows)
            pruned = dict(state, paused=sorted(set(state["paused"]) & versions.keys()),
                          dismissed={k:v for k,v in state["dismissed"].items() if versions.get(k) == v})
            if pruned != state:
                self._save(pruned)
                state = pruned
        if action == "paused":
            result = [self._item(db, row, "paused") for row in db.execute(_ACTIVE + " ORDER BY json_extract(body,'$.date'),id")
                      if row["id"] in state["paused"]]
            return self._out(True, "paused_list", entries=result)
        if action == "resume":
            row = db.execute(_ACTIVE + " AND id=? AND op_id=?", (data["id"], data["op_id"])).fetchone()
            if row is None or row["id"] not in state["paused"]:
                raise ValueError("stale_card")
            state["paused"].remove(row["id"])
            self._save(state)
            return self._out(True, "resumed")
        current = self._sessions[owner]
        now_mono = self._clock()
        tomorrow = (today + timedelta(days=1)).isoformat()
        quiet = not 8 <= now.hour < 22
        def eligible(row):
            return row and row["id"] not in state["paused"] and state["dismissed"].get(row["id"]) != row["op_id"]
        if current is not None:
            row = db.execute(_ACTIVE + " AND id=? AND op_id=? AND json_extract(body,'$.date') IN (?,?)", (current.id,current.op_id,day,tomorrow)).fetchone()
            if not eligible(row) or quiet or day != current.day or now_mono >= current.deadline:
                self._sessions[owner] = current = None
        if action in ("pause", "dismiss"):
            if current is None or not secrets.compare_digest(current.token, data["card"]):
                raise ValueError("stale_card")
            if action == "pause":
                state["paused"] = sorted(set(state["paused"]) | {current.id})
            else:
                state["dismissed"][current.id] = current.op_id
            self._save(state)
            self._sessions[owner] = None
            return self._out(True, "paused" if action == "pause" else "dismissed")
        if quiet:
            return self._out(True, "quiet")
        if current is None:
            if day <= state["last_day"]:
                return self._out(True, "daily_limit")
            rows = db.execute(_ACTIVE + " AND json_extract(body,'$.date') IN (?,?)"
                              " ORDER BY json_extract(body,'$.date'),id", (day,tomorrow))
            row = next((r for r in rows if eligible(r)), None)
            if row is None:
                return self._out(True, "none")
            self._save(dict(state, last_day=day))  # persist before returning any card
            current = _Card(secrets.token_urlsafe(18), row["id"], row["op_id"], day, now_mono + _TTL)
            self._sessions[owner] = current
        out = self._item(db, row, "agenda")
        out.update(token=current.token, expires=min(int((now+timedelta(seconds=current.deadline-now_mono)).timestamp()),
                                                  int(now.replace(hour=22, minute=0, second=0, microsecond=0).timestamp())))
        return self._out(True, "card", card=out)
