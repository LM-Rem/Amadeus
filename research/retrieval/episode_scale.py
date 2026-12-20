"""Synthetic labelled notes, sparse bookmarks and controls in a production Store."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from math import ceil
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter

from amadeus.core import Chat, Store
from amadeus.episodes import ACK, LINK_ACK, entries, connections
from amadeus.management import page
from amadeus.providers import Mock
from .project_recall import NOW, populate


def seed(db, count, groups):
    populate(db, count)
    step = count // groups
    with db:
        for i in range(groups):
            seq = i * step + 1
            label = f"合成星图{i}"
            rows = [
                (f"经历「{label}」：已撤回的底稿", ACK["dual"]),
                (f"我撤回关于{label}的说法", "好的。"),
                (f"经历「{label}」：观测记录{i}", ACK["dual"]),
                (f"更正经历「{label}」：校正日期{i}", ACK["dual"]),
                (f"别再提{label}", "好的。"),
                (f"可以继续问{label}", "好的。"),
            ]
            if i:
                rows.append((f"关联经历「{label}」「合成星图0」：来自同一观测站", LINK_ACK["dual"]))
            db.executemany("UPDATE turns SET question=?,answer=? WHERE seq=?",
                           ((q,a,seq+j) for j,(q,a) in enumerate(rows)))
            if i < 50:
                db.execute("INSERT INTO favorites VALUES(?)",(str(seq+2),))
    return step


def timed(operation):
    start = perf_counter()
    result = operation()
    return (perf_counter()-start)*1000, result


def sample(chat, i, step):
    elapsed, status = timed(lambda:chat.send(f"回顾经历「合成星图{i}」",lambda _:None))
    excerpts = chat.recollection.excerpts
    if (status!="done" or len(excerpts)!=3 or not excerpts[1].startswith(f"#{i*step+3} · ")
            or not excerpts[2].startswith(f"#{i*step+4} · ") or "已撤回" in str(excerpts)):
        raise AssertionError((i,excerpts))
    return elapsed


def report(name, samples):
    times = sorted(samples)
    print(name,"n",len(times),"p50/p95/p99_ms",
          *(round(times[ceil(p*len(times))-1],3) for p in (.5,.95,.99)),flush=True)


def run(count, groups, baseline, migration=False):
    if groups < 100 or count < groups*10:
        raise ValueError("至少 100 组，每组至少 10 条。")
    with TemporaryDirectory() as folder:
        path = Path(folder)/"events.sqlite"
        store = Store(path)
        with closing(store.db) as db:
            if migration:
                # Only the empty, disposable fixture uses the previous schema.
                db.executescript("""
                    DROP TRIGGER label_insert;
                    DROP TRIGGER label_update;
                    DROP TRIGGER label_delete;
                    DROP TABLE note_labels;
                    DROP INDEX by_control_candidates;
                    DROP INDEX by_provider_card;
                """)
            elapsed, step = timed(lambda:seed(db,count,groups))
            print("rows",count,"labels",groups,"seed_s",round(elapsed/1000,2),
                  "MiB",round(path.stat().st_size/2**20,2),flush=True)
        elapsed, store = timed(lambda:Store(path))
        with closing(store.db) as db:
            print("open_ms",round(elapsed,3),"MiB",round(path.stat().st_size/2**20,2),flush=True)
            chat = Chat(store,Mock(0),"dual",lambda:NOW)
            print("reopen_one_ms",round(sample(chat,0,step),3),flush=True)
            for name, op, check in (
                ("entries",lambda:entries(db,"mock","合成星图1"),lambda r:len(r)==3),
                ("links",lambda:connections(db,"mock","合成星图1"),lambda r:len(r)==1),
                ("favorites",lambda:page(store,"mock","demo","favorites"),
                 lambda p:len(p.rows)==40 and all(r.trails[0].changed for r in p.rows)),
                ("saved_search",lambda:page(store,"mock","demo","favorites","观测记录"),
                 lambda p:len(p.rows)==40 and not store.timeline.indexed()),
                ("directory",lambda:page(store,"mock","demo","episodes"),lambda p:len(p.rows)==40),
                ("graph",lambda:page(store,"mock","demo","graph"),lambda p:len(p.rows)==40)):
                if baseline and name=="saved_search":
                    continue  # Older builds create a full FTS index here.
                times = []
                for _ in range(1 if baseline else 10):
                    elapsed, result = timed(op)
                    if not check(result):
                        raise AssertionError(name)
                    times.append(elapsed)
                report(name,times)
        if baseline:
            return

        def batch(indices):
            local = Store(path)
            with closing(local.db):
                chat = Chat(local,Mock(0),"dual",lambda:NOW)
                return [sample(chat,i,step) for i in indices]

        cases = [i*groups//100 for i in range(100)]
        report("serial",batch(cases))
        with ThreadPoolExecutor(max_workers=2) as pool:
            report("two_readers",[t for part in pool.map(batch,[cases[::2],cases[1::2]]) for t in part])


if __name__=="__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--rows",type=int,default=1_000_000)
    parser.add_argument("--groups",type=int,default=1000)
    parser.add_argument("--baseline",action="store_true",help="Only take one sample per query")
    parser.add_argument("--migration",action="store_true",help="Populate a synthetic pre-index schema first")
    args = parser.parse_args()
    run(args.rows,args.groups,args.baseline,args.migration)
