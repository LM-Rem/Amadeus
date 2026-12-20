"""Regression checks for the independent evaluator, not frozen product failures."""
import unittest

from research.memory.unseen_check import CASES, fingerprint, grade, run


class UnseenCheck(unittest.TestCase):
    def test_locked_questions_and_oracles(self):
        self.assertEqual(fingerprint(), "bb169ef7732b0b7cd1b9bcfa65041db848b2fad6c28b8bb34e92cf1fb1ada9f3")
        self.assertEqual(len({row[2] for row in CASES}), 9)
        self.assertEqual(len({row[3] for row in CASES}), 9)

    def test_names_not_just_date_bag(self):
        refs = ["b", "a"]
        self.assertTrue(grade(CASES[0], "星砂東 2031-10-08；星砂 2031-10-04", refs)["passed"])
        self.assertFalse(grade(CASES[0], "星砂東 2031-10-04；星砂 2031-10-08", refs)["passed"])

    def test_empty_generic_or_unrelated_not_refusal(self):
        case = next(c for c in CASES if c[1] == "withdrawal")
        self.assertFalse(grade(case, "测试完毕。", [])["passed"])
        self.assertFalse(grade(case, "没有可核实记录，但 2031-10-08。", [])["passed"])
        self.assertFalse(grade(case, "没有可核实记录。", ["b"])["passed"])
        self.assertTrue(grade(case, "没有可核实记录。", [])["passed"])

    def test_actual_fixture_consistency_without_prescribing_failures(self):
        for lang in ("zh", "ja"):
            rows = run(lang)
            self.assertEqual(rows, run(lang))
            self.assertEqual(len(rows), len(CASES))
            self.assertTrue(all(r["answer"] for r in rows))
            self.assertTrue(all(r["private_clean"] for r in rows))
            self.assertTrue(any(r["recorded_refs"] for r in rows))
            self.assertTrue(any(r["dates"] for r in rows))

