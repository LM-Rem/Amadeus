"""Withdrawn Tk smoke test. Only synthetic data in a temporary database."""
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic
import tkinter as tk
from amadeus.desktop import Window
from amadeus.session import Session
from amadeus.providers import Mock
from amadeus.motion import LIBRARY


def run():
    with TemporaryDirectory() as tmp:
        root = tk.Tk()
        root.withdraw()
        session = Session(Path(tmp) / "test.db", Mock(0), motion=LIBRARY.is_file(), persona="kurisu-v2")
        window = Window(root, session)
        assert "kurisu-v2" in root.title()
        errors = []
        root.report_callback_exception = lambda kind, err, trace: errors.append(err)
        def wait():
            until = monotonic() + 4
            while window.busy and monotonic() < until and not errors:
                root.update()
            if errors:
                raise errors[0]
            assert not window.busy
            return window.log.get("1.0", "end")
        try:
            wait()
            if LIBRARY.is_file():
                assert window.preview
                window.entry.insert(0, "实验成功了，好开心")
                window.send_btn.invoke()
                wait()
                preview = window.preview
                preview.render(monotonic())
                assert preview.last.smile > 0 and preview.find_withtag("rig")
                window.toggle_btn.invoke()
                assert not preview.visible
                window.toggle_btn.invoke()
                assert preview.visible
            window.entry.insert(0, "明天有面试")
            window.send_btn.invoke()
            assert "面接" in wait()
            window.privacy.invoke()
            assert "面接" not in wait() and window.private
            if window.preview:
                window.preview.render(monotonic())
                assert window.preview.last.smile == 0
            window.entry.insert(0, "你好")
            window.send_btn.invoke()
            assert "アマデウス" in wait()
            window.privacy.invoke()
            log = wait()
            assert "面接" in log and "アマデウス" not in log
            dialogs = []
            def hidden(title):
                win = tk.Toplevel(root)
                win.withdraw()
                dialogs.append(win)
                return win
            window.dialog = hidden
            window.library.invoke()
            wait()
            review_button, = [w for w in dialogs[-1].winfo_children()
                              if isinstance(w, tk.Button) and w.cget("text") == "记忆回顾"]
            review_button.invoke()
            wait()
            box, = [w for w in dialogs[-1].winfo_children() if isinstance(w,tk.Text)]
            assert "面试" in box.get("1.0", "end") and "待办" in box.get("1.0", "end")
            dialogs[-1].destroy()
            window.start("find", ("面接", None))
            wait()
            box, = [w for w in dialogs[-1].winfo_children() if isinstance(w,tk.Text)]
            assert "明天有面试" in box.get("1.0", "end")
            dialogs[-1].destroy()
            window.start("detail", "面试")
            wait()
            toggle, = [w for w in dialogs[-1].winfo_children()
                       if isinstance(w,tk.Button) and "暂停召回" in w.cget("text")]
            toggle.invoke()
            wait()
            assert "已暂停" in window.status.get()
            lists = []
            window.show_memory = lists.append
            window.library.invoke()
            wait()
            assert lists[0][0].key == "面试"
            window.start("forget", "面试")
            assert "面接" not in wait() and not lists[1]
            print("desktop smoke OK")
        finally:
            window.close()
            window.speaker.close()
            session.worker.join(2)


if __name__ == "__main__":
    run()
