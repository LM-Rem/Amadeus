"""Bounded skew at the formal signed-peer gate; synthetic identities/data only."""
from copy import deepcopy
from unittest import TestCase, mock

from amadeus import web_component_formal_dual as f
from amadeus import web_component_dual_witness as dual
from amadeus import web_component_formal_activation as a
import test_web_component_formal_dual280 as fixture


class FormalClock332(TestCase):
    # Reuse only the isolated setup helpers, not the inherited #280 test cases.
    setUpClass = classmethod(fixture.FormalDual280.setUpClass.__func__)
    setUp = fixture.FormalDual280.setUp
    sign = fixture.FormalDual280.sign
    fence = fixture.FormalDual280.fence
    boot = fixture.FormalDual280.boot
    serve = fixture.FormalDual280.serve

    def pair_at(self):
        pc = self.boot("pc")
        cloud = self.boot("cloud")
        now = self.g["from_ms"] + 60_000
        pc.clock = cloud.clock = lambda: now
        return pc, cloud, now

    def test_signed_time_edges(self):
        pc, cloud, now = self.pair_at()
        # Exact boundaries are inclusive. The past limit remains 30 seconds.
        self.assertEqual(dual.TTL_MS, 30_000)
        for offset, accepted in (
            (-30_001, False), (-30_000, True), (-1, True),
            (0, True), (1, True), (2_000, True), (2_001, False),
        ):
            with self.subTest(offset=offset):
                pc.clock = lambda: now + offset
                env = pc._sign("hello", {}, fixture.uid())
                if accepted:
                    self.assertEqual(cloud._check(env, "hello"), env["payload"])
                else:
                    with self.assertRaisesRegex(ValueError, "enrolled_dual_peer_binding"):
                        cloud._check(env, "hello")
        self.assertFalse(cloud.status()["peer_mutually_verified"])

    def test_real_mtls_handshake_both_clock_directions_and_confirm_replay(self):
        pc, cloud, now = self.pair_at()
        srv = self.serve("cloud")
        cfg = self.lanes["cloud"][1]
        # With the peer fast or slow beyond the bound, neither opens from cold.
        for offset in (-2_001, 2_001):
            with self.subTest(rejected_offset=offset):
                pc.clock = lambda: now + offset
                with self.assertRaisesRegex(ValueError, "enrolled_dual_peer_binding"):
                    pc.reconcile(srv.server_port, cfg)
                for gate in (pc, cloud):
                    self.assertFalse(gate.status()["peer_mutually_verified"])
                    with self.assertRaisesRegex(ValueError, "enrolled_dual_cold_peer_required"):
                        gate.require_ready()
        original = pc._call
        confirms = []

        def capture(env, port, lane):
            if env["payload"]["kind"] == "confirm":
                confirms.append(deepcopy(env))
            return original(env, port, lane)

        # One direction exercises future hello/confirm, the other exercises
        # future hello-reply/confirmed. All four signatures use real Ed25519.
        with mock.patch.object(pc, "_call", side_effect=capture):
            for offset in (2_000, -2_000):
                with self.subTest(accepted_offset=offset):
                    pc.clock = lambda: now + offset
                    self.assertTrue(pc.reconcile(srv.server_port, cfg)["peer_mutually_verified"])
                    for gate in (pc, cloud):
                        self.assertIsNone(gate.require_ready())
                        self.assertFalse(gate.status()["external_channels_authorized"])
        self.assertEqual(len(confirms), 2)
        # The last authentic confirmation is still within the signed message
        # time window, but its nonce was consumed.
        with self.assertRaisesRegex(ValueError, "dual_challenge_replay_or_changed"):
            original(confirms[-1], srv.server_port, cfg)

    def test_future_timestamp_never_relaxes_signature_or_identity(self):
        pc, cloud, now = self.pair_at()
        pc.clock = lambda: now + 1_999
        envelope = pc._sign("hello", {}, fixture.uid())
        self.assertEqual(cloud._check(envelope, "hello"), envelope["payload"])
        altered = deepcopy(envelope)
        altered["payload"]["at_ms"] += 1  # Still inside time window, signature invalid.
        with self.assertRaisesRegex(ValueError, "activation_bad_signature"):
            cloud._check(altered, "hello")
        for field, value in (
            ("pair", fixture.uid()), ("node", "cloud"),
            ("profile", "0" * 64), ("epoch", fixture.uid()),
        ):
            with self.subTest(field=field):
                altered = deepcopy(envelope)
                altered["payload"][field] = value
                # Authentic sender signature over the wrong bound identity
                # is still refused by the receiver.
                altered["signature"] = pc.signer(f.message("hello", altered["payload"]))
                with self.assertRaisesRegex(ValueError, "enrolled_dual_peer_binding"):
                    cloud._check(altered, "hello")

    def test_nonce_age_not_extended_by_future_message_tolerance(self):
        pc, cloud, now = self.pair_at()
        pc.clock = lambda: now + 2_000
        own, known = pc.local(), pc.ledger.report()["retained"]
        request = fixture.uid()
        hello = pc._sign("hello", {"state": own, "known_peer": known}, request)
        response = cloud.respond(hello)
        body = response["payload"]["body"]
        cloud.clock = lambda: now + dual.TTL_MS + 1
        pc.clock = lambda: cloud.clock() + 2_000
        confirm = pc._sign("confirm", {
            "nonce": body["nonce"],
            "hello_sha": a.digest(hello),
            "response_sha": a.digest(response),
            "state": own,
        }, request)
        self.assertEqual(cloud._check(confirm, "confirm"), confirm["payload"])
        with self.assertRaisesRegex(ValueError, "dual_challenge_replay_or_changed"):
            cloud.respond(confirm)
        self.assertFalse(cloud.status()["peer_mutually_verified"])

    def test_local_owner_grant_period_and_writer_fence_stay_strict(self):
        pc, cloud, now = self.pair_at()
        for receiver_time in (self.g["from_ms"] - 1, self.g["until_ms"] + 1):
            with self.subTest(receiver_time=receiver_time):
                cloud.clock = lambda: receiver_time
                pc.clock = lambda: receiver_time + 1_000
                env = pc._sign("hello", {}, fixture.uid())
                with self.assertRaisesRegex(ValueError, "enrolled_dual_expired"):
                    cloud._check(env, "hello")
        cloud.clock = lambda: now
        pc.clock = lambda: now + 1_000
        env = pc._sign("hello", {}, fixture.uid())
        self.bad["cloud"] = True
        with self.assertRaisesRegex(ValueError, "retired_writer_fence_lost"):
            cloud._check(env, "hello")
        self.assertFalse(cloud.status()["peer_mutually_verified"])
