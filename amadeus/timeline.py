"""Explicit local history search with rebuildable short-word postings."""
from dataclasses import dataclass
from base64 import b64decode
from datetime import datetime, timedelta, timezone
import sqlite3
import unicodedata


PREPARE_THRESHOLD = 8192
PREPARE_BATCH = 512
PREPARE_BYTES = 128 * 1024


# Use the same expression for the partial index and its read path.
CONTROL = """status='done' AND (instr(question,'撤回关于') OR instr(question,'别再问')
        OR instr(question,'别再提') OR instr(question,'不要再问')
        OR instr(question,'不要再提') OR instr(question,'可以继续问'))"""


def rebuild_labels(db):
    db.execute("DELETE FROM note_labels")
    db.execute("""INSERT INTO note_labels
        SELECT seq,experience_tag(question,0),experience_tag(question,1) IS NOT NULL
        FROM turns WHERE status='done' AND instr(question,'经历「')>0""")


def install_candidates(db):
    with db:
        db.execute("BEGIN IMMEDIATE")
        db.execute(f"CREATE INDEX IF NOT EXISTS by_control_candidates ON turns(provider,seq) WHERE {CONTROL}")
        db.execute(f"""CREATE TEMP VIEW control_candidates AS
            SELECT * FROM main.turns INDEXED BY by_control_candidates WHERE {CONTROL}""")
        db.execute("CREATE INDEX IF NOT EXISTS by_provider_card ON turns(provider,card)")
        installed = db.execute("""SELECT count(*) FROM sqlite_schema WHERE
            (type='table' AND name='note_labels') OR
            (type='trigger' AND name IN ('label_insert','label_update','label_delete'))""").fetchone()[0]
        db.execute("""CREATE TABLE IF NOT EXISTS note_labels(
            seq INTEGER PRIMARY KEY, label TEXT, original INTEGER NOT NULL)""")
        db.execute("CREATE INDEX IF NOT EXISTS by_label ON note_labels(label,seq)")
        if installed != 4:
            rebuild_labels(db)
        # Archive replay disables foreign keys, so explicitly mirror removals.
        matches = "new.status='done' AND instr(new.question,'经历「')>0"
        add = f"""INSERT INTO note_labels
            SELECT new.seq,experience_tag(new.question,0),experience_tag(new.question,1) IS NOT NULL
            WHERE {matches};"""
        remove = "DELETE FROM note_labels WHERE seq=old.seq;"
        previous = matches.replace("new.","old.")
        for action, guard, body in (("insert",matches,add),
                                    ("update",f"({previous}) OR ({matches})",remove+add),
                                    ("delete",previous,remove)):
            db.execute(f"""CREATE TRIGGER IF NOT EXISTS label_{action} AFTER {action} ON turns
                WHEN {guard} BEGIN {body} END""")
        # NULL labels include relations. Each consumer still checks mode, time,
        # picture exclusion and the matching completion receipt in the source.
        db.execute("""CREATE TEMP VIEW note_candidates AS
            SELECT n.seq,t.id,t.provider,t.question,t.answer,t.status,n.label,n.original
            FROM main.note_labels n
            CROSS JOIN main.turns t ON t.seq=n.seq WHERE t.status='done'""")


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
        install_candidates(db)
        db.execute("""CREATE TABLE IF NOT EXISTS episode_time(
                    turn TEXT PRIMARY KEY REFERENCES turns(id) ON DELETE CASCADE, recorded INTEGER NOT NULL)""")
        db.execute("CREATE INDEX IF NOT EXISTS episode_by_recorded ON episode_time(recorded)")
        db.execute("""CREATE TABLE IF NOT EXISTS favorites(
                    turn TEXT PRIMARY KEY REFERENCES turns(id) ON DELETE CASCADE)""")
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

    def preparation(self):
        """Return state and completed batch rows, without starting any work."""
        if self.indexed():
            return "ready", 0
        if self.db.execute("SELECT 1 FROM sqlite_schema WHERE name='episode_progress'").fetchone():
            paused, done = self.db.execute("SELECT paused,processed FROM episode_progress").fetchone()
            return ("paused" if paused else "running"), done
        return "absent", 0

    def needs_preparation(self):
        state, _ = self.preparation()
        return state == "running" or (state == "absent" and bool(self.db.execute(
            "SELECT 1 FROM turns LIMIT 1 OFFSET ?", (PREPARE_THRESHOLD-1,)).fetchone()))

    def _create_search(self, name):
        if sqlite3.sqlite_version_info < (3,43,0):
            raise ValueError("此功能需要带 FTS5 的 SQLite 3.43 或更新版本。")
        self.db.execute(f"""CREATE VIRTUAL TABLE {name}
            USING fts5(terms,content='',contentless_delete=1,detail=none)""")
        self.db.execute(f"INSERT INTO {name}({name},rank) VALUES('secure-delete',1)")

    def _watch_search(self, name):
        # Only mirror the covered suffix. Older inserts are picked up by the
        # next range scan. Deleting by rowid is harmless for an unindexed row.
        guard = " WHERE new.seq >= (SELECT boundary FROM episode_progress)" if name=="episode_stage" else ""
        add = f"INSERT INTO {name}(rowid,terms) SELECT new.seq,episode_postings(new.question,new.answer){guard};"
        remove = f"DELETE FROM {name} WHERE rowid=old.seq;"
        for action, body in (("insert",add), ("update",remove+add), ("delete",remove)):
            self.db.execute(f"""CREATE TRIGGER episode_{action} AFTER {action} ON turns
                                BEGIN {body} END""")

    def _unwatch_search(self):
        for action in ("insert", "update", "delete"):
            self.db.execute(f"DROP TRIGGER IF EXISTS episode_{action}")

    def _start_preparation(self):
        self._create_search("episode_stage")
        self.db.execute("CREATE TABLE episode_progress(boundary INTEGER,processed INTEGER,paused INTEGER)")
        self.db.execute("INSERT INTO episode_progress VALUES(NULL,0,0)")
        self._watch_search("episode_stage")

    def set_paused(self, paused):
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            state, _ = self.preparation()
            if state == "ready":
                return
            if state == "absent":
                self._start_preparation()
            self.db.execute("UPDATE episode_progress SET paused=?", (int(paused),))

    def prepare_batch(self, limit=PREPARE_BATCH):
        """Build newest first. Publish only when every retained row is covered."""
        if type(limit) is not int or limit < 1:
            raise ValueError("批量大小必须为正整数。")
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            state, done = self.preparation()
            if state in ("ready","paused"):
                return state, done
            if state == "absent":
                self._start_preparation()
            boundary, = self.db.execute("SELECT boundary FROM episode_progress").fetchone()
            where, params = ("", ()) if boundary is None else ("WHERE seq<?", (boundary,))
            keys = self.db.execute(f"""SELECT seq,length(CAST(question AS BLOB))+length(CAST(answer AS BLOB))
                FROM turns {where} ORDER BY seq DESC LIMIT ?""", (*params,limit+1)).fetchall()
            if keys:
                # A row is indivisible. Make progress even on one unusually
                # long turn, but never process a whole batch of those at once.
                size = count = 0
                for _, length in keys:
                    if count == limit or (count and size+length > PREPARE_BYTES):
                        break
                    size += length
                    count += 1
                lower = keys[count-1][0]
                self.db.execute("""INSERT INTO episode_stage(rowid,terms)
                    SELECT seq,episode_postings(question,answer) FROM turns WHERE seq BETWEEN ? AND ?""",
                    (lower,keys[0][0]))
                done += count
                if len(keys)>count:
                    self.db.execute("UPDATE episode_progress SET boundary=?,processed=?", (lower,done))
                    return "running", done
            self._unwatch_search()
            self.db.execute("ALTER TABLE episode_stage RENAME TO episode_search")
            self.db.execute("DROP TABLE episode_progress")
            self._watch_search("episode_search")
            return "ready", done

    def build(self):
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            self.db.execute("REINDEX by_control_candidates")
            rebuild_labels(self.db)
            self._unwatch_search()
            self.db.execute("DROP TABLE IF EXISTS episode_stage")
            self.db.execute("DROP TABLE IF EXISTS episode_progress")
            self.db.execute("DROP TABLE IF EXISTS episode_search")
            self._create_search("episode_search")
            self.db.execute("""INSERT INTO episode_search(rowid,terms)
                                SELECT seq,episode_postings(question,answer) FROM turns""")
            self._watch_search("episode_search")

    def set_favorite(self, scope, turn_id, enabled):
        if scope == "pocket" or type(enabled) is not bool:
            raise ValueError("只能收藏当前模式的已完成对话。")
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            if not self.db.execute("""SELECT 1 FROM turns
                    WHERE id=? AND provider=? AND status='done'""", (turn_id, scope)).fetchone():
                raise ValueError("原文已删除、未完成或不属于当前模式，请刷新。")
            self.db.execute("INSERT OR IGNORE INTO favorites(turn) VALUES(?)" if enabled else
                            "DELETE FROM favorites WHERE turn=?", (turn_id,))

    def search_ranges(self, text):
        """Yield newest-first disjoint ranges for an exact, read-only query."""
        state, _ = self.preparation()
        boundary = None
        if state in ("running","paused"):
            boundary, = self.db.execute("SELECT boundary FROM episode_progress").fetchone()
        if state == "ready" or boundary is not None:
            name = "episode_search" if state == "ready" else "episode_stage"
            # The FTS cursor must be outermost, not a MATCH per turn.
            source = f"{name} CROSS JOIN turns t ON t.seq={name}.rowid"
            match = " AND ".join(sorted(grams(text)))
            yield source, f"{name} MATCH ?", f"{name}.rowid", [match]
        if state != "ready":
            if boundary is None:
                yield "turns t", "1", "t.seq", []
            else:
                yield "turns t", "t.seq<?", "t.seq", [boundary]

    def find(self, scope, query, before=None, limit=10, *, favorites=False):
        text = canonical(query.strip())
        if not 1 <= len(text) <= 64 or not 1 <= limit <= 50:
            raise ValueError("请输入 1 至 64 个字符的查询。")
        if favorites:
            # Start with the explicitly saved IDs. A scoped lookup should
            # never require building a full-history FTS database.
            source = "favorites f CROSS JOIN turns t ON t.id=f.turn"
            ranges = [(source,"t.status='done'","t.seq",[])]
        else:
            if self.preparation()[0]=="absent":
                self.build()
            ranges = self.search_ranges(text)
        found = []
        for source, predicate, order, params in ranges:
            bound = "" if before is None else f" AND {order} < ?"
            params.extend((scope, text, text))
            if before is not None:
                params.append(before)
            params.append(limit-len(found))
            rows = self.db.execute(f"""
                SELECT t.seq,et.recorded,t.question,t.answer,t.status,
                       EXISTS(SELECT 1 FROM pictures p WHERE p.turn=t.id)
                FROM {source}
                LEFT JOIN episode_time et ON et.turn=t.id
                WHERE {predicate} AND t.provider=?
                  AND (instr(episode_normal(t.question),?) OR instr(episode_normal(t.answer),?))
                  {bound} ORDER BY {order} DESC LIMIT ?""", params)
            found.extend(Episode(*row) for row in rows)
            if len(found)==limit:
                break
        return found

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
