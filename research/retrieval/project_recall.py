"""Synthetic local named-project benchmark, exercising production Store and Chat."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from math import ceil
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter
import argparse

from amadeus.core import Chat, Store
from amadeus.providers import Mock

NOW = 1790000000
LOCATIONS = ("河堤", "美术馆", "小公园", "旧书店", "图书馆", "海边", "山路", "天台")
TASKS = ("整理照片", "速写练习", "观察云层", "背单词", "准备便当", "做读书笔记", "记下沿途的色彩")
REPLIES = ("なるほどね。｜原来如此。", "その考え、面白いね。｜这个想法挺有意思。",
           "急がなくてもいいわ。｜慢慢来就好。")
CASES = 100


def populate(db, n):
    step = n // CASES
    def records():
        for i in range(1, n+1):
            group, offset = divmod(i-1, step)
            if offset < 2 and group < CASES:
                topic = f"星轨{group:03d}号"
                text = ("我开始做" if offset == 0 else "我完成了") + topic
            else:
                text = (f"第{i}次记录，今天在{LOCATIONS[i % 8]}花了{i % 50 + 10}分钟{TASKS[i % 7]}。"
                        + ("这件事比我预想的花时间，回去以后我又尝试了一次。" if i % 3 else ""))
            yield i, str(i), text, REPLIES[i % 3]
    with db:
        db.executemany("INSERT INTO turns(seq,id,question,answer,provider,status) VALUES(?,?,?,?,'mock','done')",
                       records())
        db.execute("INSERT INTO episode_time SELECT id, ? + seq FROM turns", (NOW - n,))
    return step


def check(chat, i, step):
    topic = f"星轨{i:03d}号"
    start = perf_counter()
    out = []
    status = chat.send(f"上次{topic}做到哪了？", out.append)
    elapsed = (perf_counter() - start) * 1000
    if (status != "done" or len(out) != 1 or "已经完成" not in out[0]
            or [v.seq for v in chat.recollection.sources] != [i * step + 2]):
        raise AssertionError((i, out))
    return elapsed


def run(n, progressive=False):
    if n < 1000:
        raise ValueError("至少 1000 条。")
    with TemporaryDirectory() as folder:
        path = Path(folder) / "events.sqlite"
        store = Store(path)
        with closing(store.db) as db:
            step = populate(db, n)
            print("rows", n, "main_mib", round(path.stat().st_size / 2**20, 1), flush=True)
            chat = Chat(store, Mock(0), "dual", lambda: NOW)
            print("scan_one_ms", round(check(chat, 0, step), 2), flush=True)
            start = perf_counter()
            if progressive:
                chunks = []
                midway = None
                while True:
                    before = perf_counter()
                    state, done = store.timeline.prepare_batch()
                    chunks.append((perf_counter()-before)*1000)
                    if state == "ready":
                        break
                    if state != "running" or done >= n:
                        raise AssertionError((state, done))
                    if midway is None and done>=n//2:
                        midway = [check(chat,i,step) for i in (0,CASES-1)]
                        print("half_old_and_new_ms",*[round(m,3) for m in midway],flush=True)
                if done != n or not store.timeline.indexed():
                    raise AssertionError("incomplete index")
                chunks.sort()
                print("batches",len(chunks),"p95_ms",round(chunks[ceil(.95*len(chunks))-1],3),
                      "max_ms",round(chunks[-1],3),flush=True)
            else:
                store.timeline.build()
            duration = sum(chunks)/1000 if progressive else perf_counter()-start
            print("build_s", round(duration, 2),
                  "indexed_mib", round(path.stat().st_size / 2**20, 1), flush=True)

        def batch(indices):
            store = Store(path)
            with closing(store.db):
                chat = Chat(store, Mock(0), "dual", lambda: NOW)
                return [check(chat, i, step) for i in indices]

        def report(label, timings):
            samples = sorted(timings)
            print(label, "checks", len(samples), "p50_ms", round(samples[len(samples)//2], 3),
                  "p95_ms", round(samples[ceil(.95*len(samples))-1], 3),
                  "p99_ms", round(samples[ceil(.99*len(samples))-1], 3), flush=True)

        print("reopen_one_ms", round(batch([0])[0], 3), flush=True)
        report("serial", batch(range(CASES)))
        with ThreadPoolExecutor(max_workers=2) as pool:
            report("two_readers", [t for times in pool.map(batch, [range(0, CASES, 2), range(1, CASES, 2)])
                                   for t in times])


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--rows", type=int, default=100000)
    parser.add_argument("--progressive",action="store_true")
    args = parser.parse_args()
    run(args.rows,args.progressive)
