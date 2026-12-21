"""One no-hardware Field83 Link + current Windows #23 scenario in a dedicated AVD.

No action by default. --emulator uses a frozen APK, a temporary Mock Session,
zero PCM, an isolated ADB broker and the owned loopback route exclusively.
"""
import argparse
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from unittest.mock import patch


CODE = "b" * 16  # fixed emulator-only code
PAUSED = "问观点「北辰」：合成札记先复核哪一页？"
BOUND = "经历「北辰」：合成札记的封面用白色。"
PLAIN = "普通句子提到北辰但没有标签。"
OTHER = "经历「远山」：另一份合成札记仍可看。"
LINES = ("ページの順番を確認します。", "その後で表紙を見ます。")
TRANSLATION = ("先核对页面顺序。", "然后查看封面。")


def run(device, log, root):
    import numpy as np
    from amadeus.phone import Bridge, Link
    from amadeus.playback import Speaker
    from amadeus.providers import Mock
    from amadeus.session import Session
    from research.clients.pocket_field_visible_usb import REMOTE
    from research.clients.pocket_field_voice_gate import ACTIVITY, PACKAGE, NAMES, OUT
    from research.clients.pocket_unified_gate import pocket_controls, VoiceTimeline

    assert not device("reverse", "--list").strip()
    assert "default" not in device("shell", "ip", "route", "show")
    assert not device("shell", "pm", "list", "packages", "org.amadeus.pocket").strip()
    assert "Success" in device("install", str(OUT / NAMES["x86_64"]), timeout=150)
    activity = PACKAGE + "/" + ACTIVITY
    assert "Status: ok" in device("shell", "am", "start", "-W", "-a", "android.intent.action.MAIN",
                                  "-c", "android.intent.category.LAUNCHER", "-n", activity)
    _, see, all_text, visible, point, tap, _ = pocket_controls(device, package=PACKAGE)

    def surface(label):
        return see(lambda nodes: label in all_text(nodes), "Missing expected " + label, 26)

    class SilentPCM:
        rate = 44100
        def generate(self, text):
            assert text in LINES
            return np.zeros(14 * self.rate, dtype=np.float32)

    def no_pc_audio(*_):
        raise RuntimeError("Host audio is forbidden")

    events = VoiceTimeline()
    frame_seen = Event()
    old_epoch = None
    old_version = 0
    muted_version = 0
    after = Event()
    granted = []

    with TemporaryDirectory(dir=root, prefix="pocket-pause21-") as temp:
        provider = Mock(0)
        provider.stream = lambda _messages, emit: emit("\n".join(
            ja + "｜" + zh for ja, zh in zip(LINES, TRANSLATION)))
        session = Session(Path(temp) / "only-synthetic.sqlite", provider)
        speaker = Speaker(lambda *_: None, SilentPCM, no_pc_audio)
        with patch("amadeus.phone.secrets.token_hex", return_value=CODE):
            link = Link(session, speaker, voice=SilentPCM)
        session.link = link
        normal = link.handle
        bridge, owned = None, False

        def ready(action=None, value=None):
            if action:
                session.request(action, value)
            while True:
                kind, item = session.events.get(timeout=13)
                assert kind not in {"error", "fatal", "phone_error"}, (kind, action)
                if kind == "ready":
                    return

        def observed(frame):
            nonlocal old_epoch, old_version
            _, operation, version, number, body = frame.decode().split("\t", 4)
            assert operation in {"sync", "agenda", "take_next", "next_audio", "beat", "drain", "release"}
            assert not body
            response, audio = normal(frame)
            status, updated, text = response.decode().split("\t", 2)
            if operation == "sync" and status == "snapshot":
                if not after.is_set() and PAUSED in text and BOUND in text:
                    old_version = int(updated)
                    events.mark("app-snapshot-before")
                elif (PLAIN in text and OTHER in text and PAUSED not in text and BOUND not in text
                                        and int(updated) > old_version):
                    events.mark("app-snapshot-filtered")
            if operation == "take_next" and status == "ok":
                old_epoch = int(updated)
                granted.append(int(updated))
                events.mark("app-old-lease", int(text))
            if operation == "next_audio" and audio:
                assert int(version) == old_epoch and not after.is_set()
                frame_seen.set()
                events.mark("app-first-frame", int(number))
            if operation == "beat" and status == "ok" and frame_seen.is_set():
                events.mark("app-old-heartbeat")
            if operation == "take_next" and status == "unavailable" and int(version) == muted_version:
                events.mark("app-fresh-take-unavailable")
            if operation == "drain" and after.is_set() and status in ("next", "finished"):
                raise AssertionError("Old synthetic sentence unexpectedly confirmed after pause")
            return response, audio

        def host_receipt(operation, version, number=""):
            # Explicitly exercises a previously issued synthetic ticket; no new grant.
            packet, pcm = normal(f"{CODE}\t{operation}\t{version}\t{number}\t".encode())
            assert not pcm
            return packet.split(b"\t", 1)[0]

        try:
            ready()
            for question in (BOUND, PLAIN, OTHER, PAUSED):
                ready("send", question)
            # Register the label after these turns: the ordinary mention must
            # have no actual recall evidence, not merely no explicit metadata.
            ready("correct", ("北辰", "合成标签"))
            assert PAUSED in link.snapshot and BOUND in link.snapshot
            assert link.blocks == LINES
            link.handle = observed
            bridge = Bridge(link, 0)
            host, port = bridge.server_address
            assert host == "127.0.0.1" and port != 38194
            device("reverse", "--no-rebind", REMOTE, f"tcp:{port}")
            owned = True
            tap("联机对话与朗读", surface("联机对话与朗读"))
            fields = [n for n in surface("电脑端 16 位连接码") if n.get("class") == "android.widget.EditText"
                      and n.get("password") == "true"]
            assert len(fields) == 1
            point(fields[0])
            device("shell", "input", "text", CODE)
            tap("连接")
            paired = surface("已同步")
            before = all_text(paired)
            assert all(x in before for x in (BOUND, PAUSED, PLAIN, OTHER))
            events.require("app-snapshot-before", seconds=6)
            tap("接续朗读", paired)
            events.require("app-old-lease", 1, seconds=12)
            events.require("app-first-frame", 1, seconds=10)
            events.require("app-old-heartbeat", seconds=8)
            events.mark("host-mute-requested")
            ready("mute", ("北辰", True))
            muted_version = link.version
            after.set()
            assert muted_version > old_version and not link.blocks and link.turn_id is None
            assert host_receipt("next_audio", old_epoch, "1") == b"stale"
            assert host_receipt("drain", old_epoch, "1") == b"stale"
            assert host_receipt("take_next", old_version) == b"stale"
            events.require("app-snapshot-filtered", seconds=12)
            changed = see(lambda ns: (PLAIN in all_text(ns) and OTHER in all_text(ns) and
                          PAUSED not in all_text(ns) and BOUND not in all_text(ns) and
                          visible(ns, "接续朗读") and not visible(ns, "停止")),
                          "The Android transcript did not reach the filtered nonplaying state", 26)
            tap("接续朗读", changed)
            events.require("app-fresh-take-unavailable", seconds=10)
            surface("暂无可接续的普通双语回复")
            assert len(granted) == 1
            events.order(("app-snapshot-before", 0), ("app-old-lease", 1), ("app-first-frame", 1),
                         ("app-old-heartbeat", 0), ("host-mute-requested", 0), ("app-snapshot-filtered", 0),
                         ("app-fresh-take-unavailable", 0))
            log("Real frozen LinkActivity displayed authorized snapshot, held a software lease, then kept only the unbound and unrelated synthetic text; old ticket stale and fresh resume unavailable.")
        finally:
            try:
                if owned:
                    device("reverse", "--remove", REMOTE)
                    assert not device("reverse", "--list").strip()
            finally:
                try:
                    if bridge is not None:
                        bridge.close()
                finally:
                    session.request("exit")
                    session.worker.join(8)
                    speaker.close()
                    assert not session.worker.is_alive()


def emulate():
    from research.clients.p9_private_selection_smoke import run_linkclean
    from research.clients.pocket_field_voice_gate import file_sha, NAMES, OUT, SHA, static_link

    static_link()
    run_linkclean(5252, 5656, run, settled_guest=True)
    assert file_sha(OUT / NAMES["x86_64"]) == SHA["x86_64"]
    print("FIELD83 NOTEBOOK PAUSE PASS after cleanup. Actual API37 x86_64 UI and current source; no human/device sound.")


if __name__ == "__main__":
    assert __debug__, "Run with assertions"
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--emulator", action="store_true")
    args = parser.parse_args()
    if args.emulator:
        emulate()
    else:
        parser.print_help()
