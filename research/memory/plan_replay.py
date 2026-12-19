"""Development replay of bilingual plan questions. Synthetic data only."""
from collections import Counter
from datetime import date, datetime, timedelta
from contextlib import closing
import re

from amadeus.core import Chat, Store
from amadeus.extraction import ZONE
from amadeus.providers import Mock

KINDS = [("面试", "面接"), ("会议", "会議"), ("答辩", "口頭試問"),
         ("考试", "試験"), ("演讲", "スピーチ")]


def run():
    totals, failed = Counter(), Counter()
    for i in range(200):
        kind, ja = KINDS[i % len(KINDS)]
        day = date(2026, 12, 25) + timedelta(days=i * 7)
        now = int(datetime.combine(day, datetime.min.time(), ZONE).timestamp())
        first, second, third = [str(day + timedelta(days=n)) for n in (1, 2, 3)]
        label = f"星河{i}"
        key = f"{kind}-{label}"
        event, jp = f"「{label}」{kind}", f"「{label}」の{ja}"
        store = Store(":memory:")
        with closing(store.db):
            chat = Chat(store, Mock(0), "dual", lambda: now)

            def say(text):
                parts = []
                if chat.send(text, parts.append) != "done":
                    raise RuntimeError(text)
                return "".join(parts)

            def check(group, text, dates, revisions, phrase):
                answer = say(text)
                turn, = store.db.execute("SELECT id FROM turns ORDER BY seq DESC LIMIT 1").fetchone()
                actual = {r for r, _ in store.memory.dependencies(turn)}
                totals[group] += 1
                if (set(re.findall(r"\d{4}-\d\d-\d\d", answer)) != dates
                        or actual != revisions or phrase not in answer):
                    if not failed[group]:
                        print("example", group, text, answer, sorted(actual))
                    failed[group] += 1

            say(f"今天有「星河」{kind}")
            say(f"明天有{event}")
            original = chat.saved[0]
            say(f"{event}改到后天，因为设备维修")
            updated = chat.saved[0]
            japanese = bool(i % 2)
            check("current", f"{jp}はいつ？" if japanese else f"{event}是哪天？",
                  {second}, {updated}, label)
            check("original", f"{jp}は元々いつ？" if japanese else f"{event}原定几号？",
                  {first, second}, {original, updated}, "最早记录")
            check("reason", f"{jp}はなぜ延期されたの？" if japanese else f"{event}为什么改期？",
                  set(), {updated}, "设备维修")
            store.memory.mute("mock", key, True)
            check("muted", f"{jp}はいつ？" if japanese else f"{event}是哪天？",
                  set(), set(), "没有可核实")
            store.memory.mute("mock", key, False)
            def interrupt(_):
                raise KeyboardInterrupt()
            if chat.send(f"{event}改到{third}", interrupt) != "stopped":
                raise RuntimeError("expected interruption")
            check("interrupted", f"{event}改到哪一天了？", {second}, {updated}, label)
    for group, total in totals.items():
        print(group, total - failed[group], "/", total)
    if failed:
        raise SystemExit(1)


if __name__ == "__main__":
    run()
