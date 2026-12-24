"""Owner console helpers. The HTTP mount authenticates the session and validates CSRF first.

No raw SQL mutations, model invocations, direct store writes or free-form command endpoints.
"""
import json
from pathlib import Path

from . import web_live_context as context
from .web_store import _uuid, _text, _date

_ASSETS = {"/admin": ("admin.html", "text/html; charset=utf-8"),
           "/admin.css": ("admin.css", "text/css; charset=utf-8"),
           "/admin.js": ("admin.js", "text/javascript; charset=utf-8")}
ASSET_PATHS = frozenset(_ASSETS)
MEMORY_PATHS = frozenset(("/api/admin/status", "/api/admin/memory/query", "/api/admin/memory/source", "/api/admin/memory/agendas",
                          "/api/admin/memory/agenda/edit", "/api/admin/memory/agenda/delete"))


class AdminError(ValueError):
    def __init__(self, status, code):
        self.status = status
        self.code = code
        super().__init__(code)


def asset(path):
    if path not in _ASSETS:
        raise AdminError(404, "admin_not_found")
    name, mime = _ASSETS[path]
    module = Path(__file__).resolve().parent
    base = module / "admin_ui"
    if not base.is_dir():
        base = module.parent / "clients" / "admin_ui"
    try:
        return mime, (base / name).read_bytes()
    except OSError:
        raise AdminError(503, "admin_ui_unavailable") from None


def _ordinary(server):
    manager = getattr(server, "live_private", None)
    try:
        if manager is not None and manager.private_present() is False:
            return
    except Exception:
        pass
    raise AdminError(403, "private_mode")


def _keys(data, keys):
    if type(data) is not dict or set(data) != set(keys):
        raise AdminError(400, "invalid_payload")


def _revision(data):
    rev = data["revision"]
    if type(rev) is not int or not 0 <= rev <= 2**63 - 1:
        raise AdminError(400, "invalid_revision")
    return rev


def _source(pair, data):
    _keys(data, ("revision", "origin", "op_id"))
    rev = _revision(data)
    origin = data["origin"]
    if origin not in ("cloud", "pc"):
        raise AdminError(400, "invalid_origin")
    op = _uuid(data["op_id"], "invalid_op_id")
    def read(db, meta):
        if rev != meta["revision"]:
            raise AdminError(409, "stale_memory_cursor")
        row = db.execute("SELECT e.node,e.op_id,e.modified_ms,e.counter,e.body FROM events e WHERE "
                         + context._CHAT_VISIBLE + " AND e.node=? AND e.op_id=?", (origin,op)).fetchone()
        turn = context._live_turn(db, row, {}) if row is not None else None
        if turn is None:
            raise AdminError(404, "source_unavailable")
        original = json.loads(row["body"])
        return {k:turn[k] for k in ("origin","op_id","modified_ms","assistant_ja","assistant_zh")} | {
            "user_text":original["text"], "original_answer":original["answer"],
            "revision":rev, "sources":[{"agenda_id":aid,"origin":node,"op_id":version}
                                      for aid,node,version in turn["input_versions"]]}
    return context._verify_and_read(pair,read)


def _agenda_page(pair, data):
    """Enumerate every current item without exporting a full snapshot or scanning the whole history per page."""
    if type(data) is not dict or set(data) not in (set(), {"cursor"}):
        raise AdminError(400, "invalid_payload")
    cur = data.get("cursor")
    after, expect = "", None
    if "cursor" in data:
        _keys(cur, ("revision", "after"))
        expect = _revision(cur)
        after = _uuid(cur["after"], "invalid_id")
    def read(db, meta):
        rev = meta["revision"]
        if expect is not None and rev != expect:
            raise AdminError(409, "stale_memory_cursor")
        ids = [r["id"] for r in db.execute("""SELECT DISTINCT e.id FROM events e
                WHERE e.id>? AND e.action='agenda' AND e.held=0 AND e.body IS NOT NULL
                AND NOT EXISTS(SELECT 1 FROM tombstones t WHERE t.id=e.id)
                ORDER BY e.id LIMIT 13""", (after,))]
        items = []
        for aid in ids[:12]:
            v = db.execute(context._CURRENT_AGENDA,(aid,)).fetchone()
            if v is None:
                raise AdminError(409, "stale_agenda")
            body = json.loads(v["body"])
            timeline, truncated = context._timeline(db, aid)
            first = next((x for x in timeline if x["kind"]=="created"),None)
            links = []
            for row in context._chat_rows(db,context._QUERY_SCAN,source=aid):
                turn = context._live_turn(db,row,{aid:v["op_id"]})
                if turn:
                    links.append(context._public_turn(turn))
                    if len(links)>=context._LINK_LIMIT:
                        break
            items.append({"id":aid,"op_id":v["op_id"],"origin":v["node"],"modified_ms":v["modified_ms"],
                          "title":body["title"],"current_date":body["date"],"original_date":first["date"] if first else None,
                          "origin_recorded":first is not None,"timeline":timeline,"timeline_truncated":truncated,"linked_turns":links})
        return {"revision":rev, "agenda":items, "next_cursor":{"revision":rev,"after":ids[11]} if len(ids)>12 else None}
    return context._verify_and_read(pair,read)


def _agenda(pair, data, remove):
    keys = {"revision","id","expected_op","confirm","op_id"}
    _keys(data, keys if remove else keys | {"title","date"})
    rev = _revision(data)
    aid = _uuid(data["id"], "invalid_id")
    version = _uuid(data["expected_op"], "invalid_op_id")
    op = _uuid(data["op_id"], "invalid_op_id")
    if data["confirm"] != ("delete" if remove else "edit") or op in (aid, version):
        raise AdminError(400, "invalid_confirmation")
    payload = {"op_id":op, "id":aid}
    if not remove:
        payload.update(title=_text(data["title"],120,"title"),date=_date(data["date"]))
    def check(db, meta):
        if meta["revision"] != rev:
            raise AdminError(409,"stale_memory_cursor")
        cur = db.execute(context._CURRENT_AGENDA,(aid,)).fetchone()
        if cur is None or cur["op_id"] != version:
            raise AdminError(409,"stale_agenda")
        # Never reuse a command ID from another action (even if it happens to be from the other node).
        if db.execute("SELECT 1 FROM events WHERE op_id=? LIMIT 1",(op,)).fetchone():
            raise AdminError(409,"stale_agenda")
    with pair.lock:
        context._verify_and_read(pair,check)
        pair.state("delete" if remove else "agenda", payload)
    return {"ok":True,"id":aid,"op_id":op}


def dispatch_memory(server, path, data):
    """Authenticated + CSRF-validated POST adapter. Only exact endpoints and schemas are accepted."""
    if path not in MEMORY_PATHS:
        raise AdminError(404, "admin_not_found")
    _ordinary(server)
    if path == "/api/admin/status":
        _keys(data, ())
        return {"ready": True}
    pair = server.replica
    try:
        if path.endswith("/query"):
            if type(data) is not dict or set(data) not in ({"query"},{"query","cursor"}):
                raise AdminError(400, "invalid_payload")
            return context.query_memory_evidence(pair, data["query"], cursor=data.get("cursor"))
        if path.endswith("/agendas"):
            return _agenda_page(pair,data)
        if path.endswith("/source"):
            return _source(pair, data)
        return _agenda(pair, data, path.endswith("/delete"))
    except AdminError:
        raise
    except ValueError as e:
        if str(e) in ("stale_memory_cursor","stale_local_context","op_id_conflict"):
            raise AdminError(409,"stale_memory_cursor") from None
        raise AdminError(400,"invalid_payload") from None
