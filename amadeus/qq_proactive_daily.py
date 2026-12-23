"""Explicit ordinary-turn QQ follow-ups; no transcript inference, sidecar, network or timer."""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from hashlib import sha256
import json
import re
import time

from .qq_proactive import Candidate, P8AgendaSources, Policy
from .web_live_context import _CHAT_VISIBLE, _CURRENT_AGENDA, _verify_and_read
from .web_replica import _SCHEMA as _AMF1_SCHEMA


# A whole *user* message must use the dedicated syntax. An assistant reply, quotation,
# passive mention or private draft is never a grant. The label is a key, not a topic query.
_TYPES = {"经历": "experience", "兴趣": "interest", "约定": "commitment"}
_LABEL = re.compile(r"[A-Za-z0-9_\-\u3400-\u9fff]{1,24}\Z")
_DAY = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}\Z")
_PREFIX = "QQ跟进｜"
_STOP = "QQ取消跟进｜"
_LIMIT = 512


def _declaration(text):
    parts = text.split("｜")
    if len(parts) == 2 and parts[0] == "QQ取消跟进" and _LABEL.fullmatch(parts[1]):
        return parts[1], None
    if len(parts) < 3 or parts[0] != "QQ跟进" or not _LABEL.fullmatch(parts[2]):
        return None
    label = parts[2]
    # A newer command for the same label that is incomplete, unsafe or no longer
    # supported suppresses its predecessor rather than accidentally sending it.
    if len(parts) != 5 or parts[1] not in _TYPES or not _DAY.fullmatch(parts[3]):
        return label, None
    try:
        due = date.fromisoformat(parts[3])
    except ValueError:
        return label, None
    note = parts[4]
    if (not 2 <= len(note) <= 96 or not note.isprintable() or note.strip() != note
            or any(c in note for c in "@<>[]") or "://" in note or "www." in note.lower()):
        return label, None
    return label, (_TYPES[parts[1]], due, note)


def _current_refs(db, refs, memo):
    for target, node, op in refs:
        if target not in memo:
            row = db.execute(_CURRENT_AGENDA, (target,)).fetchone()
            memo[target] = (row["node"], row["op_id"]) if row is not None else None
        if memo[target] != (node, op):
            return False
    return True


class QQDailySources:
    """Drop-in P8AgendaSources plus optional normal-turn follow-ups, default OFF.

    Example normal owner message: QQ跟进｜兴趣｜试听对比｜2026-12-25｜比较两版的尾音
    Replacement uses exactly the same label; QQ取消跟进｜试听对比 cancels it.
    No grants are read from model answers or inferred from ordinary conversation.
    Same-day dispatch only, within 0–7 local calendar days of declaration; the
    owner/platform/quiet/activity/model/one-per-revision gates remain in the outbox.
    The caller must supply the live ordinary pair and recheck its own dynamic grants.
    """
    def __init__(self, live_proactive, *, memory_enabled=False, clock=time.time, policy=Policy()):
        if type(memory_enabled) is not bool:
            raise ValueError("invalid_qq_memory_opt_in")
        self.agenda = P8AgendaSources(live_proactive, clock=clock, policy=policy)
        self.memory_enabled = memory_enabled
        self.clock, self.policy = clock, policy

    def _memory(self, source_id=None):
        if not self.memory_enabled:
            return []
        now = int(self.clock())
        tz = timezone(timedelta(minutes=self.policy.utc_offset_minutes))
        local = datetime.fromtimestamp(now, tz)
        midnight = local.replace(hour=0, minute=0, second=0, microsecond=0)
        start = int((midnight - timedelta(days=7)).timestamp()) * 1000
        end = int((midnight + timedelta(days=1)).timestamp())
        pair = self.agenda.live.pair

        def read(db, meta):
            from .web_provider_service import APP as ordinary_db
            if (db.execute("PRAGMA application_id").fetchone()[0] != ordinary_db
                    or db.execute("PRAGMA user_version").fetchone()[0] != _AMF1_SCHEMA):
                return []  # unsupported migration/provenance: no inferred compatibility
            # Bound SQLite work by ordinary ledger clock index. Read only matching USER
            # declarations into Python; do not project even their assistant response.
            # If busy, older declarations may be missed, never examined without limit.
            sql = """WITH recent AS MATERIALIZED (
                SELECT rowid n FROM events WHERE action='chat' AND held=0 AND modified_ms>=?
                ORDER BY modified_ms DESC,counter DESC,node DESC,op_id DESC LIMIT ?
            ) SELECT e.node,e.op_id,e.modified_ms,json_extract(e.body,'$.text') AS prompt,
               json_extract(e.body,'$.sources') AS refs,
               json_extract(e.body,'$.withdrawn') AS revoked,
               (json_type(e.body,'$.answer')='text') AS has_answer
               FROM recent JOIN events e ON e.rowid=recent.n WHERE """ + _CHAT_VISIBLE + """
                 AND (substr(json_extract(e.body,'$.text'),1,?)=? OR
                      substr(json_extract(e.body,'$.text'),1,?)=?)
               ORDER BY e.modified_ms DESC,e.counter DESC,e.node DESC,e.op_id DESC"""
            seen, memo, output = set(), {}, []
            for row in db.execute(sql, (start, _LIMIT, len(_PREFIX), _PREFIX, len(_STOP), _STOP)):
                parsed = _declaration(row["prompt"])
                if parsed is None:
                    continue
                label, details = parsed
                if label in seen:
                    continue
                seen.add(label)  # even invalid, cancelled, future or stale wins over old
                key = sha256((meta["identity"] + ":" + label).encode("utf-8")).hexdigest()
                if details is None or (source_id is not None and source_id != key):
                    continue
                kind, due, note = details
                created = datetime.fromtimestamp(row["modified_ms"] / 1000, tz).date()
                if (due != local.date() or not 0 <= (due - created).days <= 7
                        or row["modified_ms"] >= (now+1)*1000 or not row["has_answer"]
                        or json.loads(row["revoked"]) or not _current_refs(db,json.loads(row["refs"]),memo)):
                    continue
                # Only the explicitly approved follow-up, not surrounding text/answer.
                c = Candidate(kind, key, row["op_id"], end, "你约好今天跟进这件事：" + note)
                if c.eligible(now):
                    output.append(c)
                if len(output) >= 24:
                    break
            return output
        return _verify_and_read(pair, read)

    def candidates(self):
        return [*self.agenda.candidates(), *self._memory()]

    def resolve(self, kind, source_id):
        if kind == "agenda":
            return self.agenda.resolve(kind, source_id)
        if kind not in _TYPES.values() or type(source_id) is not str or not re.fullmatch("[0-9a-f]{64}", source_id):
            return None
        return next((c for c in self._memory(source_id) if c.kind == kind), None)
