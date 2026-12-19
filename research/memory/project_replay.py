"""Grounded named-project regression. Generated templates, not a blind test."""
from collections import Counter
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

from amadeus.core import Chat, Store
from amadeus.persona import pair
from amadeus.providers import Mock


def run(count=200):
    now = 1790000000
    checks = Counter()
    with TemporaryDirectory() as folder:
        path = Path(folder) / "synthetic.sqlite"
        store = Store(path)
        with closing(store.db) as db:
            with db:
                for i in range(count):
                    topic, event = f"星河{i}号", f"小展{i}号"
                    actor, place = f"同伴{i}", f"展厅{i}"
                    lines = (f"今天我和{actor}在{place}完成了{topic}",
                             f"昨天我还在做{topic}",
                             f"因为场馆{i}要维修，所以我取消了{event}",
                             f"我估计{topic}可能需要改动")
                    for j, line in enumerate(lines):
                        key = str(4*i+j+1)
                        db.execute("INSERT INTO turns(id,provider,question,answer,status) VALUES(?,'mock',?,'ok','done')",
                                   (key, line))
                        db.execute("INSERT INTO episode_time VALUES(?,?)", (key, now))
            store.timeline.build()
        store = Store(path)
        with closing(store.db) as db:
            chat = Chat(store, Mock(0), "dual", clock=lambda: now)
            def check(kind, query, expected, seq):
                output = []
                before = db.total_changes
                state = chat.send(query, output.append)
                if state != "done" or len(output) != 1 or not chat.recollection or db.total_changes != before:
                    raise AssertionError((kind, query, state))
                ja, zh = pair(output[0])
                ids = [s.seq for s in chat.recollection.sources]
                if not ja or expected not in zh or ids != ([] if seq is None else [seq]):
                    raise AssertionError((kind, query, zh, ids, expected, seq))
                checks[kind] += 1

            for i in range(count):
                topic, event = f"星河{i}号", f"小展{i}号"
                jp = i % 2
                first = 4*i+1
                check("latest", topic + ("の進捗は？" if jp else "上次做到哪了？"), "已经完成", first)
                check("earliest", topic + ("の最初の予定は？" if jp else "最初是什么情况？"), "没做完", first+1)
                check("person", topic + ("は誰と作った？" if jp else "和谁一起做的？"), f"「同伴{i}」", first)
                check("place", topic + ("はどこで作った？" if jp else "在哪儿做的？"), f"「展厅{i}」", first)
                check("reason", event + ("はなぜ中止した？" if jp else "为什么取消了？"), f"场馆{i}要维修", first+2)
                check("missing", f"星河{i}号外传做完了吗？", "没法确认", None)
                check("wrong_outcome", event + "为什么失败了？", "没法确认", None)
                store.timeline.erase("mock", store.timeline.preview("mock", first))
                check("removed", topic + "在哪里做的？", "没法确认", None)
                check("retained", topic + "还差什么？", "没做完", first+1)
            store.timeline.build()
            for i in range(count):
                check("reindexed", f"星河{i}号跟谁做的？", "没法确认", None)
        print("checks", sum(checks.values()), dict(checks))


if __name__ == "__main__":
    run()
