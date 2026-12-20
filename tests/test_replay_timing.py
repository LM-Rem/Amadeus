"""Signals only. The software probe is opt-in to an available native Tk/rig on Windows."""
import json
import os
from pathlib import Path
import subprocess
import sys
import unittest

from amadeus.motion import LIBRARY
from research.clients.replay_timing import findings


class InterpretationTest(unittest.TestCase):
    def test_only_active_mouth_and_nominal_output_count_as_mismatch(self):
        def row(name, caption, out, mouth):
            return dict(phase=name, caption=caption, output=out, mouth=mouth)

        trace = [row("lead", 2, 1, .8), row("missing", None, 1, .8),
                 row("match", 1, 1, .8), row("quiet", None, 1, 0),
                 row("no_output", 2, None, 0)]
        self.assertEqual(findings(trace), [
            dict(phase="lead", kind="caption_other_than_output"),
            dict(phase="missing", kind="no_caption")])
        self.assertEqual(findings([row("fixed", 1, 1, .8)]), [])


@unittest.skipUnless(os.name == "nt" and LIBRARY.is_file(), "requires Windows Tk and built pose DLL")
class WindowProbeTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # Keep Tcl/worker lifetime completely outside other tests' interpreters.
        root = Path(__file__).resolve().parents[1]
        result = subprocess.run([sys.executable, "-B", "-X", "utf8", "-m", "research.clients.replay_timing"],
                                cwd=root, capture_output=True, text=True, encoding="utf-8", timeout=40)
        if result.returncode:
            raise AssertionError("probe failed: "+result.stderr)
        cls.report = json.loads(result.stdout)
        cls.rows = {r["phase"]: r for r in cls.report["rows"]}

    def test_interrupt_fences_old_line_and_mouth(self):
        late, new = self.rows["late_line_after_interrupt"], self.rows["fresh_output"]
        self.assertIsNone(late["caption"])
        self.assertEqual(late["mouth"], 0)
        self.assertEqual((new["caption"], new["output"]), (4, 4))
        self.assertGreater(new["mouth"], 0)

    def test_resume_and_retry_observe_the_correct_blocks(self):
        phases = ("resume_first_output", "resume_second_output", "retry_second_output")
        self.assertEqual([self.rows[p]["output"] for p in phases], [1, 2, 2])
        self.assertTrue(all(self.rows[p]["mouth"] > 0 for p in phases))
        for p in ("cancel_first", "output_failure"):
            self.assertEqual(self.rows[p]["mouth"], 0)
        self.assertEqual([self.rows[p]["caption"] for p in phases], [1, 2, 2])
        self.assertIsNone(self.rows["output_failure"]["caption"])
        self.assertFalse(self.report["gaps"])
        self.assertEqual(self.report["gaps"], findings(self.report["rows"]))

    def test_queued_next_line_during_confirmed_first_output(self):
        row = self.rows["first_output"]
        self.assertEqual((row["caption"], row["output"]), (1, 1))
        self.assertGreater(row["mouth"], 0)
        later = self.rows["second_line_first_output"]
        self.assertEqual((later["output"], later["caption"]), (1, 1))
        self.assertGreater(later["mouth"], 0)


if __name__ == "__main__":
    unittest.main()

