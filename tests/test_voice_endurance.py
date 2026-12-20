"""Device-free endurance across production output, pose cursor and subtitle selection."""
import unittest

from research.clients.voice_endurance import run


class VoiceEnduranceTests(unittest.TestCase):
    def test_many_output_epochs(self):
        report = run(120)
        self.assertEqual(report["simulated_seconds"], 1080)
        self.assertEqual(report["drains"], 40)
        self.assertEqual(report["interruptions"], 80)
        self.assertEqual(report["late_callbacks"], 119)
        self.assertEqual(report["queue_peak"], 8)
        self.assertEqual(report["caption_timers_peak"], 1)
        self.assertEqual(report["streams_closed"], 120)

    def test_bounded_parameters(self):
        for invalid in (2, 100001):
            with self.subTest(turns=invalid), self.assertRaises(ValueError):
                run(invalid)

