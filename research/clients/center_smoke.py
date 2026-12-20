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
        root.attributes("-alpha",0)
        root.option_add("*Toplevel.takeFocus",0)
        def hide_dialog(event):
            if isinstance(event.widget,tk.Toplevel):
                event.widget.attributes("-alpha",0)
        root.bind_all("<Map>",hide_dialog,add="+")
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
                             "更正经历「北辰」：仅完成提纲","「北辰」后来有更正吗？","明天有面试","改到后天"):
                window.entry.insert(0,question)
                window.send()
                wait()
                if question.endswith("更正吗？"):
                    transcript = window.log.get("1.0","end")
                    assert "最后一条是你的更正" in transcript and "更正  仅完成提纲" in transcript
            window.manage.invoke()
            wait()
            center = window.center
            assert len(center.page.rows)==6
            click("核对修订")
            detail, = [w for w in children(root) if isinstance(w,tk.Toplevel) and "修订记录" in w.title()]
            detail.destroy()
            wait()
            listing, = [w for w in children(center.body) if isinstance(w,tk.Listbox)]
            listing.selection_clear(0,"end")
            listing.selection_set(5)
            listing.event_generate("<<ListboxSelect>>")
            wait()
            assert center.selected==5, (center.selected,listing.curselection())
            assert "后续更正 #4" in center.page.rows[5].trails[0].summary
            click("核对经历与关联")
            history, = [w for w in children(root) if isinstance(w,tk.Toplevel) and "经历时间线" in w.title()]
            assert any("答辩需要初版" in w.get("1.0","end") for w in children(history) if isinstance(w,tk.Text))
            history.destroy()
            wait()
            click("收藏原文")
            click("我的收藏")
            assert center.page.rows[0].seq==1
            click("取消收藏")
            click("时间线")
            click("收藏原文")
            click("我的收藏")
            assert len(center.page.rows)==1 and center.page.rows[0].seq==6
            click("回看当天")
            assert center.page.section=="day" and center.page.rows[0].favorite
            click("取消收藏")
            click("我的收藏")
            assert not center.page.rows
            click("经历图谱")
            assert center.page.rows[0].value==("港湾","北辰")
            click("记忆与修订")
            assert len(center.page.rows)==2
            click("查看来源与管理")
            click("暂停召回，保留记录")
            assert "已暂停" in center.page.rows[0].title
            click("版本与恢复")
            click("刷新状态")
            assert "已登记 0 个安装" in center.page.cache_status
            assert "共登记 0 个安装" in center.page.history_status
            click("准备索引")
            end = monotonic()+5
            while center.index_button["text"]!="已就绪":
                wait()
                if monotonic()>end:
                    raise TimeoutError("index preparation")
                sleep(.01)
            with patch("tkinter.simpledialog.askstring",return_value="BACKUP"), patch("tkinter.messagebox.showinfo") as message:
                click("导出加密快照")
                assert center.page.archived
                click("恢复演练")
                assert "通过" in message.call_args.args[1]
                click("重建原文索引")
            from amadeus.pocket_import import Entry, Plan, Turn
            synthetic = Turn(1797648000000,"合成手机摘记","测试完毕")
            window.start("pocket_apply",Plan((Entry(synthetic,"new"),)))
            wait()
            click("手机原文")
            assert len(center.page.rows)==1
            with patch("tkinter.messagebox.askyesno",return_value=False) as confirm:
                click("删除原文…")
                assert "核对撤回" in confirm.call_args.args[1] and len(center.page.rows)==1
            with patch("tkinter.messagebox.askyesno",return_value=True):
                click("删除原文…")
                assert not center.page.rows
            print("Pocket deletion notice, cancellation and confirmation OK")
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
            assert not store.recent("pocket")
            assert store.db.execute("SELECT removed,digest FROM pocket_receipts").fetchall()==[(1,"")]
        print("empty-store recovery after deletion OK")


if __name__ == "__main__":
    run()
