"""Regression for PC queue -> phone -> PC across an in-flight render or receipt."""
from array import array
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from types import SimpleNamespace
import unittest

from amadeus.phone import Link, Outputs
from amadeus.playback import Speaker


class SyntheticPCM:
    def __len__(self):
        return 1

    def __mul__(self, factor):
        return self

    def astype(self, dtype):
        assert dtype == "<i2"
        return array("h", [1])


class DesktopVoice:
    rate = 44100

    def generate(self, line):
        return line


class HandoffRace(unittest.TestCase):
    def exercise(self, schedule):
        lines = ("fixture one", "fixture two", "fixture three")
        busy, sink_stop, synth, synth_end, last = (Event() for _ in range(5))
        trace = []

        def sink(line, rate, ticket):
            trace.append((line, ticket))
            if line == lines[1] and not busy.is_set():
                busy.set()
                self.assertTrue(sink_stop.wait(5), "old sink never released")

        def notify(index, status):
            if index == 3 and status == "drained":
                last.set()

        class PhoneVoice:
            rate = 44100

            def generate(self, line):
                if line != lines[1]:
                    raise ValueError("unexpected line")
                synth.set()
                if not synth_end.wait(5):
                    raise TimeoutError("phone renderer not released")
                return SyntheticPCM()

        speaker = Speaker(notify, DesktopVoice, sink)
        pool = ThreadPoolExecutor(max_workers=1)
        try:
            link = Link(SimpleNamespace(provider=SimpleNamespace(name="mock")), speaker, PhoneVoice)
            # Isolate the interleaving from wall time and the separate lease-expiry tests.
            link.outputs = Outputs(speaker, clock=lambda: 10.0)
            link.private, link.version, link.turn_id, link.blocks = False, 1, "fixture", lines

            def call(op, epoch, key=""):
                msg, audio = link.handle(f"{link.code}\t{op}\t{epoch}\t{key}\t".encode())
                status, version, item = msg.decode().split("\t", 2)
                return status, int(version), item, audio

            old, _ = link.resume_pc()
            self.assertIsNotNone(old)
            self.assertTrue(busy.wait(5))
            transfer = pool.submit(call, "take_next", link.version)
            self.assertTrue(old.wait(5), "take never cancelled old ticket")
            self.assertFalse(transfer.done(), "transferred before sink stopped")
            self.assertEqual(speaker.drained_for(old), {1})
            sink_stop.set()
            status, epoch, item, _ = transfer.result(5)
            self.assertEqual((status, item), ("ok", "2"))
            self.assertEqual([v for v, ticket in trace if ticket is old], list(lines[:2]))
            self.assertEqual(call("drain", epoch, "2")[0], "stale")  # not yet issued
            render = pool.submit(call, "next_audio", epoch, "2")
            self.assertTrue(synth.wait(5))
            if schedule != "render-late":
                synth_end.set()
                status, _, _, audio = render.result(5)
                self.assertEqual((status, len(audio)), ("audio", 2))
            if schedule == "receipt-first":
                self.assertEqual(call("drain", epoch, "2")[:3], ("next", epoch, "3"))
                self.assertEqual(call("drain", epoch, "2")[0], "stale")  # duplicate
            claim = link.request_return()
            self.assertIsNotNone(claim)
            self.assertIsNone(link.poll_return(claim), "resumed before phone stopped")
            self.assertEqual(call("release", epoch)[0], "ok")
            new, _ = link.poll_return(claim)
            self.assertIsNotNone(new)
            self.assertIsNot(new, old)
            synth_end.set()
            if schedule == "render-late":
                status, _, _, audio = render.result(5)
                self.assertEqual((status, audio), ("stale", b""))
            for op, key in (("drain", "2"), ("beat", ""), ("release", ""), ("next_audio", "3")):
                self.assertEqual(call(op, epoch, key)[0], "stale", op)
            self.assertTrue(last.wait(5))
            expected = lines[2:] if schedule == "receipt-first" else lines[1:]
            self.assertEqual(tuple(v for v, ticket in trace if ticket is new), expected)
            link.cancel_pc()
            self.assertEqual(link.cursor, len(lines))
        finally:
            sink_stop.set()
            synth_end.set()
            pool.shutdown(wait=True)
            speaker.close()

    def test_fenced_orders(self):
        for i in range(32):
            for schedule in ("render-late", "receipt-late", "receipt-first"):
                with self.subTest(iteration=i, schedule=schedule):
                    self.exercise(schedule)

