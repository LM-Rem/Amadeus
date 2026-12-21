"""Trusted-USB snapshot unit regressions; never open a socket, phone, or real store."""
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from amadeus.core import Chat, Store
from amadeus.phone import Link
from amadeus.providers import Mock


class OtherLocalScope(Mock):
    name = "ollama"


class SilentSpeaker:
    ticket = object()

    def stop_and_wait(self, ticket, timeout):
        return True

    def drained_for(self, ticket):
        return set()


class Samples:
    def __len__(self):
        return 2

    def __mul__(self, scale):
        return self

    def astype(self, dtype):
        return self

    def tobytes(self):
        return b"\0" * 4


class NotebookPauseTest(unittest.TestCase):
    def setUp(self):
        self.store = Store(":memory:")
        self.addCleanup(self.store.db.close)
        self.now = 1797710400
        self.chat = Chat(self.store, Mock(0), "dual", clock=lambda: self.now)
        self.link = self.open_link(self.chat)

    def open_link(self, chat):
        with patch("amadeus.phone.secrets.token_hex", return_value="synthetic"):
            return Link(SimpleNamespace(provider=chat.provider), SilentSpeaker())

    def send(self, text, *, chat=None):
        chat = chat or self.chat
        self.assertEqual(chat.send(text, lambda _: None), "done")

    def mute(self, enabled):
        if enabled and not self.store.memory.versions("mock", "北辰"):
            self.store.memory.put("mock", "北辰", "合成标签", self.now)
        self.store.memory.mute("mock", "北辰", enabled)

    def message(self, op, version=0, key=""):
        head, audio = self.link.handle(f"synthetic\t{op}\t{version}\t{key}\t".encode())
        tag, number, body = head.decode().split("\t", 2)
        return tag, int(number), body, audio

    def test_paused_notebook_has_no_phone_snapshot_but_manual_source_is_retained(self):
        older = "不应补位的最老普通记录"
        self.send(older)
        hidden = [
            "经历「北辰」：绑定标签的原话",
            "关联经历「远山」「北辰」：有明确关系的札记",
            "问兴趣「北辰」：对哪处感兴趣？",
            "问承诺「北辰」：下一次如何复核？",
            "问观点「北辰」：原议题宜如何排版？",
        ]
        self.send(hidden[0])
        self.send("经历「远山」：未暂停的旁支")
        for text in hidden[1:-1]:
            self.send(text)
        unbound = "自由对话也可以提到北辰，但不是带标签的札记。"
        self.send(unbound)
        for i in range(5):
            self.send(f"不相关的合成对话第{i}条。")
        self.send(hidden[-1])
        self.link.publish(self.chat)
        _, old_version, before, _ = self.message("sync")
        for text in hidden:
            self.assertIn(text, before)
        self.assertNotIn(older, before)
        self.assertTrue(self.link.reading and self.link.blocks)

        other = Chat(self.store, OtherLocalScope(0), "dual", clock=lambda: self.now)
        other_text = "经历「北辰」：另一模式的独立来源"
        self.send(other_text, chat=other)
        sibling_link = self.open_link(other)

        self.mute(True)
        self.link.publish(self.chat)
        _, new_version, after, _ = self.message("sync", old_version)
        for text in hidden:
            self.assertNotIn(text, after)
        self.assertGreater(new_version, old_version)
        self.assertIn(unbound, after)
        self.assertIn("未暂停的旁支", after)
        self.assertNotIn(older, after)
        self.assertFalse(self.link.reading or self.link.blocks or self.link.turn_id)
        self.assertEqual(self.message("take_next", old_version)[0], "stale")
        self.assertEqual(self.message("take_next", new_version)[0], "unavailable")
        self.assertTrue(self.store.timeline.find("mock", "绑定标签的原话"))
        self.assertTrue(self.store.timeline.find("mock", "原议题宜如何排版"))
        sibling_link.publish(other)
        self.assertIn(other_text, sibling_link.snapshot)

        self.mute(False)
        self.link.publish(self.chat)
        self.assertEqual(self.message("sync", new_version)[2], before)
        self.assertTrue(self.link.reading and self.link.blocks)

    def test_mute_during_existing_voice_request_invalidates_the_old_ticket(self):
        self.send("经历「远山」：另一个可见话题")
        self.send("问观点「北辰」：该先复核什么？")
        self.link.publish(self.chat)
        version = self.message("sync")[1]
        status, epoch, cursor, _ = self.message("take_next", version)
        self.assertEqual((status, cursor), ("ok", "1"))

        outer = self

        class FixtureVoice:
            rate = 44100

            def generate(self, text):
                outer.mute(True)
                outer.link.publish(outer.chat)
                return Samples()

        self.link.voice_factory = FixtureVoice
        self.assertEqual(self.message("next_audio", epoch, "1"),
                         ("stale", 0, "", b""))
        for cmd in ("next_audio", "drain", "beat"):
            self.assertEqual(self.message(cmd, epoch, "1")[0], "stale")
        current = self.message("sync", version)[1]
        self.assertEqual(self.message("take_next", current)[0], "unavailable")
        self.assertEqual(self.message("audio", current)[0], "unavailable")


if __name__ == "__main__":
    unittest.main()
