"""Hidden desktop trial with a synthetic PNG and a disposable local database."""
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic
import tkinter as tk
from unittest.mock import patch

from amadeus.desktop import Window
from amadeus.local import GEMMA, Ollama
from amadeus.session import Session
from research.personality.model_trial import panel, api


def run():
    if api("ps")["models"]:
        raise SystemExit("请等本机模型卸载后再运行。")
    with TemporaryDirectory() as tmp:
        path = Path(tmp)/"panel.png"
        path.write_bytes(panel(False))
        root = tk.Tk()
        root.withdraw()
        session = Session(Path(tmp)/"sample.db", Ollama(GEMMA))
        window = Window(root, session)
        errors, dialogs = [], []
        root.report_callback_exception = lambda kind, err, trace: errors.append(err)
        def wait():
            deadline = monotonic()+150
            while window.busy and monotonic() < deadline and not errors:
                root.update()
            if errors:
                raise errors[0]
            assert not window.busy
            return window.log.get("1.0","end")
        def dialog(title):
            win = tk.Toplevel(root)
            win.withdraw()
            dialogs.append(win)
            return win
        window.dialog = dialog
        def button(text):
            return next(w for w in dialogs[-1].winfo_children()
                        if isinstance(w,tk.Button) and w.cget("text")==text)
        try:
            wait()
            window.privacy.invoke()
            wait()
            assert window.picture_btn.cget("state") == "disabled"
            window.privacy.invoke()
            wait()
            window.entry.insert(0,"读出顶部数字和较高柱的颜色、位置。只回答数字、颜色、左或右。")
            with patch("amadeus.desktop.filedialog.askopenfilename",return_value=str(path)):
                window.picture_btn.invoke()
                button("取消").invoke()
                assert not window.busy and window.entry.get()
                window.picture_btn.invoke()
                path.write_bytes(panel(True))
                button("发送图片并保存问答").invoke()
            log = wait()
            print(log, flush=True)
            assert all(word in log for word in ("27","红","左")) and "45" not in log
            window.start("find",("图片",None))
            wait()
            box, = [w for w in dialogs[-1].winfo_children() if isinstance(w,tk.Text)]
            assert "查看图片副本" in box.get("1.0","end")
            dialogs[-1].destroy()
            window.start("view_picture",1)
            wait()
            assert any(isinstance(w,tk.Label) and w.cget("image") for w in dialogs[-1].winfo_children())
            dialogs[-1].destroy()
            with patch("amadeus.desktop.messagebox.askyesno",return_value=True):
                window.start("preview",1)
                wait()
                root.update()
                assert "27" not in wait()
            print("picture smoke OK")
        finally:
            window.close()
            window.speaker.close()
            session.worker.join(3)
            api("generate",{"model":GEMMA,"keep_alive":0,"stream":False})


if __name__=="__main__":
    run()
