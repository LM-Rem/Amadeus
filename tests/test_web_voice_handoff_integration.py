"""Real loopback CLI, two independent browser sessions, and synthetic audio handoff."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from tests.test_web_voice_integration import _cli, _compute, _login, _until


class WebVoiceHandoffIntegrationTest(TestCase):
    def setUp(self):
        folder = Path(self.enterContext(TemporaryDirectory(prefix="amadeus-voice-handoff-")))
        url = self.enterContext(_cli(folder / "isolated.sqlite", "--node", "pc", "--compute", "mock",
                                     "--voice", "mock"))
        self.a = _login(url, "原端合成浏览器")
        self.b = _login(url, "新端合成浏览器")
        self.assertIs(self.a.api("voice")["handoff"], True)
        self.reply, self.snapshot = _compute(self.a, "这条合成回复用于接续验收")
        self.message = {"message_id": self.reply["id"]}
        self.original = self.a.api("voice/start", self.message)
        self.old = {"ticket": self.original["ticket"]}
        self.assertGreaterEqual(self.original["part_count"], 3)

    def _part(self, browser, ticket, index):
        return _until(lambda: browser.api("voice/next", {**ticket, "index": index}),
                      lambda part: part["status"] == "ready")

    def _wait(self, request):
        # The waiting response conveys no playback authority and no audio.
        self.assertEqual(self.b.api("voice/claim", request), {"status": "waiting"})

    def _no_claim(self, request):
        self.assertEqual(self.b.api("voice/claim", request, status=404),
                         {"error": "voice_handoff_not_found"})

    def _history_is_unchanged(self):
        self.assertEqual(self.b.api("state"), self.snapshot)

    def test_new_ticket_only_after_stop_receipt_and_replays_first_unconfirmed_group(self):
        self._part(self.a, self.old, 0)
        self.a.api("voice/ack", {**self.old, "index": 0})
        self._part(self.a, self.old, 1)
        self.a.api("voice/ack", {**self.old, "index": 1})
        unconfirmed = self._part(self.a, self.old, 2)
        request = self.b.api("voice/handoff", self.message)
        self._wait(request)
        self.assertEqual(self.a.api("voice/lease", self.old), {"stop": True})
        self._wait(request)
        self.assertEqual(self.a.api("voice/next", {**self.old, "index": 2}, status=409),
                         {"error": "voice_handoff_stop"})
        # In Edge only the original client issues this after local hard stop.
        # This CLI test observes server receipt gating, not physical playback.
        self.assertEqual(self.a.api("voice/stop", {**self.old, "handoff": True}), {"ok": True})
        for action, payload in (("voice/next", {**self.old, "index": 2}),
                                ("voice/ack", {**self.old, "index": 2}), ("voice/lease", self.old)):
            self.assertEqual(self.a.api(action, payload, status=404), {"error": "voice_ticket_not_found"})
        claim = self.b.api("voice/claim", request)
        self.assertEqual(claim["status"], "ready")
        self.assertEqual((claim["index"], claim["part_count"]), (2, self.original["part_count"]))
        self.assertNotEqual(claim["ticket"], self.old["ticket"])
        self.assertEqual(self.b.api("voice/claim", request), claim)  # recover a lost first grant reply
        new = {"ticket": claim["ticket"]}
        for old_index in (0, 1):
            self.assertEqual(self.b.api("voice/next", {**new, "index": old_index}, status=409),
                             {"error": "invalid_voice_index"})
        resumed = self._part(self.b, new, claim["index"])
        self.assertEqual(resumed, unconfirmed)  # both subtitles and the complete original WAV
        for i in range(claim["index"], claim["part_count"]):
            if i != claim["index"]:
                self._part(self.b, new, i)
            self.b.api("voice/ack", {**new, "index": i})
        self.assertEqual(self.b.api("voice/next", {**new, "index": claim["part_count"]}), {"status": "done"})
        self._history_is_unchanged()

    def test_requester_cancels_after_stop_signal_and_no_old_or_new_ticket_revives(self):
        part = self._part(self.a, self.old, 0)
        self.assertTrue(part["wav"])
        request = self.b.api("voice/handoff", self.message)
        self._wait(request)
        self.assertEqual(self.a.api("voice/lease", self.old), {"stop": True})
        self.assertEqual(self.b.api("voice/handoff/cancel", request), {"ok": True})
        self._no_claim(request)
        self.assertEqual(self.a.api("voice/stop", {**self.old, "handoff": True}, status=404),
                         {"error": "voice_ticket_not_found"})
        self.assertEqual(self.a.api("voice/next", {**self.old, "index": 0}, status=404),
                         {"error": "voice_ticket_not_found"})
        self._history_is_unchanged()
        restarted = self.b.api("voice/start", self.message)
        self.assertNotEqual(restarted["ticket"], self.old["ticket"])
        self.b.api("voice/stop", {"ticket": restarted["ticket"]})

    def test_original_ordinary_stop_or_unobserved_receipt_never_grants(self):
        request = self.b.api("voice/handoff", self.message)
        self._wait(request)
        self.assertEqual(self.a.api("voice/stop", {**self.old, "handoff": True}, status=409),
                         {"error": "voice_handoff_unavailable"})
        self._no_claim(request)
        fresh = {"ticket": self.a.api("voice/start", self.message)["ticket"]}
        request = self.b.api("voice/handoff", self.message)
        self.assertEqual(self.a.api("voice/lease", fresh), {"stop": True})
        self.assertEqual(self.a.api("voice/stop", fresh), {"ok": True})
        self._no_claim(request)
        frozen = {"ticket": self.a.api("voice/start", self.message)["ticket"]}
        last_request = self.b.api("voice/handoff", self.message)
        self.assertEqual(self.a.api("voice/lease", frozen), {"stop": True})
        for _ in range(2):
            self.assertEqual(self.a.api("voice/stop", {**frozen, "handoff": True}), {"ok": True})
        self.assertEqual(self.a.api("voice/stop", frozen), {"ok": True})
        self._no_claim(last_request)
        self._history_is_unchanged()

    def test_requester_cancel_reverts_unconsumed_grant_after_lost_response(self):
        request = self.b.api("voice/handoff", self.message)
        self.assertEqual(self.a.api("voice/lease", self.old), {"stop": True})
        self.a.api("voice/stop", {**self.old, "handoff": True})
        grant = self.b.api("voice/claim", request)  # claim reached server; no fragment fetched
        self.assertEqual((grant["status"], grant["index"]), ("ready", 0))
        self.assertEqual(self.b.api("voice/handoff/cancel", request), {"ok": True})
        self._no_claim(request)
        new = {"ticket": grant["ticket"], "index": 0}
        self.assertEqual(self.b.api("voice/next", new, status=404), {"error": "voice_ticket_not_found"})
        self.assertEqual(self.a.api("voice/lease", self.old, status=404), {"error": "voice_ticket_not_found"})
        self._history_is_unchanged()

    def test_current_playback_session_revoked_while_claim_waits(self):
        self._part(self.a, self.old, 0)
        request = self.b.api("voice/handoff", self.message)
        self.assertEqual(self.a.api("voice/lease", self.old), {"stop": True})
        self._wait(request)
        a_id = self.a.api("session")["device_id"]
        self.b.api("revoke", {"id": a_id})
        self._no_claim(request)
        for action, payload in (("voice/lease", self.old), ("voice/stop", {**self.old, "handoff": True})):
            self.assertEqual(self.a.api(action, payload, status=401), {"error": "unauthorized"})
        self._history_is_unchanged()
