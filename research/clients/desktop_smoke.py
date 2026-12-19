"""Withdrawn Tk smoke test. Only synthetic data in a temporary database."""
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic
import tkinter as tk
from unittest.mock import patch
from amadeus.local import GEMMA, Ollama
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
            window.entry.insert(0, "我开始做北辰原型了")
            window.send_btn.invoke()
            wait()
            window.entry.insert(0, "上次北辰原型做到哪了？")
            window.send_btn.invoke()
            recalled = wait()
            assert "还没做完" in recalled and "本机回忆" in recalled
            window.entry.insert(0, "那是哪天说的？")
            window.send_btn.invoke()
            assert "按北京时间算" in wait()
            for label, expected in (("自然经历", "可跟进"), ("日记预览", "没有可用的来源")):
                window.library.invoke()
                wait()
                button, = [button for frame in dialogs[-1].winfo_children()
                           if isinstance(frame, tk.Frame) for button in frame.winfo_children()
                           if isinstance(button, tk.Button) and button.cget("text") == label]
                button.invoke()
                wait()
                box, = [w for w in dialogs[-1].winfo_children() if isinstance(w, tk.Text)]
                assert expected in box.get("1.0", "end")
                if label == "自然经历":
                    button, = [w for w in dialogs[-1].winfo_children()
                               if isinstance(w, tk.Button) and w.cget("text") == "跟进预览"]
                    button.invoke()
                    wait()
                    box, = [w for w in dialogs[-1].winfo_children() if isinstance(w, tk.Text)]
                    assert "北辰原型" in box.get("1.0", "end")
                    dialogs[-1].destroy()
                    model = Ollama(GEMMA)
                    def click(text):
                        button, = [w for row in dialogs[-1].winfo_children()
                                   if isinstance(row, tk.Frame) for w in row.winfo_children()
                                   if isinstance(w, tk.Button) and w.cget("text") == text]
                        button.invoke()
                        wait()
                    before = window.log.get("1.0", "end")
                    with patch.object(session, "provider", model), patch.object(
                            model, "stream", side_effect=lambda _, emit: emit("試作って面白いね。｜北辰原型很有趣。")) as stream:
                        window.start("followup")
                        wait()
                        click("说句感想")
                        entry, = [w for row in dialogs[-1].winfo_children()
                                  if isinstance(row, tk.Frame) for w in row.winfo_children()
                                  if isinstance(w, tk.Entry)]
                        entry.insert(0, "改天再说")
                        click("演练接话")
                        box, = [w for w in dialogs[-1].winfo_children() if isinstance(w, tk.Text)]
                        assert "不再追问" in box.get("1.0", "end")
                        assert window.log.get("1.0", "end") == before
                        stream.assert_called_once()
                dialogs[-1].destroy()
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
            window.entry.insert(0, "问观点「展板」：标题放哪里？")
            window.send_btn.invoke()
            wait()
            original = window.show_self_view
            def review_opinion(label, rows):
                assert len(rows) == 1
                original(label, rows)
                button, = [w for w in dialogs[-1].winfo_children()
                           if isinstance(w, tk.Button) and "复议观点" in w.cget("text")]
                with patch("amadeus.desktop.simpledialog.askinteger", return_value=rows[0].source.seq):
                    button.invoke()
            window.show_self_view = review_opinion
            window.start("self_view", ("展板", None))
            wait()
            assert window.entry.get().startswith("复议观点「展板」#")
            window.entry.insert("end", "场地变了")
            window.send_btn.invoke()
            wait()
            window.show_self_view = original
            window.start("self_view", ("展板", None))
            wait()
            box, = [w for w in dialogs[-1].winfo_children() if isinstance(w, tk.Text)]
            assert "复议 · 依据 #" in box.get("1.0", "end")
            dialogs[-1].destroy()
            print("desktop smoke OK")
        finally:
            window.close()
            window.speaker.close()
            session.worker.join(2)


if __name__ == "__main__":
    run()
