"""Run a full PC -> cloud -> PC transfer on disposable loopback nodes."""
from contextlib import ExitStack
from pathlib import Path
from tempfile import TemporaryDirectory

from .p9_lab import running_lab
from .p9_ledger import DEVICES, SUBJECTS
from .p9_replica import Replica
from .p9_transfer import PrimaryPair


def _expect(ok, step):
    if not ok:
        raise RuntimeError("P9 transfer failed: " + step)


def exercise():
    appointment, project = SUBJECTS
    with TemporaryDirectory(prefix="p9-transfer-") as directory, ExitStack() as stack:
        root = Path(directory)
        pair = PrimaryPair(root)
        def serve(node):
            return stack.enter_context(running_lab(pair=pair, node=node))

        old = serve("pc")
        pc, phone = [Replica(root, old, device) for device in DEVICES]
        for client in (pc, phone):
            stack.callback(client.close)
        pc.sync()
        pc.queue(appointment, 1)
        pc.sync()
        phone.sync()
        phone.queue(appointment, 4)
        stale = phone.http
        create = stale.event(1, project, 0, day=6, phase="planned")
        _expect(pair.freeze("pc", old.epoch) == 1, "freeze")
        _expect(stale.push(create)[0] == 503, "frozen writer")
        pair.promote("cloud", old.epoch)
        cloud = serve("cloud")
        phone.reconnect(cloud, submit=True)
        plan = phone.view(appointment)["current"]
        _expect((plan["original"], plan["day"], plan["revision"]) == (1, 4, 2), "offline intent")
        pc.reconnect(cloud)
        _expect(pc.view(appointment)["current"] == plan, "new primary visibility")
        pc.queue(appointment, 7)
        phone.queue(appointment, None)
        phone.queue(project, 8)
        phone.sync()
        cloud_endpoint = phone.http
        _expect(pair.freeze("cloud", cloud.epoch) == 4, "return watermark")
        pair.promote("pc", cloud.epoch)
        new = serve("pc")
        _expect(len({old.epoch, cloud.epoch, new.epoch}) == 3, "distinct epochs")
        _expect(stale.push(create)[0] == 503, "old PC endpoint")
        _expect(cloud_endpoint.request("POST", "/checkpoint", {"epoch": cloud.epoch})[0] == 503,
                "old cloud endpoint")
        for client in (pc, phone):
            client.reconnect(new)
            _expect(client.view(appointment) == dict(current=None, draft=None, retired=True), "withdrawal")
            _expect(client.view(project)["current"]["day"] == 8, "retained project")
        _expect(pc.http.push(create)[0] == 409, "stale epoch")
        pc.queue(project, 9)
        pc.sync()
        phone.sync()
        _expect(phone.view(project)["current"]["revision"] == 2, "post-return write")
        return {"transfers": 2, "accepted_events": 5, "offline_rescheduled": True,
                "old_endpoints_blocked": True, "withdrawal_preserved": True,
                "post_return_write": True}
