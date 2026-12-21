"""Frozen Field83 Link re-pair after explicit host revocation in a dedicated silent AVD."""
import argparse
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event


BEFORE = "甲号合成记录：旧授权期间能看到。"
AFTER = "乙号合成记录：需新授权才看到。"
LINE = "これは無音の試験です。"


def scenario(device, log, root):
    import numpy as np
    from amadeus.phone import Bridge, Link
    from amadeus.playback import Speaker
    from amadeus.providers import Mock
    from amadeus.session import Session
    from research.clients.pocket_field_visible_usb import REMOTE
    from research.clients.pocket_field_voice_gate import ACTIVITY, PACKAGE, NAMES, OUT
    from research.clients.pocket_unified_gate import pocket_controls, VoiceTimeline

    assert not device("reverse", "--list").strip() and "default" not in device("shell", "ip", "route", "show")
    assert not device("shell", "pm", "list", "packages", "org.amadeus.pocket").strip()
    assert "Success" in device("install", str(OUT / NAMES["x86_64"]), timeout=150)
    started = device("shell", "am", "start", "-W", "-a", "android.intent.action.MAIN",
                     "-c", "android.intent.category.LAUNCHER", "-n", PACKAGE+"/"+ACTIVITY)
    assert "Status: ok" in started
    _, see, all_text, visible, point, tap, _ = pocket_controls(device, package=PACKAGE)

    def surface(text):
        return see(lambda nodes: text in all_text(nodes), "Missing expected synthetic label: "+text, 26)

    def pair(token, nodes):
        fields = [n for n in nodes if n.get("class") == "android.widget.EditText"
                  and n.get("enabled") == "true" and n.get("password") == "true"]
        assert len(fields) == 1
        point(fields[0])
        try:
            device("shell", "input", "text", token)
        except Exception:
            raise RuntimeError("Could not enter the isolated pairing value") from None
        tap("连接")
        return surface("已同步")

    class SilentPCM:
        rate = 44100
        def generate(self, text):
            assert text == LINE
            return np.zeros(14*self.rate, dtype=np.float32)

    def no_audio(*_):
        raise RuntimeError("Host audio is forbidden")

    events = VoiceTimeline()
    old_frame = Event()
    manual = Event()
    unrelated_grants = []
    with TemporaryDirectory(dir=root,prefix="field83-repair15-") as folder:
        provider = Mock(0)
        provider.stream = lambda _messages, emit: emit(LINE+"｜这是无声试验。")
        session = Session(Path(folder)/"synthetic-only.sqlite", provider)
        speaker = Speaker(lambda *_:None, SilentPCM, no_audio)
        link = Link(session,speaker,voice=SilentPCM)
        session.link = link
        initial = link.code
        old_handle = link.handle
        bridge = None
        mapped = False

        def ready(action=None, value=None):
            if action:
                session.request(action, value)
            while True:
                kind, _ = session.events.get(timeout=13)
                assert kind not in {"error", "fatal", "phone_error"}, (kind,action)
                if kind == "ready":
                    return

        def watched(frame):
            token, operation, _, number, payload = frame.decode().split("\t",4)
            assert not payload
            assert operation in {"sync","agenda","take_next","next_audio","beat","drain","release"}
            message, samples = old_handle(frame)
            status, _, body = message.decode().split("\t",2)
            if token == initial:
                if operation == "sync" and status == "snapshot" and BEFORE in body:
                    assert AFTER not in body
                    events.mark("old-snapshot")
                elif operation == "sync" and status == "denied":
                    assert not body and not samples
                    events.mark("old-sync-denied")
                elif operation == "next_audio" and status == "audio":
                    old_frame.set()
                    events.mark("old-software-frame", int(number))
                elif operation == "beat" and status == "ok" and old_frame.is_set():
                    events.mark("old-renewed")
            elif operation == "sync" and status == "snapshot":
                assert manual.is_set() and BEFORE in body and AFTER in body
                events.mark("new-manual-snapshot")
            elif operation == "take_next" and status == "ok":
                unrelated_grants.append(True)
            return message,samples

        try:
            ready()
            ready("send",BEFORE)
            assert link.blocks == (LINE,)
            link.handle = watched
            bridge = Bridge(link,0)
            addr,port = bridge.server_address
            assert addr == "127.0.0.1" and port != 38194
            device("reverse", "--no-rebind", REMOTE, f"tcp:{port}")
            mapped = True
            tap("联机对话与朗读",surface("联机对话与朗读"))
            paired = pair(initial,surface("电脑端 16 位连接码"))
            assert BEFORE in all_text(paired)
            events.require("old-snapshot",seconds=6)
            tap("接续朗读",paired)
            events.require("old-software-frame",1,seconds=12)
            events.require("old-renewed",seconds=9)
            events.mark("explicit-host-rotation")
            replacement = link.replace_link_code()  # same confirmed host action as #16
            assert replacement and replacement != initial
            events.require("old-sync-denied",seconds=13)
            ready("send",AFTER)  # synthetic host-only turn; revoked mobile never sees it
            closed = see(lambda ns: "请核对连接码" in all_text(ns) and visible(ns,"连接") and
                         all(label not in all_text(ns) for label in (BEFORE,AFTER)) and
                         all(visible(ns,label,False) for label in ("停止","接续朗读","发送")),
                         "Old Android session did not clear and disable controls after denial",26)
            events.mark("old-app-disconnected")
            assert not unrelated_grants
            assert not any(x["event"] == "new-manual-snapshot" for x in events.snapshot())
            manual.set()
            reopened = pair(replacement,closed)
            assert all(x in all_text(reopened) for x in (BEFORE,AFTER))
            events.require("new-manual-snapshot",seconds=6)
            assert not unrelated_grants
            events.order(("old-snapshot",0),("old-software-frame",1),("old-renewed",0),
                         ("explicit-host-rotation",0),("old-sync-denied",0),
                         ("old-app-disconnected",0),("new-manual-snapshot",0))
            log("Frozen LinkActivity: active old software lease, confirmed host re-pair action, old sync denied and UI cleared/disabled, new manual pairing exposes current authorized synthetic history.")
        finally:
            try:
                if mapped:
                    device("reverse","--remove",REMOTE)
                    assert not device("reverse","--list").strip()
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
    run_linkclean(5253,5658,scenario,settled_guest=True)
    assert file_sha(OUT / NAMES["x86_64"]) == SHA["x86_64"]
    print("FIELD83 EXPLICIT LINK RE-PAIR PASS after cleanup. Software-only, no device/audio recording.")


if __name__ == "__main__":
    assert __debug__
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--emulator", action="store_true", help="Use the dedicated synthetic no-audio emulator")
    args=parser.parse_args()
    if args.emulator:
        emulate()
    else:
        parser.print_help()
