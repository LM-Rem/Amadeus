"""Same-node Web voice handoff over real HTTP with three isolated browser sessions."""
import time
from unittest.mock import patch

from amadeus.web_voice_handoff import VoiceHandoff
from tests.test_web_compute_routing import Browser, running, until
from unittest import TestCase
from tests import test_web_voice_http as fixtures


class HandoffHttpTests(TestCase):
    setUp = fixtures.VoiceHttpTests.setUp
    pc = fixtures.VoiceHttpTests.pc
    saved_answer = fixtures.VoiceHttpTests.saved_answer
    part = fixtures.VoiceHttpTests.part

    def pair(self, pc):
        a, b = Browser(pc).login(), Browser(pc).login()
        self.assertTrue(a.api("/api/voice")["handoff"])
        msg = self.saved_answer(a)
        start = a.api("/api/voice/start", {"message_id": msg})
        return a, b, msg, start["ticket"]

    @staticmethod
    def handoff(b, message):
        return b.api("/api/voice/handoff", {"message_id": message})

    @staticmethod
    def lease(a, ticket):
        return a.api("/api/voice/lease", {"ticket": ticket})

    def test_one_original_queue_uses_only_contiguous_ack_watermark(self):
        with running(self.pc(voice="mock")) as pc:
            a, b, msg, old = self.pair(pc)
            c = Browser(pc).login()
            start_state = a.api("/api/state")
            with pc.gate:
                original_player = pc.voice.current.player
            for i in (0, 1):
                self.part(a, old, i)
                a.api("/api/voice/ack", {"ticket": old, "index": i})
            part = self.part(a, old, 2)  # emitted, explicitly unacknowledged
            self.assertEqual(a.api("/api/voice/handoff", {"message_id": msg}, expected=409)["error"],
                             "voice_handoff_unavailable")
            handoff = self.handoff(b, msg)
            self.assertEqual(self.handoff(b, msg), handoff)
            self.assertEqual(b.api("/api/voice/claim", handoff), {"status": "waiting"})
            c.api("/api/voice/claim", handoff, expected=404)
            c.api("/api/voice/handoff/cancel", handoff, expected=404)
            c.api("/api/voice/handoff", {"message_id": msg}, expected=409)
            self.assertEqual(self.lease(a, old), {"stop": True})
            self.assertEqual(b.api("/api/voice/claim", handoff), {"status": "waiting"})
            a.api("/api/voice/next", {"ticket": old, "index": 2}, expected=409)
            a.api("/api/voice/stop", {"ticket": old, "handoff": True})
            a.api("/api/voice/stop", {"ticket": old, "handoff": True})  # lost receipt
            a.api("/api/voice/ack", {"ticket": old, "index": 2}, expected=404)
            a.api("/api/voice/lease", {"ticket": old}, expected=404)
            ready = b.api("/api/voice/claim", handoff)
            self.assertEqual((ready["status"], ready["part_count"], ready["index"]), ("ready", 3, 2))
            self.assertNotEqual(ready["ticket"], old)
            a.api("/api/voice/stop", {"ticket": old}, expected=404)
            self.assertEqual(b.api("/api/voice/claim", handoff), ready)  # lost reply recovery
            with pc.gate:
                self.assertIs(pc.voice.current.player, original_player)
            new = ready["ticket"]
            a.api("/api/voice/next", {"ticket": new, "index": 2}, expected=404)
            b.api("/api/voice/next", {"ticket": new, "index": 1}, expected=409)
            b.api("/api/voice/ack", {"ticket": new, "index": 2}, expected=409)
            self.assertEqual(self.part(b, new, 2), part)
            b.api("/api/voice/claim", handoff, expected=404)
            b.api("/api/voice/ack", {"ticket": new, "index": 2})
            self.assertEqual(b.api("/api/voice/next", {"ticket": new, "index": 3}), {"status": "done"})
            self.assertEqual(b.api("/api/state")["messages"], start_state["messages"])
            self.assertEqual(pc.store.head(), 1)

    def test_exact_stop_confirmation_and_plain_stop_no_grant(self):
        with running(self.pc(voice="mock")) as pc:
            a, b, msg, old = self.pair(pc)
            handoff = self.handoff(b, msg)
            a.api("/api/voice/stop", {"ticket": old, "handoff": True}, expected=409)
            b.api("/api/voice/claim", handoff, expected=404)
            replacement = a.api("/api/voice/start", {"message_id": msg})["ticket"]
            handoff = self.handoff(b, msg)
            self.assertTrue(self.lease(a, replacement)["stop"])
            a.api("/api/voice/stop", {"ticket": replacement})  # Esc/exit, not a handoff
            b.api("/api/voice/claim", handoff, expected=404)
            a.api("/api/voice/next", {"ticket": replacement, "index": 0}, expected=404)
            replacement = a.api("/api/voice/start", {"message_id": msg})["ticket"]
            handoff = self.handoff(b, msg)
            self.assertTrue(self.lease(a, replacement)["stop"])
            a.api("/api/voice/stop", {"ticket": replacement, "handoff": True})
            a.api("/api/voice/stop", {"ticket": replacement})
            b.api("/api/voice/claim", handoff, expected=404)

    def test_request_cancel_before_and_after_stop_observed(self):
        with running(self.pc(voice="mock")) as pc:
            a, b, msg, old = self.pair(pc)
            handoff = self.handoff(b, msg)
            b.api("/api/voice/handoff/cancel", handoff)
            self.assertEqual(self.lease(a, old), {"stop": False})
            self.part(a, old, 0)
            handoff = self.handoff(b, msg)
            self.assertTrue(self.lease(a, old)["stop"])
            b.api("/api/voice/handoff/cancel", handoff)
            a.api("/api/voice/next", {"ticket": old, "index": 0}, expected=404)
            b.api("/api/voice/claim", handoff, expected=404)

    def test_source_revocation_and_unconfirmed_timeout_never_grant(self):
        with running(self.pc(voice="mock")) as pc:
            a, b, msg, old = self.pair(pc)
            now = time.monotonic()
            clock = [now]
            with pc.gate:
                pc.voice.handoff = VoiceHandoff(ttl=3., clock=lambda: clock[0])
            handoff = self.handoff(b, msg)
            self.assertTrue(self.lease(a, old)["stop"])
            with pc.gate:
                clock[0] += 4.
            b.api("/api/voice/claim", handoff, expected=404)
            a.api("/api/voice/next", {"ticket": old, "index": 0}, expected=404)
            replacement = a.api("/api/voice/start", {"message_id": msg})["ticket"]
            handoff = self.handoff(b, msg)
            self.assertTrue(self.lease(a, replacement)["stop"])
            a.api("/api/voice/stop", {"ticket": replacement, "handoff": True})
            b.api("/api/revoke", {"id": a.api("/api/session")["device_id"]})
            b.api("/api/voice/claim", handoff, expected=404)
            self.assertIsNone(pc.voice.current)

    def test_changed_current_visible_text_revokes_frozen_offer(self):
        with running(self.pc(voice="mock")) as pc:
            a, b, msg, old = self.pair(pc)
            handoff = self.handoff(b, msg)
            self.assertTrue(self.lease(a, old)["stop"])
            a.api("/api/voice/stop", {"ticket": old, "handoff": True})
            original = pc.store.state()
            after = {**original, "messages": original["messages"][:-1]}
            with patch.object(pc.store, "state", return_value=after):
                b.api("/api/voice/claim", handoff, expected=404)
                b.api("/api/voice/start", {"message_id": msg}, expected=404)
            self.assertIsNone(pc.voice.current)

    def test_zero_is_a_valid_resume_boundary(self):
        with running(self.pc(voice="mock")) as pc:
            a, b, msg, old = self.pair(pc)
            offer = self.handoff(b, msg)
            self.assertTrue(self.lease(a, old)["stop"])
            a.api("/api/voice/stop", {"ticket": old, "handoff": True})
            ready = b.api("/api/voice/claim", offer)
            self.assertEqual(ready["index"], 0)
            self.part(b, ready["ticket"], 0)
