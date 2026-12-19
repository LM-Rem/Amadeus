from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from unittest.mock import Mock
import unittest

from amadeus import avatar
from amadeus.local_readiness import LocalReadiness, ReadinessJobs
from amadeus.startup_dependencies import _FIXED, inspect_dependencies


class StartupDependenciesTest(unittest.TestCase):
    def test_wrong_assets_browser_and_cpu_fallback_not_misrepresented(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            for name in (*_FIXED,"voice_styles/F1.json"):
                file = root/"models/supertonic-3"/name
                file.parent.mkdir(parents=True,exist_ok=True)
                file.write_bytes(b"synthetic")
            report = inspect_dependencies("F1","pilot",True,root=root,packages=lambda *p: True,
                browser=Mock(side_effect=FileNotFoundError),verify=Mock(side_effect=ValueError))
            text = "\\n".join(report.lines)
            for fragment in ("Kurisu CPU 包或运行依赖不齐","备用声 F1：模型与所选音色文件存在",
                             "转写模型或词表缺失","DLL 缺失","未找到支持",
                             "渲染库：大小或摘要不符","角色资源：大小或摘要不符"):
                self.assertIn(fragment,text)
            f2 = inspect_dependencies("F2",None,False,root=root,packages=lambda *p: True)
            self.assertIn("所选音色文件缺失",f2.lines[0])
            self.assertNotIn("角色","".join(f2.lines))

    def test_workers_discard_late_dependency_fixture(self):
        active, done = Event(), Event()
        def inventory():
            active.set()
            done.wait(1)
            return "do not publish"
        jobs=ReadinessJobs(lambda _: LocalReadiness("unreachable"))
        self.assertTrue(jobs.start("fixture",inventory))
        try:
            self.assertTrue(active.wait(1))
            jobs.invalidate()
        finally:
            done.set()
            jobs.worker.join(1)
        self.assertIsNone(jobs.take())

    def test_hash_checker_detects_actual_checksum_mismatch(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            (root/"assets/live2d/runtime").mkdir(parents=True)
            name = next(iter(avatar.RUNTIME))
            (root/"assets/live2d/runtime"/name).write_bytes(b"wrong by construction")
            value=inspect_dependencies("F1",None,True,root=root,packages=lambda *p: False,
                                       browser=Mock(side_effect=FileNotFoundError))
            self.assertIn("渲染库：大小或摘要不符","".join(value.lines))
            self.assertIn("角色资源：缺失","".join(value.lines))
