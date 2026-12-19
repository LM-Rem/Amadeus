"""Actual Windows management launcher with a disposable labelled-episode store."""
from gc import collect
import os
from pathlib import Path
import re
import sys
from tempfile import TemporaryDirectory
from time import monotonic,sleep
import tkinter as tk
from unittest.mock import patch

from amadeus import desktop
from amadeus.core import Chat, cli_store
from amadeus.local import Ollama,GEMMA
from amadeus.management import page
from amadeus.providers import Mock


def run():
    repo=Path(__file__).resolve().parents[2]
    args=re.search(r"-m amadeus.desktop ([^\r\n]+)",(repo/"Amadeus-Memory.cmd").read_text("ascii"))[1].split()
    window=desktop.Window
    errors=[]

    def children(widget):
        for child in widget.winfo_children():
            yield child
            yield from children(child)

    with TemporaryDirectory(prefix="amadeus-episode-directory-") as tmp:
        path=Path(tmp)/"Amadeus"/"p1.sqlite3"
        with cli_store(path) as store:
            local=Chat(store,Ollama(GEMMA),"dual")
            for q in ("经历「灯罩A」：先用浅蓝薄纸做合成灯罩。",
                      "更正经历「灯罩a」：合成更正为灰纸。",
                      "经历「无关联主题」：合成测试专用。"):
                assert local.send(q,lambda _:None)=="done"
            assert Chat(store,Mock(0),"dual").send("经历「模式外」：不出现在本机 Gemma 目录。",lambda _:None)=="done"
            store.archive.export()

        def launch(root,session,style,**options):
            root.withdraw()
            ui=window(root,session,style,**options)
            assert Path(session.path)==path
            root.report_callback_exception=lambda _kind,value,_trace:errors.append(value)

            def until(predicate, seconds=6):
                deadline=monotonic()+seconds
                while monotonic()<deadline:
                    root.update()
                    if errors:
                        raise errors[0]
                    if predicate():
                        return
                    sleep(.007)
                raise AssertionError("experience directory verification timed out")

            def button(parent,title):
                return next(w for w in children(parent) if isinstance(w,tk.Button) and w.cget("text")==title)

            def verify():
                try:
                    until(lambda:not ui.busy and ui.center is not None and ui.center.page is not None)
                    center=ui.center
                    button(center.win,"经历目录").invoke()
                    until(lambda:not ui.busy and center.page.section=="episodes")
                    assert [row.value for row in center.page.rows]==["无关联主题","灯罩a"]
                    control=next(w for w in children(center.body) if isinstance(w,tk.Entry))
                    control.insert(0,"罩Ａ")
                    button(center.body,"搜索").invoke()
                    until(lambda:not ui.busy and center.page.query=="罩Ａ")
                    assert [item.value for item in center.page.rows]==["灯罩a"]
                    button(center.win,"打开经历时间线").invoke()
                    until(lambda:not ui.busy)
                    details=next(w for w in root.winfo_children() if isinstance(w,tk.Toplevel)
                                 and w.title()=="经历时间线 · 灯罩a")
                    text=next(w for w in children(details) if isinstance(w,tk.Text)).get("1.0","end")
                    assert all(t in text for t in ("#1","#2","先用浅蓝薄纸","合成更正为灰纸"))
                    details.destroy()

                    # Remove the base through the existing original-turn path.
                    ui.start("center",("timeline","先用浅蓝薄纸",None))
                    until(lambda:not ui.busy and center.page.section=="timeline")
                    assert center.page.rows[0].seq==1
                    with patch("tkinter.messagebox.askyesno",return_value=True):
                        button(center.win,"删除原文…").invoke()
                        until(lambda:not ui.busy and not center.page.rows)
                    button(center.win,"经历目录").invoke()
                    until(lambda:not ui.busy and center.page.section=="episodes")
                    assert [item.value for item in center.page.rows]==["无关联主题"]

                    ui.privacy.invoke()
                    until(lambda:not ui.busy and ui.private)
                    assert not center.win.winfo_exists()
                    ui.start("center",("episodes","",None))
                    until(lambda:not ui.busy)
                    assert not center.win.winfo_exists()
                    print("Manage launcher: catalog, partial lookup, source notes, removal and private isolation OK",flush=True)
                except BaseException as exc:
                    errors.append(exc)
                finally:
                    ui.close()

            root.after(100,verify)
            return ui

        with patch.dict(os.environ,{"LOCALAPPDATA":tmp}),patch.object(sys,"argv",["desktop",*args]), \
             patch.object(desktop,"Window",launch), \
             patch.object(Ollama,"prepare",side_effect=AssertionError("directory must not use a model")):
            desktop.main()
        if errors:
            raise errors[0]
        collect()
        path.rename(path.with_suffix(".original"))
        with cli_store(path,recover=True) as recovery:
            rows=page(recovery,"ollama","kurisu-v3","episodes").rows
            assert [r.value for r in rows]==["无关联主题"]
            assert not recovery.timeline.find("ollama","先用浅蓝薄纸")
            recovery.archive.verify()
        print("Synthetic local archive: restored directory does not revive the deleted base",flush=True)


if __name__=="__main__":
    run()
