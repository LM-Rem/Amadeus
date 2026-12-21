"""Local-only checks for the fixture's redacted playback event witness."""
import unittest

from research.clients.pocket_unified_gate import VoiceTimeline


class VoiceTimelineTest(unittest.TestCase):
    def test_observed_numbers_and_order_are_not_inferred(self):
        t = VoiceTimeline()
        t.mark("phone-ui-tap")
        t.mark("phone-granted", 2)
        t.mark("phone-drained", 2)
        t.require("phone-drained", 2, seconds=0)
        t.order(("phone-ui-tap", 0), ("phone-granted", 2), ("phone-drained", 2))
        with self.assertRaisesRegex(AssertionError, "Missing ordered"):
            t.order(("phone-drained", 2), ("phone-granted", 2))
        with self.assertRaisesRegex(AssertionError, "observe phone-drained"):
            t.require("phone-drained", 3, seconds=0)

    def test_safe_output_and_monotonic_offsets(self):
        t = VoiceTimeline()
        t.mark("pc-sink-enter", 1)
        t.mark("pc-sink-exit", 1)
        rows = t.snapshot()
        self.assertEqual([x["sentence"] for x in rows], [1, 1])
        self.assertGreaterEqual(rows[1]["offsetMs"], rows[0]["offsetMs"])
        self.assertTrue(all(set(x) == {"event", "sentence", "offsetMs"} for x in rows))


if __name__ == "__main__":
    unittest.main()