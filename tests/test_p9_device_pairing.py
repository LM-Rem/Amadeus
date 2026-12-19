"""Real loopback pairing and authorization using fixed synthetic fixture records."""
from contextlib import ExitStack
import unittest

from amadeus.p9_lab import running_lab
from amadeus.p9_pairing import (APPROVAL_SECONDS, INVITE_SECONDS, SESSION_SECONDS,
                                PairingController, PairingError)
from amadeus.p9_transport import Transport

PC, PHONE = "desktop-fixture", "mobile-fixture"
OBJECT = "sample-appointment"


def client(lab, token=""):
    return Transport(lab.port, lab.epoch, token)


def checkpoint(c):
    return c.request("POST", "/checkpoint", {"epoch": c.epoch})


def claim(c, invitation):
    return c.request("POST", "/pair/claim", {"invitation": invitation})


def finish(c, continuation):
    return c.request("POST", "/pair/finish", {"claim": continuation})


def pull(c):
    return c.request("GET", f"/sync?epoch={c.epoch}&after=0&limit=64")


class PairingHTTPTests(unittest.TestCase):
    def enroll(self, controller, lab, device, scope):
        transport = client(lab)
        invitation = controller.create_invite(device, scope)
        status, pending = claim(transport, invitation)
        self.assertEqual(status, 200)
        self.assertEqual(claim(transport, invitation), (401, {"error": "pairing_unavailable"}))
        self.assertEqual(finish(transport, pending["claim"]), (409, {"error": "approval_pending"}))
        self.assertIn({"request_id": pending["request_id"], "device": device, "scope": scope},
                      controller.pending())
        controller.approve(pending["request_id"])
        status, grant = finish(transport, pending["claim"])
        self.assertEqual(status, 200)
        self.assertEqual((grant["device"], grant["scope"]), (device, scope))
        self.assertEqual(finish(transport, pending["claim"]), (401, {"error": "pairing_unavailable"}))
        self.assertNotIn(grant["token"], repr(controller.grants()))
        return client(lab, grant["token"])

    def test_two_devices_minimum_scope_and_revocation_on_reconnect(self):
        operator = PairingController()
        with running_lab(pairing=operator) as lab:
            self.assertFalse(lab.tokens)
            self.assertEqual(checkpoint(client(lab)), (401, {"error": "credential_required"}))
            pc = self.enroll(operator, lab, PC, "read-write")
            phone = self.enroll(operator, lab, PHONE, "read")
            self.assertEqual(pull(phone), (409, {"error": "checkpoint_required"}))
            first = pc.event(1, OBJECT, 0, day=2, phase="planned")
            self.assertEqual(pc.push(first), (409, {"error": "checkpoint_required"}))
            self.assertEqual(checkpoint(pc)[1]["device"], PC)
            self.assertEqual(pc.push(first)[0], 201)
            self.assertEqual(checkpoint(phone)[1]["device"], PHONE)
            reconnect = client(lab, phone.token)
            self.assertEqual(pull(reconnect)[1]["records"][0]["payload"]["day_offset"], 2)
            refused = phone.event(1, OBJECT, 1, day=5, phase="rescheduled")
            self.assertEqual(reconnect.push(refused), (403, {"error": "capability_required"}))
            self.assertEqual(checkpoint(phone)[1]["client_seq"], 0)
            self.assertEqual(pc.push(pc.event(2, OBJECT, 1))[0], 201)
            revoke = pull(reconnect)[1]
            self.assertEqual(revoke["kind"], "revocations")
            self.assertEqual(reconnect.request("POST", "/sync/ack", {"epoch": lab.epoch, "through": revoke["records"][0]["seq"]})[0], 200)
            self.assertFalse(pull(reconnect)[1]["records"])
            with self.assertRaisesRegex(PairingError, "revoke_device_first"):
                operator.create_invite(PHONE, "read-write")
            operator.revoke(PHONE)
            self.assertEqual(checkpoint(reconnect), (401, {"error": "credential_required"}))
            self.assertEqual(checkpoint(pc)[1]["client_seq"], 2)
            restored = self.enroll(operator, lab, PHONE, "read-write")
            self.assertEqual(checkpoint(restored)[1]["retired"], [OBJECT])
            self.assertFalse(pull(restored)[1]["records"])

    def test_invitation_approval_and_session_have_independent_deadlines(self):
        now = 0
        operator = PairingController(clock=lambda: now)
        with running_lab(pairing=operator) as lab:
            user = client(lab)
            invite = operator.create_invite(PHONE, "read")
            now += INVITE_SECONDS
            self.assertEqual(claim(user, invite), (401, {"error": "pairing_unavailable"}))
            invite = operator.create_invite(PHONE, "read")
            pending = claim(user, invite)[1]
            operator.approve(pending["request_id"])
            now += APPROVAL_SECONDS
            self.assertEqual(finish(user, pending["claim"]), (401, {"error": "pairing_unavailable"}))
            pc = self.enroll(operator, lab, PC, "read-write")
            now += SESSION_SECONDS - 1
            phone = self.enroll(operator, lab, PHONE, "read")
            self.assertEqual(checkpoint(pc)[0], 200)
            now += 1
            self.assertEqual(checkpoint(pc), (401, {"error": "credential_required"}))
            self.assertEqual(checkpoint(phone)[0], 200)

    def test_replace_and_revoke_pending_without_affecting_other_device(self):
        operator = PairingController()
        with running_lab(pairing=operator) as lab:
            user = client(lab)
            read = operator.create_invite(PHONE, "read")
            pending = claim(user, read)[1]
            newer = operator.create_invite(PHONE, "read-write")
            with self.assertRaisesRegex(PairingError, "approval_unavailable"):
                operator.approve(pending["request_id"])
            self.assertEqual(finish(user, pending["claim"]), (401, {"error": "pairing_unavailable"}))
            granted = self.enroll(operator, lab, PC, "read-write")
            self.assertEqual(checkpoint(granted)[0], 200)
            phone = claim(user, newer)[1]
            operator.approve(phone["request_id"])
            operator.revoke(PHONE)
            self.assertEqual(finish(user, phone["claim"]), (401, {"error": "pairing_unavailable"}))
            self.assertEqual(checkpoint(granted)[0], 200)
            self.assertFalse(operator.pending())

    def test_not_enabled_in_old_lab_or_reusable_with_another_service(self):
        operator = PairingController()
        with ExitStack() as stack:
            legacy = stack.enter_context(running_lab())
            paired = stack.enter_context(running_lab(pairing=operator))
            pc = self.enroll(operator, paired, PC, "read-write")
            self.assertEqual(checkpoint(client(paired, legacy.tokens[PC])), (401, {"error": "credential_required"}))
            self.assertEqual(claim(client(legacy), pc.token), (404, {"error": "path_unknown"}))
            self.assertEqual(checkpoint(client(legacy, pc.token)), (401, {"error": "credential_required"}))
        with self.assertRaisesRegex(PairingError, "controller_used"):
            with running_lab(pairing=operator):
                self.fail("closed controller reused")
