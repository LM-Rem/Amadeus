"""Exercise the default desktop history threshold with a synthetic, isolated store."""
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

from amadeus.core import Store
from amadeus.providers import Mock
from amadeus.session import Session


def run():
    with TemporaryDirectory() as temp:
        path = Path(temp)/"history.sqlite"
        store = Store(path)
        with closing(store.db) as db, db:
            db.executemany("""INSERT INTO turns(id,provider,question,answer,status)
                VALUES(?,'mock',?,'合成答复','done')""",
                ((str(i),f"第{i}次记录，今天在合成观测站整理各类观测材料。") for i in range(20000)))
            db.execute("UPDATE turns SET question='我开始做旅行相册' WHERE seq=1")
            db.execute("UPDATE turns SET question='我完成了旅行相册' WHERE seq=20000")
            db.execute("INSERT INTO episode_time SELECT id,1700000000+seq FROM turns")

        def until(event, state=None):
            while True:
                kind, value = session.events.get(timeout=15)
                if kind in ("fatal","error") or (kind=="index_progress" and value[0]=="failed"):
                    raise AssertionError((kind,value))
                if kind==event and (state is None or value[0]==state):
                    return value

        def close():
            session.request("exit")
            session.worker.join(5)
            assert not session.worker.is_alive()

        session = Session(path,Mock(0),idle_index=True)
        try:
            until("index_progress","running")
            session.request("index_control","pause")
            _, done = until("index_progress","paused")
            assert 0 < done < 20000
            session.request("send","旅行相册做完了吗？")
            assert "#20000" in until("recall_sources")
        finally:
            close()
        store = Store(path)
        with closing(store.db):
            assert store.timeline.preparation()==("paused",done)
            store.timeline.erase("mock",store.timeline.preview("mock",20000))
        session = Session(path,Mock(0),idle_index=True)
        try:
            session.request("center",("system",))
            assert until("index_progress")==("paused",done)
            session.request("index_control","resume")
            until("index_progress","ready")
            session.request("send","旅行相册做完了吗？")
            sources = until("recall_sources")
            assert "#1 " in sources and "#20000" not in sources
        finally:
            close()
        store = Store(path)
        with closing(store.db):
            assert store.timeline.indexed()
            assert not store.timeline.find("mock","我完成了旅行相册")
            assert store.db.execute("SELECT count(*) FROM episode_search").fetchone()==(19999,)
        print("20k desktop session: auto, pause, reopen, removal, resume and sources OK")


if __name__=="__main__":
    run()
