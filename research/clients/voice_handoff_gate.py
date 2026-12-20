"""Three synthetic lines through real Session, Bridge, F1 and cancellation; no audio devices."""
from pathlib import Path
from socket import create_connection
from struct import pack
from tempfile import TemporaryDirectory
from time import monotonic, sleep
from threading import Event, Thread

from amadeus.phone import Bridge, Link
from amadeus.playback import Speaker
from amadeus.providers import Mock
from amadeus.session import Session
from amadeus.speech import JapaneseVoice

SCRIPT = ("朝だよ。｜早上好。", "昼だよ。｜中午好。", "夜だよ。｜晚上好。")


def require(condition, stage):
    if not condition:
        raise AssertionError(stage)


def wait_ready(session):
    while True:
        kind, _ = session.events.get(timeout=12)
        require(kind not in ("error", "fatal", "phone_error"), kind)
        if kind == "ready":
            return


def wait_for(predicate, label, timeout=25):
    end = monotonic() + timeout
    while monotonic() < end:
        if predicate():
            return
        sleep(.02)
    raise AssertionError(label)


def run():
    start = monotonic()
    def report(stage):
        print(f"{monotonic()-start:.3f}s {stage}", flush=True)

    with TemporaryDirectory(prefix="amadeus-voice-gate-") as tmp:
        provider = Mock(0)
        provider.stream = lambda _, emit: emit("\n".join(SCRIPT))
        starts, receipts, active = [], [], []
        owner_overlap = Event()
        link = None

        def silent_sink(samples, rate, stop):
            # Only PC's 2..3 after handover; the emulated handset never opens a device.
            if active or not link.outputs.pc_active:
                owner_overlap.set()
            require(len(samples) > 0 and rate == 44100, "invalid F1 PC PCM")
            starts.append(len(samples))

        session = Session(Path(tmp)/"synthetic.sqlite", provider)
        speaker = Speaker(lambda *_: None, JapaneseVoice, silent_sink)
        bridge = heartbeat = None
        done, beat_failed = Event(), Event()
        try:
            wait_ready(session)
            link = Link(session, speaker)
            session.link = link
            session.request("send", "测试早中晚三段句子")
            wait_ready(session)
            require(tuple(link.blocks) == tuple(line.split("｜")[0] for line in SCRIPT), "three validated Japanese lines")
            bridge = Bridge(link, 0)

            def call(op, version=0, key=""):
                request = f"{link.code}\t{op}\t{version}\t{key}\t".encode()
                with create_connection(bridge.server_address, timeout=25) as sock, sock.makefile("rb") as body:
                    sock.sendall(pack(">I",len(request))+request)
                    length = int.from_bytes(body.read(4),"big")
                    require(0 < length < 12000, f"{op}: missing Bridge response")
                    status, epoch, value = body.read(length).decode().split("\t", 2)
                    length = int.from_bytes(body.read(4),"big")
                    require(0 <= length <= 44100*90, f"{op}: bad PCM size")
                    pcm = body.read(length)
                    require(len(pcm)==length, f"{op}: truncated PCM")
                return status, int(epoch), value, pcm

            state, version, _, _ = call("sync")
            require(state=="snapshot", "Bridge ready")
            report("Bridge sync ready")
            status, epoch, position, _ = call("take_next", version)
            require(status=="ok" and position=="1" and not link.outputs.pc_active, "handset has first lease")
            require(link.resume_pc()[0] is None, "PC must not start during handset lease")

            def renew():
                while not done.wait(.35):
                    try:
                        if call("beat",epoch)[0] != "ok":
                            beat_failed.set()
                            return
                    except OSError:
                        beat_failed.set()
                        return

            heartbeat = Thread(target=renew, daemon=True)
            heartbeat.start()

            def fetch(position):
                begin = monotonic()
                status, _, _, pcm = call("next_audio", epoch, position)
                require(status=="audio" and len(pcm)>4096 and any(pcm), f"F1 handset PCM {position}: {status}")
                report(f"F1 synthetic PCM line {position}, {len(pcm)//2} frames, {monotonic()-begin:.3f}s")
                return pcm

            first = fetch("1")
            active.append(1)
            require(call("drain", epoch, "1")[:3]==("next",epoch,"2"), "completed first receipt")
            receipts.append(active.pop())
            require(link.cursor == 1, "first line progress")
            second = fetch("2")
            require(second != first, "distinct line PCM")
            active.append(2)
            # Simulate local stop before draining the submitted second PCM.
            require(link.resume_pc()[0] is None and not starts, "must not output with remote in-flight")
            active.pop()
            done.set()
            heartbeat.join(3)
            require(not heartbeat.is_alive() and not beat_failed.is_set(), "independent handset heartbeats")
            require(call("release",epoch)[0]=="ok" and link.outputs.pc_active, "handset stop transfers lease")
            require(call("drain",epoch,"2")[0]=="stale" and link.cursor==1, "late obsolete drain cannot advance")
            require(call("next_audio",epoch,"2")[0]=="stale", "old owner cannot request audio")
            report("line 1 confirmed; line 2 interrupted; old owner receipt stale")

            ticket, label = link.resume_pc()
            require(ticket is not None and label.endswith("2 / 3 句"), "PC resumes at line 2")
            wait_for(lambda: speaker.drained_for(ticket)=={2,3}, "PC did not drain lines 2+3", 40)
            require(receipts==[1] and len(starts)==2 and not owner_overlap.is_set(), "single playback owner, no duplicate")
            require(link.resume_pc()[0] is None and link.cursor==3, "all lines completed exactly once")
            report("PC confirmed 2 + 3 only; one owner, no audio devices")
        finally:
            done.set()
            if heartbeat:
                heartbeat.join(3)
            if bridge:
                bridge.close()
            session.request("exit")
            session.worker.join(10)
            speaker.close()
            require(not session.worker.is_alive(), "synthetic session failed to close")


if __name__=="__main__":
    run()
