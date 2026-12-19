"""Two synthetic clients exercising the disposable P9 loopback API."""
from .p9_transport import Transport
from urllib.parse import urlencode

_SAMPLE = "sample-appointment"
_OTHER = "sample-project"


def _require(ok, step):
    if not ok:
        raise RuntimeError("P9 fixture assertion failed: " + step)


class _Client(Transport):
    def __init__(self, port, epoch, token):
        super().__init__(port, epoch, token)
        self.cursor = 0
        self.cache = {}
        self.revoked = set()

    def fetch(self, *, limit=1):
        status, page = self.request("GET", "/sync?" + urlencode(
            {"epoch": self.epoch, "after": self.cursor, "limit": limit}))
        _require(status == 200 and page.get("kind") in ("events", "revocations"), "sync succeeds")
        return page

    def receive(self, page):
        if page["kind"] == "revocations":
            _require(page["next_after"] == self.cursor, "revocation does not move ordinary cursor")
            for row in page["records"]:
                self.revoked.add(row["subject"])
                self.cache.pop(row["subject"], None)
        else:
            for row in page["records"]:
                if row["subject"] not in self.revoked:
                    self.cache[row["subject"]] = row["revision"]
            self.cursor = page["next_after"]

    def ack(self, through):
        status, result = self.request("POST", "/sync/ack", {"epoch": self.epoch, "through": through})
        _require(status == 200 and result.get("acknowledged") == through, "explicit revocation ACK")

    def rebuild(self):
        # Rescan from the beginning while retaining received revocation markers.
        self.cursor = 0
        self.cache.clear()
        for _ in range(16):
            page = self.fetch()
            self.receive(page)
            if page["kind"] == "revocations":
                _require(bool(page["records"]), "revocation page has evidence")
                self.ack(page["records"][-1]["seq"])
            elif not page["more"]:
                return
        raise RuntimeError("P9 fixture did not finish rebuilding")


def replay(port, epoch, tokens):
    desktop = _Client(port, epoch, tokens["desktop-fixture"])
    mobile = _Client(port, epoch, tokens["mobile-fixture"])
    created = desktop.event(1, _SAMPLE, 0, day=1, phase="planned")
    status, receipt = desktop.push(created)
    _require(status == 201 and receipt["revision"] == 1 and receipt["replayed"] is False, "desktop create")
    first = mobile.fetch()
    _require(first["kind"] == "events", "initial event page")
    mobile.receive(first)
    _require(mobile.cache == {_SAMPLE: 1}, "mobile caches first revision")

    changed = desktop.event(2, _SAMPLE, 1, day=2, phase="rescheduled")
    status, receipt = desktop.push(changed)
    _require(status == 201 and receipt["revision"] == 2 and receipt["replayed"] is False,
             "desktop reschedules")
    status, again = desktop.push(changed)
    _require(status == 200 and again == {**receipt, "replayed": True}, "idempotent same request")
    mismatch = {**changed, "payload": {"day_offset": 3, "phase": "rescheduled"}}
    _require(desktop.push(mismatch)[0] == 409, "same ID different body is a conflict")
    stale = mobile.event(1, _SAMPLE, 1, day=4, phase="rescheduled")
    _require(mobile.push(stale)[0] == 409, "older mobile revision is a conflict")

    status, revoked = desktop.push(desktop.event(3, _SAMPLE, 2))
    _require(status == 201 and revoked["revision"] == 3, "desktop revokes appointment")
    queued = mobile.event(1, _SAMPLE, 1, day=5, phase="rescheduled")
    _require(mobile.push(queued)[0] == 410, "stale queued update cannot revive revoked subject")
    desktop_page = desktop.fetch()
    _require(desktop_page["kind"] == "revocations" and desktop_page["records"][-1]["seq"] == revoked["seq"],
             "originating device receives revocation barrier")
    desktop.receive(desktop_page)
    desktop.ack(revoked["seq"])
    status, other = desktop.push(desktop.event(4, _OTHER, 0, day=1, phase="planned"))
    _require(status == 201 and other["seq"] > revoked["seq"], "ordinary event follows revocation")
    page = mobile.fetch()
    _require(page["kind"] == "revocations" and page["records"] ==
             [{"seq": revoked["seq"], "subject": _SAMPLE, "revision": 3}], "revocation first")
    mobile.receive(page)
    _require(_SAMPLE not in mobile.cache and _OTHER not in mobile.cache, "device clears its cached object")
    _require(mobile.fetch() == page, "ordinary events wait for an explicit ACK")
    mobile.ack(revoked["seq"])
    normal = mobile.fetch(limit=8)
    _require(normal["kind"] == "events", "ordinary sync resumes after ACK")
    mobile.receive(normal)
    _require(mobile.cache == {_OTHER: 1}, "ordinary event delivered without revoked object")
    mobile.rebuild()
    _require(mobile.cache == {_OTHER: 1}, "local projection rebuild preserves revocation")
    desktop.rebuild()
    _require(desktop.cache == {_OTHER: 1}, "other device independently rebuilds with revocation")
    return {
        "synthetic_devices": 2, "accepted_events": 4, "idempotent_replay": True,
        "revision_conflict": True, "divergent_retry_conflict": True,
        "revoked_replay_rejected": True, "revocation_before_updates": True,
        "explicit_ack": True, "projection_rebuilt": True,
    }

