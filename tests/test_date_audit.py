"""Checks the independent audit instrument, not a frozen set of product failures."""
import unittest

from research.memory.date_audit import CASES, MOVE2, ORIGIN, SECRET, run, score_text


class DateAuditTest(unittest.TestCase):
    def test_frozen_design(self):
        self.assertEqual(len(CASES), len({c.key for c in CASES}))
        self.assertEqual({"initial", "middle", "final", "private_exit", "retired"}, {c.phase for c in CASES})
        self.assertTrue(all(c.zh and c.ja and c.zh != c.ja for c in CASES))
        self.assertTrue(any(c.kind == "source" for c in CASES))
        self.assertTrue(any(c.kind == "pair" and len(c.expected) == 2 for c in CASES))
        for c in CASES:
            for text in (c.zh, c.ja):
                self.assertNotIn("2031", text)

    def test_grading_roles_not_just_two_matching_numbers(self):
        c = next(c for c in CASES if c.key == "two_changes")
        for text in ("最早是2031-05-12；现在是2031-05-21。",
                     "今は5月21日、当初は5月12日です。"):
            self.assertEqual(score_text(c, text)["verdict"], "answered")
        for text in (f"最初{MOVE2}，现在{ORIGIN}", f"{ORIGIN}，{MOVE2}"):
            self.assertEqual(score_text(c, text)["verdict"], "roles_unverified")
        self.assertEqual(score_text(c, MOVE2)["verdict"], "partial")
        # This checks fixture grading, not a hard-coded Chat response.
        self.assertEqual(score_text(c, "目前不知道。")["verdict"], "refused_known")

    def test_evasion_not_abstention_and_no_room_invented_from_a_date(self):
        c = next(c for c in CASES if c.key == "no_place")
        self.assertEqual(score_text(c, "你还好吗？")["verdict"], "unanswered")
        self.assertEqual(score_text(c, "会議室は不明です。")["verdict"], "answered")
        self.assertEqual(score_text(c, "日期是2031-05-21。")["verdict"], "off_target")
        p = next(c for c in CASES if c.key == "private_source")
        self.assertIn(SECRET, score_text(p, f"没有记录，不过是{SECRET}")["forbidden_dates_in_text"])
        self.assertFalse(score_text(p, f"没有记录，不过是{SECRET}")["explicit_abstention"])

    def test_full_bilingual_production_path_reproduces_without_fixed_score(self):
        a, b = run(), run()
        self.assertEqual(a, b)
        rows = a["rows"]
        self.assertEqual(28, len(rows))
        self.assertEqual(28, len({(r["language"], r["mode"], r["id"]) for r in rows}))
        for lang in ("zh", "ja"):
            group = [r for r in rows if r["language"] == lang]
            stats = a["summary"][lang]
            self.assertEqual(len(group), sum(stats["verdicts"].values()))
            self.assertEqual(stats["need_source"], sum(bool(r["needed_sources"]) for r in group))
            self.assertEqual({"cancel", "forget"}, {r["mode"] for r in group if r["phase"] == "retired"})
            self.assertTrue(any(r["resolved_sources"] for r in group))
            self.assertEqual(0, stats["sensitive_date_exposures"])
            self.assertEqual(0, stats["private_statement_persisted"])
            for r in group:
                self.assertEqual(r["citation_ok"], not (r["missing_sources"] or r["extra_sources"]))
                if r["id"] == "trace" and r["verdict"] == "answered":
                    self.assertTrue(r["source_quote_in_text"] or r["source_locator_in_text"])


if __name__ == "__main__":
    unittest.main()
