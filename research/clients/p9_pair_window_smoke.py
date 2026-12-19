"""Actual isolated Windows Tk pairing entry; fixture-only and no system clipboard."""
from http.client import HTTPConnection
import json
import tkinter as tk
from uuid import uuid4

from amadeus.p9_lab import running_lab
from amadeus.p9_pairing import PairingController
from amadeus.p9_pair_window import PairWindow


def main():
    controller = PairingController()
    with running_lab(pairing=controller) as lab:
        assert not lab.tokens
        root = tk.Tk()
        root.withdraw()
        errors = []
        root.report_callback_exception = lambda _, exc, tb: errors.append(exc)
        window = PairWindow(root, lab, controller)

        def request(method, endpoint, body, token=None):
            conn = HTTPConnection("127.0.0.1", lab.port, timeout=3)
            headers = {"Content-Type":"application/json"} if body is not None else {}
            if token:
                headers["Authorization"] = "Bearer " + token
            try:
                conn.request(method, "/lab/p9/v0/" + endpoint, json.dumps(body).encode() if body is not None else None, headers)
                response = conn.getresponse()
                return response.status, json.loads(response.read(4097))
            finally:
                conn.close()

        def check(token):
            return request("POST", "checkpoint", {"epoch":lab.epoch}, token)

        def pair(device, scope):
            window.device.set(device)
            window.scope.set(scope)
            window.invite.invoke()
            root.update()
            assert window.invite_entry is not None
            code = window.invite_entry.get()
            status, payload = request("POST", "pair/claim", {"invitation": code})
            assert status in (200, 201)
            claim = payload["claim"]
            assert request("POST", "pair/finish", {"claim": claim})[0] == 409
            window.reload.invoke()
            assert window.review.size() == 1
            assert all(text in window.review.get(0) for text in (payload["request_id"],device,scope))
            window.review.selection_set(0)
            window._buttons()
            root.update()
            window.approve.invoke()
            root.update()
            assert not errors and window.invite_entry is None
            status, result = request("POST", "pair/finish", {"claim": claim})
            assert status in (200, 201) and (result["device"],result["scope"]) == (device,scope)
            status, checkpoint = check(result["token"])
            assert status == 200 and checkpoint["lineage"] == lab.lineage
            return result["token"]

        try:
            assert request("POST", "checkpoint", {"epoch":lab.epoch})[0] == 401
            window.device.set("desktop-fixture")
            window.invite.invoke()
            status, rejected = request("POST", "pair/claim", {"invitation": window.invite_entry.get()})
            assert status == 200
            window.reload.invoke()
            window.review.selection_set(0)
            window._buttons()
            window.approve.invoke()
            window.cancel_slot.invoke()
            assert request("POST", "pair/finish", {"claim": rejected["claim"]})[0] == 401
            desk = pair("desktop-fixture","read-write")
            phone = pair("mobile-fixture","read")
            payload = {"epoch":lab.epoch,"event_id":str(uuid4()),"client_seq":1,"subject":"sample-project",
                       "expected_revision":0,"op":"put","payload":{"day_offset":1,"phase":"planned"}}
            assert request("POST","events",payload,phone)[0] == 403
            window.reload.invoke()
            pos = next(i for i in range(window.devices.size()) if "desktop-fixture" in window.devices.get(i))
            window.devices.selection_set(pos)
            window._buttons()
            root.update()
            window.revoke.invoke()
            root.update()
            assert not errors and window.devices.size() == 1
            assert "mobile-fixture" in window.devices.get(0)
            assert check(desk)[0] == 401 and check(phone)[0] == 200
        finally:
            window.close()
    print("P9 Windows Tk: approval, cancel-before-pickup, two usable grants, read-only denied, single-device revoke, closure OK.")
    return 0

