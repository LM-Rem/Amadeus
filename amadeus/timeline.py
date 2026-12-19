"""Explicit local history search with rebuildable short-word postings."""
from dataclasses import dataclass
from base64 import b64decode
from datetime import datetime, timedelta, timezone
import sqlite3
import unicodedata


def canonical(text):
    return unicodedata.normalize("NFKC", text).casefold()


def grams(text):
    text = canonical(text)
    # ASCII hex preserves punctuation, whitespace and arbitrary Unicode literally.
    return {text[i:i+width].encode("utf-8").hex() for width in (1, 2)
            for i in range(len(text)-width+1)}


def postings(question, answer):
    return " ".join(sorted(grams(question) | grams(answer)))


@dataclass(frozen=True)
class Episode:
    seq: int
    stamp: int | None
    question: str
    answer: str
    status: str
    picture: bool = False

    def when(self):
        if self.stamp is None:
            return "旧记录 · 时间未知"
        zone = timezone(timedelta(hours=8))
        return datetime.fromtimestamp(self.stamp, zone).strftime("%Y-%m-%d %H:%M")


@dataclass(frozen=True)
class Removal:
    scope: str
    seq: int
    question: str
    ids: tuple


class Timeline:
    def __init__(self, db):
        self.db = db
        db.execute("""CREATE TABLE IF NOT EXISTS episode_time(
                    turn TEXT PRIMARY KEY REFERENCES turns(id) ON DELETE CASCADE, recorded INTEGER NOT NULL)""")
        db.execute("CREATE INDEX IF NOT EXISTS episode_by_recorded ON episode_time(recorded)")
        db.execute("""CREATE TABLE IF NOT EXISTS pictures(
                    turn TEXT PRIMARY KEY REFERENCES turns(id) ON DELETE CASCADE, png TEXT NOT NULL)""")
        db.execute("""CREATE TABLE IF NOT EXISTS quote_links(
                    child TEXT PRIMARY KEY REFERENCES turns(id) ON DELETE CASCADE,
                    parent TEXT NOT NULL REFERENCES turns(id) ON DELETE CASCADE)""")
        db.execute("CREATE INDEX IF NOT EXISTS by_parent ON quote_links(parent)")
        db.create_function("episode_postings", 2, postings, deterministic=True)
        db.create_function("episode_normal", 1, canonical, deterministic=True)

    def indexed(self):
        return bool(self.db.execute("SELECT 1 FROM sqlite_master WHERE name='episode_search'").fetchone())

    def build(self):
        if sqlite3.sqlite_version_info < (3,43,0):
            raise ValueError("此功能需要带 FTS5 的 SQLite 3.43 或更新版本。")
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            for action in ("insert", "update", "delete"):
                self.db.execute(f"DROP TRIGGER IF EXISTS episode_{action}")
            self.db.execute("DROP TABLE IF EXISTS episode_search")
            self.db.execute("""CREATE VIRTUAL TABLE episode_search
                              USING fts5(terms,content='',contentless_delete=1,detail=none)""")
            self.db.execute("INSERT INTO episode_search(episode_search,rank) VALUES('secure-delete',1)")
            self.db.execute("""INSERT INTO episode_search(rowid,terms)
                                SELECT seq,episode_postings(question,answer) FROM turns""")
            add = """INSERT INTO episode_search(rowid,terms)
                     VALUES(new.seq,episode_postings(new.question,new.answer));"""
            remove = "DELETE FROM episode_search WHERE rowid=old.seq;"
            for action, body in (("insert",add), ("update",remove+add), ("delete",remove)):
                self.db.execute(f"""CREATE TRIGGER episode_{action} AFTER {action} ON turns
                                    BEGIN {body} END""")

    def find(self, scope, query, before=None, limit=10):
        text = canonical(query.strip())
        if not 1 <= len(text) <= 64 or not 1 <= limit <= 50:
            raise ValueError("请输入 1 至 64 个字符的查询。")
        if not self.indexed():
            self.build()
        match = " AND ".join(sorted(grams(text)))
        bound = "" if before is None else " AND episode_search.rowid < ?"
        params = [match, scope, text, text]
        if before is not None:
            params.append(before)
        params.append(limit)
        rows = self.db.execute(f"""
            SELECT t.seq,et.recorded,t.question,t.answer,t.status,
                   EXISTS(SELECT 1 FROM pictures p WHERE p.turn=t.id)
            FROM episode_search JOIN turns t ON t.seq=episode_search.rowid
            LEFT JOIN episode_time et ON et.turn=t.id
            WHERE episode_search MATCH ? AND t.provider=?
              AND (instr(episode_normal(t.question),?) OR instr(episode_normal(t.answer),?))
              {bound} ORDER BY episode_search.rowid DESC LIMIT ?""", params)
        return [Episode(*row) for row in rows]

    def picture(self, scope, seq):
        row = self.db.execute("""SELECT png FROM pictures p JOIN turns t ON t.id=p.turn
            WHERE t.provider=? AND t.seq=? AND t.status='done'""", (scope, seq)).fetchone()
        if not row:
            raise ValueError("当前模式没有这张图片。")
        return b64decode(row[0], validate=True)

    def preview(self, scope, seq):
        row = self.db.execute("SELECT id,question FROM turns WHERE provider=? AND seq=?",
                              (scope, seq)).fetchone()
        if not row:
            raise ValueError("当前模式没有该条记录。")
        affected = self.db.execute("""
            WITH RECURSIVE chain(id) AS (
                SELECT ? UNION SELECT child FROM quote_links JOIN chain ON parent=chain.id)
            SELECT t.id,t.status,f.name FROM chain JOIN turns t ON t.id=chain.id
            LEFT JOIN extraction x ON x.source=t.id LEFT JOIN facts f ON f.revision=x.revision
            WHERE t.provider=? ORDER BY t.seq""", (row[0], scope)).fetchall()
        for _, status, key in affected:
            if status == "pending":
                raise ValueError("本轮尚未结束。")
            if key:
                raise ValueError(f"该记录关联自动提取来源。请在记忆详情中先处理「{key}」或使用 /forget {key}。")
        return Removal(scope, seq, row[1], tuple(r[0] for r in affected))

    def erase(self, scope, plan):
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            if scope != plan.scope or self.preview(scope, plan.seq) != plan:
                raise ValueError("记录或影响范围已变化，请重新核对。")
            self.db.executemany("DELETE FROM turns WHERE provider=? AND id=?",
                                ((scope, key) for key in plan.ids))
