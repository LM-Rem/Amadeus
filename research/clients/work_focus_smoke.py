"""Exercise the live Windows launcher widgets against a disposable ordinary store."""
from contextlib import closing
from gc import collect
from datetime import datetime
import json
import os
from pathlib import Path
import re
import sys
from tempfile import TemporaryDirectory
from time import monotonic, sleep
import tkinter as tk
from unittest.mock import patch

from amadeus import desktop
from amadeus.core import Chat, Store
from amadeus.extraction import ZONE
from amadeus.local import GEMMA, Ollama
from amadeus.providers import Mock


class Seed(Mock):
    name = "ollama"

    def stream(self,*_):
        raise AssertionError("an agenda fixture unexpectedly invoked a model")


def run():
    repo=Path(__file__).resolve().parents[2]
    args=re.search(r"-m amadeus.desktop ([^\r\n]+)",(repo/"Amadeus-Live2D.cmd").read_text("ascii"))[1].split()
    original=desktop.Window
    clock=[int(datetime(2026,12,19,12,tzinfo=ZONE).timestamp())]
    fresh=clock[0]+3700
    clipboard, failures, observations = [], [], []
    with TemporaryDirectory(prefix="amadeus-work-focus-") as tmp:
        path=Path(tmp)/"Amadeus"/"p1.sqlite3"
        path.parent.mkdir()
        # Seed through the same normal business rule, not a fabricated revision.
        store=Store(path)
        with closing(store.db):
            assert Chat(store,Seed(0),clock=lambda:clock[0]).send("今天有面试",lambda _:None)=="done"
        clock[0]=fresh
        run_no=[0]
        def top(root,session,style,**options):
            root.withdraw()
            ui=original(root,session,style,**options)
            assert Path(session.path)==path and ui.voiced.get() and style=="F1"
            assert session.provider.model == GEMMA
            ui.voiced.set(False)
            def wait(predicate, seconds=6):
                end=monotonic()+seconds
                while monotonic()<end:
                    root.update()
                    if failures:
                        raise failures[0]
                    if predicate():
                        return
                    sleep(.008)
                raise AssertionError("expected work-focus stage timed out")
            def children(widget):
                for child in widget.winfo_children():
                    yield child
                    yield from children(child)
            def buttons(text):
                return [w for w in children(root) if isinstance(w,tk.Button) and w.cget("text")==text]
            def click(text):
                wait(lambda:bool(buttons(text)))
                buttons(text)[0].invoke()
                wait(lambda:not ui.busy)
            def badge():
                return ui.work_btn.cget("text")
            def idle():
                wait(lambda:not ui.busy and ui.work_query is None)
            def send(line):
                ui.entry.insert(0,line)
                ui.send_btn.invoke()
                idle()
            def done():
                try:
                    idle()
                    assert badge()=="工作" and ui.work is None
                    if run_no[0]==0:
                        ui.work_btn.invoke()
                        click("开启本机建议")
                        idle()
                        assert badge()=="工作 · 1"
                        assert not clipboard
                        assert len(buttons("为这条起草")) == 1
                        click("核对原文")
                        assert ui.work_source and ui.work_source.winfo_exists()
                        assert any(isinstance(w,tk.Text) and "今天有面试" in w.get("1.0","end")
                                   for w in children(ui.work_source))
                        ui.work_source.destroy()
                        click("忽略这条")
                        assert badge()=="工作"
                        observations.append("normal default, explicit opt-in, one source-linked card, ignored")
                    else:
                        # The opt-in and ignore persist across separate desktop runs.
                        ui.work_btn.invoke()
                        idle()
                        assert buttons("关闭本机建议") and not buttons("为这条起草")
                        send("面试改到明天")
                        assert badge()=="工作"  # just discussed; cooling down
                        clock[0]+=3700
                        ui._refresh_work_surface()
                        idle()
                        assert badge()=="工作 · 1"
                        assert "面试" not in badge() and len(buttons("为这条起草")) == 1
                        click("当天再看")
                        idle()
                        assert badge()=="工作" and not buttons("为这条起草")
                        click("撤销暂缓")
                        idle()
                        assert badge()=="工作 · 1"
                        click("一小时后再看")
                        idle()
                        assert badge()=="工作" and buttons("撤销暂缓")
                        clock[0]+=3600
                        ui._refresh_work_surface()
                        idle()
                        assert badge()=="工作 · 1" and not buttons("撤销暂缓")
                        observations.append("defer to due date, undo, hour hold and revalidation OK")
                        print(observations[-1],flush=True)
                        click("为这条起草")
                        editor=next(w for w in children(ui.work.brief) if isinstance(w,tk.Text))
                        editor.insert("end","会前测试自填内容。")
                        click("刷新建议")
                        assert "会前测试自填内容" in editor.get("1.0","end")
                        click("复制草稿")
                        wait(lambda: len(clipboard)==1)
                        kept=clipboard[0]
                        assert "会前测试自填内容" in kept
                        # Out-of-band *fixture* update: simulate a change just
                        # before explicit copy, without a prior UI invalidation.
                        store=Store(path)
                        with closing(store.db):
                            Chat(store,Seed(0),clock=lambda:clock[0]).send("面试改到后天",lambda _:None)
                        click("复制草稿")
                        wait(lambda:ui.work.brief is None and ui.work_query is None)
                        assert clipboard==[kept] and badge()=="工作"
                        # Replace with a new valid revision and test that the
                        # foreground presentation expires without a new query.
                        send("面试改到明天")
                        clock[0]+=3700
                        ui._refresh_work_surface()
                        idle()
                        assert badge()=="工作 · 1"
                        ui._show_work_badge(monotonic()+.08)
                        wait(lambda:badge()=="工作")
                        assert ui.work_query is None
                        ui._refresh_work_surface()
                        idle()
                        assert badge()=="工作 · 1"
                        # Reopening after expiry can check again; deleting the
                        # underlying persistent source removes it instead.
                        send("面试取消了")
                        assert badge()=="工作"
                        click("进入私密")
                        assert ui.private and ui.work is None and badge()=="工作"
                        observations.append("desktop restart, new revision/cooldown, copy proof, expiry, cancellation, private")
                    print(json.dumps({"run":run_no[0]+1,"verified":observations[-1]},ensure_ascii=False),flush=True)
                except BaseException as exc:
                    failures.append(exc)
                finally:
                    ui.close()
            root.report_callback_exception=lambda _kind,error,_trace:failures.append(error)
            with patch.object(ui.avatar,"show",lambda:None), \
                    patch.object(root,"clipboard_clear",clipboard.clear),patch.object(root,"clipboard_append",clipboard.append):
                root.after(100,done)
                root.mainloop()
            root.mainloop=lambda:None
            return ui
        with patch.dict(os.environ,{"LOCALAPPDATA":tmp}),patch.object(sys,"argv",["desktop",*args]), \
                patch.object(desktop,"Window",top),patch.object(desktop.LocalOllama,"start",return_value=True), \
                patch("amadeus.session.Chat",side_effect=lambda *a,**kw:Chat(*a,clock=lambda:clock[0],**kw)), \
                patch.object(Ollama,"prepare",side_effect=AssertionError("no work model request allowed")):
            desktop.main()
            if failures:
                raise failures[0]
            # Complete Tk destruction on its creating thread before another
            # startup allocates objects in Session/Speaker workers.
            collect()
            run_no[0]=1
            desktop.main()
            if failures:
                raise failures[0]
            collect()


if __name__ == "__main__":
    run()

