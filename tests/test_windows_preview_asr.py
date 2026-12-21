"""Windows preview ASR gates; synthetic bytes/UI, never opens an audio device."""
from contextlib import redirect_stderr
from hashlib import sha256
from io import StringIO
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from time import monotonic,sleep
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from amadeus import windows_material as material, windows_release as release
from amadeus.startup_dependencies import inspect_dependencies


@unittest.skipUnless(os.name=="nt","Windows local path and Tk")
class PreviewASRTests(unittest.TestCase):
    def setUp(self):
        self.root=Path(self.enterContext(TemporaryDirectory(prefix="preview-asr-test-")))
        self.source=self.root/"source"
        self.source.mkdir()
        self.original={"tokens.txt":b"known tokens","model.int8.onnx":b"known model"}
        self.enterContext(patch.object(material,"ASR_FILES",{
            name:(len(blob),sha256(blob).hexdigest()) for name,blob in self.original.items()
        }))
        self.enterContext(patch.object(material,"find_spec",return_value=object()))
        for name,blob in self.original.items():
            (self.source/name).write_bytes(blob)

    def test_explicit_fixed_bytes_and_temporary_cleanup(self):
        with material.preview_asr(self.source) as staged:
            self.assertNotEqual(self.source,staged)
            self.assertEqual({p.name for p in staged.iterdir()},set(self.original))
            (self.source/"tokens.txt").write_bytes(b"user changed token fixture")
            for name,original in self.original.items():
                self.assertEqual((staged/name).read_bytes(),original)
        self.assertFalse(staged.exists())

    def test_invalid_second_file_cleans_partial_stage_before_typed_fallback(self):
        (self.source/"model.int8.onnx").write_bytes(b"modified")
        stages=[]
        stage=material.stage_asr
        def see(src,dst):
            stages.append(dst)
            return stage(src,dst)
        with patch.object(material,"stage_asr",side_effect=see),redirect_stderr(StringIO()) as note:
            with material.preview_asr(self.source) as path:
                self.assertIsNone(path)
                self.assertEqual(len(stages),1)
                self.assertFalse(stages[0].exists())
        self.assertIn("文字输入仍可用",note.getvalue())

    def test_no_selection_directory_scan_or_device(self):
        with patch.object(material,"model_store_location") as specify, \
             patch.object(material,"stage_asr") as stage:
            with material.preview_asr(None) as path:
                self.assertIsNone(path)
            specify.assert_not_called()
            stage.assert_not_called()

    def test_remote_relative_archive_and_reparse_are_rejected_without_reads(self):
        archive=self.root/"something.zip"
        archive.write_bytes(b"archive fixture")
        targets=[archive,Path("relative-model"),Path(r"\\example.invalid\share"),self.source/".."/"source"]
        # The constructed alias is never dereferenced. Stub reparse recognition to
        # exercise the same fail-closed path when developer symlinks are unavailable.
        actual=release._is_reparse
        with patch.object(release,"_is_reparse",side_effect=lambda p:p==self.source or actual(p)), \
             patch.object(material,"stage_asr") as stage,redirect_stderr(StringIO()):
            for item in (*targets,self.source):
                with self.subTest(item=item):
                    with material.preview_asr(item) as path:
                        self.assertIsNone(path)
            stage.assert_not_called()

    def test_windows_junction_and_exception_cleanup(self):
        alias=self.root/"junction"
        result=subprocess.run(["cmd.exe","/d","/c","mklink","/J",str(alias),str(self.source)],
                              capture_output=True,timeout=5)
        if result.returncode:
            self.skipTest("Windows junction creation unavailable")
        self.assertTrue(alias.is_junction())
        with patch.object(material,"stage_asr") as stage,redirect_stderr(StringIO()):
            with material.preview_asr(alias) as path:
                self.assertIsNone(path)
            stage.assert_not_called()
        with self.assertRaisesRegex(RuntimeError,"simulated close"):
            with material.preview_asr(self.source) as staged:
                self.assertTrue(staged.is_dir())
                raise RuntimeError("simulated close")
        self.assertFalse(staged.exists())

    def test_gemma_dispatch_holds_verified_bytes_only_during_window(self):
        from amadeus import desktop
        held=[]
        def launched(**kw):
            self.assertEqual(kw["argv"][0],"--local")
            self.assertIsNone(kw["preview_model_store"])
            recorded=kw["preview_asr_root"]
            self.assertEqual((recorded/"model.int8.onnx").read_bytes(),self.original["model.int8.onnx"])
            held.append(recorded)
        with patch.dict(os.environ,{"APPDATA":str(self.root/"appdata"),"LOCALAPPDATA":str(self.root/"local")}), \
             patch.object(desktop,"main",side_effect=launched):
            self.assertEqual(material.main(["gemma","--asr-root",str(self.source)]),0)
        self.assertEqual(len(held),1)
        self.assertFalse(held[0].exists())
        with patch.object(desktop,"main") as main:
            self.assertEqual(material.main(["gemma"]),0)
            self.assertIsNone(main.call_args.kwargs["preview_asr_root"])

    def test_verified_manager_marker_and_default_old_compatibility(self):
        install=self.root/"candidate"
        material_file=install/"versions"/"0.1.0-preview.118"/"amadeus"/"windows_material.py"
        material_file.parent.mkdir(parents=True)
        active={"active":"0.1.0-preview.118"}
        with patch.object(release,"status",return_value=active),patch.object(release,"_verify_installed"), \
             patch.object(release.subprocess,"run",return_value=SimpleNamespace(returncode=0)) as run:
            material_file.write_bytes(b"MODEL_STORE_LAUNCH_API = 1\nASR_ROOT_LAUNCH_API = 1\n")
            release.launch(install,"gemma",asr_root=self.source)
            self.assertEqual(run.call_args.args[0][-4:],[
                "amadeus.windows_material","gemma","--asr-root",str(self.source)])
            release.launch(install,"gemma")
            self.assertEqual(run.call_args.args[0][-2:],["amadeus.windows_material","gemma"])
            with redirect_stderr(StringIO()):
                release.launch(install,"gemma",asr_root=Path("relative"))
            self.assertEqual(run.call_args.args[0][-2:],["amadeus.windows_material","gemma"])
            material_file.write_bytes(b"MODEL_STORE_LAUNCH_API = 1\n")
            release.launch(install,"gemma")
            self.assertEqual(tuple(run.call_args.args[0][-4:]),release.MODES["gemma"])
            run.reset_mock()
            with self.assertRaisesRegex(release.ReleaseError,"当前安装版本"):
                release.launch(install,"gemma",asr_root=self.source)
            with self.assertRaisesRegex(release.ReleaseError,"仅用于显式启动"):
                release.launch(install,"mock",asr_root=self.source)
            run.assert_not_called()

    def test_asr_readiness_reports_opt_in_not_frozen_package_root(self):
        kwargs={"root":self.root,"packages":lambda *_:True}
        no=inspect_dependencies("F1",None,False,asr_root=None,**kwargs)
        yes=inspect_dependencies("F1",None,False,asr_root=self.source,**kwargs)
        self.assertFalse(dict(no.checks)["sensevoice"])
        self.assertTrue(dict(yes.checks)["sensevoice"])
        self.assertIn("未启用本机转写",str(no.lines))

    def test_type_only_in_real_withdrawn_window_across_private(self):
        import tkinter as tk
        from amadeus import desktop
        from amadeus.providers import Mock
        from amadeus.session import Session
        root=tk.Tk()
        root.withdraw()
        session=Session(self.root/"temporary.sqlite",Mock(0),asr_root=None)
        with patch.object(desktop,"attach_window_layout",return_value=None), \
             patch.object(desktop,"HoldRecorder",side_effect=AssertionError("no audio device")), \
             patch.object(desktop.filedialog,"askopenfilename",side_effect=AssertionError("no file picker")):
            win=desktop.Window(root,session)
            def wait(predicate):
                until=monotonic()+4
                while monotonic()<until:
                    root.update()
                    if predicate(): return
                    sleep(.007)
                self.fail("window deadline")
            try:
                wait(lambda:not win.busy)
                self.assertIn("转写未启用",win.talk["text"])
                self.assertEqual(win.talk["state"],"disabled")
                win.press()
                win.choose()
                self.assertIsNone(win.recorder)
                win.privacy.invoke()
                wait(lambda:not win.busy and win.private)
                win.privacy.invoke()
                wait(lambda:not win.busy and not win.private)
                self.assertEqual(win.file_btn["state"],"disabled")
                self.assertEqual(win.talk["state"],"disabled")
                win.entry.insert(0,"独立文字问候")
                win.send_btn.invoke()
                wait(lambda:not win.busy)
                self.assertIn("独立文字问候",win.log.get("1.0","end"))
                self.assertIn("AMADEUS",win.log.get("1.0","end"))
            finally:
                win.close()
                win.speaker.close()
                session.worker.join(3)

