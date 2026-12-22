"""W7 same-node handoff boundaries with isolated actor state and synthetic WAV."""
import base64
from dataclasses import dataclass, replace
import io
from threading import Barrier, Lock, Thread
from time import monotonic, sleep
from unittest import TestCase
import wave

from amadeus.web_voice import MockVoiceBackend, VoiceTicket, prepare
from amadeus.web_voice_handoff import VoiceHandoff


BODY = "紙の舟を作りました。青い旗を付けます。風の向きを見ます。｜我做了一只纸船。插上蓝旗。看看风向。"


@dataclass
class SyntheticPlayer:
    part_count: int = 3


@dataclass
class Playback:
    player: object
    owner: str = "old"
    ticket: str = "ticket-old"
    message: str = "sample"
    accepted_text: str = BODY
    next_index: int = 0
    delivered: bool = False
    expires: float = 30


class HandoffTests(TestCase):
    def setUp(self):
        self.time = 0.
        self.now = lambda: self.time
        self.hub = VoiceHandoff(clock=self.now)
        self.current = Playback(SyntheticPlayer())
        self.alive = {"old", "new", "third"}

    def offer(self, by="new"):
        return self.hub.request(self.current, by, "sample")

    def observe(self):
        return self.hub.stop_requested(self.current, "old", "ticket-old")

    def stopped(self):
        return self.hub.stopped(self.current, "old", "ticket-old")

    def claim(self, key, by="new"):
        return self.hub.claim(self.current, by, key)

    def test_only_the_named_requester_gets_zero_after_verified_old_stop(self):
        key = self.offer()
        self.assertEqual(len(key), 43)
        self.assertIsNone(self.claim(key))
        self.assertFalse(self.hub.stop_requested(self.current, "new", "ticket-old"))
        self.assertFalse(self.hub.stopped(self.current, "old", "other-ticket"))
        self.assertFalse(self.stopped(), "plain old stop without observing is not a receipt")
        self.assertFalse(self.hub.observed(self.current))
        self.assertFalse(self.hub.frozen(self.current))
        with self.assertRaisesRegex(ValueError, "voice_handoff_not_found"):
            self.claim(key, "third")
        self.assertTrue(self.observe())
        self.assertTrue(self.hub.observed(self.current))
        self.assertIsNone(self.claim(key), "observing the signal is not stopping")
        self.assertTrue(self.stopped())
        self.assertTrue(self.hub.frozen(self.current))
        self.assertTrue(self.stopped(), "lost receipt may be repeated while nobody took ownership")
        self.assertEqual(self.claim(key), 0)
        with self.assertRaisesRegex(ValueError, "voice_handoff_not_found"):
            self.claim(key)

    def test_reject_self_different_message_old_lease_and_any_third_requester(self):
        for by, message in (("old", "sample"), ("new", "other"), ("", "sample"), (None, "sample")):
            with self.subTest(by=by, message=message), self.assertRaisesRegex(ValueError, "voice_handoff_unavailable"):
                self.hub.request(self.current, by, message)
        key = self.offer()
        self.assertEqual(self.offer(), key)
        with self.assertRaisesRegex(ValueError, "voice_handoff_busy"):
            self.offer("third")
        self.hub.clear()
        self.current.expires = 0.
        with self.assertRaisesRegex(ValueError, "voice_handoff_unavailable"):
            self.offer()

    def test_cancel_unobserved_can_leave_playback_but_observed_must_stop(self):
        key = self.offer()
        with self.assertRaisesRegex(ValueError, "voice_handoff_not_found"):
            self.hub.cancel("third", key)
        self.assertFalse(self.hub.cancel("new", key))
        self.assertFalse(self.hub.frozen(self.current))
        for frozen in (False, True):
            key = self.offer()
            self.assertTrue(self.observe())
            if frozen:
                self.assertTrue(self.stopped())
            self.assertTrue(self.hub.cancel("new", key))
            self.assertFalse(self.stopped())
            with self.assertRaisesRegex(ValueError, "voice_handoff_not_found"):
                self.claim(key)

    def test_expiry_refresh_does_not_extend_original_request_and_lost_receipt_fails_closed(self):
        key = self.offer()
        self.time = 9.9
        self.assertEqual(self.offer(), key)
        self.assertTrue(self.observe())
        self.time = 10.
        self.assertFalse(self.stopped(), "do not treat silence or timeout as acknowledgement")
        with self.assertRaisesRegex(ValueError, "voice_handoff_not_found"):
            self.claim(key)
        self.assertTrue(self.hub.sweep(self.current, self.alive))
        self.assertFalse(self.hub.sweep(self.current, self.alive))
        key = self.offer()
        self.time += 10.
        self.assertFalse(self.hub.sweep(self.current, self.alive), "the old browser did not see a stop command")
        with self.assertRaisesRegex(ValueError, "voice_handoff_not_found"):
            self.claim(key)

    def test_source_revocation_target_revocation_and_original_lease_expiry(self):
        for lost in ("old", "new", None):
            with self.subTest(lost=lost):
                self.current.expires = 30
                key = self.offer()
                self.assertTrue(self.observe())
                self.assertTrue(self.stopped())
                if lost is None:
                    self.current.expires = self.time
                self.assertTrue(self.hub.sweep(self.current, self.alive - {lost}))
                with self.assertRaisesRegex(ValueError, "voice_handoff_not_found"):
                    self.claim(key)

    def test_text_player_and_source_replacement_never_transfer_stale_state(self):
        for field, changed in (("accepted_text", "another synthetic reply"),
                               ("player", SyntheticPlayer()), ("message", "different"),
                               ("ticket", "changed-token"), ("owner", "third")):
            with self.subTest(field=field):
                prev = getattr(self.current, field)
                key = self.offer()
                self.assertTrue(self.observe())
                self.assertTrue(self.stopped())
                setattr(self.current, field, changed)
                with self.assertRaisesRegex(ValueError, "voice_handoff_not_found"):
                    self.claim(key)
                self.assertTrue(self.hub.sweep(self.current, self.alive))
                setattr(self.current, field, prev)
        key = self.offer()
        self.assertTrue(self.observe())
        self.assertTrue(self.stopped())
        # A new playback object does not inherit a request even if its data match.
        self.current = replace(self.current)
        self.assertFalse(self.hub.sweep(self.current, self.alive), "do not stop unrelated fresh player")
        with self.assertRaisesRegex(ValueError, "voice_handoff_not_found"):
            self.claim(key)

    def test_advance_can_race_before_receipt_but_cannot_change_frozen_boundary(self):
        self.current.next_index = 1
        key = self.offer()
        self.assertTrue(self.observe())
        self.current.next_index = 2  # The prior clip drained before old browser hard-stop.
        self.assertTrue(self.stopped())
        self.assertTrue(self.hub.frozen(self.current))
        self.current.next_index = 1
        with self.assertRaisesRegex(ValueError, "voice_handoff_not_found"):
            self.claim(key)
        self.assertTrue(self.hub.sweep(self.current, self.alive))
        self.current.next_index = self.current.player.part_count
        with self.assertRaisesRegex(ValueError, "voice_handoff_unavailable"):
            self.offer()

    def test_guarded_concurrent_claims_cannot_create_two_new_leases(self):
        token = self.offer()
        self.assertTrue(self.observe())
        self.assertTrue(self.stopped())
        gate, start, outcomes = Lock(), Barrier(3), []
        def contender():
            start.wait(2)
            with gate:
                try:
                    outcomes.append(self.claim(token))
                except ValueError as exc:
                    outcomes.append(str(exc))
        threads = [Thread(target=contender, daemon=True) for _ in range(2)]
        for t in threads:
            t.start()
        start.wait(2)
        for t in threads:
            t.join(2)
            self.assertFalse(t.is_alive())
        self.assertCountEqual(outcomes, [0, "voice_handoff_not_found"])


class VoiceHandoffSampleTests(TestCase):
    def test_same_wav_producer_resumes_interrupted_clip_and_never_restarts_drained_clip(self):
        class Backend(MockVoiceBackend):
            def __init__(self):
                super().__init__(delay=0)
                self.calls = []
            def synthesize(self, ja, cancel_event):
                self.calls.append(ja)
                return super().synthesize(ja, cancel_event)
        backend = Backend()
        parts = prepare(BODY)
        player = VoiceTicket(backend, parts).start()
        self.addCleanup(player.stop)
        current = Playback(player)
        hub = VoiceHandoff(clock=lambda: 0.)

        def ready(index):
            end = monotonic() + 2
            while monotonic() < end:
                part = player.next(index)
                if part["status"] == "ready":
                    return part
                sleep(.005)
            raise AssertionError("fixture wasn't ready")

        self.assertEqual(ready(0)["zh"], parts[0].zh)
        player.ack(0)
        current.next_index = 1
        # The old endpoint obtained this part, but had not drained it.
        old_audio = ready(1)
        current.delivered = True
        request = hub.request(current, "new", "sample")
        self.assertIsNone(hub.claim(current, "new", request))
        self.assertTrue(hub.stop_requested(current, "old", current.ticket))
        self.assertTrue(hub.stopped(current, "old", current.ticket))
        index = hub.claim(current, "new", request)
        self.assertEqual(index, 1)
        current.owner, current.ticket, current.delivered = "new", "ticket-new", False
        self.assertIs(current.player, player)
        self.assertEqual(ready(index), old_audio)
        with self.assertRaisesRegex(ValueError, "invalid_voice_index"):
            player.next(0)
        with wave.open(io.BytesIO(base64.b64decode(old_audio["wav"], validate=True))) as wav:
            self.assertEqual(wav.getparams()[:3], (1, 2, 16000))
            self.assertGreater(wav.getnframes(), 0)
        player.ack(1)
        self.assertEqual(ready(2)["zh"], parts[2].zh)
        player.ack(2)
        self.assertEqual(player.next(3), {"status": "done"})
        self.assertEqual(backend.calls, [p.ja for p in parts])
