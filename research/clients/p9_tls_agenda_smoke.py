"""Windows Tk write-confirmation and authentic Android read-only #54 TLS fixture."""
import argparse
from time import monotonic, sleep
from uuid import uuid4
import tkinter as tk

from amadeus.p9_pilot_desktop import DesktopPilotWindow
from research.clients.p9_android_tls_smoke import run

APPOINTMENT = "sample-appointment"
PROJECT = "sample-project"


def story(*, bundle, material, port, desk, mobile_role, service, press, login, wait_for, sees, snapshot, log):
    """#55 owns this synthetic service, test device and files; issue no system actions here."""
    def write(epoch, *, row, seq, rev, day):
        return desk("put", "--epoch", epoch, "--event-id", str(uuid4()), "--sequence", seq,
                    "--revision", rev, "--subject", row, "--day", day, "--phase", "planned")

    with service():
        epoch = desk("health")["epoch"]
        assert desk("checkpoint", "--epoch", epoch)["device"] == "desktop-fixture"
        assert write(epoch, row=APPOINTMENT, seq=1, rev=0, day=2)["revision"] == 1
        assert write(epoch, row=PROJECT, seq=2, rev=0, day=5)["revision"] == 1

        def projection():
            response = desk("sync", "--epoch", epoch)
            assert response["kind"] == "events"
            return {row["subject"]: (row["revision"], row["payload"]["day_offset"])
                    for row in response["records"]}

        root = tk.Tk()
        window = None
        def wait_tk(predicate, reason, timeout=15):
            end = monotonic() + timeout
            while monotonic() < end:
                root.update()
                if predicate():
                    return
                sleep(0.015)
            raise AssertionError(f"Windows {reason}; status={window.status.get()!r}")

        def interact(button, reason):
            wait_tk(lambda: not window.busy, "busy before " + reason)
            assert str(button.cget("state")) != "disabled", "Windows control disabled: " + reason
            button.invoke()
            root.update()

        def day_for(subject):
            row = window.rows.get(subject)
            if row is None:
                return None
            if isinstance(row, dict):
                return row["day_offset"] if "day_offset" in row else row["payload"]["day_offset"]
            return row.day_offset

        try:
            window = DesktopPilotWindow(root, bundle=bundle)
            root.update()
            window.material.set(str(material))
            window.port.set(str(port))
            interact(window.connect_btn, "connect")
            wait_tk(lambda: not window.busy and window.epoch == epoch, "synthetic mTLS connected")
            interact(window.sync_btn, "first sync")
            wait_tk(lambda: not window.busy and day_for(APPOINTMENT) == 2 and day_for(PROJECT) == 5,
                    "first two displayed appointment values")

            unbound = login("server-ca", "已连接")
            assert not sees("D+", unbound), "Android not allowed an automatic view"
            press("同步")
            both = wait_for("D+5")
            assert sees("D+2", both)
            assert not any(n.get("text") in ("提交", "确认改期", "改期", "写入") for n in both)
            denied = mobile_role("put", "--epoch", epoch, "--event-id", str(uuid4()), "--sequence", 1,
                                 "--revision", 1, "--subject", APPOINTMENT, "--day", 6,
                                 "--phase", "planned", code=3)
            assert denied["status"] == 403 and denied["response"]["error"] == "capability_required"
            log("Windows and Android see the same synthetic appointments; mobile write scope actually denied")

            window.subject.set(APPOINTMENT)
            window.day.set("7")
            interact(window.stage_btn, "stage first date change")
            assert str(window.confirm_btn.cget("state")) != "disabled"
            assert projection()[APPOINTMENT] == (1, 2), "staging must not write"
            assert write(epoch, row=APPOINTMENT, seq=3, rev=1, day=3)["revision"] == 2
            interact(window.confirm_btn, "confirm stale draft")
            wait_tk(lambda: not window.busy and str(window.confirm_btn.cget("state")) == "disabled"
                    and window.status.get().startswith("提交被拒绝"),
                    "stale draft retired, no automatic retry")
            assert projection()[APPOINTMENT] == (2, 3)
            interact(window.sync_btn, "manual sync after stale draft")
            wait_tk(lambda: not window.busy and day_for(APPOINTMENT) == 3, "current revision reloaded")
            log("A stale drafted date was rejected; actual backend stayed at the newer revision")

            window.subject.set(APPOINTMENT)
            window.day.set("7")
            interact(window.stage_btn, "stage current date change")
            assert projection()[APPOINTMENT] == (2, 3), "restaging must not write"
            interact(window.confirm_btn, "explicit date change confirmation")
            wait_tk(lambda: not window.busy, "successful write settled")
            assert projection()[APPOINTMENT] == (3, 7)
            assert str(window.confirm_btn.cget("state")) == "disabled", "cannot confirm consumed draft twice"
            interact(window.sync_btn, "explicit Windows result sync")
            wait_tk(lambda: not window.busy and day_for(APPOINTMENT) == 7 and day_for(PROJECT) == 5,
                    "Windows reflects confirmed date")
            press("同步")
            changed = wait_for("D+7")
            assert sees("D+5", changed) and not sees("D+2", changed)
            log("Only the explicit confirmation changed D+3 to D+7; Android manual sync reflects it")

            window.subject.set(APPOINTMENT)
            interact(window.revoke_btn, "stage withdrawal")
            assert projection()[APPOINTMENT] == (3, 7), "withdrawal staging must not write"
            interact(window.confirm_btn, "explicit withdrawal confirmation")
            wait_tk(lambda: not window.busy, "withdrawal settled")
            press("同步")
            blocked = wait_for("待确认撤销")
            assert sees("已撤销 sample-appointment", blocked) and not sees("D+7", blocked) and not sees("D+5", blocked)
            press("确认撤销")
            wait_for("已撤销")
            press("同步")
            remaining = wait_for("D+5")
            assert not sees("D+7", remaining), "withdrawn Android projection returned"
            interact(window.sync_btn, "Windows post-withdrawal sync")
            wait_tk(lambda: not window.busy, "Windows tombstone read")
            if window.pending_ack:
                interact(window.ack_btn, "Windows acknowledges withdrawal")
                wait_tk(lambda: not window.busy, "Windows ACK settled")
                interact(window.sync_btn, "Windows post-ACK sync")
            wait_tk(lambda: not window.busy and day_for(APPOINTMENT) is None and day_for(PROJECT) == 5,
                    "Windows drops withdrawn row and retains unrelated row")
            assert APPOINTMENT not in projection(), "withdrawn fixture returned at source"
            log("Withdrawal surfaced before data; both windows retain only the unrelated sample")
            press("断开")
            assert not sees("D+", wait_for("未连接"))
        finally:
            if window is not None:
                window.close()
            try:
                root.destroy()
            except tk.TclError:
                pass


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, required=True, help="Dedicated non-default ADB port")
    parser.add_argument("--serial", required=True, help="Owned disposable LinkClean emulator only")
    parser.add_argument("--adb", default=r"D:\Code\AndroidSDK\platform-tools\adb.exe")
    parser.add_argument("--openssl", default=r"D:\Code\Git\mingw64\bin\openssl.exe")
    options = parser.parse_args()
    run(options.adb, options.openssl, options.port, options.serial, scenario=story)
