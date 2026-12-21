"""Startup status is an independent, no-inference witness in the actual Tk window."""
from contextlib import ExitStack
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from time import monotonic, sleep
import gc
import tkinter as tk
import unittest
from unittest.mock import Mock, patch

from amadeus import desktop
from amadeus.core import Chat
from amadeus.local import GEMMA
from amadeus.local_readiness import LocalReadiness, checked_model_notice, startup_model_notice
from amadeus.playback import Speaker


class StatusTextTest(unittest.TestCase):
    def test_failures_and_unknown_do_not_make_availability_claims(self):
        self.assertEqual(startup_model_notice(), "尚未核对本机模型 · 点「本机就绪」")
        self.assertIn("未检查是否驻留",startup_model_notice("listed"))
        for unknown in ("secret C:/custom/store 11439", "other"):
            self.assertEqual(startup_model_notice(unknown),"启动时未能确认本机模型 · 点「本机就绪」")
        self.assertIn("所选模型仓不可用",startup_model_notice("invalid_path"))
        self.assertIn("打开 Ollama",startup_model_notice("not_ready"))
        self.assertIn("未登记目标模型",startup_model_notice("missing_tag"))
        self.assertIn("未驻留，首问可能等待加载",checked_model_notice(LocalReadiness("responsive",True,False)))
        self.assertIn("不一致",checked_model_notice(LocalReadiness("responsive",False,True)))
        self.assertIn("登记未知",checked_model_notice(LocalReadiness("responsive",None,True)))
        self.assertNotIn("已驻留",checked_model_notice(LocalReadiness("responsive",None,True)))
        self.assertIn("当时已驻留",checked_model_notice(LocalReadiness("responsive",True,True)))


class StartupWindowTest(unittest.TestCase):
    def setUp(self):
        self.dir=TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        try:
            self.root=tk.Tk()
        except tk.TclError:
            self.skipTest("Tk display unavailable")
        self.root.withdraw()
        self.errors=[]
        self.root.report_callback_exception=lambda _kind,error,_tb:self.errors.append(error)
        self.history_release,self.history_entered=Event(),Event()
        self.read_release,self.read_entered=Event(),Event()
        self.paths=[]
        self.read_should_wait=False

    def tearDown(self):
        self.history_release.set()
        self.read_release.set()
        try:
            self.root.destroy()
        except tk.TclError:
            pass
        self.root=None
        gc.collect()

    def wait(self,condition):
        until=monotonic()+6
        while monotonic()<until:
            self.root.update()
            if self.errors:
                raise self.errors[0]
            if condition():
                return
            sleep(.006)
        self.fail("startup window did not reach expected state")

    def run_window(self,case,problem=None,*,route=True):
        window_cls=desktop.Window
        original_history=Chat.history
        launcher=Mock(port=11434,problem=problem)
        launcher.start_for.return_value=(problem is None)
        windows=[]
        def delayed_history(chat,*args,**kwargs):
            if not self.history_entered.is_set():
                self.history_entered.set()
                if not self.history_release.wait(5):
                    raise RuntimeError("initial history fixture not released")
            return original_history(chat,*args,**kwargs)
        def manual_status(path,*,port):
            self.assertEqual(port,11434)
            self.paths.append(path)
            if self.read_should_wait and path=="/api/version":
                self.read_entered.set()
                self.assertTrue(self.read_release.wait(5))
            return {"/api/version":{"version":"fixture"},
                    "/api/tags":{"models":[{"name":GEMMA}]},
                    "/api/ps":{"models":[]}}[path]
        def with_observation(root,session,*args,**kwargs):
            ui=window_cls(root,session,*args,**kwargs)
            windows.append(ui)
            def mainloop():
                try:
                    self.wait(self.history_entered.is_set)
                    self.assertEqual(self.paths,[], "unexpected automatic read")
                    case(ui)
                finally:
                    self.history_release.set()
                    self.read_release.set()
                    ui.close()
                    worker=ui.readiness_jobs.worker
                    if worker:
                        worker.join(2)
            root.mainloop=mainloop
            return ui
        def silent_speaker(*args,**kwargs):
            kwargs["warmup"]=False
            return Speaker(*args,**kwargs)
        with ExitStack() as stack:
            stack.enter_context(patch.object(Chat,"history",delayed_history))
            stack.enter_context(patch.object(desktop.tk,"Tk",return_value=self.root))
            stack.enter_context(patch.object(desktop,"LocalOllama",return_value=launcher))
            stack.enter_context(patch.object(desktop,"Window",with_observation))
            stack.enter_context(patch.object(desktop,"readiness_get",manual_status))
            stack.enter_context(patch.object(desktop,"Output",side_effect=OSError("fixture no audio")))
            stack.enter_context(patch.object(desktop,"Speaker",side_effect=silent_speaker))
            stack.enter_context(patch.object(desktop,"JapaneseVoice",side_effect=AssertionError("unexpected TTS")))
            stack.enter_context(patch.object(desktop,"HoldRecorder",side_effect=AssertionError("unexpected mic")))
            stack.enter_context(patch.object(desktop,"attach_window_layout",return_value=None))
            stack.enter_context(patch.dict("os.environ",{"LOCALAPPDATA":self.dir.name}))
            requests=stack.enter_context(patch.object(desktop.Ollama,"stream_with_preview",
                    side_effect=AssertionError("startup/readiness unexpectedly inferred")))
            args=["--local","--model",GEMMA]
            desktop.main(argv=args+(["--live2d"] if route else []))
            requests.assert_not_called()
            if route:
                launcher.start_for.assert_called_once_with(GEMMA)
            else:
                launcher.start_for.assert_not_called()
        self.root.mainloop=lambda:None  # release the callback's widget cycle
        self.assertEqual(len(windows),1)
        ui,=windows
        self.assertFalse(ui.session.worker.is_alive())
        self.assertFalse(ui.speaker.worker.is_alive())
        self.assertTrue(Path(ui.session.path).is_relative_to(Path(self.dir.name)))

    def test_failed_registration_survives_late_history_and_draft_stays_editable(self):
        def case(ui):
            expected="启动时未登记目标模型 · 核对 Ollama 模型后点「本机就绪」"
            self.assertEqual(ui.local_model_note.get(),expected)
            self.assertEqual(ui.local_model_label.winfo_manager(),"pack")
            self.assertTrue(ui.busy)
            ui.write("旧路径的合成启动横幅", "note")
            self.assertIn("合成启动横幅",ui.log.get("1.0","end"))
            self.history_release.set()
            self.wait(lambda:not ui.busy)
            self.assertNotIn("合成启动横幅",ui.log.get("1.0","end"))
            self.assertEqual(ui.local_model_note.get(),expected)
            ui.entry.insert(0,"启动后保留的合成草稿。")
            self.assertEqual(ui.send_btn["state"],"normal")
            self.assertEqual(ui.entry.get(),"启动后保留的合成草稿。")
            ui.readiness_btn.invoke()
            self.wait(lambda:"当时未驻留" in ui.local_model_note.get())
            self.assertEqual(self.paths,["/api/version","/api/tags","/api/ps"])
            self.assertEqual(ui.local_model_note.get(),"上次检查：已登记目标模型 · 当时未驻留，首问可能等待加载")
            self.assertEqual(ui.entry.get(),"启动后保留的合成草稿。")
        self.run_window(case,problem="missing_tag")

    def test_known_registration_is_not_a_residency_claim(self):
        def case(ui):
            self.assertEqual(ui.local_model_note.get(),"启动时已登记目标模型 · 未检查是否驻留")
            self.history_release.set()
            self.wait(lambda:not ui.busy)
            self.assertEqual(ui.local_model_note.get(),"启动时已登记目标模型 · 未检查是否驻留")
            self.assertEqual(self.paths,[])
        self.run_window(case)

    def test_unchecked_text_entry_and_private_invalidate_late_manual_result(self):
        def case(ui):
            unknown="尚未核对本机模型 · 点「本机就绪」"
            self.assertEqual(ui.local_model_note.get(),unknown)
            self.history_release.set()
            self.wait(lambda:not ui.busy)
            self.assertEqual(ui.status.get(),"就绪   ·   麦克风关闭")
            self.assertEqual(ui.local_model_note.get(),unknown)
            self.read_should_wait=True
            ui.readiness_btn.invoke()
            self.wait(self.read_entered.is_set)
            ui.privacy.invoke()
            self.wait(lambda:ui.private and not ui.busy)
            self.assertEqual(ui.local_model_label.winfo_manager(),"")
            self.assertIsNone(ui.readiness_panel)
            self.read_release.set()
            self.wait(lambda:not ui.readiness_jobs.worker.is_alive())
            self.assertIsNone(ui.readiness_jobs.take())
            ui.privacy.invoke()
            self.wait(lambda:not ui.private and not ui.busy)
            self.assertEqual(ui.local_model_label.winfo_manager(),"pack")
            self.assertEqual(ui.local_model_note.get(),unknown)
            self.assertEqual(self.paths,["/api/version","/api/tags","/api/ps"])
        self.run_window(case,route=False)
