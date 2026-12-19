"""Single-owner offline replica for the synthetic loopback lab only."""
import sqlite3
from urllib.parse import urlencode
from uuid import uuid4

from .p9_ledger import DEVICES, MAX_PAGE, SUBJECTS
from .p9_transport import Transport


class RequestFailed(RuntimeError):
    def __init__(self, code):
        super().__init__(code)
        self.code = code


class Replica:
    def __init__(self, directory, lab, device):
        if device not in DEVICES:
            raise ValueError("unknown fixture")
        self.device = device
        self.lineage = lab.lineage
        self.http = Transport(lab.port, lab.epoch, lab.tokens[device])
        self.ready = False
        self.db = sqlite3.connect(directory / (device + ".sqlite3"))
        self.db.row_factory = sqlite3.Row
        try:
            with self.db:
                self.db.execute("CREATE TABLE IF NOT EXISTS identity(epoch TEXT, device TEXT)")
                row = self.db.execute("SELECT * FROM identity").fetchone()
                if row is None:
                    self.db.execute("INSERT INTO identity VALUES (?, ?)", (self.lineage, device))
                elif tuple(row) != (self.lineage, device):
                    raise ValueError("wrong lab or device")
                self.db.execute("""CREATE TABLE IF NOT EXISTS draft(
                    subject TEXT PRIMARY KEY, event_id TEXT UNIQUE, base INTEGER, day INTEGER,
                    conflict INTEGER DEFAULT 0)""")
                self.db.execute("CREATE TABLE IF NOT EXISTS retired(subject TEXT PRIMARY KEY)")
                self.db.execute("""CREATE TABLE IF NOT EXISTS cache(
                    subject TEXT PRIMARY KEY, revision INTEGER, original INTEGER, day INTEGER)""")
        except BaseException:
            self.close()
            raise
        self.cursor = 0

    def close(self):
        self.db.close()

    def reconnect(self, lab, *, submit=False):
        """Only the lab operator supplies a new endpoint, never an HTTP redirect."""
        if lab.lineage != self.lineage:
            raise ValueError("wrong lab")
        self.http = Transport(lab.port, lab.epoch, lab.tokens[self.device])
        self.cursor = 0
        if submit:
            self.sync()
        else:
            self.ready = False
            self._refresh()
            self.ready = True

    def view(self, subject):
        if not self.ready:
            raise RuntimeError("checkpoint required")
        if subject not in SUBJECTS:
            raise ValueError("unknown subject")
        row = self.db.execute("SELECT * FROM cache WHERE subject=?", (subject,)).fetchone()
        draft = self.db.execute("SELECT * FROM draft WHERE subject=?", (subject,)).fetchone()
        retired = self.db.execute("SELECT 1 FROM retired WHERE subject=?", (subject,)).fetchone()
        return {"current": dict(row) if row else None, "draft": dict(draft) if draft else None,
                "retired": bool(retired)}

    def queue(self, subject, day):
        """None means withdraw. One explicit intent per subject until resolved."""
        item = self.view(subject)
        if item["retired"] or item["draft"]:
            raise ValueError("unavailable subject")
        if day is None:
            if not item["current"]:
                raise ValueError("missing subject")
        elif type(day) is not int or not 0 <= day <= 31:
            raise ValueError("invalid day")
        base = item["current"]["revision"] if item["current"] else 0
        with self.db:
            self.db.execute("INSERT INTO draft(subject,event_id,base,day) VALUES(?,?,?,?)",
                            (subject, str(uuid4()), base, day))

    def discard(self, subject):
        if not self.view(subject)["draft"]:
            raise ValueError("missing draft")
        with self.db:
            self.db.execute("DELETE FROM draft WHERE subject=?", (subject,))

    def _retire(self, subject):
        self.db.execute("INSERT OR IGNORE INTO retired VALUES(?)", (subject,))
        self.db.execute("DELETE FROM draft WHERE subject=?", (subject,))
        self.db.execute("DELETE FROM cache WHERE subject=?", (subject,))

    def _request(self, method, path, body=None):
        status, result = self.http.request(method, path, body)
        if status == 401:
            with self.db:
                self.db.execute("DELETE FROM cache")
                self.db.execute("DELETE FROM draft")
            raise PermissionError("device unavailable")
        if status not in (200, 201):
            raise RequestFailed(result["error"])
        return result

    def _refresh(self):
        checkpoint = self._request("POST", "/checkpoint", {"epoch": self.http.epoch})
        if checkpoint["device"] != self.device:
            raise RuntimeError("wrong device")
        with self.db:
            if not self.cursor:
                self.db.execute("DELETE FROM cache")
            for subject in checkpoint["retired"]:
                self._retire(subject)
            # A commit may have succeeded just before a connection loss.
            self.db.execute("DELETE FROM draft WHERE event_id=?", (checkpoint["last_event_id"],))
        while True:
            query = urlencode(dict(epoch=self.http.epoch, after=self.cursor, limit=MAX_PAGE))
            page = self._request("GET", "/sync?" + query)
            if page["kind"] == "revocations":
                with self.db:
                    for row in page["records"]:
                        self._retire(row["subject"])
                through = page["records"][-1]["seq"]
                ack = self._request("POST", "/sync/ack", {"epoch": self.http.epoch, "through": through})
                if ack["acknowledged"] != through:
                    raise RuntimeError("bad acknowledgement")
                continue
            with self.db:
                for row in page["records"]:
                    day = row["payload"]["day_offset"]
                    self.db.execute("""INSERT INTO cache
                        SELECT ?,?,?,? WHERE NOT EXISTS (SELECT 1 FROM retired WHERE subject=?)
                        ON CONFLICT(subject) DO UPDATE SET revision=excluded.revision, day=excluded.day""",
                        (row["subject"], row["revision"], day, day, row["subject"]))
            self.cursor = page["next_after"]
            if not page["more"]:
                break
        with self.db:
            self.db.execute("""UPDATE draft SET conflict=1 WHERE base != COALESCE(
                (SELECT revision FROM cache WHERE cache.subject=draft.subject), 0)""")
        return checkpoint["client_seq"]

    def sync(self):
        """Pull and commit withdrawals before sending anything. Never silently rebase."""
        self.ready = False
        seq = self._refresh()
        while True:
            row = self.db.execute("SELECT * FROM draft WHERE conflict=0 ORDER BY day IS NOT NULL, rowid").fetchone()
            if row is None:
                self.ready = True
                return
            body = self.http.event(seq + 1, row["subject"], row["base"], day=row["day"],
                                   phase="rescheduled" if row["base"] else "planned")
            body["event_id"] = row["event_id"]
            try:
                self._request("POST", "/events", body)
            except RequestFailed as exc:
                if exc.code not in ("revision_conflict", "fixture_revoked", "ack_revocations_first"):
                    raise
            seq = self._refresh()
