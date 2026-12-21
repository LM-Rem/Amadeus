"""Unit-only bounded preflight checks for an owned disposable LinkClean guest."""
import subprocess
import unittest

from research.clients.p9_private_selection_smoke import (
    DedicatedAdbFailure, GUEST_SETUP, adb_failure_kind, prepare_owned_guest,
)


class FakeTime:
    def __init__(self):
        self.seconds = 0

    def now(self):
        return self.seconds

    def sleep(self, seconds):
        self.seconds += seconds


class GuestSetupTest(unittest.TestCase):
    def setUp(self):
        self.clock = FakeTime()
        self.calls = []
        self.notes = []

    def run_steps(self, device=None, ready=lambda: True):
        if device is None:
            def device(*args, timeout):
                self.calls.append(args)
                self.assertLessEqual(timeout, 7)
        prepare_owned_guest(device, ready, self.notes.append, monotonic=self.clock.now, delay=self.clock.sleep)

    def test_exact_chain_no_shortcuts(self):
        self.run_steps()
        self.assertEqual(self.calls, [("shell", *args) for _, args in GUEST_SETUP])
        self.assertEqual(len(self.notes), 5)

    def test_service_delay_retries_only_the_same_step(self):
        target = ("shell", "svc", "data", "disable")
        def device(*args, timeout):
            self.calls.append(args)
            if args == target and self.calls.count(target) == 1:
                raise DedicatedAdbFailure(adb_failure_kind("cmd: Can't find service: phone"), "sanitized")
        self.run_steps(device)
        expected = [("shell", *a) for _, a in GUEST_SETUP]
        self.assertEqual(self.calls, [expected[0], expected[1], *expected[1:]])
        self.assertTrue(any("data-off retry after guest-service-not-ready" in m for m in self.notes))

    def test_unrecognized_error_stops_before_following_steps(self):
        def device(*args, timeout):
            self.calls.append(args)
            raise DedicatedAdbFailure(adb_failure_kind("Permission denial: details"), "sanitized")
        with self.assertRaisesRegex(RuntimeError, "wifi-off: adb-command-failed; APK not installed"):
            self.run_steps(device)
        self.assertEqual(self.calls, [("shell", "svc", "wifi", "disable")])
        self.assertFalse(self.notes)

    def test_missing_guest_cannot_execute_any_command(self):
        seen = []
        def ready():
            seen.append(True)
            return False
        with self.assertRaisesRegex(RuntimeError, "wifi-off: guest-transport-not-ready"):
            self.run_steps(ready=ready)
        self.assertEqual(len(seen), 3)
        self.assertFalse(self.calls)

    def test_timeout_never_advances_to_a_later_step(self):
        def device(*args, timeout):
            self.calls.append(args)
            raise subprocess.TimeoutExpired("test guest", timeout)
        with self.assertRaisesRegex(RuntimeError, "wifi-off: guest-command-timeout"):
            self.run_steps(device)
        self.assertEqual(self.calls, [("shell", "svc", "wifi", "disable")] * 3)


if __name__ == "__main__":
    unittest.main()