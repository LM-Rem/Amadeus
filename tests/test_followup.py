import io
import json
import unittest
from contextlib import redirect_stdout
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from unittest.mock import patch

from amadeus.__main__ import memory_command
from amadeus.core import Chat, Refused, Store
from amadeus.followup import describe, draft, preview, rehearse, response_mode
from amadeus.local import GEMMA, Ollama
from amadeus.providers import Mock
from amadeus.session import Session
from research.personality.followup_pilot import CASES


class FollowupTest(unittest.TestCase):
    def setUp(self):
        self.store = Store(":memory:")
        self.addCleanup(self.store.db.close)
        self.now = int(datetime(2026, 6, 1, 12).timestamp())
        self.chat = Chat(self.store, Mock(0), "dual", clock=lambda: self.now)

    def say(self, text):
        self.assertEqual(self.chat.send(text, lambda _: None), "done")

    def view(self):
        return preview(self.store, "mock", self.now)

    def project(self):
        self.say("我准备整理一本旅行相册")
        self.say("内页排版已经完成了，不过封面选图还没定")
        return self.view().candidate

    def test_eight_daily_scenarios(self):
        for (topic, part), verb in zip(CASES, ("整理一本", "布置", "写一篇", "做", "规划", "练习一首", "练习", "做")):
            with self.subTest(topic=topic):
                self.say(f"我准备{verb}{topic}")
                self.say(f"{part}还没定")
                item = self.view().candidate
                self.assertEqual((item.topic, item.part), (topic, part))
                self.assertEqual(len(item.sources), 2)
                self.say(f"我撤回关于{topic}的说法")
                self.assertIsNone(self.view().candidate)

    def test_timing_and_no_side_effects(self):
        item = self.project()
        self.assertEqual(item.sources, (1, 2))
        count = self.store.db.total_changes
        self.assertIn("一小时", self.view().reason)
        self.now += 3600
        self.assertIn("考虑", self.view().reason)
        self.now += 9 * 3600
        self.assertIn("静默", self.view().reason)
        self.now += 10 * 3600
        self.assertIn("考虑", self.view().reason)
        self.now += 7 * 86400
        self.assertIsNone(self.view().candidate)
        self.assertEqual(count, self.store.db.total_changes)

    def test_pause_reopen_and_memory_mute(self):
        self.project()
        self.say("别再问旅行相册了")
        self.say("我还在做旅行相册")
        self.assertIsNone(self.view().candidate)
        self.say("可以继续问旅行相册了")
        self.assertEqual(self.view().candidate.topic, "旅行相册")
        mem = self.store.memory
        mem.put("mock", "旅行相册", "合成", self.now)
        mem.mute("mock", "旅行相册", True)
        self.assertIsNone(self.view().candidate)
        mem.mute("mock", "旅行相册", False)
        self.assertIsNotNone(self.view().candidate)
        mem.put("mock", "交流偏好", "只倾听", self.now)
        self.assertIsNone(self.view().candidate)

    def test_later_part_update_does_not_finish_project(self):
        from amadeus.threads import format_threads, review_threads
        self.project()
        self.now += 86400
        self.say("封面选图已经定好了")
        self.assertIsNone(self.view().candidate)
        groups = review_threads(self.store.db, "mock", self.now)
        self.assertNotIn("可跟进", format_threads(groups))
        self.assertEqual(len(groups["旅行相册"]), 2)
        self.assertEqual(groups["封面选图"][0].seq, 3)

    def test_part_pause_and_resume(self):
        self.project()
        self.say("不要再提封面选图了")
        self.assertIsNone(self.view().candidate)
        self.say("可以继续问封面选图了")
        self.assertEqual(self.view().candidate.part, "封面选图")

    def test_uncertainty_and_erase(self):
        self.project()
        self.say("原本打算明天整理完，估计得延到下周")
        self.assertIsNone(self.view().candidate)
        timeline = self.store.timeline
        timeline.erase("mock", timeline.preview("mock", 3))
        self.assertIsNotNone(self.view().candidate)
        timeline.erase("mock", timeline.preview("mock", 1))
        timeline.build()
        self.assertIsNone(self.view().candidate)

    def test_no_network_or_private_history(self):
        self.project()
        self.assertIsNone(preview(self.store, "ollama", self.now).candidate)
        with self.assertRaises(ValueError):
            preview(self.store, "deepseek", self.now)
        self.chat.toggle_private()
        with redirect_stdout(io.StringIO()) as output:
            memory_command(self.chat, "/followup")
        self.assertIn("不读取", output.getvalue())
        self.assertNotIn("相册", output.getvalue())

    def test_minimal_payload_and_guardrails(self):
        item = self.project()
        self.assertNotIn("内页排版", describe(self.view()))
        model, stop = Ollama(GEMMA), Event()
        def send(body, emit):
            request = json.loads(body)
            self.assertNotIn("内页排版", str(request))
            self.assertEqual(json.loads(request["messages"][-1]["content"]),
                             {"主题": "旅行相册"})
            self.assertNotIn("封面选图", str(request))
            emit("旅行の写真っていいね。｜旅行相册看着真有意思。")
        with patch.object(model, "stream", side_effect=send):
            self.assertIn("写真", draft(model, item, "share", stop))
        for bad in ("写真だ。｜旅行相册。", "どう？どう？｜旅行相册呢？", "写真（しゃしん）は？｜相册呢？",
                    "写真2枚？｜相册3张？", "どうなった？｜相册进展如何？", "海は？｜大海呢？"):
            with patch.object(model, "stream", side_effect=lambda _, emit: emit(bad)):
                with self.assertRaises(Refused):
                    draft(model, item, "invite", stop)
        with self.assertRaises(Refused):
            draft(Ollama(), item, "share", stop)
        with self.assertRaises(Refused):
            draft(model, item, "curiosity", stop)
        stop.set()
        self.assertIsNone(draft(model, item, "share", stop))

    def test_reaction_gates(self):
        item = self.project()
        model, stop = Ollama(GEMMA), Event()
        for reply in ("", "嗯。", "改天再说", "别问了", "我不想聊相册", "また今度"):
            with patch.object(model, "stream") as stream:
                result = rehearse(model, item, "开场", reply, stop)
                self.assertEqual(result.mode, "stop")
                self.assertIsNone(result.response)
                stream.assert_not_called()
        for reply in ("旅行相册做完了", "有点累，不想想封面选图了", "纠结晚饭", "还没想好"):
            self.assertEqual(response_mode(reply, item), "listen")
        with patch.object(model, "stream") as stream:
            result = rehearse(model, item, "开场", "先别给我建议，只听我说就好。", stop)
            self.assertEqual(result.mode, "acknowledge")
            self.assertNotIn("？", result.response)
            stream.assert_not_called()
        self.assertEqual(response_mode("我还在纠结封面选图，你觉得呢？", item), "answer")
        self.assertEqual(response_mode("封面选图卡在两张照片之间", item), "explore")
        with self.assertRaises(Refused):
            response_mode("多行\n文本", item)

    def test_rehearsal_limits_context_and_questions(self):
        item = self.project()
        model, stop = Ollama(GEMMA), Event()
        def send(body, emit):
            payload = json.loads(json.loads(body)["messages"][-1]["content"])
            self.assertEqual(payload, {"开场": "合成开场", "对方回应": "我有点累了"})
            emit("そうなの？｜真的吗？")
        with patch.object(model, "stream", side_effect=send), self.assertRaises(Refused):
            rehearse(model, item, "合成开场", "我有点累了", stop)

    def test_stale_preview_session(self):
        with TemporaryDirectory() as tmp:
            model = Ollama(GEMMA)
            session = Session(Path(tmp) / "trial.sqlite", model)
            def receive():
                events = []
                while True:
                    event = session.events.get(timeout=5)
                    if event[0] == "ready":
                        return events
                    events.append(event)
            try:
                receive()
                def local_fixture(_owner,_request,emit,_preview,cancelled):
                    if not cancelled.is_set():
                        emit("そうね。｜是啊。")
                # Desktop follows the cancellable class method, while the
                # follow-up draft still uses the instance's legacy stream.
                with patch.object(Ollama,"stream_with_preview",side_effect=local_fixture), \
                        patch("amadeus.local.http.client.HTTPConnection",
                              side_effect=AssertionError("stale-preview fixture must stay offline")):
                    session.request("send", "我准备整理旅行相册")
                    receive()
                    session.request("followup")
                    item = receive()[0][1][0].candidate
                    self.assertIsNotNone(item)
                    opening = "旅の写真っていいね。｜旅行相册很有意思。"
                    with patch.object(model, "stream", side_effect=lambda _, emit: emit(opening)):
                        session.request("draft_followup", (item, "share"))
                        self.assertEqual(receive(), [("followup", (unittest.mock.ANY, opening))])
                    session.request("rehearse_followup", (item, "改天吧"))
                    self.assertEqual(receive()[0][1][1].mode, "stop")
                    session.request("rehearse_followup", (item, "再说一遍"))
                    self.assertIn("失效", receive()[0][1])
                    session.request("send", "我完成了旅行相册")
                    receive()
                with patch.object(model, "stream") as stream:
                    session.request("draft_followup", (item, "share"))
                    self.assertIn("已变化", receive()[0][1])
                    stream.assert_not_called()
                session.request("private")
                receive()
                session.request("followup")
                self.assertIn("私密", receive()[0][1])
            finally:
                session.request("exit")
                session.worker.join(4)
