import unittest
from datetime import datetime
from unittest.mock import MagicMock

from amadeus.core import Chat, Store, BEIJING
from amadeus.providers import Mock


class PlanHistoryTest(unittest.TestCase):
    def setUp(self):
        self.store = Store(":memory:")
        self.addCleanup(self.store.db.close)
        self.memory = self.store.memory
        self.now = int(datetime(2026, 12, 31, tzinfo=BEIJING).timestamp())
        self.chat = Chat(self.store, Mock(0), "dual", lambda: self.now)

    def say(self, text):
        out = []
        self.assertEqual(self.chat.send(text, out.append), "done")
        return "".join(out)

    def test_earliest_and_previous(self):
        provider = MagicMock()
        provider.name = "deepseek"
        self.chat.provider = provider
        self.say("明天有面试")
        self.say("改到后天")
        self.say("改到下周一")
        self.now += 3 * 86400
        answer = self.say("面试原定哪天，现在呢？")
        self.assertIn("最早记录是2027-01-01", answer)
        self.assertIn("现在定在2027-01-04", answer)
        self.assertNotIn("2027-01-02", answer)
        current, middle, first = self.memory.versions("deepseek", "面试")
        turn, = self.store.db.execute("SELECT id FROM turns ORDER BY seq DESC LIMIT 1").fetchone()
        self.assertEqual({r for r, _ in self.memory.dependencies(turn)}, {current.revision, first.revision})
        self.assertIn("明天有面试", self.memory.source("deepseek", first.revision))
        self.assertNotIn(turn, [r[0] for r in self.memory.context("deepseek")])
        self.assertIn(middle.due, self.say("面试改期前是哪一天？"))
        self.now += 3 * 86400
        self.assertIn("已过期", self.say("最初面试定在哪天？"))
        provider.prepare.assert_not_called()
        provider.stream.assert_not_called()
        self.assertEqual(self.store.usage(), (0, 0))

    def test_labels_and_cancellation(self):
        self.say("明天有「星河」面试")
        self.say("后天有「月光」面试")
        self.assertIn("标签", self.say("面试原来是哪天？"))
        self.say("「星河」面试取消了")
        answer = self.say("「星河」面试原定几号？")
        self.assertIn("已取消", answer)
        self.assertIn("2027-01-01", answer)
        self.assertNotIn("2027-01-02", answer)
        self.say("下周一有「星河」面试")
        answer = self.say("面试-星河最初是哪天？")
        self.assertIn("2027-01-04", answer)
        self.assertNotIn("2027-01-01", answer)

    def test_compare_original_and_current_with_two_revisions(self):
        self.say("明天有「星河」面试")
        self.say("「星河」面试改到后天")
        self.say("「星河」面试改到下周一")
        self.say("后天有「月光」面试")
        latest, middle, first = self.memory.versions("mock", "面试-星河")
        for q in ("「星河」面试最初和现在分别在哪一天？", "我的「星河」面试原定与目前各是几号？",
                  "「星河」の面接の初回と今の日程を順に教えて？", "「星河」面接は当初と現在でそれぞれいつですか？"):
            with self.subTest(question=q):
                answer = self.say(q)
                self.assertIn(first.due, answer)
                self.assertIn(latest.due, answer)
                self.assertLess(answer.index(first.due), answer.index(latest.due))
                self.assertNotIn(middle.due, answer)
                turn, = self.store.db.execute("SELECT id FROM turns ORDER BY seq DESC LIMIT 1").fetchone()
                self.assertEqual({r for r, _ in self.memory.dependencies(turn)}, {first.revision, latest.revision})
        self.assertIn("标签", self.say("面试最初和现在分别是哪天？"))
        self.assertEqual(len(self.memory.versions("mock", "面试-星河")), 3)

    def test_compound_date_comparison_cites_both_exact_source_turns(self):
        self.say("明天有会议")
        self.say("会议改到后天")
        self.say("会议改到下周一")
        self.say("明天有「星河」面试")
        self.say("「星河」面试改到下周一")
        self.say("本周日有「星河2」面试")
        for question, key, original, updated in (
            ("会议最初和现在分别是哪天？依据是哪两条消息？", "会议", 1, 3),
            ("会議の当初と現在の日程を教えてください。根拠になった発言も。", "会议", 1, 3),
            ("会議の当初と現在の日程を教えてください。どの記録ですか？", "会议", 1, 3),
            ("「星河」面试最初和现在分别是哪天？分别依据哪条原文？", "面试-星河", 4, 5),
            ("「星河」の面接の初回と今の日程を順に教えて？どの記録ですか？", "面试-星河", 4, 5),
        ):
            with self.subTest(question=question):
                answer = self.say(question)
                current, *_, first = self.memory.plan_history("mock", key)
                self.assertIn(first.due, answer)
                self.assertIn(current.due, answer)
                self.assertLess(answer.index(first.due), answer.index(current.due))
                self.assertIn(f"原定记录依据是消息 #{original}，当前状态依据是消息 #{updated}", answer)
                self.assertIn(f"最初の根拠は発言 #{original}、現在の状態の根拠は発言 #{updated}", answer)
                self.assertNotIn("2027-01-02", answer)
                self.assertNotIn("2027-01-03", answer)
                turn, = self.store.db.execute("SELECT id FROM turns ORDER BY seq DESC LIMIT 1").fetchone()
                self.assertEqual({r for r, _ in self.memory.dependencies(turn)}, {first.revision, current.revision})
        self.assertNotIn("消息 #", self.say("会议最初和现在分别是哪天？"))

    def test_compound_comparison_keeps_unknown_ambiguous_and_other_clause_closed(self):
        self.say("明天有「雁湾」会议")
        self.say("「雁湾」会议改到下周一")
        self.say("后天有「雁湾2」会议")
        for q in ("会议原定和现在各是几号？分别依据哪条消息？",
                  "「雁湾3」会议原定和现在各是几号？分别依据哪条消息？",
                  "「雁湾」会议原定和现在各是几号？「雁湾2」会议依据是哪条消息？",
                  "会议原定和现在各是几号？依据是哪条消息？还记得其他安排吗？"):
            with self.subTest(question=q):
                answer = self.say(q)
                self.assertNotIn("2027", answer)
                self.assertNotIn("消息 #", answer)

    def test_compound_comparison_omits_paused_private_withdrawn_and_missing_sources(self):
        self.say("明天有会议")
        self.say("会议改到下周一")
        first = self.memory.plan_history("mock", "会议")[-1]
        q = "会議の当初と現在の日程を教えてください。どの記録が根拠ですか？"
        self.assertIn("原定记录依据是消息 #1", self.say(q))
        self.chat.toggle_private()
        self.assertNotIn("2027", self.say(q))
        self.assertNotIn("消息 #", self.say(q))
        self.chat.toggle_private()
        self.memory.mute("mock", "会议", True)
        self.assertNotIn("2027", self.say(q))
        self.assertNotIn("消息 #", self.say(q))
        self.memory.mute("mock", "会议", False)
        with self.store.db:
            self.store.db.execute("UPDATE extraction SET source=NULL WHERE revision=?", (first.revision,))
        answer = self.say(q)
        self.assertIn("没有更早的日期记录", answer)
        self.assertIn("当前状态依据是消息 #2", answer)
        self.assertNotIn("消息 #1", answer)
        self.assertNotIn(first.due, answer)
        self.store.timeline.build()
        self.memory.forget("mock", "会议")
        self.store.timeline.build()
        answer = self.say(q)
        self.assertNotIn("2027", answer)
        self.assertNotIn("消息 #", answer)

    def test_compare_dates_respects_withdrawal_and_private(self):
        q = "会議の最初と今の日程を教えてください。"
        self.say("明天有会议")
        self.say("会议改到后天")
        self.assertIn("2027-01-01", self.say(q))
        self.chat.toggle_private()
        self.assertNotIn("2027", self.say(q))
        self.chat.toggle_private()
        self.memory.mute("mock", "会议", True)
        self.assertNotIn("2027", self.say(q))
        self.memory.mute("mock", "会议", False)
        self.say("会议取消了")
        self.assertIn("已取消", self.say(q))
        self.store.timeline.build()
        self.memory.forget("mock", "会议")
        self.store.timeline.build()
        self.assertNotIn("2027", self.say(q))
        self.assertFalse(self.store.timeline.find("mock", "2027"))

    def test_named_comparison_and_source_never_guess_nearby_labels(self):
        self.say("明天有「雨声」会议")
        self.say("「雨声」会议改到下周一")
        trace = self.say("雨声约在哪天？哪条消息能确认？")
        self.assertIn("消息 #2", trace)
        self.assertNotIn("2027-01-01", trace)
        ask = "雨声的原定日期和现在是哪一天？"
        self.assertIn("2027-01-01", self.say(ask))
        self.assertNotIn("2027", self.say("雨声分组最初和现在的日期？"))
        self.say("后天有「雨声」面试")
        self.assertIn("请指定", self.say(ask))
        self.chat.toggle_private()
        self.assertNotIn("2027", self.say(ask))
        self.assertNotIn("消息 #", self.say("雨声约在哪天？哪条消息能确认？"))

    def test_missing_source_and_other_scope(self):
        self.say("明天有答辩")
        self.say("改到下周一")
        self.assertFalse(self.memory.plan_history("deepseek", "答辩"))
        with self.store.db:
            self.store.db.execute("UPDATE extraction SET source=NULL WHERE due='2027-01-04'")
        self.assertNotIn("2027", self.say("答辩原定是哪天？"))

    def test_isolation_and_rebuild(self):
        question = "考试原定哪天？"
        self.say("明天有考试")
        self.say("改到下周一")
        self.chat.toggle_private()
        self.assertNotIn("2027", self.say(question))
        self.chat.toggle_private()
        self.memory.mute("mock", "考试", True)
        self.assertNotIn("2027", self.say(question))
        self.memory.mute("mock", "考试", False)
        self.assertIn("2027", self.say(question))
        self.store.timeline.build()
        self.memory.forget("mock", "考试")
        self.store.timeline.build()
        self.assertFalse(self.store.timeline.find("mock", "2027"))
        self.assertNotIn("2027", self.say(question))

    def test_no_stale_fallback(self):
        self.say("今天有会议")
        self.now += 86400
        self.say("明天有会议")
        self.assertNotIn("2026-12-31", self.say("会议之前是哪天？"))
        self.memory.put("mock", "会议", "待确认", self.now)
        self.assertNotIn("2027", self.say("会议原定哪天？"))

    def test_reason_revision_and_source(self):
        self.say("明天有面试")
        self.say("因为场地维修，所以改到后天")
        answer = self.say("面试为什么改期了？")
        self.assertIn("场地维修", answer)
        rev = self.memory.versions("mock", "面试")[0].revision
        self.assertIn("因为场地维修", self.memory.source("mock", rev))
        self.assertIsNone(self.memory.plan_reason("ollama", rev))
        self.say("面试改到后天，因为考官出差")
        self.say("面试改到后天，因为考官出差")
        self.assertEqual(len(self.memory.versions("mock", "面试")), 3)
        answer = self.say("为什么面试改期？")
        self.assertIn("考官出差", answer)
        self.assertNotIn("场地维修", answer)
        self.assertIn("2027-01-01", self.say("面试改期前是哪天？"))
        self.say("面试改到下周一")
        self.assertIn("没有可核实", self.say("面试改期的原因是什么？"))

    def test_cancellation_and_isolation(self):
        self.say("明天有「星河」面试")
        self.say("「星河」面试取消了，因为航班停飞")
        question = "「星河」面试为什么取消了？"
        self.assertIn("航班停飞", self.say(question))
        self.assertNotIn("航班停飞", self.say("面试为什么改期？"))
        self.chat.toggle_private()
        self.assertNotIn("航班停飞", self.say(question))
        self.chat.toggle_private()
        self.memory.mute("mock", "面试-星河", True)
        self.assertNotIn("航班停飞", self.say(question))
        self.memory.mute("mock", "面试-星河", False)
        self.store.timeline.build()
        self.memory.forget("mock", "面试-星河")
        self.store.timeline.build()
        self.assertFalse(self.store.timeline.find("mock", "航班停飞"))
        self.assertNotIn("航班停飞", self.say(question))

    def test_reason_requires_delivery(self):
        self.say("明天有会议")
        def stop(piece):
            raise KeyboardInterrupt()
        self.assertEqual(self.chat.send("会议改到后天，因为设备维修", stop), "stopped")
        self.assertNotIn("设备维修", self.say("会议为什么改期？"))
        self.assertEqual(len(self.memory.versions("mock", "会议")), 1)

    def test_exact_label_and_japanese(self):
        self.say("今天有「星河」会议")
        self.say("明天有「星河2」会议")
        self.say("「星河2」会议改到后天，因为设备维修")
        self.assertIn("设备维修", self.say("「星河2」の会議はなぜ延期されたの？"))
        self.assertIn("2027-01-01", self.say("「星河2」の会議は元々いつでしたか？"))
        self.assertNotIn("2026-12-31", self.say("「星河2」会议是哪天？"))
        self.memory.mute("mock", "会议-星河2", True)
        self.assertIn("没有可核实", self.say("「星河2」の会議はいつ？"))
        self.assertIn("没有可核实", self.say("「星河3」会议是哪天？"))

    def test_change_count_date_groups_and_sources(self):
        self.say("明天有面试")
        self.say("面试改到后天，因为设备维修")
        self.say("面试改到后天，因为场地更换")
        self.say("面试改到下周一")
        answer = self.say("面试一共改了几次？")
        self.assertIn("改期有2次", answer)
        self.assertNotIn("场地更换", answer)
        self.assertIn("第1次改到2027-01-02", answer)
        self.assertIn("第2次改到2027-01-04", answer)
        report = self.say("面试每次为什么改期？")
        self.assertIn("场地更换", report)
        self.assertNotIn("设备维修", report)
        self.assertIn("这次没有可核实的原因", report)
        last = self.store.db.execute("SELECT id FROM turns ORDER BY seq DESC LIMIT 1").fetchone()[0]
        self.assertEqual({r.revision for r in self.memory.plan_history("mock", "面试")},
                         {rev for rev, _ in self.memory.dependencies(last)})
        self.assertIn("改期有2次", self.say("面接は何回変更されたの？"))
        self.say("面试取消了")
        self.assertIn("已取消", self.say("面试改期过程"))
        self.say("后天有面试")
        self.assertIn("改期有0次", self.say("面试改过几次？"))

    def test_change_history_privacy_and_rebuild(self):
        self.say("明天有「蓝」会议")
        self.say("「蓝」会议改到后天，因为设备维修")
        self.say("后天有「绿」会议")
        self.assertIn("标签", self.say("会议改了几次？"))
        question = "「蓝」会议每次改期的原因是什么？"
        self.assertIn("设备维修", self.say(question))
        self.chat.toggle_private()
        self.assertNotIn("设备维修", self.say(question))
        self.chat.toggle_private()
        self.memory.mute("mock", "会议-蓝", True)
        self.assertNotIn("设备维修", self.say(question))
        self.memory.mute("mock", "会议-蓝", False)
        self.store.timeline.build()
        self.memory.forget("mock", "会议-蓝")
        self.store.timeline.build()
        self.assertFalse(self.store.timeline.find("mock", "设备维修"))
        self.assertNotIn("设备维修", self.say(question))

    def test_many_changes_cycle_expiry_and_local_only(self):
        provider = MagicMock()
        provider.name = "deepseek"
        self.chat.provider = provider
        self.say("明天有「原因」考试")
        for day in ("后天", "明天", "后天", "下周一", "后天"):
            self.say(f"「原因」考试改到{day}，因为考场调整")
        answer = self.say("「原因」考试改过几次？")
        self.assertIn("有5次", answer)
        self.assertIn("最近4次", answer)
        self.assertIn("第5次", answer)
        self.assertNotIn("第1次", answer)
        self.assertNotIn("考场调整", answer)
        self.now += 7 * 86400
        answer = self.say("「原因」考试改了几次，分别为什么？")
        self.assertIn("已过期", answer)
        self.assertIn("考场调整", answer)
        provider.prepare.assert_not_called()
        provider.stream.assert_not_called()
        self.assertEqual(self.store.usage(), (0, 0))
