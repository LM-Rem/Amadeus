from concurrent.futures import ThreadPoolExecutor
from threading import Event
import os
import unittest

from amadeus.handoff import Coordinator
from amadeus.playback import Speaker


class HandoffTest(unittest.TestCase):
    def setUp(self):
        self.now = 0
        self.core = Coordinator("s", ("pc", "phone", "tablet"), "pc", clock=lambda: self.now)
        self.pc = self.core.current()
        self.assertTrue(self.core.begin(self.pc, "t"))
        self.assertTrue(self.core.dispatch(self.pc, "t", "one", 0, 500))

    def report(self, key, ms, kind="speech.progress", sender="pc", **changes):
        event = dict(type=kind, event_id=key, session_id="s", device_id="pc",
                     epoch=1, turn_id="t", payload={"played_ms": ms})
        event.update(changes)
        return self.core.accept(sender, event)

    def test_transfer(self):
        c = self.core
        self.assertFalse(c.request("unknown", 1))
        self.assertFalse(c.request("phone", True))
        self.assertTrue(c.request("phone", 1))
        self.assertFalse(c.request("tablet", 1))
        self.assertFalse(c.dispatch(self.pc, "t", "two", 500, 600))
        self.assertIsNone(c.renew(self.pc))
        self.assertFalse(c.stopped("phone", 1))
        self.assertTrue(self.report("last", 500))
        self.assertTrue(c.stopped("pc", 1))
        self.assertFalse(c.stopped("pc", 1))
        self.assertEqual(c.receipt("t").completed, ("one",))
        phone = c.current()
        self.assertEqual((phone.device_id, phone.epoch), ("phone", 2))
        self.assertFalse(c.begin(self.pc, "new"))
        self.assertFalse(c.begin(phone, "t"))
        self.assertTrue(c.begin(phone, "new"))
        self.assertFalse(self.report("late", 0, turn_id="new", epoch=2))
        self.assertFalse(self.report("fake", 0, turn_id="new", epoch=2, device_id="phone"))
        self.assertFalse(c.request("pc", 1))

    def test_expiry(self):
        c = self.core
        self.now = 8
        renewed = c.renew(self.pc)
        self.assertEqual(renewed.expires, 18)
        self.assertTrue(c.request("phone", 1))
        self.now = 17
        self.assertEqual(c.current(), renewed)
        self.now = 18
        self.assertFalse(self.report("late", 500))
        self.assertEqual(c.current().device_id, "phone")
        self.assertEqual(c.receipt("t").reason, "expired")
        self.assertEqual(c.receipt("t").completed, ())
        self.now = 28
        self.assertIsNone(c.current())
        self.assertFalse(c.begin(None, "lost"))
        self.assertTrue(c.request("pc", 2))
        self.assertEqual(c.current().epoch, 3)

    def test_receipts(self):
        c = self.core
        for ms in (True, -1, 1.2, 501):
            self.assertFalse(self.report("a", ms))
        self.assertFalse(self.report("a", 500, "speech.finished"))
        self.assertFalse(self.report("a", 500, "speech.cancel"))
        self.assertFalse(self.report("a", 500, "other"))
        self.assertFalse(self.report("a", 500, session_id="other"))
        self.assertTrue(self.report("a", 410))
        self.assertFalse(self.report("a", 500))
        self.assertFalse(self.report("b", 409))
        self.assertFalse(c.dispatch(self.pc, "t", "two", 501, 650))
        self.assertFalse(c.dispatch(self.pc, "t", "one", 500, 650))
        self.assertTrue(c.dispatch(self.pc, "t", "two", 500, 650, final=True))
        self.assertFalse(c.dispatch(self.pc, "t", "three", 650, 700))
        self.assertFalse(self.report("b", 500, "speech.finished"))
        self.assertTrue(self.report("b", 650, "speech.finished"))
        self.assertFalse(self.report("c", 650))
        self.assertEqual(c.receipt("t").completed, ("one", "two"))

    @unittest.skipUnless(os.name == "nt", "Windows current-user DPAPI")
    def test_continuity(self):
        from research.clients.continuity import run
        run()

    def test_stop_barrier(self):
        entered, release = Event(), Event()
        reports = []

        class Voice:
            rate = 24000

            def generate(self, text):
                return text

        def sink(samples, rate, ticket):
            entered.set()
            release.wait(3)

        player = Speaker(lambda *args: reports.append(args), Voice, sink)
        self.addCleanup(player.close)
        self.addCleanup(release.set)
        ticket = player.cancel()
        self.assertTrue(player.submit(ticket, 1, "old"))
        self.assertTrue(entered.wait(2))
        self.assertTrue(self.core.request("phone", 1))
        self.assertFalse(player.stop_and_wait(ticket, 0))
        self.assertEqual(self.core.current(), self.pc)
        self.assertFalse(player.submit(ticket, 2, "late"))
        release.set()
        self.assertTrue(player.stop_and_wait(ticket, 2))
        self.assertTrue(self.core.stopped("pc", 1))
        self.assertEqual(self.core.current().device_id, "phone")
        self.assertEqual(reports, [])
        player.cancel()
        self.assertFalse(player.stop_and_wait(ticket, 0))

    def test_contention(self):
        c = self.core
        with ThreadPoolExecutor(2) as pool:
            for epoch in range(1, 101):
                old = c.current()
                choices = sorted({"pc", "phone", "tablet"} - {old.device_id})
                results = list(pool.map(lambda target: c.request(target, epoch), choices))
                self.assertEqual(sum(results), 1)
                self.assertTrue(c.stopped(old.device_id, epoch))
                self.assertEqual(c.current().device_id, choices[results.index(True)])
                self.assertEqual(c.current().epoch, epoch + 1)
