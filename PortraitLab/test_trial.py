import tempfile
import unittest
from pathlib import Path

from trial import CONFIG, plan, prepare


class TrialTests(unittest.TestCase):
    def test_empty_workspace(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            job = plan(root, "listen", 17)
            self.assertEqual(len(job["missing"]), 3)
            with self.assertRaises(ValueError):
                prepare(job)
            self.assertFalse((root / "output").exists())

    def test_isolated_config(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            for name in plan(root, "doubt", 29)["missing"]:
                path = root / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.touch()
            source = root / "private" / "LTX-Video" / "configs" / CONFIG
            job = plan(root, "doubt", 29)
            with self.assertRaises(ValueError):
                prepare(job)
            source.write_text("prompt_enhancement_words_threshold: 120\n")
            prepare(job)
            self.assertIn("120", source.read_text())
            dest = root / "output" / "doubt-29" / CONFIG
            self.assertEqual(dest.read_text().strip(), "prompt_enhancement_words_threshold: 0")
            self.assertTrue(dest.with_name("job.json").is_file())
            with self.assertRaises(FileExistsError):
                prepare(job)
