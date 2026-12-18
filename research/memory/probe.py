"""Offline P0 probes using only synthetic data and SQLite in RAM."""
import platform
import random
import sqlite3
import statistics
import time
import unittest


def db():
    conn = sqlite3.connect(":memory:")
    conn.executescript("""
    CREATE TABLE revoked(id TEXT PRIMARY KEY);
    CREATE TABLE ev(id TEXT PRIMARY KEY, subject TEXT, scope TEXT,
                    day INTEGER, recorded INTEGER, content TEXT);
    CREATE TABLE derived(child TEXT, parent TEXT, PRIMARY KEY(child,parent));
    CREATE TRIGGER reject_stale BEFORE INSERT ON ev
      WHEN EXISTS(SELECT 1 FROM revoked WHERE id = new.id)
      BEGIN SELECT RAISE(ABORT,'revoked'); END;
    """)
    return conn


def status(c, day, known, subject="self", scope="drinks"):
    # Simplified one-valued status field. Answer ties with uncertainty.
    rows = c.execute("""
      SELECT day,content FROM ev WHERE subject=? AND scope=? AND day<=? AND recorded<=?
      ORDER BY day DESC
    """, (subject, scope, day, known)).fetchall()
    values = {v for d, v in rows if d == rows[0][0]}
    return values.pop() if len(values) == 1 else None


def erase(c, event):
    with c:
        c.execute("""
        WITH RECURSIVE gone(id) AS (
          SELECT ? UNION SELECT child FROM derived JOIN gone ON gone.id=derived.parent
        ) INSERT OR IGNORE INTO revoked SELECT id FROM gone
        """, (event,))
        c.execute("DELETE FROM ev WHERE id IN revoked")
        c.execute("DELETE FROM derived WHERE child IN revoked OR parent IN revoked")


class Probe(unittest.TestCase):
    def setUp(self):
        self.c = db()
        self.addCleanup(self.c.close)
        self.c.executemany("INSERT INTO ev VALUES(?,?,?,?,?,?)", [
            ("a", "self", "drinks", 1, 1, "daily"),
            ("b", "self", "drinks", 100, 200, "stopped"),
            ("c", "self", "drinks", 300, 300, "occasionally"),
            ("d", "friend", "drinks", 301, 301, "daily"),
            ("e", "self", "project", 302, 302, "paused"),
        ])
        self.c.commit()

    def test_late_arrival(self):
        self.assertEqual(status(self.c, 101, 102), "daily")
        self.assertEqual(status(self.c, 101, 201), "stopped")

    def test_scope(self):
        self.assertEqual(status(self.c, 310, 310), "occasionally")
        self.assertEqual(status(self.c, 310, 310, "friend"), "daily")

    def test_abstain(self):
        self.assertIsNone(status(self.c, 0, 310))
        self.c.execute("INSERT INTO ev VALUES('x','self','drinks',300,301,'daily')")
        self.assertIsNone(status(self.c, 310, 310))

    def test_revocation(self):
        for key in ("summary", "embedding"):
            self.c.execute("INSERT INTO ev VALUES(?,'self','derived',0,0,'x')", (key,))
        self.c.executemany("INSERT INTO derived VALUES(?,?)",
                           [("summary","b"), ("summary","a"), ("embedding","summary")])
        erase(self.c, "b")
        erase(self.c, "b")
        self.assertEqual(set(self.c.execute("SELECT id FROM ev")), {("a",), ("c",), ("d",), ("e",)})
        self.assertEqual(self.c.execute("SELECT count(*) FROM derived").fetchone()[0], 0)
        with self.assertRaises(sqlite3.IntegrityError):
            self.c.execute("INSERT INTO ev VALUES('embedding','self','derived',0,0,'x')")


def run_microbench():
    c = db()
    try:
        print("Python", platform.python_version(), "SQLite", sqlite3.sqlite_version)
        for mode in ("unicode61", "trigram"):
            try:
                c.execute(f"CREATE VIRTUAL TABLE docs USING fts5(body,tokenize='{mode}')")
            except sqlite3.OperationalError as e:
                print(mode, "unsupported:", e)
                continue
            c.execute("INSERT INTO docs VALUES('今天在咖啡馆写代码')")
            for q in ("咖啡", "咖啡馆"):
                n = c.execute("SELECT count(*) FROM docs WHERE docs MATCH ?", (q,)).fetchone()[0]
                print(mode, ascii(q), n)
            c.execute("DROP TABLE docs")
        # Exercise B-tree lookup only. No LLM, vector search or disk I/O.
        c.executescript("""
        CREATE TABLE fact(k INTEGER, day INTEGER, value INTEGER, PRIMARY KEY(k,day)) WITHOUT ROWID;
        WITH RECURSIVE i(n) AS (SELECT 0 UNION ALL SELECT n+1 FROM i WHERE n<999999)
        INSERT INTO fact SELECT n/100,n%100,n FROM i;
        """)
        n = c.execute("SELECT COUNT(*) FROM fact").fetchone()[0]
        times = []
        rng = random.Random(27)
        for i in range(10100):
            key, day = rng.randrange(10000), rng.randrange(100)
            start = time.perf_counter_ns()
            value = c.execute("SELECT value FROM fact WHERE k=? AND day<=? ORDER BY day DESC LIMIT 1",
                              (key, day)).fetchone()[0]
            elapsed = (time.perf_counter_ns() - start) / 1000
            if value != key * 100 + day:
                raise ValueError("bad result")
            if i >= 100:
                times.append(elapsed)
        print(f"rows={n} lookups={len(times)} p50_us={statistics.median(times):.2f} "
              f"p95_us={sorted(times)[9499]:.2f}")
    finally:
        c.close()


if __name__ == "__main__":
    if not unittest.main(exit=False).result.wasSuccessful():
        raise SystemExit(1)
    run_microbench()
