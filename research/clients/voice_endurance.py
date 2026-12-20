"""Synthetic, accelerated desktop output endurance; never opens an audio or Tk device."""
import argparse
import json
from queue import Queue
from threading import Event
from time import perf_counter
from types import SimpleNamespace as NS

from amadeus.desktop import Window
from amadeus.mini import LiveCaption
from amadeus.motion import Output, IDLE, LISTEN, THINK, SPEAK
from amadeus.playback import Speaker
from amadeus.speech_resume import Resume


def check(ok, what):
    if not ok:
        raise AssertionError(what)


class Clock:
    """UI timers are advanced by test input, never by wall-clock sleeping."""
    def __init__(self):
        self.ms = self.next_id = 0
        self.timers = {}
        self.peak = 0

    def after(self, delay, callback):
        self.next_id += 1
        self.timers[self.next_id] = self.ms + delay, callback
        self.peak = max(self.peak, len(self.timers))
        return self.next_id

    def after_cancel(self, key):
        del self.timers[key]

    def step(self, ms):
        self.ms += ms
        for key, (due, callback) in tuple(self.timers.items()):
            if due <= self.ms:
                del self.timers[key]
                callback()

    def winfo_viewable(self):
        return True


class Var:
    def __init__(self, value):
        self.value = value

    def get(self):
        return self.value

    def set(self, value):
        self.value = value


class SinkBuffer:
    """Only the operations Output.fill performs on PortAudio's destination."""
    def fill(self, value):
        self.count = 0

    def __setitem__(self, key, values):
        self.count += len(values)


class Driver:
    class CallbackStop(Exception):
        pass

    class CallbackAbort(Exception):
        pass

    def __init__(self):
        self.started = Queue()
        self.opened = self.closed = self.aborted = 0

    def OutputStream(self, **kw):
        self.opened += 1
        return Stream(self, kw)


class Stream:
    def __init__(self, driver, kw):
        self.driver, self.kw = driver, kw
        self.release = Event()

    def block(self):
        buf = SinkBuffer()
        self.kw["callback"](buf, self.kw["blocksize"],
                            NS(outputBufferDacTime=0, currentTime=0), None)

    def start(self):
        self.block()
        self.driver.started.put(self)
        check(self.release.wait(5), "synthetic output gate timed out")
        try:
            self.block()
        except self.driver.CallbackStop:
            pass
        except self.driver.CallbackAbort:
            self.driver.aborted += 1
        else:
            raise AssertionError("expected a terminal callback")
        self.kw["finished_callback"]()

    def abort(self):
        self.kw["finished_callback"]()

    def close(self):
        self.driver.closed += 1


class Voice:
    rate = 8000

    def __init__(self):
        self.closed = 0

    def generate(self, _text):
        return (0.2,) * 320  # 40 ms of synthetic samples; never sent to hardware

    def close(self):
        self.closed += 1


class PoseProbe:
    def envelope(self, _samples, _rate):
        return (0.2,) * 4

    def pose(self, elapsed, mode, affect, curve=None, cursor=-1):
        return mode, cursor


def run(turns=600):
    if not 3 <= turns <= 100000:
        raise ValueError("turns must be 3..100000")
    start = perf_counter()
    clock, driver, voice = Clock(), Driver(), Voice()
    output = Output(PoseProbe(), driver, clock=lambda: clock.ms / 1000)
    notices = Queue()
    speaker = Speaker(lambda idx, status: notices.put((idx, status)), lambda: voice, output)
    cap = object.__new__(LiveCaption)
    cap.timer, cap._pair, cap.root = None, ("", ""), clock
    cap.mode, cap.display = Var("zh"), Var("")
    cap.label = NS(pack=lambda **kw: None, pack_forget=lambda: None)
    ui = NS(captions=cap, speaker=speaker, resume=Resume(), ticket=speaker.ticket,
            caption_block=None, private=False, bridge=None, mini=None, root=clock, voiced=Var(True))
    counts = dict(interruptions=0, late_callbacks=0, drains=0, queue_peak=0)
    previous = gated = None
    try:
        for n in range(turns):
            cut = n % 3 != 0
            ui.ticket = speaker.cancel()
            ui.resume.reset(capture=True)
            mode = (LISTEN, THINK, IDLE)[n % 3]
            check(output.frame(clock.ms, mode, None) == (mode, -1), "stale speaking pose at turn start")
            ja, zh = f"行{n}", f"字幕{n}"
            ui.resume.add(1, ja, (ja, zh))
            cap.mode.set(("ja", "zh", "both")[n % 3])
            check(speaker.submit(ui.ticket, 1, ja), "fresh submit rejected")
            gated = driver.started.get(timeout=5)
            Window.sync_output_caption(ui)
            check(cap.display.get() == (ja, zh, zh+"\n"+ja)[n % 3], "wrong output caption")
            check(output.frame(clock.ms, mode, None) == (SPEAK, 0), "output cursor not bound to current clip")
            if previous:
                old, old_ticket = previous
                old.kw["finished_callback"]()  # late previous-stream feedback while new clip owns output
                check(speaker.playing_index(old_ticket) is None and speaker.playing_index(ui.ticket) == 1,
                      "late finish changed playback ownership")
                check(output.active.ticket is ui.ticket and not speaker.drained_for(ui.ticket), "false new receipt")
                counts["late_callbacks"] += 1
            current = ui.ticket
            if cut:
                for i in range(2, 10):
                    check(speaker.submit(current, i, ja), "queue full before expected boundary")
                check(not speaker.submit(current, 10, ja), "unbounded speaker queue")
                with speaker.condition:
                    counts["queue_peak"] = max(counts["queue_peak"], len(speaker.pending))
                ui.ticket, receipts = speaker.cancel_report(current)
                cap.clear()
                check(receipts == frozenset() and not speaker.submit(current, 99, ja), "old turn accepted")
                check(output.frame(clock.ms, mode, None) == (mode, -1), "mouth active after cancel")
                Window.sync_output_caption(ui)
                check(not cap.display.get(), "cancelled caption returned")
                counts["interruptions"] += 1
            gated.release.set()
            if not cut:
                check(notices.get(timeout=5) == (1, "drained"), "normal block failed to drain")
                check(speaker.drained_for(current) == {1}, "missing current receipt")
                counts["drains"] += 1
            with speaker.condition:
                check(speaker.condition.wait_for(lambda: not speaker.output_active, 5), "output stayed busy")
                check(not speaker.pending and speaker._playing is None, "retained pending output")
            check(notices.empty() and output.active is None and driver.opened == driver.closed, "unfinished stream")
            clock.step(9000)  # includes idle and 8-second caption expiry
            check(not clock.timers and not cap.display.get() and cap.timer is None, "caption/timer retained")
            previous, gated = (gated, current), None
    finally:
        if gated:
            gated.release.set()
        speaker.close()
    check(not speaker.worker.is_alive() and voice.closed == 1, "worker or voice not released")
    check(driver.aborted == counts["interruptions"] and driver.closed == turns, "stream lifecycle mismatch")
    return dict(turns=turns, simulated_seconds=clock.ms/1000, elapsed_seconds=round(perf_counter()-start, 4),
                streams_closed=driver.closed, caption_timers_peak=clock.peak, **counts)


if __name__ == "__main__":
    arg = argparse.ArgumentParser(description=__doc__)
    arg.add_argument("--turns", type=int, default=600)
    print(json.dumps(run(arg.parse_args().turns), sort_keys=True))

