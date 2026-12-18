"""Local, single-user P1 session and spending ledger."""
from datetime import datetime, timedelta, timezone
from pathlib import Path
import sqlite3
from contextlib import closing, contextmanager
from uuid import uuid4
from .persona import compose, load_card, pair

BEIJING = timezone(timedelta(hours=8))
# Integer micro-CNY. Reserve the other planned costs even before cloud deployment.
TEXT_LIMIT = 35_000_000
HOLD = 50_000
MAX_BYTES = 12000


class Refused(Exception):
    pass


def month():
    return datetime.now(BEIJING).strftime("%Y-%m")


@contextmanager
def cli_store(path):
    """Hold a separate SQLite writer lock for the lifetime of one local CLI."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(str(path)+".lock.sqlite", timeout=0)) as guard:
        try:
            guard.execute("BEGIN IMMEDIATE")
        except sqlite3.OperationalError as exc:
            raise Refused("无法独占会话，请检查是否已有 Amadeus 终端运行。") from exc
        store = Store(path)
        with closing(store.db):
            with store.db:
                store.db.execute("UPDATE turns SET status='interrupted' WHERE status='pending'")
            yield store


class Store:
    def __init__(self, path):
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path, isolation_level="IMMEDIATE")
        self.db.executescript("""
            PRAGMA secure_delete=ON;
            CREATE TABLE IF NOT EXISTS turns(
              seq INTEGER PRIMARY KEY, id TEXT UNIQUE NOT NULL,
              provider TEXT NOT NULL, question TEXT NOT NULL,
              answer TEXT NOT NULL DEFAULT '', status TEXT NOT NULL DEFAULT 'pending');
            CREATE TABLE IF NOT EXISTS ledger(
              id TEXT PRIMARY KEY, period TEXT NOT NULL, amount INTEGER NOT NULL,
              pending INTEGER NOT NULL DEFAULT 1);
        """)
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            fields = {r[1] for r in self.db.execute("PRAGMA table_info(turns)")}
            if "card" not in fields:
                self.db.execute("ALTER TABLE turns ADD COLUMN card TEXT NOT NULL DEFAULT 'p1'")
            if "lang" not in fields:
                self.db.execute("ALTER TABLE turns ADD COLUMN lang TEXT NOT NULL DEFAULT 'zh'")
            self.db.execute("CREATE INDEX IF NOT EXISTS recent_turns ON turns(provider,seq)")

    def pending(self):
        return self.db.execute("SELECT id,period,amount FROM ledger WHERE pending=1").fetchall()

    def reconcile(self, key, micro):
        if type(micro) is not int or not 0 <= micro <= 10**12:
            raise Refused("请给出已核实的非负整数微元。")
        with self.db:
            changed = self.db.execute("""UPDATE ledger SET amount=?,pending=0
                WHERE id=? AND pending=1 AND NOT EXISTS
                (SELECT 1 FROM turns WHERE id=? AND status='pending')""",
                (micro, key, key)).rowcount
            if not changed:
                raise Refused("请求不存在、尚在进行或已核对。")

    def usage(self):
        return self.db.execute("""
            SELECT COALESCE(SUM(amount),0), COALESCE(SUM(pending),0)
            FROM ledger WHERE period=? OR pending=1""", (month(),)).fetchone()

    def begin(self, key, provider, question, card, lang):
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            if provider == "deepseek":
                if self.usage()[0] + HOLD > TEXT_LIMIT:
                    raise Refused("本月文字额度不足，未联网。")
                self.db.execute("INSERT INTO ledger(id,period,amount) VALUES(?,?,?)",
                                (key, month(), HOLD))
            self.db.execute("INSERT INTO turns(id,provider,question,card,lang) VALUES(?,?,?,?,?)",
                            (key, provider, question, card, lang))

    def finish(self, key, answer, status, cost):
        with self.db:
            updated = self.db.execute("""
              UPDATE turns SET answer=?,status=? WHERE id=? AND status='pending'
            """, (answer, status, key)).rowcount
            if updated and cost is not None:
                self.db.execute("UPDATE ledger SET amount=?,pending=0 WHERE id=?",
                                (cost, key))

    def recent(self, provider):
        return self.db.execute("""
            SELECT question,answer,status FROM turns WHERE provider=?
            ORDER BY seq DESC LIMIT 12""", (provider,)).fetchall()[::-1]

    def clear(self, provider):
        with self.db:
            self.db.execute("DELETE FROM turns WHERE provider=?", (provider,))


class Chat:
    def __init__(self, store, provider, lang="zh"):
        self.store = store
        self.provider = provider
        self.private = None
        self.lang = lang
        self.card = load_card()

    def toggle_private(self):
        self.private = [] if self.private is None else None

    def history(self):
        if self.private is not None:
            return self.private[-12:]
        return self.store.recent(self.provider.name)

    def send(self, question, emit):
        if not question.strip() or len(question.encode()) > MAX_BYTES:
            raise Refused("请输入非空文本，单条上限 12000 个 UTF-8 字节。")
        ephemeral = self.private is not None
        provider = self.provider
        if ephemeral and provider.name != "mock":
            raise Refused("私密会话只支持本地模拟。")
        messages = [{"role": "user", "content": question}]
        size = len(question.encode())
        for q, a, status in reversed(self.history()):
            if status != "done":
                continue
            size += len(q.encode()) + len(a.encode())
            if size > MAX_BYTES:
                break
            messages[:0] = [{"role": "user", "content": q},
                            {"role": "assistant", "content": a}]
        prompt = compose(self.card, self.lang, question, len(messages) > 1)
        messages.insert(0, {"role": "system", "content": prompt})
        request = provider.prepare(messages)
        key = uuid4().hex
        if not ephemeral:
            self.store.begin(key, provider.name, question, self.card["version"], self.lang)
        parts, status, cost = [], "failed", None
        try:
            def deliver(piece):
                # Never pass terminal control sequences through model output.
                clean = "".join(c for c in piece if c.isprintable() or c in "\n\t")
                if clean:
                    emit(clean)
                    parts.append(clean)
            buffer = ""
            invalid = False
            def accept(piece):
                nonlocal buffer, invalid
                if invalid:
                    return
                if self.lang != "dual":
                    deliver(piece)
                    return
                buffer += piece
                while "\n" in buffer:
                    line, buffer = buffer.split("\n", 1)
                    if not line.strip():
                        continue
                    try:
                        ja, zh = pair(line)
                    except ValueError:
                        # Drain the rest without displaying it so that usage can settle.
                        invalid = True
                        return
                    deliver(("\n" if parts else "") + ja + "｜" + zh)

            cost = provider.stream(request, accept)
            if buffer:
                accept("\n")
            if invalid:
                raise Refused("双语分句格式或数字不一致，已停止展示。")
            if not parts:
                raise Refused("没有收到有效正文。")
            status = "done"
        except KeyboardInterrupt:
            status = "stopped"
        finally:
            answer = "".join(parts)
            if ephemeral:
                self.private.append((question, answer, status))
                del self.private[:-12]
            else:
                self.store.finish(key, answer, status, cost)
        return status
