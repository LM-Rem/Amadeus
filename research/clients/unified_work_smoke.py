"""Actual Windows Tk widgets using only a disposable, synthetic history."""
from contextlib import closing
from datetime import datetime
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic, sleep
import tkinter as tk
from unittest.mock import patch

from amadeus.core import Chat, Store, cli_store
from amadeus.desktop import Window
from amadeus.extraction import ZONE
from amadeus.pocket_import import FORMAT
from amadeus.providers import Mock
from amadeus.session import Session


def main(apk_fixture=None):
    fixed = int(datetime(2026, 12, 19, 13,tzinfo=ZONE).timestamp())
    with TemporaryDirectory() as temp:
        path = Path(temp)/"test.sqlite"
        with closing(Store(path).db):
            pass
        with cli_store(path) as store:
            chat=Chat(store,Mock(0),clock=lambda:fixed-7200)
            for question in ("我准备整理一本旅行相册","封面选图还没定","明天有面试"):
                chat.send(question,lambda _:None)
        item = Path(temp)/"export.json"
        item.write_text(json.dumps({"format":FORMAT,"turns":[
            {"at":fixed*1000,"question":"手机上的折纸模型","answer":"已经折好。"}
        ]},ensure_ascii=False),encoding="utf-8")
        if apk_fixture:
            fixture=Path(apk_fixture).resolve(strict=True)
            if not fixture.is_relative_to(Path("build/pocket-export-avd").resolve()):
                raise ValueError("Only use the synthetic Pocket emulator export.")
            item.write_bytes(fixture.read_bytes())
        root=tk.Tk()
        root.withdraw()
        errors=[]
        root.report_callback_exception=lambda _,exc,tb:errors.append(exc)

        def children(parent):
            for child in parent.winfo_children():
                yield child
                yield from children(child)

        with patch("amadeus.session.Chat", side_effect=lambda *a,**kw: Chat(*a,clock=lambda:fixed,**kw)):
            session=Session(path,Mock(0))
            window=Window(root,session)
            def wait():
                end=monotonic()+10
                while monotonic()<end:
                    root.update()
                    if errors:
                        raise errors[0]
                    if not window.busy:
                        root.update()
                        if not window.busy:
                            return
                    sleep(.01)
                raise TimeoutError("Windows action did not become ready")

            def button(text, parent=None):
                return next(w for w in children(parent or root) if isinstance(w,tk.Button) and w["text"]==text)

            def click(text, parent=None):
                button(text,parent).invoke()
                wait()

            try:
                wait()
                click("工作")
                click("开启本机建议",window.work.frame)
                def check_source(expected):
                    click("核对原文",window.work.frame)
                    source=window.work_source
                    assert any(expected in w.get("1.0","end") for w in children(source) if isinstance(w,tk.Text))
                    source.destroy()
                # The current agenda now has priority. Dismissing it must
                # preserve the established pending-follow-up path.
                check_source("明天有面试")
                click("忽略这条",window.work.frame)
                check_source("封面选图")
                click("忽略这条",window.work.frame)
                assert not any(isinstance(w,tk.Button) and w["text"]=="忽略这条" for w in children(window.work.frame))
                click("进入私密")
                assert window.private and not window.work
                click("返回普通")
                click("管理中心")
                center=window.center
                click("版本与恢复",center.win)
                with patch("tkinter.simpledialog.askstring",return_value="BACKUP"),patch("tkinter.messagebox.showinfo"):
                    click("导出加密快照",center.win)
                click("手机原文",center.win)
                with patch("tkinter.filedialog.askopenfilename",return_value=str(item)):
                    click("预览手机交接文件",center.win)
                    click("取消",center.win)
                    assert not center.page.rows
                    click("预览手机交接文件",center.win)
                    with patch("tkinter.messagebox.askyesno",return_value=True):
                        click("合并可加入的原文",center.win)
                    assert len(center.page.rows)==1
                    click("预览手机交接文件",center.win)
                    assert button("合并可加入的原文",center.win)["state"]=="disabled"
                    click("取消",center.win)
                    with patch("tkinter.messagebox.askyesno",return_value=True):
                        click("删除原文…",center.win)
                        wait()
                    assert not center.page.rows
                    click("预览手机交接文件",center.win)
                    assert button("合并可加入的原文",center.win)["state"]=="disabled"
                    click("取消",center.win)
            finally:
                window.close()
                window.speaker.close()
                session.worker.join(5)
        with cli_store(path) as store:
            assert not store.recent("pocket")
            assert len(store.recent("mock"))==3
            assert store.archive.verify()>0
        print("Windows work sidebar, source and dismiss; private isolation; Pocket cancel, backup, import, dedupe, erase and reimport rejection OK")


if __name__=="__main__":
    import argparse
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--apk-fixture")
    main(cli.parse_args().apk_fixture)

