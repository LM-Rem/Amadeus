import unittest
from decimal import Decimal
from research.budget.estimate import cost, scenario
from research.clients.playback_probe import Probe as PlaybackChecks
from research.memory.probe import Probe as MemoryChecks
from research.retrieval.bench import run


class ScenarioChecks(unittest.TestCase):
    def test_budget(self):
        self.assertEqual(scenario(0)[1:3], (Decimal("6.3"), Decimal("12.6")))
        self.assertEqual(scenario(30)[3], Decimal("14.84"))
        self.assertEqual(scenario(30, 6000)[3], Decimal("0.44"))
        self.assertLess(scenario(30, 6100)[3], 0)
        with self.assertRaises(ValueError):
            cost(-1, 1, 1, True)

    def test_short_terms(self):
        for ordered in (False, True):
            with self.subTest(ordered=ordered):
                self.assertEqual(run(2000, 27, ordered)["exact_top5"], 27)

    def test_offline_arrivals_change_order(self):
        result = run(2000, 27, ordered=True, late=500)
        self.assertGreater(result["changed_top5"], 0)
        self.assertEqual(result["exact_top5"], 27)
