from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from amadeus.startup_check import collect, main
from amadeus.startup_dependencies import Dependencies


class StartupCheckTest(unittest.TestCase):
    def fixture(self, root, *failed):
        for name in ("Amadeus.cmd","Amadeus-Live2D.cmd","amadeus/desktop.py","amadeus/cards/kurisu-v3.json"):
            item=root/name
            item.parent.mkdir(exist_ok=True,parents=True)
            item.touch()
        def probe(style, qwen, live2d, *, root):
            keys = ("fixed_voice","sensevoice","controller","browser","web","runtime","kurisu") if live2d else ("kurisu_cpu",)
            return Dependencies(("synthetic checks",),tuple((key,key not in failed) for key in keys))
        return probe

    def test_missing_render_does_not_make_plain_gui_missing(self):
        with TemporaryDirectory() as tmp, patch("amadeus.startup_check.sys.platform","win32"):
            root=Path(tmp)
            result=collect(root, dependency_probe=self.fixture(root,"runtime"),tk_probe=lambda:True,
                           python=(3,13,5),sqlite=(3,49,1))
            self.assertEqual(result["exit_code"],2)
            self.assertTrue(result["profiles"]["ordinary_gui_inventory"])
            self.assertFalse(result["profiles"]["live2d_character_inventory"])
            self.assertIn("未连接 Ollama",result["unverified"][0])

    def test_only_optional_asr_and_kurisu_missing_does_not_fail_default(self):
        with TemporaryDirectory() as tmp, patch("amadeus.startup_check.sys.platform","win32"):
            root=Path(tmp)
            result=collect(root,dependency_probe=self.fixture(root,"sensevoice","kurisu_cpu"),
                           tk_probe=lambda:True,python=(3,13,5),sqlite=(3,49,1))
            self.assertEqual(result["exit_code"],0)
            self.assertFalse(result["profiles"]["kurisu_1_7b_files"])
            self.assertFalse(result["profiles"]["sensevoice_files"])
            with patch("amadeus.startup_check.collect",return_value=result), redirect_stdout(StringIO()) as out:
                self.assertEqual(main(["--json"]),0)
            self.assertEqual(json.loads(out.getvalue()),result)

    def test_missing_tk_and_old_python_fail_without_real_dependencies(self):
        with TemporaryDirectory() as tmp, patch("amadeus.startup_check.sys.platform","win32"):
            root=Path(tmp)
            self.fixture(root)
            result=collect(root,tk_probe=lambda:False,python=(3,12,1),sqlite=(3,49,1))
            self.assertFalse(result["profiles"]["ordinary_gui_inventory"])
            self.assertEqual(result["exit_code"],2)
            self.assertIn("跳过组件清单",result["details"][0])

