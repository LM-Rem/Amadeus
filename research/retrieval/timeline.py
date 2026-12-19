"""Benchmark production postings against a separately enumerated synthetic corpus."""
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter
import statistics

from amadeus.core import Store


def run(n=100000):
    topics = ("猫","珈琲","午后实验","次の面接","仮説","咖啡","旧书店","ＡＢＣ","月光")
    queries = ("猫","珈琲","午后","次の面接","仮説","咖啡","旧书店","abc","月光","回家","缺失片段","编号9200")
    with TemporaryDirectory() as tmp:
        path = Path(tmp) / "temporary.sqlite"
        store = Store(path)
        with closing(store.db) as db:
            with db:
                db.executemany("INSERT INTO turns(seq,id,provider,question,answer,status) VALUES(?,?,?,?,?,'done')",
                    ((i,str(i),"mock" if i%7 else "other",
                      f"编号{i} 现在准备回家，别忘了今天讨论的{topics[i%9]}。",
                      "分かったわ。｜我知道了。") for i in range(1,n+1)))
            before = path.stat().st_size
            started = perf_counter()
            store.timeline.build()
            print("rows", n, "build_s", round(perf_counter()-started,2),
                  "growth_mib",round((path.stat().st_size-before)/2**20,2),flush=True)
            timings = []
            for q in queries:
                expected = []
                for i in range(n,0,-1):
                    if i%7 and q in f"编号{i} 现在准备回家，别忘了今天讨论的{topics[i%9]}。".replace("ＡＢＣ","abc"):
                        expected.append(i)
                        if len(expected)==10:
                            break
                for _ in range(5):
                    start = perf_counter()
                    found = store.timeline.find("mock",q)
                    timings.append((perf_counter()-start)*1000)
                    if [r.seq for r in found] != expected:
                        raise AssertionError(q)
            print("exact",len(timings),"median_ms",round(statistics.median(timings),3),
                  "p95_ms",round(sorted(timings)[56],3))


if __name__ == "__main__":
    run()
