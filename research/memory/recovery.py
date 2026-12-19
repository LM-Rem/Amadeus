"""Synthetic same-machine recovery exercise. Never opens the user's database."""
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter

from amadeus.core import Chat, cli_store
from amadeus.providers import Mock
from amadeus.archive import digest
from amadeus.review import review


def run():
    with TemporaryDirectory() as tmp:
        path = Path(tmp) / "synthetic.sqlite"
        with cli_store(path) as store:
            chat = Chat(store, Mock(0), "dual")
            def ask(question):
                assert_done = chat.send(question, lambda text: None)
                if assert_done != "done":
                    raise RuntimeError("incomplete")
            for i in range(1000):
                ask(f"第{i}次合成实验。怎样验证假设？")
            ask("明天有「星河」面试")
            ask("明天有「月光」面试")
            start = perf_counter()
            snap = store.archive.export()
            print("export+verify", round(perf_counter()-start,3), "bytes", snap.stat().st_size)
            start = perf_counter()
            ask("「月光」面试改到后天，因为场地维修")
            ask("「星河」面试取消了，因为航班停飞")
            ask("「星河」面试为什么取消了？")
            ask("「星河」面试是哪天")
            store.memory.forget("mock","面试-星河")
            for i in range(100):
                ask(f"后续合成实验 {i}。")
            print("changes", round(perf_counter()-start,3))
            expected = digest(store.db)
            print("delta rows", store.archive.verify())
        path.rename(path.with_suffix(".retained"))
        start = perf_counter()
        with cli_store(path, recover=True) as store:
            if digest(store.db) != expected:
                raise AssertionError("digest")
            if store.db.execute("SELECT 1 FROM turns WHERE question LIKE '%星河%' OR answer LIKE '%星河%'").fetchone():
                raise AssertionError("deleted text")
            if len(store.memory.versions("mock","面试-月光")) != 2:
                raise AssertionError("retained revisions")
            now = store.memory.versions("mock","面试-月光")[0].at
            report = str(review(store.memory, "mock", now))
            store.timeline.build()
            if "场地维修" not in report or "航班停飞" in report or store.timeline.find("mock", "航班停飞"):
                raise AssertionError("recovered reason mismatch")
            print("restore+verify", round(perf_counter()-start,3), "OK")


if __name__ == "__main__":
    run()
