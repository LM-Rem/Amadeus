"""Field83 physical-voice operator, inert by default.

Use --self-check to exercise the synthetic Link, fake output and route ownership.
Only after explicit user permission use a visible local console with
--serve --synthetic-only --token <local status nonce>. No start or pairing code
is produced by the checks, and the live window does not play until clicked.
"""
import argparse
from contextlib import contextmanager
import ctypes
from datetime import datetime, timedelta, timezone
import re
from tempfile import TemporaryDirectory
from pathlib import Path
from threading import Event, Timer
from time import monotonic
from unittest.mock import MagicMock, patch
import wave

from research.clients.pocket_field_voice_gate import FIXTURE, LINES, file_sha
from research.clients.pocket_field_visible_usb import PhysicalUSB, REMOTE

TITLE = "Amadeus Pocket 83 - voice calibration"
LIFETIME = 180
CODE_FOR_TEST_ONLY = "d" * 16
SAMPLE_HASHES = (
    "627902b78244c2d3e64816e1be2c18acb9574c17e4e90bc61dd40cf36e80fe3c",
    "dbbe8011bff2f9758fad9a32cc3dc0270e7e83a9ef07abd917e6dbb9fcf6e584",
    "3cbd740c3e065d4be6a263c88141313f48f9251be77d6e06698bcd330d6c6655",
)
VISUAL = {"sync", "agenda"}
VOICE = {"take_next", "next_audio", "drain", "release", "beat"}


def pinned_samples():
    import numpy as np
    samples = {}
    for i, ((ja, _), digest) in enumerate(zip(LINES, SAMPLE_HASHES), 1):
        path = FIXTURE / f"sentence-{i}.wav"
        if file_sha(path) != digest:
            raise RuntimeError("One of the three previously validated synthetic files has changed.")
        with wave.open(str(path), "rb") as decoder:
            if (decoder.getframerate(), decoder.getnchannels(), decoder.getsampwidth()) != (44100, 1, 2):
                raise RuntimeError("Unexpected synthetic WAV format.")
            n = decoder.getnframes()
            values = np.frombuffer(decoder.readframes(n), dtype="<i2").astype(np.float32) / 32767.0
            if not 0 < n <= 44100 * 15 or len(values) != n:
                raise RuntimeError("Unexpected synthetic WAV duration.")
            values.flags.writeable = False
            samples[ja] = values
    return samples


class Round:
    def __init__(self, session, link, speaker, *, now):
        self.session, self.link, self.speaker = session, link, speaker
        self.original = link.handle
        self.link.handle = self.handle
        self.now = now
        self.cutoff = now() + LIFETIME
        self.stopped = Event()
        self.started = False

    def alive(self):
        return not self.stopped.is_set() and self.now() < self.cutoff

    def handle(self, wire):
        from amadeus.phone import reply
        try:
            _, op, version, number, body = wire.decode("utf-8").split("\t", 4)
        except ValueError:
            return reply("invalid")
        if (op not in VISUAL | VOICE or body or not version.isascii() or not version.isdigit()
                or len(version) > 19 or len(number) > 2):
            return reply("invalid")
        if not self.alive() or (op in VOICE and not self.started):
            return reply("locked")
        return self.original(wire)

    def begin(self):
        if self.started or not self.alive() or self.link.blocks != tuple(x[0] for x in LINES):
            return False
        if not all(self.link.outputs.submit(self.ticket, i, ja) for i, (ja, _) in enumerate(LINES, 1)):
            self.stop()
            return False
        self.started = True
        return True

    def stop(self):
        self.stopped.set()
        self.link.disabled.set()
        self.speaker.cancel()


@contextmanager
def fixture(path, waveforms, sink, *, now=monotonic, test_only=False):
    from amadeus.phone import Link
    from amadeus.playback import Speaker
    from amadeus.providers import Mock
    from amadeus.session import Session

    class ClipVoice:
        rate = 44100
        def generate(self, text):
            return waveforms[text]

    provider = Mock(0)
    bilingual = "\n".join(ja+"｜"+zh for ja, zh in LINES)
    provider.stream = lambda _messages, emit: emit(bilingual)
    session = Session(path, provider)
    speaker = Speaker(lambda *_: None, ClipVoice, sink)
    link = None
    round_ = None
    try:
        if test_only:
            with patch("amadeus.phone.secrets.token_hex", return_value=CODE_FOR_TEST_ONLY):
                link = Link(session, speaker, voice=ClipVoice)
        else:
            link = Link(session, speaker, voice=ClipVoice)
        session.link = link
        round_ = Round(session, link, speaker, now=now)
        def ready():
            while True:
                kind, _ = session.events.get(timeout=10)
                if kind in ("error", "fatal", "phone_error"):
                    raise RuntimeError("Synthetic calibration round could not be prepared.")
                if kind == "ready":
                    return
        ready()
        round_.ticket = link.cancel_pc(starting=True)
        session.request("send", "合成语音两端接续校准")
        ready()
        if link.blocks != tuple(x[0] for x in LINES):
            raise RuntimeError("Only the three frozen Japanese test lines may be played.")
        # No output is queued. The visible Start button is the only caller of begin().
        yield round_
    finally:
        if round_ is not None:
            round_.stop()
        session.request("exit")
        session.worker.join(8)
        speaker.close()
        if session.worker.is_alive():
            raise RuntimeError("The temporary synthetic worker failed to exit.")


def show(usb, samples):
    # Nothing below this point is reached by help or the self-check.
    import tkinter as tk
    from amadeus.phone import Bridge
    from amadeus.playback import output as physical_sink

    usb.preflight()  # exact authorized handset, visible console, package SHA, no existing override
    ctypes.windll.kernel32.SetConsoleTitleW(TITLE)
    port = usb.establish()  # no-rebind; owns only observed mapping on that exact handset
    with TemporaryDirectory(prefix="amadeus-field83-voice-") as temporary:
        with fixture(Path(temporary)/"calibration.sqlite", samples, physical_sink) as trial:
            bridge = None
            timer = None
            opening = None
            try:
                bridge = Bridge(trial.link, port)
                if bridge.server_address != ("127.0.0.1", port):
                    raise RuntimeError("The calibration endpoint is not the owned loopback target.")

                opening = tk.Tk()
                opening.title("Pocket 83 USB · 合成语音校准")
                opening.minsize(490, 145)
                status = tk.StringVar(value="等待手机在「联机对话与朗读」里配对。不会自动发声。")
                tk.Label(opening, textvariable=status, wraplength=460, padx=15, pady=15).pack()
                row = tk.Frame(opening)
                row.pack(pady=(0, 12))

                def stop():
                    trial.stop()
                    opening.quit()

                def start():
                    if trial.begin():
                        begin.config(state="disabled")
                        status.set("电脑朗读。读到「二番」时，在手机点「接续朗读」。")
                    else:
                        status.set("本轮无法启动，或时间已到。")
                        stop()

                def reclaim():
                    claim = trial.link.request_return() if trial.started and trial.alive() else None
                    if claim is None:
                        status.set("等手机已经接管并开始第三句后，再点此钮。")
                        return
                    status.set("等手机停止并归还播放权…")
                    def collect():
                        if not trial.alive():
                            return
                        result = trial.link.poll_return(claim)
                        if result is None:
                            opening.after(75, collect)
                            return
                        status.set(result[1] or "本次收回已结束。")
                    collect()

                begin = tk.Button(row, text="开始试听", command=start)
                begin.pack(side="left", padx=4)
                tk.Button(row, text="接续朗读", command=reclaim).pack(side="left", padx=4)
                tk.Button(row, text="停止并退出", command=stop).pack(side="left", padx=4)
                opening.bind("<Escape>", lambda _: stop())
                opening.protocol("WM_DELETE_WINDOW", stop)

                def expiry():
                    if not trial.alive():
                        stop()
                        return
                    opening.after(100, expiry)

                timer = Timer(max(0, trial.cutoff-monotonic()), trial.stop)
                timer.daemon = True
                timer.start()
                expires_utc = (datetime.now(timezone.utc) +
                               timedelta(seconds=max(0, trial.cutoff-monotonic()))).isoformat()
                print("仅本机查看：本轮 Link 联机朗读码（非 Pocket 记忆同步码）", flush=True)
                print(trial.link.code, flush=True)
                print("打开「Pocket 83 USB · 合成语音校准」窗口，手机配对后才点「开始试听」。", flush=True)
                usb.record("ready", expiresUTC=expires_utc, title=TITLE, ownedMapping=True, audioArmed=False)
                opening.after(100, expiry)
                opening.mainloop()
            finally:
                try:
                    trial.stop()
                    if timer is not None:
                        timer.cancel()
                    if opening is not None:
                        opening.destroy()
                finally:
                    if bridge is not None:
                        bridge.close()


def self_check():
    """No window, real USB, listening socket, physical sink, or active credential."""
    import numpy as np
    from research.clients import pocket_field_visible_usb as adapter

    assert len(pinned_samples()) == 3
    fake_waves = {ja: np.full(80, i*.01, dtype=np.float32) for i, (ja, _) in enumerate(LINES, 1)}
    entered = Event()
    now = [50.0]
    heard = []
    def sink(samples, rate, stop):
        assert rate == 44100
        n = round(float(samples[0])*100)
        heard.append(n)
        if n == 2:
            entered.set()
            assert stop.wait(5)
    with TemporaryDirectory(prefix="amadeus-field83-voice-selfcheck-") as temporary:
        with fixture(Path(temporary)/"test.sqlite", fake_waves, sink, now=lambda: now[0], test_only=True) as trial:
            assert trial.link.code == CODE_FOR_TEST_ONLY
            def wire(op, version=trial.link.version, number="", payload=""):
                message, audio = trial.handle(f"{CODE_FOR_TEST_ONLY}\t{op}\t{version}\t{number}\t{payload}".encode())
                return message.decode().split("\t"), audio
            assert not heard and wire("take_next")[0][0] == "locked"
            assert wire("send", payload="not allowed")[0][0] == "invalid"
            assert trial.begin() and entered.wait(4)
            ticket = trial.ticket
            assert trial.speaker.drained_for(ticket) == {1}
            (ok, epoch, line), _ = wire("take_next")
            assert ok == "ok" and line == "2" and ticket.is_set()
            assert wire("next_audio", epoch, "2")[1]
            assert wire("drain", epoch, "2")[0][0] == "next"
            assert wire("next_audio", epoch, "3")[1]
            claim = trial.link.request_return()
            assert claim and trial.link.poll_return(claim) is None
            assert wire("release", epoch)[0][0] == "ok" and wire("drain", epoch, "3")[0][0] == "stale"
            new, _ = trial.link.poll_return(claim)
            assert new
            # Wait for the real Speaker worker's synthetic third drain; no hardware used.
            with trial.speaker.condition:
                assert trial.speaker.condition.wait_for(lambda: trial.speaker.drained_for(new) == {3}, 4)
            assert heard == [1, 2, 3]
            now[0] = trial.cutoff
            assert trial.cutoff == 230 and wire("sync")[0][0] == "locked" and not trial.begin()
    assert not Path(temporary).exists()

    class FakeUSB(PhysicalUSB):
        def __init__(self, initial):
            self.rows, self.operations, self.notes = initial, [], []
            self.target = None
            self.cleaned = self.owned = False
        def remote_rows(self):
            return self.rows
        def device(self, *args):
            self.operations.append(args)
            if args[1] == "--no-rebind":
                self.rows = [[args[2], args[3]]]
            elif args[1] == "--remove":
                self.rows = []
        def record(self, state, **safe):
            self.notes.append(state)

    reserve = MagicMock()
    reserve.__enter__.return_value = reserve
    reserve.getsockname.return_value = ("127.0.0.1", 48183)
    with patch.object(adapter.socket, "socket", return_value=reserve):
        occupied = FakeUSB([[REMOTE, "tcp:48182"]])
        try:
            occupied.establish()
        except RuntimeError:
            pass
        else:
            raise AssertionError("An occupied USB route was not rejected.")
        assert not occupied.operations
        owned = FakeUSB([])
        assert owned.establish() == 48183 and owned.owned
        reserve.bind.assert_called_with(("127.0.0.1", 0))
        assert owned.operations == [("reverse", "--no-rebind", REMOTE, "tcp:48183")]
        owned.close()
        assert owned.operations[-1] == ("reverse", "--remove", REMOTE) and not owned.rows
        replaced = FakeUSB([])
        replaced.establish()
        replaced.rows = [[REMOTE, "tcp:48184"]]
        replaced.close()
        assert len(replaced.operations) == 1 and replaced.notes == ["route_changed"]
    print("Calibration self-check passed: three pinned WAVs, manual-only start, dual handover, 180s deny, exact no-rebind ownership/cleanup. No live operations.")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    group = p.add_mutually_exclusive_group()
    group.add_argument("--self-check", action="store_true")
    group.add_argument("--serve", action="store_true")
    p.add_argument("--synthetic-only", action="store_true")
    p.add_argument("--token")
    a = p.parse_args()
    if a.self_check:
        self_check()
    elif not a.serve:
        p.print_help()
    else:
        if not a.synthetic_only or not re.fullmatch(r"[a-f0-9]{16}", a.token or ""):
            p.error("Serving requires explicit --synthetic-only and a fresh nonsecret 16-hex readiness token.")
        usb = PhysicalUSB(a.token)
        state = "closed"
        try:
            show(usb, pinned_samples())
        except Exception:
            state = "failed"
            raise
        finally:
            try:
                usb.close()
            except Exception:
                usb.record("cleanup_needed", audioArmed=False)
                raise
            else:
                usb.record(state, ownedMappingRemaining=not usb.cleaned, audioArmed=False)


if __name__ == "__main__":
    main()