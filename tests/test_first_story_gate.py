import io
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from zipfile import ZipFile

from tools.first_story_gate import GateFailure, assert_matching_android, main, run_story_tool


class FirstStoryGateTest(TestCase):
    def test_compare_abi_signer_and_same_managed_payload(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            def fixture(name, code):
                path = root / name
                with ZipFile(path, "w") as output:
                    output.writestr("AndroidManifest.xml", b"same-header")
                    output.writestr("classes.dex", b"common")
                    output.writestr("classes10.dex", code)
                    output.writestr("lib/the-abi/not-shared", name)
                return path
            a = fixture("arm.apk", b"same")
            b = fixture("x64.apk", b"same")
            c = fixture("stale.apk", b"older")
            assert_matching_android(a,b,("a"*64,),("a"*64,))
            with self.assertRaisesRegex(GateFailure, "签名证书"):
                assert_matching_android(a,b,("a"*64,),("b"*64,))
            with self.assertRaisesRegex(GateFailure, "应用代码"):
                assert_matching_android(a,c,("a"*64,),("a"*64,))

    def test_emulator_requires_explicit_dedicated_serial_and_port(self):
        for args in (["--serial","emulator-5596"], ["--adb-port","5037","--serial","emulator-5596"],
                     ["--adb-port","5205","--serial","physical-device"]):
            with self.subTest(args=args), self.assertRaises(SystemExit), patch("sys.stderr"):
                main(args)

    def test_streamed_story_tail_and_nonzero_exit(self):
        with patch("sys.stdout", new_callable=io.StringIO) as stdout:
            log = run_story_tool([sys.executable, "-B", "-u", "-c", "print('ADB ready'); print('story complete')"], 10)
            self.assertIn("ADB ready", log)
            self.assertIn("story complete", stdout.getvalue())
            with self.assertRaisesRegex(GateFailure, "stage one only"):
                run_story_tool([sys.executable, "-B", "-u", "-c", "print('stage one only'); raise SystemExit(1)"], 10)

    def test_story_requires_the_installed_calendar_and_extractor(self):
        from tools.first_story_gate import STORY_SOURCES, bridge_sources_match
        self.assertIn("amadeus/calendar_reply.py", STORY_SOURCES)
        self.assertIn("amadeus/extraction.py", STORY_SOURCES)
        self.assertIn("amadeus/mobile_agenda.py", STORY_SOURCES)
        with TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "amadeus").mkdir()
            bundle = root / "fixture.zip"
            with ZipFile(bundle, "w") as out:
                for name in STORY_SOURCES:
                    (root / name).write_bytes(b"synthetic")
                    out.writestr(name, b"synthetic")
            self.assertTrue(bridge_sources_match(bundle, root))
            for name in ("amadeus/calendar_reply.py", "amadeus/extraction.py", "amadeus/phone.py", "amadeus/mobile_agenda.py"):
                (root / name).write_bytes(b"changed")
                self.assertFalse(bridge_sources_match(bundle, root))
                (root / name).write_bytes(b"synthetic")
