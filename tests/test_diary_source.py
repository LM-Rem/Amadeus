from contextlib import closing
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic,sleep
import tkinter as tk
import unittest

from amadeus.core import Chat, Store
from amadeus.desktop import Window
from amadeus.providers import Mock
from amadeus.reflection import diary, diary_source
from amadeus.session import Session


class DiarySourceTest(unittest.TestCase):
    def test_stable_identity_and_pause(self):
        with TemporaryDirectory() as temp:
            store=Store(Path(temp)/"fixture.sqlite")
            with closing(store.db):
                now=int(datetime.now().timestamp())
                chat=Chat(store,Mock(0),"dual",clock=lambda:now)
                chat.send("经历「灯塔」：第一份原文",lambda _:None)
                card="kurisu-v3"
                view=diary(store.db,"mock",card,now)
                original,=view.sources
                def resolve():
                    return diary_source(store,"mock",card,now,view.day.isoformat(),original.turn_id)
                self.assertIn("第一份原文",resolve())
                store.memory.put("mock","灯塔","合成主题",now)
                store.memory.mute("mock","灯塔",True)
                with self.assertRaises(ValueError):
                    resolve()
                store.memory.mute("mock","灯塔",False)
                store.timeline.erase("mock",store.timeline.preview("mock",original.seq))
                chat.send("经历「灯塔」：同编号的另一条原文",lambda _:None)
                self.assertEqual(diary(store.db,"mock",card,now).sources[0].seq,original.seq)
                with self.assertRaises(ValueError):
                    resolve()

    def test_actual_hidden_windows_diary_view(self):
        try:
            root=tk.Tk()
        except tk.TclError:
            self.skipTest("Tk display unavailable")
        root.withdraw()
        with TemporaryDirectory() as temp:
            path=Path(temp)/"fixture.sqlite"
            store=Store(path)
            with closing(store.db):
                Chat(store,Mock(0),"dual").send("经历「灯塔」：合成核对文本",lambda _:None)
            session=Session(path,Mock(0))
            window=Window(root,session)
            errors=[]
            root.report_callback_exception=lambda _,value,tb:errors.append(value)
            def widgets(widget):
                for child in widget.winfo_children():
                    yield child
                    yield from widgets(child)
            def wait_until(condition):
                stop=monotonic()+5
                while monotonic()<stop:
                    root.update()
                    if errors:
                        raise errors[0]
                    if condition():
                        return
                    sleep(.01)
                self.fail("diary action did not finish")
            try:
                wait_until(lambda:not window.busy)
                window.start("diary")
                def buttons():
                    return [w for w in widgets(root) if isinstance(w,tk.Button) and w["text"]=="核对所选原文"]
                wait_until(lambda:not window.busy and buttons())
                buttons()[0].invoke()
                def sources():
                    return [w for w in root.winfo_children() if isinstance(w,tk.Toplevel) and w.title()=="日记 · 核对原文"]
                wait_until(lambda:not window.busy and sources())
                self.assertTrue(any("合成核对文本" in w.get("1.0","end") for w in widgets(sources()[0]) if isinstance(w,tk.Text)))
                sources()[0].destroy()
                window.start("private")
                wait_until(lambda:window.private and not window.busy)
                window.start("diary_source",("2026-12-19","placeholder"))
                wait_until(lambda:not window.busy)
                self.assertFalse(sources())
            finally:
                window.close()
                window.speaker.close()
                session.worker.join(5)

