
"""Real LinkClean Android first-story gate, then restore and replay that same PC fixture."""
import argparse
from contextlib import closing, contextmanager
from importlib.util import find_spec
import os
from pathlib import Path
import re
import socket
import subprocess
import struct
from tempfile import TemporaryDirectory
from time import monotonic, sleep
from types import SimpleNamespace
from unittest.mock import patch

from amadeus.archive import read_file
from amadeus.core import Store, cli_store
from amadeus.phone import Bridge, Link
from amadeus.providers import Mock
from amadeus.session import Session
from research.clients import pocket_connected_smoke as pocket

GUEST = "emulator-5616"
ADB_PORT = 5231
PHONE_ROWS = ("What is 2 plus 3?", "What did I just ask?")
AGENDA = "面试"
CONTROL = "合成恢复对照：桌上有一枚紫色书签。"
FILLER = "。まず日程を手帳に書き、それから持ち物を机の上に並べ、最後に道順をゆっくり確認しましょう。忘れないように、帰りの予定も一緒にメモしておきましょう。"


def wait(session):
    records = {}
    while True:
        name, data = session.events.get(timeout=25)
        if name in ("error", "fatal"):
            raise AssertionError("Synthetic session operation failed")
        records[name] = data
        if name == "ready":
            return records


def run(adb, serial=GUEST, port=ADB_PORT, *, conflict=False):
    if type(port) is not int or not 1024 < port < 65536 or port == 5037 or not re.fullmatch(r"emulator-\d{4,5}", serial):
        raise ValueError("Requires a dedicated local ADB port and numeric emulator")
    if find_spec("supertonic") is None:
        raise RuntimeError("Use the project's .venv Python (installed F1 voice required)")
    # Never ask adb to auto-start an arbitrary server. A launcher must already
    # own this local broker, and its inventory must contain exactly one emulator.
    with socket.create_connection(("127.0.0.1", port), timeout=2):
        pass
    env = {**os.environ, "ANDROID_ADB_SERVER_PORT": str(port),
           "ADB_SERVER_SOCKET": f"tcp:127.0.0.1:{port}"}
    listing = subprocess.check_output([adb,"-H","127.0.0.1","-P",str(port),"devices"],
                                      env=env,timeout=8).decode("utf-8")
    rows = [line.split() for line in listing.splitlines() if line.strip() and "List of devices attached" not in line]
    if rows != [[serial,"device"]]:
        raise ValueError("Dedicated ADB did not enumerate exactly the expected emulator")
    start = monotonic()
    def step(message):
        print(f'{monotonic()-start:.3f}s {message}', flush=True)

    step('ADB local broker ready: exact emulator transport; verifying actual App')
    with TemporaryDirectory(prefix="amadeus-story-") as tmp:
        path = Path(tmp)/"connected.sqlite"
        owned = {}

        @contextmanager
        def retain_fixture():
            yield tmp

        class StorySession(Session):
            def request(self, action, value=None, **kwargs):
                if action == "maintenance" and value == "BACKUP" and not owned.get("control"):
                    super().request("send", CONTROL)
                    wait(self)
                    owned["control"] = True
                return super().request(action, value, **kwargs)

        def checkpoint_before_draft(session):
            session.request("maintenance", "BACKUP")
            assert "maintained" in wait(session)
            owned["old_snapshot"] = True
            step("verified DPAPI checkpoint before the phone reads a new draft binding")

        class StoryLink(Link):
            def handle(self, data):
                start_request = monotonic()
                operation = data.split(b"\t", 2)[1]
                message, audio = super().handle(data)
                status = message.split(b"\t", 1)[0]
                if operation in (b"take_next", b"next_audio", b"drain", b"release") or (
                        operation == b"beat" and status != b"ok"):
                    step(f"Bridge {operation.decode()} -> {status.decode()}, cursor={self.cursor}, "
                         f"pcm_frames={len(audio)//2}, {monotonic()-start_request:.3f}s")
                return message, audio

        def voice_probe(link, speaker, page, show, tap):
            step("actual connected LinkActivity confirmed both date replies")
            with link.lock:
                first, second = link.blocks
                # Keep both real source-aware date sentences; prolong line 2 only
                # in this isolated fixture so UI automation can stop after start.
                link.blocks = (first, second.rstrip("。") + FILLER, "これで確認は終わりです。")
            generated = []
            def silent_sink(samples, rate, stop):
                assert len(samples) and rate == 44100 and link.outputs.pc_active
                generated.append(len(samples))
            speaker.sink = silent_sink
            tap(page, "接续朗读")
            page = show("接续朗读 · 第 2 句", timeout=100)
            with link.lock:
                assert link.cursor == 1 and link.issued and link.issued[1] == "2"
                old_epoch = link.remote_epoch
                assert old_epoch and not link.outputs.pc_active and not generated
            assert link.resume_pc()[0] is None
            tap(page, "停止")
            end = monotonic()+12
            while monotonic()<end and not link.outputs.pc_active:
                sleep(.04)
            assert link.outputs.pc_active and link.cursor == 1
            command = f"{link.code}\tdrain\t{old_epoch}\t2\t".encode()
            with socket.create_connection(("127.0.0.1", owned["host_port"]), timeout=4) as sock, sock.makefile("rb") as reader:
                sock.sendall(struct.pack(">I",len(command))+command)
                assert reader.read(int.from_bytes(reader.read(4),"big")).split(b"\t",1)[0] == b"stale"
            assert link.cursor == 1
            ticket, label = link.resume_pc()
            assert ticket is not None and label.endswith("2 / 3 句")
            end = monotonic()+60
            while monotonic()<end and speaker.drained_for(ticket)!={2,3}:
                sleep(.04)
            assert speaker.drained_for(ticket)=={2,3} and len(generated)==2
            assert link.resume_pc()[0] is None and link.cursor==3
            step("actual Android AudioTrack completed 1 and started 2; user stop simulated by UI tap; "
                 "late old receipt rejected; Windows drained 2+3 to silent sink")

        def dynamic_bridge(link):
            bridge = Bridge(link, 0)
            owned["host_port"] = bridge.server_address[1]
            assert owned["host_port"] != pocket.PORT
            step("isolated Windows Bridge bound")
            return bridge

        def rewritten(argv, **kwargs):
            command = list(argv)
            guest = f"tcp:{pocket.PORT}"
            if command[5:] == ["reverse", "--no-rebind", guest, guest]:
                command[-1] = f"tcp:{owned['host_port']}"
            command[1:1] = ["-H","127.0.0.1"]
            return subprocess.check_output(command, env=env, **kwargs)

        with (patch.object(pocket, "Session", StorySession),
              patch.object(pocket, "Bridge", dynamic_bridge),
              patch.object(pocket, "Link", StoryLink),
              patch.object(pocket, "subprocess", SimpleNamespace(check_output=rewritten)),
              patch.object(pocket, "TemporaryDirectory", retain_fixture)):
            pocket.run(adb, port, serial, lose_receipt=True, unified=True, voice_probe=voice_probe,
                       before_withdrawal_draft=checkpoint_before_draft, conflict=conflict)
        assert owned["old_snapshot"] and path.is_file()
        mobile_elapsed = monotonic()-start
        # This is the same test DB and authenticated backup chain. Preserve the
        # original file, then explicitly recover into an empty primary path.
        step("Phone withdrawal verified; starting DPAPI restore of the same synthetic store")
        path.rename(path.with_suffix(".pre-restore.sqlite"))
        with cli_store(path, recover=True) as store:
            token, checksum, count = store.archive.head()
            assert count > 0 and store.archive.verify() == count
            snapshot = store.archive.root / (token + ".ama")
            with closing(Store(":memory:").db) as old:
                old.execute("PRAGMA foreign_keys=OFF")
                read_file(old, snapshot, token, checksum)
                questions = {row[0] for row in old.execute("SELECT question FROM turns")}
                assert set(PHONE_ROWS) <= questions and CONTROL in questions
                assert any(AGENDA in q for q in questions)
                assert "面试改了几次，分别为什么？" in questions
                mobile = [q for q in questions if "RoomBusy" in q]
                assert len(mobile)==1 and "手机离线改期" in mobile[0] and mobile[0].endswith("，因为RoomBusy")
            assert not store.db.execute("SELECT 1 FROM turns WHERE question LIKE '%RoomBusy%' OR "
                                        "answer LIKE '%RoomBusy%' OR answer LIKE '%改期有%次%'").fetchone()
            assert not store.db.execute("SELECT 1 FROM turns WHERE question IN (?,?)", PHONE_ROWS).fetchone()
            assert store.db.execute("SELECT 1 FROM turns WHERE question=?", (CONTROL,)).fetchone()
        session = Session(path, Mock(0))
        try:
            wait(session)
            session.request("center", ("pocket","",None))
            assert not wait(session)["center"].rows
            session.request("agenda")
            plans, _ = wait(session)["agenda"]
            assert AGENDA not in repr(plans)
            session.request("review", ("week", None))
            review = repr(wait(session)["review"])
            session.request("diary")
            diary = repr(wait(session)["diary"])
            assert not any(text in review or text in diary for text in (*PHONE_ROWS, AGENDA))
        finally:
            session.request("exit")
            session.worker.join(10)
            assert not session.worker.is_alive()
        print(f"Actual Android/Windows journey {mobile_elapsed:.1f}s + same-store DPAPI restore/relaunch "
              f"{monotonic()-start-mobile_elapsed:.1f}s: pre-withdrawal authenticated snapshot held both phone rows; "
              "later withdrawals remained absent in source/agenda/review/diary; unrelated synthetic control retained.",flush=True)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--adb",default=r"D:\Code\AndroidSDK\platform-tools\adb.exe")
    parser.add_argument("--port",type=int,default=ADB_PORT)
    parser.add_argument("--serial",default=GUEST)
    parser.add_argument("--conflict",action="store_true")
    opts=parser.parse_args()
    run(opts.adb,opts.serial,opts.port,conflict=opts.conflict)
