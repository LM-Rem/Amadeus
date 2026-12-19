"""P9 development ledger. An isolated single writer for two synthetic fixtures."""
from contextlib import closing, contextmanager
from pathlib import Path
import sqlite3
from uuid import UUID, uuid4


DEVICES = ("desktop-fixture","mobile-fixture")
SUBJECTS = ("sample-appointment","sample-project")
PHASES = ("planned","rescheduled","done")
MAX_EVENTS = 2000
MAX_PAGE = 64
DB_NAME = "p9-fixtures.sqlite3"
APP_ID = 0x4150394C  # Local Amadeus P9 Lab marker; not a secret.
SCHEMA_VERSION = 1
SCHEMA = f"""
BEGIN IMMEDIATE;
PRAGMA application_id = {APP_ID};
PRAGMA user_version = {SCHEMA_VERSION};
CREATE TABLE metadata (epoch TEXT NOT NULL);
CREATE TABLE device_state (
    device TEXT PRIMARY KEY,
    client_seq INTEGER NOT NULL DEFAULT 0,
    rev_acked INTEGER NOT NULL DEFAULT 0,
    rev_offered INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE subjects (
    subject TEXT PRIMARY KEY,
    revision INTEGER NOT NULL,
    retired INTEGER NOT NULL CHECK (retired IN (0,1))
);
CREATE TABLE events (
    seq INTEGER PRIMARY KEY,
    device TEXT NOT NULL REFERENCES device_state(device),
    event_id TEXT NOT NULL UNIQUE,
    client_seq INTEGER NOT NULL,
    subject TEXT NOT NULL REFERENCES subjects(subject),
    expected_revision INTEGER NOT NULL,
    revision INTEGER NOT NULL,
    op TEXT NOT NULL CHECK (op IN ('put','revoke')),
    day_offset INTEGER,
    phase TEXT,
    UNIQUE(device, client_seq)
);
CREATE INDEX event_subject ON events(subject);
CREATE INDEX event_revocation ON events(seq) WHERE op='revoke';
"""


class LedgerError(Exception):
    def __init__(self,status,code):
        super().__init__(code)
        self.status,self.code = status,code


def _integer(value, low, high):
    return type(value) is int and low <= value <= high


def _event_id(value):
    if type(value) is not str or len(value)!=36:
        return False
    try:
        ident = UUID(value)
    except ValueError:
        return False
    return ident.version==4 and str(ident)==value


def _command(body):
    if (type(body) is not dict or type(body.get("op")) is not str or
            body["op"] not in ("put", "revoke")):
        raise LedgerError(400,"invalid_command")
    op = body["op"]
    fields = {"epoch","event_id","client_seq","subject","expected_revision","op"}
    if op=="put":
        fields.add("payload")
    if set(body)!=fields or not _event_id(body["event_id"]):
        raise LedgerError(400,"invalid_command")
    if (type(body["subject"]) is not str or body["subject"] not in SUBJECTS or
            not _integer(body["client_seq"],1,MAX_EVENTS)):
        raise LedgerError(400,"invalid_fixture")
    if not _integer(body["expected_revision"],0,MAX_EVENTS):
        raise LedgerError(400,"invalid_revision")
    if op=="revoke":
        return None,None
    payload = body["payload"]
    if type(payload) is not dict or set(payload)!={"day_offset","phase"}:
        raise LedgerError(400,"invalid_fixture")
    if (not _integer(payload["day_offset"],0,31) or type(payload["phase"]) is not str or
            payload["phase"] not in PHASES):
        raise LedgerError(400,"invalid_fixture")
    return payload["day_offset"],payload["phase"]


class Ledger:
    """Use only the service-owned temporary fixture path; no import or migration."""

    def __init__(self, path, *, authority=None, require_existing=False):
        path = Path(path)
        if path.name!=DB_NAME or path.is_symlink():
            raise LedgerError(503,"not_fixture_database")
        existing = path.exists()
        if (authority is not None or require_existing) and not existing:
            raise LedgerError(503, "node_missing")
        if existing:
            try:
                with closing(sqlite3.connect(path.absolute().as_uri()+"?mode=ro",uri=True)) as probe:
                    marker = probe.execute("PRAGMA application_id").fetchone()[0]
                    version = probe.execute("PRAGMA user_version").fetchone()[0]
            except sqlite3.Error as exc:
                raise LedgerError(503,"not_fixture_database") from exc
            if (marker,version)!=(APP_ID,SCHEMA_VERSION):
                raise LedgerError(503,"not_fixture_database")
        else:
            try:
                path.touch(exist_ok=False)
            except FileExistsError as exc:
                raise LedgerError(503,"not_fixture_database") from exc
        self.db = sqlite3.connect(path.absolute().as_uri()+"?mode=rw", uri=True, isolation_level=None, timeout=2)
        self.db.row_factory = sqlite3.Row
        try:
            self.db.execute("PRAGMA foreign_keys=ON")
            if require_existing:
                self.db.execute("PRAGMA trusted_schema=OFF")
                self.db.execute("PRAGMA synchronous=FULL")
                if self.db.execute("PRAGMA journal_mode").fetchone()[0] != "delete":
                    raise LedgerError(503, "fixture_journal_mode")
            if not existing:
                self.db.executescript(SCHEMA)
                self.db.execute("INSERT INTO metadata VALUES(?)",(uuid4().hex,))
                self.db.executemany("INSERT INTO device_state(device) VALUES(?)",[(name,) for name in DEVICES])
                self.db.commit()
            self.epoch = self.db.execute("SELECT epoch FROM metadata").fetchone()[0]
            managed = self.db.execute("SELECT 1 FROM sqlite_master WHERE name='membership'").fetchone()
            if bool(managed) != (authority is not None):
                raise LedgerError(503, "authority_required")
            self.authority = authority
            if authority:
                authority.attach(self.db, path)
        except BaseException:
            self.db.close()
            raise

    def __enter__(self):
        return self

    def __exit__(self,*_):
        self.db.close()

    @contextmanager
    def _transaction(self, device):
        self.db.execute("BEGIN IMMEDIATE")
        try:
            if self.authority:
                self.authority.check(self.db, self.epoch, device)
            yield
            if self.authority:
                self.authority.record(self.db)
            self.db.commit()
        except BaseException:
            self.db.rollback()
            raise

    def _scope(self,device,epoch):
        if device not in DEVICES:
            raise LedgerError(401,"device_required")
        if type(epoch) is not str or epoch!=self.epoch:
            raise LedgerError(409,"epoch_mismatch")

    def _state(self,device):
        return self.db.execute("SELECT * FROM device_state WHERE device=?",(device,)).fetchone()

    def _tip(self):
        return self.db.execute("SELECT coalesce(max(seq),0) FROM events").fetchone()[0]

    def _rev_tip(self):
        return self.db.execute("SELECT coalesce(max(seq),0) FROM events WHERE op='revoke'").fetchone()[0]

    def submit(self, device, body):
        day,phase = _command(body)
        self._scope(device,body["epoch"])
        req, n, subject, expected, op = (body[key] for key in (
            "event_id","client_seq","subject","expected_revision","op"))
        with self._transaction(device):
            previous = self.db.execute("SELECT * FROM events WHERE event_id=?",(req,)).fetchone()
            if previous is not None:
                identity = ("device","client_seq","subject","expected_revision","op")
                if tuple(previous[key] for key in identity)!=(device,n,subject,expected,op):
                    raise LedgerError(409,"event_identity_conflict")
                if op=="put" and previous["day_offset"] is None:
                    raise LedgerError(410,"fixture_revoked")
                if (previous["day_offset"],previous["phase"])!=(day,phase):
                    raise LedgerError(409,"event_payload_conflict")
                return self._receipt(previous["seq"],previous["revision"],True)
            head = self.db.execute("SELECT revision,retired FROM subjects WHERE subject=?",(subject,)).fetchone()
            if head and head["retired"]:
                raise LedgerError(410,"fixture_revoked")
            state = self._state(device)
            if state["rev_acked"]<self._rev_tip():
                raise LedgerError(409,"ack_revocations_first")
            if n!=state["client_seq"]+1:
                raise LedgerError(409,"client_sequence_conflict")
            current = head["revision"] if head else 0
            if current!=expected or (not head and op=="revoke"):
                raise LedgerError(409,"revision_conflict")
            # Once the ordinary synthetic budget runs out, both existing
            # objects must still be individually revocable.
            limit = MAX_EVENTS if op=="revoke" else MAX_EVENTS-len(SUBJECTS)
            if self._tip()>=limit:
                raise LedgerError(429,"fixture_limit")
            revision = current+1
            retired = int(op=="revoke")
            self.db.execute("""INSERT INTO subjects(subject,revision,retired) VALUES(?,?,?)
                ON CONFLICT(subject) DO UPDATE SET revision=excluded.revision,retired=excluded.retired""",
                (subject,revision,retired))
            if retired:
                self.db.execute("UPDATE events SET day_offset=NULL,phase=NULL WHERE subject=? AND op='put'",
                                (subject,))
            seq = self.db.execute("""INSERT INTO events(device,event_id,client_seq,subject,expected_revision,revision,
                op,day_offset,phase) VALUES(?,?,?,?,?,?,?,?,?)""",
                (device,req,n,subject,expected,revision,op,day,phase)).lastrowid
            self.db.execute("UPDATE device_state SET client_seq=? WHERE device=?",(n,device))
            return self._receipt(seq,revision,False)

    @staticmethod
    def _receipt(seq,revision,replayed):
        return {"seq":seq,"revision":revision,"replayed":replayed}

    @staticmethod
    def _identity(row):
        return {key:row[key] for key in ("seq","subject","revision")}

    def checkpoint(self, device, epoch):
        """A restored cache may predate even the device's acknowledged deletions."""
        self._scope(device, epoch)
        with self._transaction(device):
            state = self._state(device)
            last = self.db.execute(
                "SELECT event_id FROM events WHERE device=? AND client_seq=?",
                (device, state["client_seq"])).fetchone()
            retired = self.db.execute(
                "SELECT subject FROM subjects WHERE retired=1 ORDER BY subject")
            return {"device": device, "client_seq": state["client_seq"],
                    "last_event_id": last[0] if last else None,
                    "retired": [row[0] for row in retired]}

    def sync(self, device, epoch, after, limit):
        self._scope(device,epoch)
        if not _integer(after,0,MAX_EVENTS) or not _integer(limit,1,MAX_PAGE):
            raise LedgerError(400,"invalid_cursor")
        with self._transaction(device):
            if after>self._tip():
                raise LedgerError(409,"cursor_ahead")
            state = self._state(device)
            rev = self.db.execute("""SELECT seq,subject,revision FROM events
                WHERE op='revoke' AND seq>? ORDER BY seq LIMIT ?""",
                (state["rev_acked"],limit+1)).fetchall()
            if rev:
                delivered = rev[:limit]
                self.db.execute("UPDATE device_state SET rev_offered=? WHERE device=?",
                                (delivered[-1]["seq"],device))
                return {"kind":"revocations","records":[self._identity(row) for row in delivered],
                        "next_after":after,"more":len(rev)>limit}
            scanned = self.db.execute("""SELECT seq,subject,revision,op,day_offset,phase FROM events
                WHERE seq>? ORDER BY seq LIMIT ?""",(after,limit+1)).fetchall()
            page = scanned[:limit]
            visible = []
            for row in page:
                if row["op"]=="put" and row["day_offset"] is not None:
                    visible.append({**self._identity(row),"payload":{
                        "day_offset":row["day_offset"],"phase":row["phase"]}})
            return {"kind":"events","records":visible,
                    "next_after":page[-1]["seq"] if page else after,
                    "more":len(scanned)>limit}

    def ack(self, device, epoch, through):
        self._scope(device,epoch)
        if not _integer(through,1,MAX_EVENTS):
            raise LedgerError(400,"invalid_ack")
        with self._transaction(device):
            state = self._state(device)
            if through==state["rev_acked"]:
                return {"acknowledged":through}
            if through!=state["rev_offered"] or through<state["rev_acked"]:
                raise LedgerError(409,"ack_not_offered")
            self.db.execute("UPDATE device_state SET rev_acked=?,rev_offered=0 WHERE device=?",
                            (through,device))
            return {"acknowledged":through}
