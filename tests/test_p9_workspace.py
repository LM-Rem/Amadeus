"""Functional restart and data-boundary tests for explicit synthetic P9 workspaces."""
from http.client import HTTPConnection
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import monotonic, sleep
import unittest

from amadeus.p9_pairing import SESSION_SECONDS
from amadeus.p9_transport import Transport
from amadeus.p9_workspace import AUTH_NAME, WorkspaceError, running_recoverable_lab


PC, PHONE = "desktop-fixture", "mobile-fixture"
SUBJECT = "sample-appointment"


def checkpoint(c):
    return c.request("POST", "/checkpoint", {"epoch": c.epoch})


def pull(c):
    return c.request("GET", f"/sync?epoch={c.epoch}&after=0&limit=64")


def paired(lab, device, scope):
    broker = Transport(lab.port, lab.epoch, "")
    invite = lab.pairing.create_invite(device, scope)
    status, request = broker.request("POST", "/pair/claim", {"invitation": invite})
    if status != 200:
        raise AssertionError("fixture invitation not accepted")
    lab.pairing.approve(request["request_id"])
    status, grant = broker.request("POST", "/pair/finish", {"claim": request["claim"]})
    if status != 200:
        raise AssertionError("fixture request not approved")
    transport = Transport(lab.port, lab.epoch, grant["token"])
    if checkpoint(transport)[0] != 200:
        raise AssertionError("fixture initial checkpoint missing")
    return transport


# This child opens only the already-initialized synthetic workspace. It is
# stopped without a graceful shutdown by its own test parent after receipts.
_ABRUPT_WORKER = """
import json, sys
from pathlib import Path
from threading import Event
from amadeus.p9_workspace import running_recoverable_lab

with running_recoverable_lab(Path(sys.argv[1])) as lab:
    lab.revoke("mobile-fixture")
    with Path(sys.argv[2]).open("x",encoding="ascii") as ready:
        ready.write(json.dumps({"port":lab.port,"epoch":lab.epoch}))
    Event().wait()
"""


class P9WorkspaceTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.path = self.base / "trial"

    def test_recovery_preserves_device_permissions_and_drops_unclaimed_request(self):
        with running_recoverable_lab(self.path) as before:
            pc = paired(before, PC, "read-write")
            phone = paired(before, PHONE, "read")
            self.assertEqual(pc.push(pc.event(1, SUBJECT, 0, day=2, phase="planned"))[0], 201)
            before.revoke(PC)
            invitation = before.pairing.create_invite(PC, "read-write")
            broker = Transport(before.port, before.epoch, "")
            attempt = broker.request("POST", "/pair/claim", {"invitation": invitation})[1]
            before.pairing.approve(attempt["request_id"])
            old_epoch, old_port = before.epoch, before.port
        # The lab stores only fixed-slot approval state and a verifier, not
        # the secret used by the retained local client or unfinished invite.
        state = (self.path / AUTH_NAME).read_bytes()
        for secret in (pc.token, phone.token, invitation, attempt["claim"]):
            self.assertNotIn(secret.encode("ascii"), state)
        with running_recoverable_lab(self.path, port=old_port) as second:
            self.assertEqual((second.epoch, second.port), (old_epoch,old_port))
            self.assertEqual(pull(phone), (409, {"error": "checkpoint_required"}))
            self.assertEqual(checkpoint(pc), (401, {"error": "credential_required"}))
            self.assertEqual(broker.request("POST", "/pair/finish", {"claim": attempt["claim"]}),
                             (401, {"error": "pairing_unavailable"}))
            self.assertEqual(checkpoint(phone)[1]["client_seq"], 0)
            self.assertEqual(pull(phone)[1]["records"][0]["payload"]["day_offset"], 2)
            self.assertEqual(phone.push(phone.event(1, SUBJECT, 1, day=3, phase="rescheduled")),
                             (403, {"error": "capability_required"}))

    def test_owned_worker_abrupt_exit_after_data_and_device_revocations(self):
        with running_recoverable_lab(self.path) as lab:
            pc = paired(lab, PC, "read-write")
            phone = paired(lab, PHONE, "read")
            first = pc.event(1, SUBJECT, 0, day=7, phase="planned")
            self.assertEqual(pc.push(first)[0], 201)
        ready = self.base / "ready.json"
        proc = subprocess.Popen([sys.executable, "-B", "-c", _ABRUPT_WORKER,
                                 str(self.path), str(ready)],
                                 cwd=Path(__file__).resolve().parents[1],
                                 stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                 stderr=subprocess.DEVNULL,
                                 creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
        try:
            deadline = monotonic() + 8
            payload = None
            while monotonic() < deadline and proc.poll() is None:
                if ready.is_file():
                    try:
                        payload = json.loads(ready.read_text(encoding="ascii"))
                        break
                    except json.JSONDecodeError:
                        pass
                sleep(.03)
            self.assertIsNotNone(payload, "isolated worker did not start")
            current = Transport(payload["port"], payload["epoch"], pc.token)
            obsolete = Transport(payload["port"], payload["epoch"], phone.token)
            self.assertEqual(checkpoint(obsolete), (401, {"error":"credential_required"}))
            self.assertEqual(checkpoint(current)[0], 200)
            self.assertEqual(current.push(current.event(2, SUBJECT, 1))[0], 201)
        finally:
            if proc.poll() is None:
                proc.kill()
            proc.wait(5)

        with running_recoverable_lab(self.path) as resumed:
            self.assertEqual(resumed.epoch, pc.epoch)
            current = Transport(resumed.port, resumed.epoch, pc.token)
            obsolete = Transport(resumed.port, resumed.epoch, phone.token)
            self.assertEqual(checkpoint(obsolete), (401, {"error":"credential_required"}))
            self.assertEqual(pull(current), (409, {"error":"checkpoint_required"}))
            self.assertEqual(checkpoint(current)[1]["retired"], [SUBJECT])
            self.assertEqual(current.push(first), (410, {"error":"fixture_revoked"}))
            page = pull(current)[1]
            self.assertEqual(page["kind"], "revocations")
            self.assertEqual(current.request("POST", "/sync/ack",
                {"epoch":current.epoch, "through":page["records"][0]["seq"]})[0], 200)
            self.assertEqual(pull(current)[1]["records"], [])

    def test_recoverable_requests_only_allow_declared_synthetic_class_and_closed_schema(self):
        with running_recoverable_lab(self.path) as lab:
            c = paired(lab, PC, "read-write")
            put = c.event(1, SUBJECT, 0, day=4, phase="planned")
            conn = HTTPConnection("127.0.0.1", lab.port, timeout=3)
            try:
                conn.request("POST", "/lab/p9/v0/events", json.dumps(put).encode(),
                             {"Authorization": "Bearer "+c.token, "Content-Type":"application/json",
                              "X-Amadeus-Record-Class":"ordinary-memory"})
                response = conn.getresponse()
                self.assertEqual((response.status,json.loads(response.read())),
                                 (403,{"error":"fixture_data_only"}))
            finally:
                conn.close()
            failures = [
                {**put, "subject":"ordinary-memory"}, {**put, "private":True},
                {**put, "payload": {"day_offset":4, "phase":"planned", "text":"拒绝文本型合成样例"}},
                {**put, "payload": {"day_offset":False, "phase":"planned"}},
                {**put, "payload": {"day_offset":4, "phase":["planned"]}},
            ]
            for fixture in failures:
                self.assertEqual(c.push(fixture)[0], 400)
            self.assertEqual(checkpoint(c)[1]["client_seq"], 0)
            self.assertEqual(c.push(put)[0], 201)
        with running_recoverable_lab(self.path) as reopened:
            c = Transport(reopened.port,reopened.epoch,c.token)
            self.assertEqual(checkpoint(c)[1]["client_seq"], 1)
            only, = pull(c)[1]["records"]
            self.assertEqual(only["payload"], {"day_offset":4,"phase":"planned"})

    def test_single_owner_and_missing_or_swapped_auth_file_fail_closed(self):
        with running_recoverable_lab(self.path) as first:
            c = paired(first, PC, "read")
            with self.assertRaises(WorkspaceError):
                with running_recoverable_lab(self.path):
                    self.fail("same workspace was reopened by two writers")
            self.assertEqual(checkpoint(c)[0], 200)
        self.auth = self.path / AUTH_NAME
        self.auth.rename(self.base / "isolated-test-auth")
        with self.assertRaisesRegex(WorkspaceError, "档案不齐全"):
            with running_recoverable_lab(self.path):
                self.fail("missing state was silently recreated")
        self.assertFalse(self.auth.exists())
        other = self.base / "other-trial"
        with running_recoverable_lab(other):
            pass
        self.auth.write_bytes((other / AUTH_NAME).read_bytes())
        with self.assertRaises(WorkspaceError):
            with running_recoverable_lab(self.path):
                self.fail("different workspace authorization was loaded")

    def test_expiry_and_observed_clock_regression_remain_closed_after_restart(self):
        now = 1_800_000_000
        def wall():
            return now
        with running_recoverable_lab(self.path, wall=wall) as before:
            desktop = paired(before, PC, "read")
            now += SESSION_SECONDS - 1
            phone = paired(before, PHONE, "read")
        now += 1
        with running_recoverable_lab(self.path, wall=wall) as opened:
            self.assertEqual(checkpoint(Transport(opened.port, opened.epoch, desktop.token))[0], 401)
            self.assertEqual(checkpoint(Transport(opened.port, opened.epoch, phone.token))[0], 200)
        now -= 2
        with self.assertRaises(WorkspaceError):
            with running_recoverable_lab(self.path, wall=wall):
                self.fail("recovery must not accept an observed backward clock")
        now += 2
        with running_recoverable_lab(self.path, wall=wall) as recovered:
            self.assertEqual(checkpoint(Transport(recovered.port, recovered.epoch, desktop.token))[0], 401)
            self.assertEqual(checkpoint(Transport(recovered.port, recovered.epoch, phone.token))[0], 200)
