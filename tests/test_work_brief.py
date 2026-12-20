from contextlib import closing
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from amadeus import work_brief
from amadeus.core import Chat, Refused, Store
from amadeus.providers import Mock


class WorkBriefTest(unittest.TestCase):
    def test_revalidate_reschedule_private_and_deleted_source(self):
        a = int(datetime(2026, 12, 19, 13).timestamp())
        with TemporaryDirectory() as tmp:
            store = Store(Path(tmp)/"fixture.sqlite")
            with closing(store.db):
                chat = Chat(store,Mock(0),clock=lambda: a)
                self.assertEqual(chat.send("明天有面试",lambda _:None),"done")
                item, = work_brief.recent(store,"mock",a)
                changes = store.db.total_changes
                draft = work_brief.render(store,"mock",a,item.token)
                self.assertIn(item.due,draft)
                self.assertIn("目标：［填写］",draft)
                self.assertIn(f"修订 #{item.revision}",draft)
                self.assertEqual(changes,store.db.total_changes)
                with self.assertRaises(Refused):
                    work_brief.render(store,"mock",a,item.token,private=True)
                with self.assertRaises(Refused):
                    work_brief.render(store,"deepseek",a,item.token)
                self.assertEqual(chat.send("改到后天",lambda _:None),"done")
                with self.assertRaises(Refused):
                    work_brief.render(store,"mock",a,item.token)
                updated, = work_brief.recent(store,"mock",a)
                self.assertNotEqual(updated.due,item.due)
                store.memory.forget("mock",updated.key)
                with self.assertRaises(Refused):
                    work_brief.render(store,"mock",a,updated.token)


    def test_current_outside_sidebar_projection_and_denials(self):
        a = int(datetime(2026, 12, 19, 13).timestamp())
        wrong_store, store = Store(":memory:"), Store(":memory:")
        with closing(wrong_store.db), closing(store.db):
            chat = Chat(store,Mock(0),clock=lambda: a)
            def send(text):
                self.assertEqual(chat.send(text,lambda _:None),"done")
            send("下周五有「远处」面试")
            far, = work_brief.recent(store,"mock",a)
            for label in ("甲", "乙", "丙"):
                send(f"明天有「{label}」面试")
            self.assertEqual(len(work_brief.recent(store,"mock",a)),3)
            self.assertNotIn(far,work_brief.recent(store,"mock",a))
            before=store.db.total_changes
            self.assertEqual(work_brief.current(store,"mock",a,far.token),far)
            self.assertEqual(store.db.total_changes,before)
            for target,scope,now,token,private in (
                (wrong_store,"mock",a,far.token,False),
                (store,"deepseek",a,far.token,False),
                (store,"mock",a,far.token,True),
                (store,"mock",a,(far.revision,"other-source"),False),
                (store,"mock",a,(True,far.source),False),
                (store,"mock",a,list(far.token),False),
                (store,"mock",10**100,far.token,False),
                (store,"mock",a+90*86400,far.token,False),
            ):
                with self.assertRaises(Refused):
                    work_brief.current(target,scope,now,token,private=private)
            store.memory.mute("mock",far.key,True)
            with self.assertRaises(Refused):
                work_brief.current(store,"mock",a,far.token)
            store.memory.mute("mock",far.key,False)
            self.assertEqual(work_brief.current(store,"mock",a,far.token),far)
            send("「远处」面试取消了")
            with self.assertRaises(Refused):
                work_brief.current(store,"mock",a,far.token)

    def test_date_report_revalidates_scope_history_and_deletion(self):
        now = int(datetime(2026, 12, 19, 13).timestamp())
        store = Store(":memory:")
        with closing(store.db):
            chat = Chat(store, Mock(0), clock=lambda: now)
            def send(text):
                self.assertEqual(chat.send(text, lambda _:None), "done")
                return work_brief.recent(store, "mock", now)[0]
            def report(item):
                return work_brief.date_report(store, "mock", now, item.token)
            first = send("明天有面试")
            self.assertIn("没有可核对的其他日期", report(first))
            second = send("面试改到后天，因为考官出差")
            last = send("面试改到下周五")
            changes = store.db.total_changes
            text = report(last)
            self.assertIn("当前日期  " + last.due, text)
            self.assertIn("最早可核对日期  " + first.due, text)
            self.assertIn("上次变更前  " + second.due, text)
            self.assertIn("记录的原因  考官出差", text)
            self.assertIn(f"原文 #{first.seq}", text)
            self.assertEqual(store.db.total_changes, changes)
            with self.assertRaises(Refused):
                report(second)
            with self.assertRaises(Refused):
                work_brief.date_report(store, "mock", now, last.token, private=True)
            store.memory.mute("mock", last.key, True)
            with self.assertRaises(Refused):
                report(last)
            store.memory.mute("mock", last.key, False)
            store.memory.forget("mock", last.key)
            with self.assertRaises(Refused):
                report(last)
            new = send("明天有面试")
            self.assertNotIn("考官出差", report(new))
            self.assertIn("没有可核对的其他日期", report(new))

    def test_open_dates_from_actual_work_sidebar(self):
        import tkinter as tk
        from time import monotonic, sleep
        from amadeus.desktop import Window
        from amadeus.session import Session

        try:
            root = tk.Tk()
        except tk.TclError:
            self.skipTest("Tk display unavailable")
        root.withdraw()
        with TemporaryDirectory() as folder:
            path = Path(folder) / "ordinary.sqlite"
            store = Store(path)
            with closing(store.db):
                chat = Chat(store, Mock(0), "dual")
                for message in ("明天有面试", "面试改到后天，因为考官出差"):
                    self.assertEqual(chat.send(message, lambda _:None), "done")
            session = Session(path, Mock(0))
            window = Window(root, session)
            errors = []
            root.report_callback_exception = lambda _, error, trace: errors.append(error)

            def wait(condition):
                deadline = monotonic() + 6
                while monotonic() < deadline:
                    root.update()
                    if errors:
                        raise errors[0]
                    if not window.busy and condition():
                        return
                    sleep(.01)
                self.fail("Work dates window timed out")

            def controls():
                return [button for button in window.work.cards.winfo_children()
                        if isinstance(button, tk.Button) and button["text"] == "核对日期与改期原因"]

            try:
                wait(lambda: True)
                window.toggle_work()
                wait(controls)
                controls()[0].invoke()
                wait(lambda: window.work_source is not None)
                dialog = window.work_source
                text, = [widget.get("1.0", "end") for widget in dialog.winfo_children()
                         if isinstance(widget, tk.Text)]
                self.assertIn("最早可核对日期", text)
                self.assertIn("考官出差", text)
                window.start("private")
                wait(lambda: window.private)
                self.assertFalse(dialog.winfo_exists())
            finally:
                window.close()
                window.speaker.close()
                session.worker.join(5)
