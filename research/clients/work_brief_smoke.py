"""Real Tk work draft controls. Never touches the live DB or system clipboard."""
from contextlib import closing
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic, sleep
import tkinter as tk
from unittest.mock import patch

from amadeus.core import Chat, Store
from amadeus.desktop import Window
from amadeus.providers import Mock
from amadeus.session import Session


def main():
    clock = int(datetime(2026, 12, 19, 13).timestamp())
    with TemporaryDirectory() as tmp:
        path = Path(tmp)/"draft.sqlite"
        store = Store(path)
        with closing(store.db):
            assert Chat(store, Mock(0), clock=lambda:clock).send("明天有面试",lambda _:None) == "done"
        root = tk.Tk()
        root.withdraw()
        errors, clipboard = [], []
        root.report_callback_exception = lambda _, exc, tb: errors.append(exc)

        def children(widget):
            for child in widget.winfo_children():
                yield child
                yield from children(child)

        with patch("amadeus.session.Chat",side_effect=lambda *a,**kw:Chat(*a,clock=lambda:clock,**kw)), \
                patch.object(root,"clipboard_clear",lambda:clipboard.clear()), \
                patch.object(root,"clipboard_append",clipboard.append):
            session = Session(path,Mock(0))
            window = Window(root,session)
            def wait():
                deadline = monotonic()+10
                while monotonic()<deadline:
                    root.update()
                    if errors:
                        raise errors[0]
                    if not window.busy:
                        return
                    sleep(.01)
                raise TimeoutError("Windows draft request")
            def click(label):
                next(w for w in children(root) if isinstance(w,tk.Button) and w["text"]==label).invoke()
                wait()
            try:
                wait()
                click("工作")
                click("会前简报草稿")
                editor = next(w for w in children(window.work.brief) if isinstance(w,tk.Text))
                assert "修订 #1" in editor.get("1.0","end")
                assert not clipboard
                editor.insert("end","自填内容")
                click("复制草稿")
                until = monotonic()+3
                while not clipboard and monotonic()<until:
                    root.update()
                    sleep(.008)
                assert len(clipboard)==1 and "自填内容" in clipboard[0]
                click("丢弃草稿")
                assert window.work.brief is None
                click("会前简报草稿")
                click("进入私密")
                assert window.private and not window.work
            finally:
                window.close()
                window.speaker.close()
                session.worker.join(5)
        store=Store(path)
        with closing(store.db):
            assert len(store.recent("mock")) == 1
    print("Windows Tk: select, edit, explicit copy, discard, private teardown, no new turns")


if __name__=="__main__":
    main()

