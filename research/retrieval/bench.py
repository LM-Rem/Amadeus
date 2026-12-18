"""Synthetic short-word recall and time-filter benchmark. No API or private data."""
import argparse
import json
import platform
import sqlite3
import statistics
import tempfile
import time
from pathlib import Path

TOPICS = ("咖啡", "珈琲", "面试", "猫", "研究室", "アニメ", "零号机", "試験", "Amadeus")
ALIASES = {"咖啡": ("咖啡", "珈琲"), "珈琲": ("咖啡", "珈琲")}


def tokens(text):
    return sorted({text[i:i+n] for n in (1, 2) for i in range(len(text)-n+1)})


def retrieve(db, query, asof, owner=1, ordered=False):
    terms = ALIASES.get(query, (query,))
    # Each pretokenized document is a sorted bag. Use AND, never rely on positions.
    match = " OR ".join("(" + " AND ".join('"' + t.replace('"', '""') + '"' for t in tokens(w)) + ")" for w in terms)
    sql = """SELECT e.id FROM terms JOIN e ON e.id=terms.rowid
             WHERE terms MATCH ? AND e.owner=? AND e.start<=? AND e.stop>?
               AND e.removed=0 AND (""" + " OR ".join("instr(e.body,?)>0" for _ in terms) + """)
             ORDER BY e.start DESC LIMIT 5"""
    if ordered:
        # In this synthetic projection only, rowid is the event-time rank.
        sql = sql.replace("terms MATCH ?", "terms MATCH ? AND terms.rowid<=?").replace(
            "ORDER BY e.start", "ORDER BY terms.rowid")
        return [row[0] for row in db.execute(sql, (match, asof, owner, asof, asof, *terms))]
    return [row[0] for row in db.execute(sql, (match, owner, asof, asof, *terms))]


def run(n, repeats, ordered=False, late=0):
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "probe.db"
        db = sqlite3.connect(path)
        try:
            db.executescript("""
            CREATE TABLE e(id INTEGER PRIMARY KEY, body TEXT, owner INT, start INT, stop INT, removed INT);
            CREATE VIRTUAL TABLE terms USING fts5(parts, content='');
            """)
            # Only the sealed partition is ordered by event time.
            db.execute("CREATE TABLE late AS SELECT * FROM e WHERE 0")
            start = time.perf_counter()
            docs = ["今天聊到" + topic + "的安排" for topic in TOPICS]
            parts = [" ".join(tokens(body)) for body in docs]
            def row(i):
                return (i, docs[i % len(docs)], 2 if i % 7 == 0 else 1, i,
                        i+100 if i % 3 == 0 else 2*n, int(i % 5 == 0))
            with db:
                db.executemany("INSERT INTO e VALUES(?,?,?,?,?,?)", (row(i) for i in range(1, n+1)))
                db.executemany("INSERT INTO terms(rowid,parts) VALUES(?,?)",
                               ((i, parts[i % len(parts)]) for i in range(1, n+1)))
            arrivals = []
            if late:
                import random
                rng = random.Random(27)
                for i in range(n+1, n+late+1):
                    item = list(row(i))
                    item[3] = rng.randrange(1, n)
                    item[4] = item[3]+100 if i % 3 == 0 else 2*n
                    arrivals.append(item)
                with db:
                    db.executemany("INSERT INTO late VALUES(?,?,?,?,?,?)", arrivals)
                    db.execute("CREATE INDEX late_time ON late(start DESC, id DESC)")
            build = time.perf_counter()-start
            samples = []
            hits = 0
            changes = 0
            for i in range(repeats):
                query = TOPICS[i % len(docs)]
                asof = n - (i * 67) % (n//2)
                gold = []
                for j in range(asof, 0, -1):
                    _, body, owner, _, stop, removed = row(j)
                    if owner == 1 and not removed and stop > asof and any(
                            t in body for t in ALIASES.get(query, (query,))):
                        gold.append(j)
                        if len(gold) == 5:
                            break
                keys = ALIASES.get(query, (query,))
                expected = [(j, j) for j in gold]
                expected.extend((t, j) for j, body, owner, t, end, deleted in arrivals
                                if owner == 1 and not deleted and t <= asof < end
                                and any(k in body for k in keys))
                expected = [j for _, j in sorted(expected, reverse=True)[:5]]
                changes += expected != gold
                before = time.perf_counter()
                got = retrieve(db, query, asof, ordered=ordered)
                if late:
                    sql = """SELECT start,id FROM late WHERE start<=? AND stop>? AND
                             owner=1 AND removed=0 AND (""" + " OR ".join(
                                 "instr(body,?)>0" for _ in keys) + ") ORDER BY start DESC,id DESC LIMIT 5"
                    delta = db.execute(sql, (asof, asof, *keys)).fetchall()
                    got = [j for _, j in sorted([(j, j) for j in got] + delta, reverse=True)[:5]]
                samples.append((time.perf_counter()-before)*1000)
                hits += got == expected
            return dict(rows=n, ordered=ordered, late=late, changed_top5=changes,
                        queries=repeats, exact_top5=hits, build_s=round(build, 2),
                        file_mib=round(path.stat().st_size/2**20, 2),
                        median_ms=round(statistics.median(samples), 2),
                        p95_ms=round(sorted(samples)[(repeats*95+99)//100-1], 2),
                        python=platform.python_version(), sqlite=sqlite3.sqlite_version)
        finally:
            db.close()


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("--rows", type=int, default=10000)
    cli.add_argument("--queries", type=int, default=90)
    cli.add_argument("--ordered", action="store_true")
    cli.add_argument("--late", type=int, default=0)
    args = cli.parse_args()
    if args.rows < 1000 or args.queries < 1:
        cli.error("rows >= 1000 and queries >= 1")
    if args.late < 0:
        cli.error("late >= 0")
    print(json.dumps(run(args.rows, args.queries, args.ordered, args.late), indent=2))
