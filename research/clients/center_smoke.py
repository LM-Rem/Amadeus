"""Synthetic Tk exercise of the memory center and empty-store recovery."""
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic, sleep
import tkinter as tk
from unittest.mock import patch

from amadeus.core import cli_store
from amadeus.desktop import Window, recover_missing
from amadeus.providers import Mock
from amadeus.session import Session


def run():
    with TemporaryDirectory() as temp:
        path = Path(temp)/"center.sqlite"
        root = tk.Tk()
        root.withdraw()
        session = Session(path,Mock(0))
        window = Window(root,session)
        errors = []
        root.report_callback_exception = lambda _,exc,tb: errors.append(exc)

        def wait():
            end = monotonic()+6
            while True:
                root.update()
                if errors:
                    raise errors[0]
                if not window.busy:
                    return
                if monotonic() > end:
                    raise TimeoutError()
                sleep(.01)

        def children(parent):
            for child in parent.winfo_children():
                yield child
                yield from children(child)

        def click(text):
            button, = [w for w in children(root) if isinstance(w,tk.Button) and w["text"]==text]
            button.invoke()
            wait()

        try:
            wait()
            for question in ("经历「北辰」：完成初版","经历「港湾」：准备答辩","关联经历「港湾」「北辰」：答辩需要初版",
                             "明天有面试","改到后天"):
                window.entry.insert(0,question)
                window.send()
                wait()
            window.manage.invoke()
            wait()
            center = window.center
            assert len(center.page.rows)==5
            click("经历图谱")
            assert center.page.rows[0].value==("港湾","北辰")
            click("记忆与修订")
            assert len(center.page.rows)==2
            click("查看来源与管理")
            click("暂停召回，保留记录")
            assert "已暂停" in center.page.rows[0].title
            click("版本与恢复")
            with patch("tkinter.simpledialog.askstring",return_value="BACKUP"), patch("tkinter.messagebox.showinfo") as message:
                click("导出加密快照")
                assert center.page.archived
                click("恢复演练")
                assert "通过" in message.call_args.args[1]
                click("重建原文索引")
            click("经历图谱")
            with patch("tkinter.messagebox.askyesno",return_value=True):
                click("删除关联…")
                wait()
            assert not center.page.rows
            print("timeline, graph, revisions, pause, backup, verification, deletion OK")
        finally:
            window.close()
            window.speaker.close()
            session.worker.join(5)
        path.rename(path.with_suffix(".retained"))
        with patch("tkinter.simpledialog.askstring",return_value=None):
            assert not recover_missing(None,path) and not path.exists()
        with patch("tkinter.simpledialog.askstring",return_value="RESTORE"):
            assert recover_missing(None,path)
        with cli_store(path) as store:
            assert len(store.memory.versions("mock","面试"))==2
            assert store.memory.hidden("mock")=={"面试"}
            assert not store.timeline.find("mock","答辩需要初版")
        print("empty-store recovery after deletion OK")


if __name__ == "__main__":
    run()
