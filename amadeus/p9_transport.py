"""HTTP transport for disposable P9 devices."""
import http.client
import json
from uuid import uuid4

_BASE = "/lab/p9/v0"


class Transport:
    def __init__(self, port, epoch, token):
        self.port, self.epoch, self.token = port, epoch, token

    def request(self, method, path, body=None):
        headers = {"Authorization": "Bearer " + self.token}
        if body is not None:
            headers["Content-Type"] = "application/json"
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=3)
        try:
            conn.request(method, _BASE + path,
                         json.dumps(body, separators=(",", ":")).encode("utf-8") if body is not None else None,
                         headers)
            result = conn.getresponse()
            payload = result.read(65537)
            if len(payload) > 65536:
                raise RuntimeError("oversize response")
            try:
                return result.status, json.loads(payload)
            except (ValueError, UnicodeError):
                raise RuntimeError("P9 fixture response was not JSON") from None
        finally:
            conn.close()

    def event(self, client_seq, subject, revision, *, day=None, phase=None):
        body = {
            "epoch": self.epoch, "event_id": str(uuid4()), "client_seq": client_seq,
            "subject": subject, "expected_revision": revision, "op": "put" if day is not None else "revoke",
        }
        if day is not None:
            body["payload"] = {"day_offset": day, "phase": phase}
        return body

    def push(self, body):
        return self.request("POST", "/events", body)
