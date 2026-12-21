"""One explicit synthetic Field83 calendar trial. With no arguments prints help.

--check uses only a disposable local fixture and fixed non-live code, --emulator
uses a dedicated isolated AVD, --serve is only for a separately approved operator.
"""
import argparse
from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
from functools import partial
import json
from pathlib import Path
import re
import sqlite3
from tempfile import TemporaryDirectory
from threading import RLock
from time import monotonic, sleep
from unittest.mock import patch


LIFETIME = 180
TOPIC = "面试"
SEED = "明天有面试"
CONSOLE = "Amadeus Pocket 83 - synthetic reschedule"
TEST_CODE = "f" * 16


def yes(condition, problem):
    if not condition:
        raise RuntimeError(problem)


class Trial:
    def __init__(self, path, link, item, now=monotonic):
        self.path, self.link, self.now = path, link, now
        self.original = link.handle
        self.day = item["due"]
        self.target = (date.fromisoformat(self.day) + timedelta(days=3)).isoformat()
        self.proposal = {"key": TOPIC, "revision": item["revision"], "original": self.day,
                         "due": self.target, "source": item["source"]}
        self.binding = item["binding"]
        self.lock = RLock()
        self.end = now() + LIFETIME
        self.armed = False
        self.operation = None
        self.seen = set()
        self.calls = 0

    def alive(self):
        return self.now() < self.end

    def stop(self):
        with self.lock:
            self.end = self.now()
            self.link.stop_pocket()

    def snapshot(self):
        from contextlib import closing
        with closing(sqlite3.connect(self.path.as_uri() + "?mode=ro", uri=True, timeout=3)) as db:
            dates = db.execute("""SELECT x.due, f.revision, x.source FROM facts f
                JOIN extraction x USING(revision)
                WHERE f.scope='mock' AND f.name=? ORDER BY f.revision""", (TOPIC,)).fetchall()
            writes = db.execute("""SELECT t.id,q.parent FROM turns t
                LEFT JOIN quote_links q ON q.child=t.id
                WHERE t.id LIKE 'pocket-plan-%' AND t.status='done'""").fetchall()
        return dates, writes

    def arm(self):
        with self.lock:
            if self.armed or self.end - self.now() < 25:
                return False
            dates, writes = self.snapshot()
            if (len(dates) != 1 or dates[0][:2] != (self.day, self.proposal["revision"])
                    or writes or self.operation):
                return False
            self.armed = True
            return True

    def completed(self):
        with self.lock:
            dates, writes = self.snapshot()
            if (not self.operation or len(dates) != 2 or len(writes) != 1
                    or dates[0][:2] != (self.day, self.proposal["revision"])
                    or dates[1][0] != self.target or dates[1][1] <= dates[0][1]):
                return False
            operation = "pocket-plan-" + self.operation
            return dates[1][2] == operation and writes == [(operation, dates[0][2])]

    @staticmethod
    def status(value):
        return value[0].split(b"\t", 1)[0]

    def handle(self, data):
        from amadeus.mobile_agenda import parse, parse_probe
        from amadeus.phone import reply
        from amadeus.pocket_import import unique
        with self.lock:
            if not self.alive():
                return reply("locked")
            try:
                _, op, raw, key, body = data.decode("utf-8").split("\t", 4)
                versioned = op in {"pocket_cache", "pocket_history"}
                if not re.fullmatch(r"[0-9]{1,18}", raw):
                    return reply("locked")
                version = int(raw)
                if op == "pocket_view":
                    if key or body:
                        return reply("locked")
                    self.calls += 1
                    return self.original(data)
                if not re.fullmatch(r"[a-f0-9]{32}", key) or (version > 0) != versioned:
                    return reply("locked")
                if op == "pocket_result" and not body:
                    result = self.original(data)
                    operation = getattr(self, "check_requests", {}).get(key)
                    if operation and self.status(result) == b"current":
                        self.seen.add(operation)
                    return result
                if op == "pocket_check":
                    probe = parse_probe(body)
                    if ((probe.revision, probe.source, probe.binding) !=
                            (self.proposal["revision"], self.proposal["source"], self.binding)
                            or not self.armed or (probe.candidate and not self.operation)
                            or (self.operation and self.operation != probe.operation)):
                        return reply("locked")
                    result = self.original(data)
                    if self.status(result) == b"pending" and len(self.check_requests) < 24:
                        self.check_requests[key] = probe.operation
                    elif self.status(result) == b"current":
                        self.seen.add(probe.operation)
                    return result
                if op == "pocket_plan":
                    p = parse(body)
                    if (not self.armed or self.operation is not None or key not in self.seen
                            or p.reason is not None or json.loads(body, object_pairs_hook=unique) != self.proposal):
                        return reply("locked")
                    result = self.original(data)
                    if self.status(result) == b"pending":
                        self.operation = key
                    return result
                if versioned:
                    obj = json.loads(body, object_pairs_hook=unique)
                    if type(obj) is not dict or not isinstance(obj.get("client"), str):
                        return reply("locked")
                    if op == "pocket_history" and (set(obj) != {"client", "rows"} or obj["rows"] != []):
                        return reply("locked")
                    if op == "pocket_cache" and (set(obj) != {"client", "state"}
                            or obj["state"] not in ("enroll", "held", "empty", "unreadable")):
                        return reply("locked")
                    return self.original(data)
            except (ValueError, RecursionError):
                return reply("locked")
            return reply("locked")


@contextmanager
def fixture(workspace, *, test_code=False, now=monotonic):
    from amadeus.phone import Link
    from amadeus.playback import Speaker
    from amadeus.providers import Mock
    from amadeus.session import Session

    path = (workspace / "one-synthetic.sqlite").resolve()
    yes(not path.exists(), "Fixture path must be empty")
    speaker = Speaker(lambda *_: None)
    def no_audio():
        raise RuntimeError("This fixture has no audio")
    session = Session(path, Mock(0))
    link = Link(session, speaker, voice=no_audio)
    session.link = link
    trial = None

    def step(action=None, value=None):
        if action:
            session.request(action, value)
        cutoff = monotonic() + 12
        while monotonic() < cutoff:
            kind, _ = session.events.get(timeout=max(.05, cutoff-monotonic()))
            yes(kind not in {"error", "fatal", "phone_error"}, "Synthetic session startup failed")
            if kind == "ready":
                return
        raise RuntimeError("Synthetic session setup timed out")

    try:
        step()
        step("maintenance", "BACKUP")
        step("send", SEED)
        with link.lock:
            rows = json.loads(link.pocket.state)["agenda"]
            yes(len(rows) == 1 and rows[0]["key"] == TOPIC, "Expected exactly one synthetic agenda")
        if test_code:
            with patch("amadeus.phone_memory.secrets.token_hex", return_value=TEST_CODE):
                code = link.authorize_pocket()
        else:
            code = link.authorize_pocket()
        yes(code and (test_code or code != TEST_CODE), "Could not create a temporary Pocket code")
        trial = Trial(path, link, rows[0], now=now)
        trial.check_requests = {}
        dates, writes = trial.snapshot()
        yes(len(dates) == 1 and not writes, "Unexpected seed projection")
        link.handle = trial.handle
        yield trial, code
    finally:
        if trial:
            trial.stop()
        session.request("exit")
        session.worker.join(8)
        speaker.close()
        yes(not session.worker.is_alive(), "Synthetic session did not exit")


def verify():
    tick = [110.0]
    with TemporaryDirectory(prefix="amadeus-field83-draft-") as folder:
        with fixture(Path(folder), test_code=True, now=lambda: tick[0]) as (trial, code):
            draft, check, client = "2"*32, "3"*32, "4"*32
            def wire(op, number="", body="", version=0):
                if isinstance(body, dict):
                    body = json.dumps(body, ensure_ascii=False)
                return trial.handle(f"{code}\t{op}\t{version}\t{number}\t{body}".encode())
            def expect(message, op, *args):
                yes(trial.status(wire(op, *args)) == message.encode(), f"Unexpected synthetic {op} state")
            def result(key, expected):
                end = monotonic() + 3
                while monotonic() < end:
                    state = trial.status(wire("pocket_result", key))
                    if state != b"pending":
                        yes(state == expected.encode(), "Unexpected transaction result")
                        return
                    sleep(.03)
                raise RuntimeError("Fixture did not settle")

            view = wire("pocket_view")
            version = int(view[0].split(b"\t")[1])
            probe = {"revision": trial.proposal["revision"], "source": trial.proposal["source"],
                     "binding": trial.binding, "operation": draft}
            expect("locked", "pocket_plan", draft, trial.proposal)
            expect("locked", "pocket_history", client, {"client": client, "rows": [["synthetic"]]}, version)
            yes(trial.arm(), "Arm requires the unchanged original")
            expect("locked", "pocket_plan", draft, trial.proposal)  # must recheck first
            expect("pending", "pocket_check", check, probe)
            result(check, "current")
            expect("locked", "pocket_plan", draft, trial.proposal | {"reason": "synthetic"})
            expect("locked", "pocket_plan", draft, trial.proposal | {"due": "2099-01-01"})
            expect("locked", "pocket_plan", "8"*32, trial.proposal)
            yes(not trial.snapshot()[1], "No agenda transaction is allowed before confirmation")
            expect("pending", "pocket_plan", draft, trial.proposal)
            result(draft, "applied")
            expect("locked", "pocket_plan", draft, trial.proposal)
            yes(trial.completed(), "Expected one application with source preserved")
            tick[0] += LIFETIME
            expect("locked", "pocket_view")
    yes(not Path(folder).exists(), "Temporary fixture should be gone")
    print("Field83 own-fixture checks passed: no agenda write before approval, exact one after, old source kept, deadline and cleanup.")


def emulator():
    from amadeus.phone import Bridge
    from research.clients.p9_private_selection_smoke import run_linkclean
    from research.clients.pocket_field_voice_gate import NAMES, OUT, PACKAGE, ACTIVITY, SHA, file_sha, static_link
    from research.clients.pocket_unified_gate import pocket_controls
    from research.clients.pocket_field_visible_usb import REMOTE

    static_link()
    apk = OUT / NAMES["x86_64"]

    def run(device, log, root):
        yes(not device("reverse", "--list").strip(), "Unexpected guest routing")
        yes("Success" in device("install", str(apk), timeout=135), "Frozen package did not install")
        yes("Status: ok" in device("shell", "am", "start", "-W", "-n", f"{PACKAGE}/{ACTIVITY}"), "Pocket failed to start")
        _, see, all_text, visible, point, tap, _ = pocket_controls(device, package=PACKAGE)
        def screen(text):
            return see(lambda ns: text in all_text(ns), "Missing expected synthetic UI state: " + text, 18)
        def pair(code):
            tap("连接电脑记忆", screen("连接电脑记忆"))
            fields = [n for n in screen("取消") if n.get("class") == "android.widget.EditText" and n.get("password") == "true"]
            yes(len(fields) == 1, "Pairing field not unique")
            point(fields[0])
            device("shell", "input", "text", code)  # fixed TEST_CODE, not a physical authorization
            if "mInputShown=true" in device("shell", "dumpsys", "input_method"):
                device("shell", "input", "keyevent", "KEYCODE_BACK")
            tap("连接", screen("取消"))

        with TemporaryDirectory(dir=root, prefix="pocket-draft27-") as folder:
            with fixture(Path(folder), test_code=True) as (trial, code):
                bridge = Bridge(trial.link, 0)
                mapped = False
                endpoint, port = bridge.server_address
                try:
                    yes(endpoint == "127.0.0.1" and port != 38194, "Wrong local endpoint")
                    device("reverse", "--no-rebind", REMOTE, f"tcp:{port}")
                    mapped = True
                    pair(code)
                    tap("改期草稿", screen("电脑近期安排"))
                    tap(TOPIC + " · " + trial.day, screen("选一项安排留作草稿"))
                    tap("保存草稿", screen("保存草稿"))
                    tap("知道了", screen("草稿已加密保存"))
                    tap("断开电脑记忆", screen("断开电脑记忆"))
                    screen("连接电脑记忆")
                    tap("改期草稿")
                    tap("修改日期和原因", screen("修改日期和原因"))
                    fields = [n for n in screen("保存草稿") if n.get("class") == "android.widget.EditText"
                              and n.get("text") == trial.day]
                    yes(len(fields) == 1, "Synthetic date field not unique")
                    point(fields[0])
                    device("shell", "input", "keyevent", "123", *(["67"]*10))
                    device("shell", "input", "text", trial.target)
                    tap("保存草稿", screen("保存草稿"))
                    tap("知道了", screen("草稿已加密保存"))
                    yes(trial.arm(), "Original agenda changed before user confirmation")
                    log("Offline (Pocket-link disconnected) synthetic edit retained original; armed single exact future proposal.")
                    pair(code)
                    tap("改期草稿", screen("草稿来源有效"))
                    tap("核对并提交", screen("核对并提交"))
                    panel = screen("确认更改电脑安排")
                    yes(not trial.snapshot()[1], "Agenda written before visible confirmation")
                    tap("确认提交", panel)
                    tap("知道了", screen("已清除本机草稿"))
                    yes(trial.completed(), "Expected exactly one source-linked revision")
                    screen(trial.target)
                    tap("改期草稿")
                    yes(not visible(screen("选一项安排留作草稿"), "删除草稿"), "The confirmed draft is still present")
                    tap("取消")
                    tap("断开电脑记忆")
                    log("Real frozen x86_64 UI accepted one explicit synthetic change; original and one revision kept, confirmed draft cleared.")
                finally:
                    trial.stop()
                    try:
                        if mapped:
                            device("reverse", "--remove", REMOTE)
                            yes(not device("reverse", "--list").strip(), "Guest test route not cleared")
                    finally:
                        bridge.close()
    run_linkclean(5251, 5654, run, settled_guest=True)
    yes(file_sha(apk) == SHA["x86_64"], "Frozen package changed")
    print("Field83 draft emulator pass after cleanup. API37 x86_64 only; no physical device or audio.")


def operate(token):
    # Only run after explicitly renewed live authorization; never called from checks.
    import ctypes
    import tkinter as tk
    from amadeus.phone import Bridge
    from research.clients.pocket_field_visible_usb import PhysicalUSB, ROOT

    class DraftUSB(PhysicalUSB):
        def __init__(self):
            super().__init__(token)
            self.path = ROOT / "build" / ("pocket-field-draft27-" + token + ".json")
            yes(not self.path.exists() and not self.path.is_symlink(), "Readiness filename must be new")

    usb = DraftUSB()
    ui, bridge = None, None
    proof = {"done": False}
    try:
        usb.preflight()
        ctypes.windll.kernel32.SetConsoleTitleW(CONSOLE)
        with TemporaryDirectory(prefix="amadeus-field83-draft-") as folder:
            with fixture(Path(folder)) as (trial, code):
                try:
                    port = usb.establish()
                    bridge = Bridge(trial.link, port)
                    yes(bridge.server_address == ("127.0.0.1", port), "Not the owned USB target")
                    ui = tk.Tk()
                    ui.title("Pocket 83 USB · 合成改期")
                    ui.minsize(510, 175)
                    message = tk.StringVar(value=f"仅合成{TOPIC}：{trial.day} → {trial.target}。先在手机保存离线草稿，原因留空。")
                    tk.Label(ui, textvariable=message, wraplength=480, padx=14, pady=14).pack()
                    def stop():
                        trial.stop()
                        ui.quit()
                    def arm():
                        if trial.arm():
                            arm_button.config(state="disabled")
                            message.set("电脑原日期未变，已解锁一次。请在手机重新配对、核对并确认。")
                        else:
                            message.set("原日期核对未通过或剩余不足 25 秒。请勿提交。")
                    arm_button = tk.Button(ui, text="核对原日期并解锁一次", command=arm)
                    arm_button.pack()
                    tk.Button(ui, text="结束并清理", command=stop).pack()
                    ui.protocol("WM_DELETE_WINDOW", stop)
                    def tick():
                        if not trial.alive():
                            stop()
                            return
                        if not proof["done"] and trial.completed():
                            proof["done"] = True
                            message.set("电脑已确认一次，保留原定日期。等手机显示清草稿后即可结束。")
                        ui.after(350, tick)
                    expires = datetime.now(timezone.utc) + timedelta(seconds=max(0, trial.end-monotonic()))
                    print(f"仅看本机的 Pocket 记忆码：{code}", flush=True)
                    print(f"唯一合成{TOPIC}；原日 {trial.day}，新日 {trial.target}。窗口自动结束，不重开。", flush=True)
                    usb.record("ready", title=CONSOLE, expiresUTC=expires.isoformat(), oldDay=trial.day,
                               newDay=trial.target, ownedMapping=True, audio=False)
                    ui.after(100, tick)
                    ui.mainloop()
                finally:
                    trial.stop()
                    try:
                        if ui is not None:
                            ui.destroy()
                    finally:
                        if bridge is not None:
                            bridge.close()
    finally:
        try:
            usb.close()
        except Exception:
            usb.record("cleanup_needed")
            raise RuntimeError("Exact USB cleanup not confirmed; no automatic replacement.") from None
        if usb.cleaned:
            usb.record("closed", verifiedExactWrite=proof["done"], ownedMappingRemaining=False,
                       audio=False)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--check", action="store_true")
    modes.add_argument("--emulator", action="store_true")
    modes.add_argument("--serve", action="store_true")
    parser.add_argument("--synthetic-only", action="store_true")
    parser.add_argument("--token")
    args = parser.parse_args()
    if args.check:
        verify()
    elif args.emulator:
        emulator()
    elif args.serve:
        if not args.synthetic_only or not re.fullmatch(r"[a-f0-9]{16}", args.token or ""):
            parser.error("Live requires --synthetic-only and a local readiness nonce")
        operate(args.token)
    else:
        parser.print_help()
