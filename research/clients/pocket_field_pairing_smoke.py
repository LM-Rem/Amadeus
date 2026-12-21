"""Focused Field83 pairing UI smoke on a new restricted API37 x86_64 emulator."""
import json
import re
import time
from pathlib import Path

from amadeus.phone import Bridge, Link, reply
from amadeus.playback import Speaker
from amadeus.providers import Mock
from amadeus.session import Session
from research.clients.p9_private_selection_smoke import run_linkclean
from research.clients.pocket_field_candidate import ACTIVITY, OUT, PACKAGE, VERSION, file_sha
from research.clients.pocket_unified_gate import pocket_controls

ROUTE = "tcp:38194"
READY = "连接电脑记忆"
USB = "没有收到完整的电脑回复"
CODE = "电脑未接受这个 Pocket 连接码"
AGENDA = "电脑近期安排"
MARKER = "面试"


def exercise(device, log, root, apk):
    assert "default" not in device("shell", "ip", "route", "show")
    assert not device("reverse", "--list").strip()
    assert not device("shell", "pm", "list", "packages", "org.amadeus.pocket").strip()
    assert "Success" in device("install", str(apk), timeout=150)
    out = device("shell", "am", "start", "-W", "-a", "android.intent.action.MAIN",
                 "-c", "android.intent.category.LAUNCHER", "-n", PACKAGE + "/" + ACTIVITY)
    assert "Status: ok" in out
    dump = device("shell", "dumpsys", "package", PACKAGE)
    assert f"versionName={VERSION}" in dump and "versionCode=3" in dump
    _, see, all_text, visible, point, tap, _ = pocket_controls(device, PACKAGE)

    def page(fragment, timeout=35):
        return see(lambda nodes: fragment in all_text(nodes), "Expected Pocket public UI state did not appear", timeout)

    def pair(value):
        tap(READY, see(lambda p: visible(p, READY), "Pocket did not return to disconnected state"))
        dialog = page("取消")
        fields = [n for n in dialog if n.get("class") == "android.widget.EditText" and n.get("password") == "true"]
        assert len(fields) == 1 and fields[0].get("text", "") in ("", "16 位连接码")
        point(fields[0])
        device("shell", "input", "text", value)
        # Back can cancel the dialog if the emulator IME disappears during the query.
        tap("连接", see(lambda p: visible(p, "连接") and visible(p, "取消"),
                         "Pairing dialog controls disappeared before confirmation"))

    page(READY, 140)
    pair("a" * 16)
    stalled = page(USB)
    assert visible(stalled, READY) and AGENDA not in all_text(stalled) and MARKER not in all_text(stalled)
    log("New candidate: no USB reverse route returns the transport-specific banner, then waits for a manual code.")

    session = Session(Path(root) / "pairing-only.sqlite", Mock(0))
    speaker = Speaker(lambda *_: None)
    def no_voice():
        raise AssertionError("No speech is allowed in the pairing fixture")
    link = Link(session, speaker, voice=no_voice)
    session.link = link
    events = []
    bridge = None
    bound = False

    def ready(op=None, value=None):
        if op is not None:
            session.request(op, value)
        data = {}
        while True:
            key, payload = session.events.get(timeout=20)
            if key in {"error", "fatal"}:
                raise AssertionError("Synthetic Session fixture rejected the operation")
            data[key] = payload
            if key == "ready":
                return data

    original = link.handle
    def trace(data):
        _, operation, _, _, payload = data.decode().split("\t", 4)
        events.append(operation)
        if operation not in {"pocket_view", "pocket_cache", "pocket_history", "pocket_result"}:
            return reply("invalid")
        if operation == "pocket_history":
            assert json.loads(payload)["rows"] == []
        return original(data)

    try:
        ready()
        ready("maintenance", "BACKUP")
        ready("send", "明天有面试")
        plans, _ = ready("agenda")["agenda"]
        item, = plans
        assert MARKER in str(item)
        code = link.authorize_pocket()
        assert re.fullmatch(r"[a-f0-9]{16}", code or "")
        session.request("link")
        link.handle = trace
        bridge = Bridge(link, 0)
        assert bridge.server_address[0] == "127.0.0.1"
        device("reverse", "--no-rebind", ROUTE, f"tcp:{bridge.server_address[1]}")
        bound = True
        time.sleep(2.0)
        assert not events
        pair("a" * 16 if code != "a" * 16 else "b" * 16)
        denied = page(CODE)
        assert visible(denied, READY) and MARKER not in all_text(denied)
        assert events == ["pocket_view"]
        time.sleep(2.0)
        assert events == ["pocket_view"]
        log("Real local Link denied a synthetic code; UI asked for the current Pocket code, not Link voice code. No automatic traffic followed.")
        pair(code)
        success = page(AGENDA)
        assert MARKER in all_text(success) and visible(success, "断开电脑记忆")
        assert {"pocket_view", "pocket_cache", "pocket_history", "pocket_result"} == set(events)
        tap("断开电脑记忆", success)
        cleared = page(READY)
        assert MARKER not in all_text(cleared) and AGENDA not in all_text(cleared)
        count = len(events)
        time.sleep(2.0)
        assert count == len(events)
        log("Manually supplying the fresh synthetic code connected normally and showed the one synthetic schedule; manual disconnect hid it.")
    finally:
        try:
            if bound:
                device("reverse", "--remove", ROUTE)
        finally:
            if bridge is not None:
                bridge.close()
            session.request("exit")
            session.worker.join(9)
            speaker.close()
            assert not session.worker.is_alive()


if __name__ == "__main__":
    assert __debug__
    report = json.loads((OUT / "manifest.json").read_text(encoding="utf-8"))
    assert report["package"] == PACKAGE and report["version"] == VERSION and not report["upgrade"]
    variant = report["abis"]["x86_64"]
    apk = OUT / variant["apk"]
    assert file_sha(apk) == variant["sha256"]
    run_linkclean(5249, 5650, lambda *args: exercise(*args, apk))
    assert file_sha(apk) == variant["sha256"]
    print("FIELD83 PAIRING PASS after cleanup: no-route, rejected code, verified manual success, no automatic retry.", flush=True)