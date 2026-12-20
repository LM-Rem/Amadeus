"""No-device desktop replay audit; reports software event order, not acoustic timing."""
import gc
import json
from queue import Queue
from threading import Event
from time import monotonic, sleep
from types import SimpleNamespace
import tkinter as tk
from unittest.mock import patch

from amadeus import avatar, desktop, motion

# Unique synthetic utterances; IDs below identify output and captions separately.
ROWS = (("一つ目です。", "第一段。"), ("二つ目です。", "第二段。"),
        ("前の返事です。", "旧轮。"), ("新しい返事です。", "新轮。"))
IDS = {t: i for i, pair in enumerate(ROWS, 1) for t in pair}


class PosePort(avatar.AvatarHost):
    """Keep the actual six-number publisher, replace its HTTP/browser boundary."""
    def __init__(self, _files):
        self.reset()

    def close(self):
        pass


class Buffer:
    def fill(self, value):
        pass

    def __setitem__(self, key, value):
        if not value:
            raise ValueError("empty fixture buffer")


class Driver:
    class CallbackAbort(Exception):
        pass

    class CallbackStop(Exception):
        pass

    def __init__(self):
        self.now = 1.0
        self.streams = Queue()
        self.ja = None

    def OutputStream(self, **options):
        return Stream(self, options)


class Stream:
    def __init__(self, driver, options):
        self.driver, self.options = driver, options
        self.block = IDS[driver.ja]
        self.closed = Event()

    def start(self):
        self.driver.streams.put(self)

    def abort(self):
        self.options["finished_callback"]()

    def close(self):
        self.closed.set()

    def pulse(self):
        """Submit one synthetic 20-ms buffer and advance its virtual DAC clock."""
        try:
            self.options["callback"](Buffer(), self.options["blocksize"],
                                     SimpleNamespace(currentTime=0, outputBufferDacTime=0), None)
        except self.driver.CallbackStop:
            self.options["finished_callback"]()
        self.driver.now += .010

    def drain(self):
        for _ in range(4):
            if self.closed.is_set():
                break
            self.pulse()
            if self.closed.wait(.02):
                break
        require(self.closed.wait(2), "output did not close")


def require(value, message):
    if not value:
        raise AssertionError(message)


def findings(rows):
    """Describe observed gaps instead of requiring a known defect to persist."""
    return [{"phase": r["phase"], "kind": ("no_caption" if r["caption"] is None
                                          else "caption_other_than_output")}
            for r in rows if r["output"] is not None and r["mouth"] > 0
            and r["caption"] != r["output"]]


def run():
    root = tk.Tk()
    root.attributes("-alpha", 0.0)  # mapped for production caption visibility check
    driver, request_log, callback_errors, trace = Driver(), [], [], []
    root.report_callback_exception = lambda _type, value, _tb: callback_errors.append(value)

    def request(action, value=None):
        if action == "send":
            request_log.append(value)
        return Event()

    def synth(ja):
        driver.ja = ja
        return [.4] * 960

    s = SimpleNamespace(provider=desktop.Ollama(), motion=False, persona="synthetic",
                        events=Queue(), request=request)
    ui = None
    try:
        # No audio API, layout store, model call, network, asset or browser launch.
        output = motion.Output(motion.Controller(), driver, lambda: driver.now)
        with patch.object(desktop, "attach_window_layout", return_value=None):
            ui = desktop.Window(root, s)
        ui.speaker.factory = lambda: SimpleNamespace(rate=16000, generate=synth)
        ui.speaker.sink = output
        ui.voiced.set(True)
        with patch.object(avatar, "AvatarHost", PosePort):
            rig = avatar.Avatar(root, output, ui.activity, lambda: ui.private, prepared=(None, {}))
        ui.avatar = rig
        rig.process = SimpleNamespace(poll=lambda: None, terminate=lambda: None, wait=lambda **_: 0)

        def tick():
            root.update()
            if callback_errors:
                raise callback_errors[0]

        def until(condition):
            deadline = monotonic() + 4
            while not condition():
                tick()
                if monotonic() > deadline:
                    raise TimeoutError("Tk or output gate timed out")
                sleep(.003)

        def emit(kind, value):
            s.events.put((kind, value))
            until(s.events.empty)

        def line(n):
            emit("line", "｜".join(ROWS[n-1])+"\n")

        def send(text):
            ui.entry.insert(0, text)
            ui.send_btn.invoke()

        def opened(n):
            stream = driver.streams.get(timeout=3)
            require(stream.block == n, "unexpected speech source")
            stream.pulse()
            # Allow one normal Tk poll after the worker enters the audio sink.
            # Never wait on the caption value under test.
            timer = ui.poll_timer
            until(lambda: ui.poll_timer != timer)
            return stream

        def sample(phase, stream=None):
            root.after_cancel(rig.tick_id)
            rig.tick()  # production Avatar -> Output.frame -> native pose -> PosePort
            caption = ui.captions.display.get()
            mouth = json.loads(rig.host.pose)[0]
            trace.append(dict(phase=phase, caption=IDS[caption] if caption else None,
                              output=stream.block if stream else None, mouth=mouth))

        tick()
        require(root.winfo_viewable(), "caption surface is not mapped")
        emit("ready", None)
        send("合成测试：两段。")
        line(1)
        first = opened(1)
        sample("first_output", first)
        line(2)  # second model line arrives before the first stream has drained
        sample("second_line_first_output", first)
        emit("speech_complete", None)
        emit("ready", ui.stop_event)
        ui.stop()  # Esc: pending output cannot become an acknowledged block
        sample("cancel_first")
        require(first.closed.wait(3), "cancelled stream failed to close")
        ui.resume_btn.invoke()
        resumed = opened(1)
        sample("resume_first_output", resumed)
        resumed.drain()
        failed = opened(2)
        sample("resume_second_output", failed)
        failed.options["finished_callback"]()  # simulate premature output termination
        until(lambda: ui.resume.can_retry() and not ui.busy)
        sample("output_failure")
        require(ui.resume_btn.cget("text") == "重试朗读", "explicit retry not available")
        ui.resume_btn.invoke()
        retry = opened(2)
        sample("retry_second_output", retry)
        retry.drain()
        until(lambda: ui.speaker.drained_for(ui.ticket) == {2})
        send("合成旧轮。")
        line(3)
        old = opened(3)
        sample("before_text_interrupt", old)
        prior = ui.stop_event
        send("合成新轮。")  # same button now interrupts the incomplete turn
        require(prior.is_set(), "old turn was not cancelled")
        line(3)  # old event arriving after interrupt, before matching ready
        sample("late_line_after_interrupt")
        require(old.closed.wait(3), "old stream failed to close")
        emit("ready", prior)
        until(lambda: request_log[-1:] == ["合成新轮。"])
        line(4)
        fresh = opened(4)
        sample("fresh_output", fresh)
        fresh.drain()
        require(request_log == ["合成测试：两段。", "合成旧轮。", "合成新轮。"], "unexpected requests")
        return {"unit": "ordered software checkpoints, synthetic output clock",
                "rows": trace, "gaps": findings(trace)}
    finally:
        if ui is not None:
            ui.close()
            ui.speaker.close()
        else:
            root.destroy()
        # Tcl objects must be finalized on the owning thread between probe runs.
        del ui
        gc.collect()


if __name__ == "__main__":
    print(json.dumps(run(), ensure_ascii=False, indent=2))

