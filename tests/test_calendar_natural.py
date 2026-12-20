"""Natural typed subjects must resolve completely before any date is disclosed."""
import re
import unittest
from datetime import datetime, timezone

from amadeus.core import Chat, Store
from amadeus.providers import Mock


class NaturalCalendar(unittest.TestCase):
    def setUp(self):
        self.store = Store(":memory:")
        self.addCleanup(self.store.db.close)
        clock = datetime(2033, 3, 1, tzinfo=timezone.utc).timestamp()
        self.chat = Chat(self.store, Mock(delay=0), lang="zh", clock=lambda: clock)
        self.one = self.seed("栖田", "面试", 10)
        self.two = self.seed("栖田北", "面试", 14)
        self.last = self.seed("栖田", "面试", 20, "改到")

    def answer(self, text):
        buf = []
        self.assertEqual(self.chat.send(text, buf.append), "done")
        return "".join(buf)

    def seed(self, title, kind, day, verb="定在"):
        self.answer(f"「{title}」{kind}{verb}2033-03-{day:02d}")
        rev, change = self.chat.saved
        self.assertEqual(change.key, kind + "-" + title)
        return rev

    def check(self, text, days=(), refs=()):
        ans = self.answer(text)
        turn, = self.store.db.execute(
            "SELECT id FROM turns WHERE question=? ORDER BY seq DESC LIMIT 1", (text,)
        ).fetchone()
        self.assertEqual(re.findall(r"2033-03-(\d\d)", ans), list(days), ans)
        self.assertEqual({r for r, _ in self.store.memory.dependencies(turn)}, set(refs))
        return ans

    def test_joint_positive_order_and_titles(self):
        ans = self.check("栖田北和栖田的面试分别几号？", ("14", "20"), (self.two, self.last))
        self.assertRegex(ans, r"栖田北[^\n]+03-14")
        self.assertRegex(ans, r"栖田的[^\n]+03-20")

    def test_missing_or_wrong_kind_never_borrows(self):
        for text in ("栖田北和栖田西的面试分别是几号？", "栖田的演讲是哪天？",
                     "栖田的面试和栖田西分别是哪天？", "不是栖田的面试，哪天？"):
            with self.subTest(text=text):
                self.check(text)

    def test_opposed_subjects_and_source(self):
        self.chat.lang = "ja"
        ans = self.check("栖田の面接ではなく栖田北の面接。日付の根拠はどれ？",
                         ("14",), (self.two,))
        self.assertRegex(ans, r"発言 #\d+")

    def test_withdrawn_subject_does_not_disclose_survivor(self):
        self.store.memory.forget("mock", "面试-栖田")
        self.check("栖田的面试几号？")
        self.check("栖田北和栖田的面试各是哪天？")
        self.check("栖田北的面试是几号？", ("14",), (self.two,))

    def test_single_and_paired_endpoints(self):
        self.check("栖田的面试最早定在哪天？", ("10",), (self.one,))
        self.check("栖田的面试最早日期与最后日期各是哪天？",
                   ("10", "20"), (self.one, self.last))
        self.check("栖田的面试现在几号？", ("20",), (self.last,))

    def test_private_no_persistence_or_public_dates(self):
        self.chat.toggle_private()
        before = self.store.db.total_changes
        answer = self.answer("栖田北的面试到底是几号？")
        self.assertIn("没有可核实", answer)
        self.assertNotIn("2033", answer)
        self.assertEqual(self.store.db.total_changes, before)

    def test_order_uses_both_latest_revisions_and_ties(self):
        q = "栖田与栖田北的面试哪场比较早？"
        answer = self.check(q, ("14",), (self.two, self.last))
        self.assertIn("「栖田北」", answer)
        new = self.seed("栖田北", "面试", 20, "改到")
        answer = self.check("栖田与栖田北的面试哪场更晚？", ("20",), (self.last, new))
        self.assertIn("「栖田」", answer)
        self.assertIn("「栖田北」", answer)

    def test_comparison_unstated_second_arg_and_incomplete_pair(self):
        self.check("栖田的面试哪场更早？")
        self.check("栖田北与村西的面试哪次更晚？")
        self.chat.lang = "ja"
        self.check("村西と栖田北の面接はどちらが遅い？")

    def test_confirm_order_answers_the_question_without_guessing(self):
        refs = (self.two, self.last)
        self.assertIn("不是", self.check("栖田的面试比栖田北的面试早吗？", ("14",), refs))
        self.chat.lang = "ja"
        self.assertIn("はい", self.check("栖田北の面接の方が栖田の面接より早い？", ("14",), refs))
        self.assertIn("いいえ", self.check("栖田北の面接は栖田の面接より遅い？", ("20",), refs))
        self.check("栖田の面接は栖田東の面接より早い？")
        new = self.seed("栖田北", "面试", 20, "改到")
        self.assertIn("同じ日", self.check("栖田の面接は栖田北の面接より早い？", ("20",), (self.last, new)))

    def test_exact_title_takes_precedence_over_polite_suffix(self):
        full = self.seed("栖田君", "面试", 27)
        self.check("栖田君的面试几号？", ("27",), (full,))
        self.check("栖田君との面接は何日？", ("27",), (full,))
        self.check("「栖田様」の面接は何日？")

    def test_polite_names_in_japanese_and_mixed_roles(self):
        self.chat.lang = "ja"
        self.check("栖田様との面接は何日？", ("20",), (self.last,))
        self.check("栖田北氏の面接、日付はいつ？", ("14",), (self.two,))
        self.check("栖田原氏との面接は何日？")
        self.check("栖田北さんの試験は何日？")
