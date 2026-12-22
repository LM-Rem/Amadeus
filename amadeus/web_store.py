"""Isolated single-user W1 store. No production archives, network or model credentials."""
import hashlib
import json
import re
import sqlite3
import unicodedata
from contextlib import closing
from datetime import date, timedelta
from pathlib import Path
from uuid import UUID, uuid4

from .persona import LANG
from .providers import Mock


_APP_ID = 0x414D5731  # AMW1; this database is not a desktop memory database.
_SCHEMA = 1
_TABLES = (
    "CREATE TABLE revision (singleton INTEGER PRIMARY KEY CHECK(singleton=1), value INTEGER NOT NULL)",
    "CREATE TABLE agenda (id TEXT PRIMARY KEY, title TEXT NOT NULL, date TEXT NOT NULL)",
    "CREATE INDEX agenda_order ON agenda(date, id)",
    "CREATE TABLE messages (seq INTEGER PRIMARY KEY, id TEXT NOT NULL UNIQUE, "
    "role TEXT NOT NULL CHECK(role IN ('user','assistant')), text TEXT NOT NULL)",
    "CREATE TABLE sources (message_id TEXT NOT NULL REFERENCES messages(id), "
    "agenda_id TEXT NOT NULL REFERENCES agenda(id), PRIMARY KEY(agenda_id,message_id))",
    "CREATE INDEX sources_message ON sources(message_id)",
    "CREATE TABLE operations (id TEXT PRIMARY KEY, digest BLOB NOT NULL)",
)
_TAG = "【离线模拟】"
_WITHDRAWN = _TAG + "原答复引用的日程已修改或撤回。请重新询问，以当前记录为准。"
_LIST_WORD = re.compile(r"(?:请|请问|帮我|给我|我想|能否|能不能|可以|看一?[下眼]|看看|查一?下|列出|显示|告诉我|说说|核对|一下|"
                   r"我|有|的|在|什么|哪些|几[项条个]?|哪[些几天]|多少|全部|所有|目前|现在|最近|接下来|还有|安排|日程|计划|行程|"
                   r"下一[项个]|下一个|一览|吗|呢|呀|是|日期|[，。！？?,.!\s])", re.I)
_RELATED = re.compile(r"日程|安排|行程|计划|下一项|下一个|几号|哪天|什么时候|哪一天|日期|几月几日|时间表")
_DAY = re.compile(r"(?<!\d)[0-9]{4}-[0-9]{2}-[0-9]{2}(?!\d)|今天|明天|后天|昨天")
_MUTATE = re.compile(r"(?:请|帮我|把|将|想要|想)?(?:删除|删掉|取消|改期|改到|改为|添加|新建|新增|创建|推迟|移动到)")
_ISO = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}\Z")


def _uuid(value, error):
    if type(value) is not str or len(value) != 36:
        raise ValueError(error)
    try:
        parsed = str(UUID(value))
    except ValueError:
        raise ValueError(error) from None
    if parsed != value.lower():
        raise ValueError(error)
    return parsed


def _text(value, limit, field, *, multiline=False):
    if type(value) is not str or not value.strip() or len(value) > limit:
        raise ValueError("invalid_" + field)
    if any(unicodedata.category(c) in ("Cc", "Cs") and not (multiline and c in "\n\r\t")
           for c in value):
        raise ValueError("invalid_" + field)
    return value.strip()


def _date(value):
    if type(value) is not str or not _ISO.fullmatch(value):
        raise ValueError("invalid_date")
    try:
        date.fromisoformat(value)
    except ValueError:
        raise ValueError("invalid_date") from None
    return value


def _request(action, payload):
    if action not in ("agenda", "chat", "delete"):
        raise ValueError("unknown_action")
    if type(payload) is not dict:
        raise ValueError("invalid_payload")
    required = {"op_id", "text"} if action == "chat" else (
        {"op_id", "id"} if action == "delete" else {"op_id", "title", "date"})
    allowed = required | ({"id"} if action == "agenda" else set())
    if payload.keys() - allowed or required - payload.keys():
        raise ValueError("invalid_payload")
    data = {}
    op_id = _uuid(payload["op_id"], "invalid_op_id")
    if "id" in payload:
        data["id"] = _uuid(payload["id"], "invalid_id")
    if action == "chat":
        data["text"] = _text(payload["text"], 2000, "text", multiline=True)
    elif action == "agenda":
        data["title"] = _text(payload["title"], 120, "title")
        data["date"] = _date(payload["date"])
    # Store no duplicate copy of titles, dates or chat text in the replay ledger.
    # Compare the submitted action/content, not the current value of its target.
    submitted = {k: v for k, v in payload.items() if k != "op_id"}
    digest = hashlib.sha256(json.dumps([action, submitted], ensure_ascii=True,
                                        sort_keys=True, separators=(",", ":")).encode("ascii")).digest()
    return op_id, data, digest


def _snapshot(db):
    return {
        "revision": db.execute("SELECT value FROM revision WHERE singleton=1").fetchone()[0],
        "messages": [dict(row) for row in db.execute("SELECT id,role,text FROM messages ORDER BY seq")],
        "agenda": [dict(row) for row in db.execute("SELECT id,title,date FROM agenda ORDER BY date,id")],
    }


def _list_query(text):
    # Recognize a small closed vocabulary without backtracking over a long
    # unrecognized user line. A bare date is a valid agenda filter.
    at = 0
    while at < len(text):
        token = _LIST_WORD.match(text, at)
        if token is None:
            return False
        at = token.end()
    return True


def _calendar_answer(items, revision, text):
    query = text.casefold()
    names = [r for r in items if r["title"].casefold() in query]
    day = _DAY.search(text)
    if not (names or _RELATED.search(text) or day):
        return None
    if _MUTATE.search(text):
        return _TAG + "聊天不会更改日程。请在日程面板中确认新增、编辑或删除。", ()
    matching = list(names or items)
    if day:
        word = day.group()
        if _ISO.fullmatch(word):
            try:
                chosen = date.fromisoformat(word)
            except ValueError:
                return _TAG + "这个日期无效，请使用 YYYY-MM-DD。", ()
        else:
            chosen = date.today() + timedelta(days={"今天":0, "明天":1, "后天":2, "昨天":-1}[word])
        matching = [r for r in matching if r["date"] == chosen.isoformat()]
    general = _list_query(_DAY.sub("", text))
    if not names and not general:
        return _TAG + "没有找到可核对的日程名称。可以问“我的日程有哪些”，或带上日程的完整标题。", ()
    if not names and ("下一项" in text or "下一个" in text or "接下来" in text):
        matching = [r for r in matching if r["date"] >= date.today().isoformat()]
        if "下一项" in text or "下一个" in text:
            matching = matching[:1]
    if not matching:
        return _TAG + "当前没有符合条件的日程。", ()
    shown = matching[:8]
    answer = _TAG + f"依据日程面板（修订 {revision}）：\n" + "\n".join(
        f"{r['date']} · {r['title']}" for r in shown)
    if len(matching) > len(shown):
        answer += f"\n仅列前 {len(shown)} 项，其他请查看日程面板。"
    # Only shown records are quoted. Do not retain a second copy of source content.
    return answer, tuple(row["id"] for row in shown)


def _calendar_reply(db, text):
    items = db.execute("SELECT id,title,date FROM agenda ORDER BY date,id").fetchall()
    revision = db.execute("SELECT value FROM revision WHERE singleton=1").fetchone()[0]
    return _calendar_answer(items, revision, text)


def _mock_answer(recent, text):
    # Preserve alternating role boundaries; user input never becomes a system prompt.
    turns = [{"role": "system", "content": LANG["zh"]},
             *({"role": row["role"], "content": row["text"]} for row in recent),
             {"role": "user", "content": text}]
    output = []
    mock = Mock(delay=0)
    mock.stream(mock.prepare(turns), output.append)
    return _TAG + "".join(output)


def _chat(db, text):
    result = _calendar_reply(db, text)
    if result is None:
        recent = db.execute("SELECT role,text FROM messages ORDER BY seq DESC LIMIT 4").fetchall()
        result = _mock_answer(reversed(recent), text), ()
    answer, sources = result
    response_id = str(uuid4())
    db.executemany("INSERT INTO messages(id,role,text) VALUES(?,?,?)",
                   [(str(uuid4()), "user", text), (response_id, "assistant", answer)])
    db.executemany("INSERT INTO sources(message_id,agenda_id) VALUES(?,?)",
                   [(response_id, source) for source in sources])


def _invalidate(db, agenda_id):
    # If any cited row changes, the whole old answer (possibly multi-source) is
    # withdrawn. Keep the transcript ordering and original user-authored question.
    db.execute("UPDATE messages SET text=? WHERE id IN "
               "(SELECT message_id FROM sources WHERE agenda_id=?)", (_WITHDRAWN, agenda_id))
    db.execute("DELETE FROM sources WHERE message_id IN "
               "(SELECT message_id FROM sources WHERE agenda_id=?)", (agenda_id,))


class WebStore:
    """Each request owns a short SQLite transaction; shared across server threads."""

    def __init__(self, db_path):
        if str(db_path) == ":memory:":
            raise ValueError("isolated_file_required")
        self.path = Path(db_path).absolute()
        with closing(self._open(create=True)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            app_id = db.execute("PRAGMA application_id").fetchone()[0]
            if app_id == _APP_ID:
                self._check_schema(db)
            else:
                if app_id or db.execute("PRAGMA user_version").fetchone()[0] or db.execute(
                        "SELECT 1 FROM sqlite_schema LIMIT 1").fetchone():
                    raise ValueError("not_web_database")
                for sql in _TABLES:
                    db.execute(sql)
                db.execute("INSERT INTO revision VALUES(1,0)")
                db.execute(f"PRAGMA application_id={_APP_ID}")
                db.execute(f"PRAGMA user_version={_SCHEMA}")

    @staticmethod
    def _check_schema(db):
        if db.execute("PRAGMA application_id").fetchone()[0] != _APP_ID:
            raise ValueError("not_web_database")
        if db.execute("PRAGMA user_version").fetchone()[0] != _SCHEMA:
            raise ValueError("unsupported_web_schema")

    def _open(self, *, create=False):
        # Never silently recreate a removed or replaced database during a request.
        mode = "rwc" if create else "rw"
        db = sqlite3.connect(self.path.as_uri() + "?mode=" + mode, uri=True, timeout=8)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("PRAGMA secure_delete=ON")
        return db

    def state(self):
        with closing(self._open()) as db, db:
            db.execute("BEGIN")
            self._check_schema(db)
            return _snapshot(db)

    def apply(self, action, payload):
        op_id, data, digest = _request(action, payload)
        with closing(self._open()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            self._check_schema(db)
            receipt = db.execute("SELECT digest FROM operations WHERE id=?", (op_id,)).fetchone()
            if receipt:
                if receipt[0] != digest:
                    raise FileExistsError("op_conflict")
                return _snapshot(db)

            changed = True
            if action == "chat":
                _chat(db, data["text"])
            elif "id" not in data:
                db.execute("INSERT INTO agenda(id,title,date) VALUES(?,?,?)",
                           (str(uuid4()), data["title"], data["date"]))
            else:
                row = db.execute("SELECT title,date FROM agenda WHERE id=?", (data["id"],)).fetchone()
                if row is None:
                    raise KeyError("not_found")
                changed = action == "delete" or (row["title"], row["date"]) != (data["title"], data["date"])
                if changed:
                    _invalidate(db, data["id"])
                    if action == "delete":
                        db.execute("DELETE FROM agenda WHERE id=?", (data["id"],))
                    else:
                        db.execute("UPDATE agenda SET title=?,date=? WHERE id=?",
                                   (data["title"], data["date"], data["id"]))
            db.execute("INSERT INTO operations VALUES(?,?)", (op_id, digest))
            if changed:
                db.execute("UPDATE revision SET value=value+1 WHERE singleton=1")
            return _snapshot(db)
