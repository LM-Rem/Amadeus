import unittest
from threading import Event
from time import monotonic, sleep

from amadeus.pipelined_voice import pilot_parts
from amadeus.playback import Speaker

TEXT = "最初の実験は終わりました。次に条件を変えます。最後に結果を比べます。"
PARTS = ("最初の実験は終わりました。", "次に条件を変えます。", "最後に結果を比べます。")


def require(event):
    if not event.wait(2):
        raise AssertionError("benchmark barrier not reached")


class PrefetchTest(unittest.TestCase):
    def test_boundaries_keep_short_and_quoted_thoughts(self):
        self.assertEqual(pilot_parts(TEXT), PARTS)
        self.assertEqual(pilot_parts("今日は晴れです。"), ())
        self.assertEqual(pilot_parts("さっき本を読みました、では次に数値を見比べます。"),
                         ("さっき本を読みました、", "では次に数値を見比べます。"))
        self.assertEqual(pilot_parts("この数値は、予想より少し大きく見えます。"), ())
        self.assertEqual(pilot_parts("彼は「最初の実験はどうなった？まだ？」と私に尋ねました。"),
                         ())
        self.assertEqual(pilot_parts("最初の実験はどうなった？「まだ終了していません。"), ())

    def test_writing_overlaps_one_following_voice_and_ack_is_whole(self):
        entered, next_gen, next_ready, release, all_done = (Event() for _ in range(5))
        rendered, device, receipts = [], [], []
        class Voice:
            rate = 24000
            def generate_interruptible(self, text, ticket):
                rendered.append(text)
                if text == PARTS[1]:
                    require(entered)
                    next_gen.set()
                    self.rate = 44100  # captured per buffer, not when playback begins
                    next_ready.set()
                return text
        def sink(data, rate, ticket):
            device.append((data, rate))
            if data == PARTS[0]:
                entered.set()
                require(release)
        def notify(index, status):
            receipts.append((index, status))
            all_done.set()
        s = Speaker(notify, Voice, sink, segment=True, chunk_size=40, prefetch_parts=True)
        try:
            t = s.ticket
            self.assertTrue(s.submit(t, 7, TEXT))
            require(next_gen)
            require(next_ready)
            self.assertEqual(rendered, list(PARTS[:2]))
            self.assertEqual(s.playing_index(t), 7)
            self.assertFalse(s.drained_for(t))
            release.set()
            require(all_done)
            self.assertEqual(rendered, list(PARTS))
            self.assertEqual(device, list(zip(PARTS, (24000, 44100, 44100))))
            self.assertEqual(receipts, [(7, "drained")])
        finally:
            release.set()
            s.close()

    def test_esc_and_new_turn_reject_late_generation_and_device_result(self):
        entered, next_gen, release_old, release_device, new_done = (Event() for _ in range(5))
        synthesized, writes, receipts = [], [], []
        newer = "新しい返事です。"
        class Voice:
            rate = 24000
            def generate_interruptible(self, text, ticket):
                synthesized.append(text)
                if text == PARTS[1]:
                    require(entered)
                    next_gen.set()
                    require(release_old)  # Deliberately ignore cancellation until late.
                return text
        def sink(data, rate, ticket):
            writes.append(data)
            if data == PARTS[0]:
                entered.set()
                require(release_device)
        def notify(index, status):
            receipts.append((index, status))
            new_done.set()
        s = Speaker(notify, Voice, sink, segment=True, chunk_size=40, prefetch_parts=True)
        try:
            old = s.ticket
            self.assertTrue(s.submit(old, 1, TEXT))
            require(next_gen)
            next_ticket, old_drained = s.cancel_report(old)
            self.assertTrue(old.is_set())
            self.assertEqual(old_drained, frozenset())
            self.assertIsNone(s.playing_index(old))
            self.assertFalse(s.submit(old, 2, "以前の音です。"))
            self.assertTrue(s.submit(next_ticket, 1, newer))
            release_device.set()
            sleep(.05)
            self.assertEqual(synthesized, list(PARTS[:2]))
            self.assertEqual(writes, [PARTS[0]])
            release_old.set()
            require(new_done)
            self.assertEqual(writes,[PARTS[0],newer])
            self.assertEqual(receipts,[(1,"drained")])
            self.assertEqual(s.drained_for(next_ticket), {1})
        finally:
            release_old.set()
            release_device.set()
            s.close()

    def test_sink_failure_never_acknowledges_partial_sentence(self):
        hit, done, observed_stop = Event(), Event(), Event()
        class Voice:
            rate = 24000
            def generate_interruptible(self, text, stop):
                if text != PARTS[0]:
                    hit.set()
                    limit = monotonic() + 2
                    while not stop.is_set() and monotonic() < limit:
                        sleep(.005)
                    if stop.is_set():
                        observed_stop.set()
                return text
        def sink(*args):
            require(hit)
            raise OSError("fixture")
        s = Speaker(lambda *_: None, Voice, sink, segment=True, chunk_size=40,
                    prefetch_parts=True, on_failure=lambda t: done.set())
        try:
            t = s.ticket
            self.assertTrue(s.submit(t,2,TEXT))
            require(done)
            self.assertTrue(observed_stop.is_set())
            self.assertEqual(s.failure_receipts(t), frozenset())
            self.assertTrue(s.output_idle())
        finally:
            s.close()

