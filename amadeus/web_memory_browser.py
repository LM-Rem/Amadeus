"""Local-only, session-scoped evidence UI mixin. No provider credentials, inference or transport."""
from contextlib import closing
from dataclasses import asdict
import hashlib
import hmac
import json
from pathlib import Path
import secrets
import stat
import time
from uuid import NAMESPACE_URL, uuid5
from weakref import WeakKeyDictionary

from . import web
from .web_memory_context import _selected, read_local_context
from .web_store import _text

_FILES = {
    "/memory": ("memory.html", "text/html; charset=utf-8"),
    "/memory.js": ("memory.js", "text/javascript; charset=utf-8"),
    "/memory.css": ("memory.css", "text/css; charset=utf-8"),
}
MEMORY_READ = frozenset((*_FILES, "/api/memory/revision"))
MEMORY_WRITE = frozenset("/api/memory/" + a for a in ("sources", "prepare", "preview", "clear"))
_TTL = 45
_COUNT = 40


def _peek(pair, *, sources=False):
    with pair.lock, closing(pair.store._open()) as db, db:
        if pair.done.is_set():
            raise web._Problem(409, "memory_unavailable")
        pair._vector()
        db.execute("PRAGMA query_only=ON")
        db.execute("BEGIN")
        meta = pair.store._check(db)
        ledger = pair.ledger.current
        if (meta["identity"] != ledger.identity or meta["head"] < max(ledger.confirmed, ledger.head_floor)
                or meta["received"] < ledger.in_floor):
            raise web._Problem(409, "memory_unavailable")
        result = {"revision": meta["revision"]}
        if not sources:
            return result
        # Bounded recent-event scan; duplicates and heavily revised subjects
        # may result in fewer choices. Do not advertise this as search of all history.
        order = " ORDER BY modified_ms DESC,counter DESC,node DESC,op_id DESC LIMIT 256"
        agenda, turns = {}, {}
        for r in db.execute("""SELECT id, json_extract(body,'$.title') AS title FROM events
                WHERE action='agenda' AND held=0 AND body IS NOT NULL
                AND NOT EXISTS (SELECT 1 FROM tombstones WHERE tombstones.id=events.id)""" + order):
            agenda.setdefault(r["id"], r["title"])
            if len(agenda) == _COUNT:
                break
        for r in db.execute("""SELECT op_id,substr(json_extract(body,'$.text'),1,48) AS excerpt FROM events
                WHERE action='chat' AND held=0""" + order):
            mid = str(uuid5(NAMESPACE_URL, "amadeus:w6:" + r["op_id"] + ":user"))
            turns.setdefault(mid, r["excerpt"])
            if len(turns) == _COUNT:
                break
        return {**result, "agenda": [{"id": k, "label": v} for k, v in agenda.items()],
                "messages": [{"id": k, "label": v} for k, v in turns.items()]}


def _scope(data):
    if set(data) != {"query", "agenda_ids", "message_ids", "revision"}:
        raise web._Problem(400, "invalid_selection")
    try:
        query = _text(data["query"], 256, "query")
        a, m = _selected(data["agenda_ids"], data["message_ids"])
        if not (a or m) or type(data["revision"]) is not int or not 0 <= data["revision"] < 2**63:
            raise ValueError()
    except (ValueError, TypeError):
        raise web._Problem(400, "invalid_selection") from None
    return (query, a, m, data["revision"])


def _digest(scope):
    return hashlib.sha256(json.dumps(scope, ensure_ascii=True, separators=(",", ":")).encode("ascii")).digest()


class MemoryBrowserMixin:
    def _memory_session(self, *, csrf=False):
        s = self.server
        if (getattr(s, "memory_sources", False) is not True or self.client_address[0] != "127.0.0.1"
                or any(self.headers.get_all(h) for h in ("Forwarded", "X-Forwarded-For", "X-Forwarded-Host",
                                                        "X-Forwarded-Proto"))):
            raise web._Problem(404, "not_found")
        s.prune(time.monotonic())
        _, session = self._session()
        if getattr(session, "private", False) is not False:
            raise web._Problem(403, "memory_unavailable")
        if csrf:
            values = self.headers.get_all("X-CSRF-Token", [])
            if (self.headers.get_all("Origin", []) != [s.origin] or len(values) != 1
                    or not web._TOKEN.fullmatch(values[0]) or not hmac.compare_digest(values[0], session.csrf)):
                raise web._Problem(403, "invalid_memory_confirmation")
        return session

    def _get(self):
        if self.path not in MEMORY_READ:
            return super()._get()
        with self.server.gate:
            session = self._memory_session()
            if self.path == "/api/memory/revision":
                out = {**_peek(self.server.replica), "device_id": session.id}
            else:
                filename, kind = _FILES[self.path]
                path = Path(web._ROOT) / filename
                try:
                    if path.resolve(strict=True) != path or not stat.S_ISREG(path.lstat().st_mode):
                        raise OSError()
                    with path.open("rb") as f:
                        raw = f.read(64 * 1024 + 1)
                except OSError:
                    raise web._Problem(404, "not_found") from None
                if len(raw) > 64 * 1024:
                    raise web._Problem(500, "memory_unavailable")
        if self.path == "/api/memory/revision":
            return self._json(200, out)
        return self._reply(200, raw, kind)

    def _post(self):
        if self.path not in MEMORY_WRITE:
            return super()._post()
        s = self.server
        with s.gate:
            self._memory_session(csrf=True)
        data = self._body(limit=4096)
        with s.gate:
            session = self._memory_session(csrf=True)
            if not hasattr(s, "_memory_grants"):
                s._memory_grants = WeakKeyDictionary()
            grants = s._memory_grants    # One ID+digest/expiry per live authenticated session. No source text.
            if self.path.endswith("/clear") or self.path.endswith("/sources"):
                if data:
                    raise web._Problem(400, "invalid_selection")
                grants.pop(session, None)
                out = ({"cleared": True} if self.path.endswith("/clear") else
                       {**_peek(s.replica, sources=True), "device_id": session.id})
            else:
                ticket = data.pop("ticket", None) if self.path.endswith("/preview") else None
                scope = _scope(data)
                digest = _digest(scope)
                if self.path.endswith("/prepare"):
                    if scope[-1] != _peek(s.replica)["revision"]:
                        raise web._Problem(409, "selection_changed")
                    value = secrets.token_urlsafe(24)
                    grants[session] = (value, digest, time.monotonic() + _TTL)
                    out = {"ticket": value, "expires_in": _TTL}
                else:
                    rec = grants.pop(session, None)
                    if (not rec or type(ticket) is not str or not ticket.isascii() or len(ticket) != 32
                            or rec[2] <= time.monotonic() or not hmac.compare_digest(rec[0], ticket)
                            or not hmac.compare_digest(rec[1], digest)):
                        raise web._Problem(403, "confirmation_required")
                    # The trusted ordinary runtime admits this one query and no other use.
                    ctx = read_local_context(s.replica, scope[0], agenda_ids=scope[1], message_ids=scope[2],
                                             allow_local=True, private=False)
                    if ctx.revision != scope[3]:
                        raise web._Problem(409, "selection_changed")
                    out = {"status": ctx.status, "revision": ctx.revision, "device_id": session.id,
                           "evidence": [asdict(hit) for hit in ctx.evidence]}
        self._json(200, out)
