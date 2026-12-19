import unittest

from amadeus.p9_demo import replay
from amadeus.p9_lab import running_lab


class P9DemoTest(unittest.TestCase):
    def test_two_synthetic_clients(self):
        with running_lab() as lab:
            result = replay(lab.port, lab.epoch, lab.tokens)
        self.assertEqual(result["synthetic_devices"], 2)
        self.assertEqual(result["accepted_events"], 4)
        self.assertTrue(all(result[key] is True for key in result
                            if key not in ("synthetic_devices", "accepted_events")))

