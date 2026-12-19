"""Offline acceptance story. Two simulated senders share one temporary Windows Core."""
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory

from amadeus.archive import digest
from amadeus.core import Chat, cli_store
from amadeus.extraction import ZONE
from amadeus.handoff import Coordinator
from amadeus.providers import Mock
from amadeus.reflection import diary
from amadeus.review import review


def check(condition, stage):
    if not condition:
        raise AssertionError(stage)


def run():
    now = int(datetime(2026, 12, 31, 12, tzinfo=ZONE).timestamp())
    elapsed = 0
    core = Coordinator("demo", ("pc", "phone"), "pc", clock=lambda: elapsed)
    with TemporaryDirectory() as tmp:
        path = Path(tmp) / "synthetic.sqlite"
        with cli_store(path) as store:
            chat = Chat(store, Mock(0), "dual", lambda: now)

            def say(device, question):
                check(core.current().device_id == device, "wrong device")
                parts = []
                check(chat.send(question, parts.append) == "done", "chat")
                return "".join(parts)

            say("pc", "周五有面试")
            original, = store.memory.agenda("mock", now)
            check(original.due == "2027-01-01", "Friday")
            store.archive.export()
            check(core.request("phone", 1), "request")
            elapsed += 11
            now += 11
            say("phone", "改到下周一了")
            current, = store.memory.agenda("mock", now)
            check(current.due == "2027-01-04" and current.revision != original.revision, "Monday")
            check(original not in store.memory.agenda("mock", now + 86400), "stale Friday")
            store.memory.mute("mock", "面试", True)
            check(not store.memory.agenda("mock", now), "muted")
            store.memory.mute("mock", "面试", False)
            answer = say("phone", "面试原定哪天，现在呢？")
            check(original.due in answer and current.due in answer, "history")
            print("跨年改期与原计划核对通过")

            phone = core.current()
            check(core.begin(phone, "reply"), "begin")
            check(core.dispatch(phone, "reply", "a", 0, 800), "a")
            check(core.dispatch(phone, "reply", "b", 800, 1600, final=True), "b")
            event = dict(type="speech.cancel", event_id="interrupt", session_id="demo",
                         device_id="phone", epoch=2, turn_id="reply",
                         payload=dict(played_ms=1180, reason="barge_in"))
            check(core.accept("phone", event) and not core.accept("phone", event), "duplicate")
            check(core.request("pc", 2) and core.stopped("phone", 2), "stop")
            receipt = core.receipt("reply")
            check(receipt.completed == ("a",) and receipt.played_ms == 1180, "partial")
            check(not core.begin(phone, "late") and not core.accept("phone", event), "late")
            check(core.begin(core.current(), "resume"), "new turn")
            check(core.dispatch(core.current(), "resume", "b", 0, 800, final=True), "resume b")
            check(core.accept("pc", dict(type="speech.finished", event_id="end", session_id="demo",
                                         device_id="pc", epoch=3, turn_id="resume",
                                         payload=dict(played_ms=800))), "finish")
            print("断连换主、打断、重复与迟到事件、未完整句重新派发通过")

            chat.toggle_private()
            say("pc", "私密合成标记，面试取消了")
            chat.toggle_private()
            check(store.memory.agenda("mock", now) == [current], "private")
            store.memory.forget("mock", "面试")
            expected = digest(store.db)
            check(store.archive.verify() > 0, "journal")
        path.rename(path.with_suffix(".retained"))
        with cli_store(path, recover=True) as restored:
            check(digest(restored.db) == expected, "restore")
            restored.timeline.build()
            check(not restored.memory.agenda("mock", now), "agenda")
            check(not restored.memory.versions("mock", "面试"), "facts")
            check(not restored.timeline.find("mock", "面试"), "timeline")
            check(not restored.timeline.find("mock", "私密合成标记"), "private text")
            check(not review(restored.memory, "mock", now).topics, "review")
            check(not diary(restored.db, "mock", "kurisu-v3", now).sources, "diary")
            check(not restored.db.execute("SELECT 1 FROM turns").fetchone(), "raw")
            print("私密隔离、旧快照加增量恢复、重建后删除核对通过")


if __name__ == "__main__":
    run()
