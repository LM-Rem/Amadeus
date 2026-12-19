"""Run the real Windows pairing surface around a recoverable synthetic process lifetime."""
from pathlib import Path
from tempfile import TemporaryDirectory
import tkinter as tk

from amadeus.p9_pair_window import PairWindow
from amadeus.p9_transport import Transport
from amadeus.p9_workspace import running_recoverable_lab


PC, PHONE = "desktop-fixture", "mobile-fixture"
FIXTURE = "sample-appointment"


def checkpoint(device):
    return device.request("POST", "/checkpoint", {"epoch": device.epoch})


def pull(device):
    return device.request("GET", f"/sync?epoch={device.epoch}&after=0&limit=64")


def opener(lab):
    root = tk.Tk()
    root.withdraw()
    issues = []
    root.report_callback_exception = lambda _, value, tb: issues.append(value)
    return root, PairWindow(root, lab, lab.pairing), issues


def accept(window, lab, device, scope):
    window.device.set(device)
    window.scope.set(scope)
    window.invite.invoke()
    window.root.update()
    broker = Transport(lab.port, lab.epoch, "")
    status, reply = broker.request("POST", "/pair/claim",
                                   {"invitation": window.invite_entry.get()})
    assert status == 200
    window.reload.invoke()
    matches = [i for i in range(window.review.size()) if reply["request_id"] in window.review.get(i)]
    assert len(matches) == 1
    window.review.selection_set(matches[0])
    window._buttons()
    window.approve.invoke()
    window.root.update()
    status, credential = broker.request("POST", "/pair/finish", {"claim": reply["claim"]})
    assert status == 200 and credential["device"] == device and credential["scope"] == scope
    identity = Transport(lab.port, lab.epoch, credential["token"])
    assert checkpoint(identity)[0] == 200
    return identity


def main():
    with TemporaryDirectory(prefix="amadeus-p9-restart-window-") as tmp:
        workspace = Path(tmp) / "owned-fixtures"
        with running_recoverable_lab(workspace) as first:
            root, window, issues = opener(first)
            try:
                desktop = accept(window, first, PC, "read-write")
                android = accept(window, first, PHONE, "read")
                assert desktop.push(desktop.event(1, FIXTURE, 0, day=3, phase="planned"))[0] == 201
                assert pull(android)[1]["records"][0]["payload"]["day_offset"] == 3
                assert desktop.push(desktop.event(2, FIXTURE, 1))[0] == 201
                synced = pull(android)[1]
                assert synced["kind"] == "revocations"
                window.reload.invoke()
                row = next(i for i in range(window.devices.size()) if PC in window.devices.get(i))
                window.devices.selection_set(row)
                window._buttons()
                window.revoke.invoke()
                root.update()
                assert not issues and checkpoint(desktop)[0] == 401
                port, epoch = first.port, first.epoch
            finally:
                window.close()
        # The launcher reopens the exact experimental loopback endpoint and
        # stable synthetic epoch. There is no access to an Android handset.
        with running_recoverable_lab(workspace, port=port) as second:
            assert (second.port, second.epoch) == (port, epoch)
            root, window, issues = opener(second)
            try:
                active = tuple(window.devices.get(0, "end"))
                assert len(active) == 1 and PHONE in active[0] and "read" in active[0]
                assert checkpoint(desktop) == (401, {"error": "credential_required"})
                assert pull(android) == (409, {"error": "checkpoint_required"})
                assert checkpoint(android)[1]["retired"] == [FIXTURE]
                pending = pull(android)[1]
                assert pending["kind"] == "revocations"
                mark = pending["records"][0]["seq"]
                assert android.request("POST", "/sync/ack", {"epoch":epoch,"through":mark})[0] == 200
                assert pull(android)[1]["records"] == []
                assert android.push(android.event(1, "sample-project", 0, day=4, phase="planned"))[0] == 403
                assert not issues
            finally:
                window.close()
    print("Windows P9: paired permissions, device/data revocations, exact same endpoint reopened, checkpoint/ack and no resurrection passed.")
    return 0
