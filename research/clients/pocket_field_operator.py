"""Explicit, local-only synthetic Windows fixture for an authorized Field83 USB field check.

By default prints help; it never touches ADB or binds a port without --serve
--synthetic-only. Start only after the handset operator is ready. Use an
interactive local console and do not redirect the short-lived code to a log.
"""
import argparse
import json
from pathlib import Path
import re
import sys
from tempfile import TemporaryDirectory
from time import monotonic, sleep


LEASE_SECONDS = 180
EXERCISE_TURN = "明天有面试"  # fixed synthetic text; never take command-line text
REJECTED_SAMPLE = "0000000000000000"
ALLOWED = {"pocket_view", "pocket_cache", "pocket_history", "pocket_result"}


def synthetic_request_allowed(data: bytes) -> bool:
    """Do not pass any ordinary/mobile content or write operation to the fixture."""
    try:
        _, op, _, _, payload = data.decode("utf-8").split("\t", 4)
        if op not in ALLOWED:
            return False
        if op != "pocket_history":
            return True  # only actual Link's own bounded view/cache/result validation below
        body = json.loads(payload)
        return (type(body) is dict and body.keys() == {"client", "rows"} and body["rows"] == [] and
                isinstance(body["client"], str) and re.fullmatch(r"[a-f0-9]{32}", body["client"]) is not None)
    except (ValueError, RecursionError):
        return False


def verify_plan():
    # No live bridge, real identifier/code, ADB, persistence or server calls.
    sample = "fixture\t{}\t1\tfixture\t{}".format
    gates = {
        "wire-view": synthetic_request_allowed(sample("pocket_view", "").encode()),
        "wire-cache": synthetic_request_allowed(sample("pocket_cache", "{}").encode()),
        "wire-result": synthetic_request_allowed(sample("pocket_result", "").encode()),
        "empty-history": synthetic_request_allowed(sample("pocket_history", json.dumps({"client": "0"*32, "rows": []})).encode()),
        "nonempty-history-refused": not synthetic_request_allowed(sample("pocket_history", json.dumps({"client": "0"*32, "rows": [["sample"]]})).encode()),
        "writes-refused": all(not synthetic_request_allowed(sample(op, "{}").encode()) for op in
                              ("pocket_plan", "pocket_add", "pocket_put", "send", "drain", "next_audio")),
        "lease-is-bounded": LEASE_SECONDS == 180,
    }
    if not all(gates.values()):
        raise RuntimeError("Fixture plan failed: " + ", ".join(k for k, v in gates.items() if not v))
    print("7 synthetic-only plan checks passed. No listener, code, ADB or database created.")


def serve(authorized_usb=None):
    from amadeus.phone import Bridge, Link, reply
    from amadeus.playback import Speaker
    from amadeus.providers import Mock
    from amadeus.session import Session

    with TemporaryDirectory(prefix="amadeus-field83-local-") as root:
        deadline = monotonic() + LEASE_SECONDS
        session = Session(Path(root) / "only-synthetic.sqlite", Mock(0))
        speaker = Speaker(lambda *_: None)  # audio remains off, independent of host settings
        def no_audio():
            raise RuntimeError("Audio is deliberately unavailable for this data-only test")
        link = Link(session, speaker, voice=no_audio)
        session.link = link
        hub = None

        def ready(action=None, value=None):
            if action is not None:
                session.request(action, value)
            while True:
                kind, result = session.events.get(timeout=min(12, max(.05, deadline-monotonic())))
                if kind in ("error", "fatal"):
                    raise RuntimeError("Synthetic fixture setup failed")
                if kind == "ready":
                    return

        def local_only(data):
            if monotonic() >= deadline or not synthetic_request_allowed(data):
                return reply("locked")
            return original(data)

        try:
            ready()
            ready("maintenance", "BACKUP")
            ready("send", EXERCISE_TURN)
            code = link.authorize_pocket()
            if code == REJECTED_SAMPLE:  # keep the known synthetic refusal deterministic
                link.stop_pocket()
                code = link.authorize_pocket()
            if not code or code == REJECTED_SAMPLE:
                raise RuntimeError("Could not initialize an isolated fixture code")
            session.request("link")
            original = link.handle
            link.handle = local_only
            hub = Bridge(link, authorized_usb.establish() if authorized_usb is not None else 0)  # Bind only the existing implementation's 127.0.0.1.
            address, port = hub.server_address
            if address != "127.0.0.1" or port == 38194:
                raise RuntimeError("Unexpected fixture listener; refusing")
            print(f"本机合成 USB 目标：127.0.0.1:{port}。仅此窗口有效，3 分钟内自动停止。", flush=True)
            print(f"正确 Pocket 同步码（请只在这个本机窗口查看）：{code}", flush=True)
            print("音频关闭。Ctrl+C 可立即结束。USB reverse 只能由现场人员手动建立和移除。", flush=True)
            if authorized_usb is not None:
                authorized_usb.ready(deadline)
            while monotonic() < deadline:
                sleep(min(.2, max(0, deadline - monotonic())))
        except KeyboardInterrupt:
            pass
        finally:
            link.stop_pocket()
            if hub is not None:
                hub.close()
            session.request("exit")
            session.worker.join(9)
            speaker.close()
            if authorized_usb is not None:
                authorized_usb.close()
            if session.worker.is_alive():
                raise RuntimeError("Temporary synthetic session did not stop")
    print("合成码已撤销，本机窗口及临时账本已关。若建立了 USB 映射，请仅移除这一轮确认属于自己的映射。", flush=True)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    choice = parser.add_mutually_exclusive_group()
    choice.add_argument("--serve", action="store_true")
    choice.add_argument("--verify-plan", action="store_true")
    parser.add_argument("--synthetic-only", action="store_true", help="Explicitly confirm this has no real records")
    a = parser.parse_args(argv)
    if a.verify_plan:
        verify_plan()
    elif a.serve:
        if not a.synthetic_only or not sys.stdout.isatty():
            parser.error("Live fixture requires --synthetic-only and a visible local console (no redirected output).")
        serve()
    else:
        parser.print_help()


if __name__ == "__main__":
    main()