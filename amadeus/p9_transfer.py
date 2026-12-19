"""Local two-node fixture. The independent journal and both nodes share one disk."""
from contextlib import closing, contextmanager
from pathlib import Path
import sqlite3
from uuid import uuid4

from .p9_ledger import (DB_NAME, DEVICES, MAX_EVENTS, PHASES, SUBJECTS, Ledger,
                        LedgerError, _event_id)

NODES = ("pc", "cloud")


def _require(ok, code="recovery_mismatch"):
    if not ok:
        raise LedgerError(503, code)


def _rw(path):
    _require(path.is_file() and not path.is_symlink(), "missing_database")
    return path.absolute().as_uri() + "?mode=rw"


class PrimaryPair:
    """Local operator interface. No admin routes or client-supplied paths."""
    def __init__(self, directory):
        self.root = Path(directory) / "p9-cluster"
        self.journal = self.root / "authority.sqlite3"
        self.cluster_id = uuid4().hex
        self.root.mkdir()
        for node in NODES:
            path = self.path(node)
            path.parent.mkdir()
            with Ledger(path) as ledger:
                ledger.db.execute("CREATE TABLE membership(cluster_id TEXT, node TEXT)")
                ledger.db.execute("INSERT INTO membership VALUES(?,?)", (self.cluster_id, node))
                if node == "pc":
                    epoch = ledger.epoch
                    ledger.db.execute("ATTACH DATABASE ? AS control", (str(self.journal),))
                    ledger.db.executescript("""
                        CREATE TABLE control.owner(cluster_id TEXT, node TEXT, epoch TEXT,
                            frozen INTEGER, tip INTEGER);
                        CREATE TABLE control.log AS SELECT * FROM events;
                        CREATE UNIQUE INDEX control.by_seq ON log(seq);
                        CREATE TABLE control.devices AS SELECT * FROM device_state;
                        CREATE TABLE control.withdrawals(subject TEXT PRIMARY KEY, seq INTEGER);
                        CREATE TABLE control.disabled(device TEXT PRIMARY KEY);
                    """)
                    ledger.db.execute("INSERT INTO control.owner VALUES(?,?,?,0,0)",
                                      (self.cluster_id, node, epoch))

    def path(self, node):
        if node not in NODES:
            raise ValueError("unknown node")
        return self.root / node / DB_NAME

    @classmethod
    def reopen(cls, directory, cluster_id):
        """Resume an interrupted exercise only with the original operator identity."""
        pair = cls.__new__(cls)
        pair.root = Path(directory) / "p9-cluster"
        pair.journal = pair.root / "authority.sqlite3"
        pair.cluster_id = cluster_id
        with pair._operator():
            return pair

    def open(self, node):
        return Ledger(self.path(node), authority=self)

    def attach(self, db, path):
        cluster, node = db.execute("SELECT * FROM membership").fetchone()
        _require(cluster == self.cluster_id and self.path(node) == path, "wrong_node")
        db.execute("ATTACH DATABASE ? AS control", (_rw(self.journal),))
        for schema in ("main", "control"):
            _require(db.execute(f"PRAGMA {schema}.journal_mode").fetchone()[0] == "delete")
            db.execute(f"PRAGMA {schema}.synchronous=FULL")

    def check(self, db, epoch, device):
        owner = db.execute("""SELECT tip FROM control.owner, membership m, metadata d
            WHERE owner.cluster_id=m.cluster_id AND owner.node=m.node AND owner.epoch=d.epoch
            AND owner.epoch=? AND frozen=0""", (epoch,)).fetchone()
        _require(owner, "primary_unavailable")
        if db.execute("SELECT 1 FROM control.disabled WHERE device=?", (device,)).fetchone():
            raise LedgerError(401, "credential_required")
        self._compare(db, owner[0])

    @staticmethod
    def _compare(db, tip):
        _require(db.execute("SELECT count(*) FROM events").fetchone()[0] == tip)
        _require(db.execute("SELECT count(*) FROM control.log").fetchone()[0] == tip)
        for local, journal in (("events", "log"), ("device_state", "devices")):
            for left, right in ((local, "control." + journal), ("control." + journal, local)):
                _require(not db.execute(f"SELECT * FROM {left} EXCEPT SELECT * FROM {right} LIMIT 1").fetchone())
        _require(not db.execute("""SELECT subject,seq FROM control.withdrawals EXCEPT
            SELECT subject,seq FROM events WHERE op='revoke'""").fetchone())
        _require(not db.execute("""SELECT subject,seq FROM events WHERE op='revoke' EXCEPT
            SELECT subject,seq FROM control.withdrawals""").fetchone())
        heads = {r[0]: tuple(r[1:]) for r in db.execute("SELECT * FROM subjects")}
        expected = {r[0]: tuple(r[1:]) for r in db.execute("""
            SELECT subject,revision,op='revoke' FROM events
            WHERE seq IN (SELECT max(seq) FROM events GROUP BY subject)""")}
        _require(heads == expected)

    @staticmethod
    def record(db):
        # Called under the same BEGIN IMMEDIATE as the data mutation. Only the
        # new event and changes to delivery state need to cross to the journal.
        tip = db.execute("SELECT tip FROM control.owner").fetchone()[0]
        row = db.execute("SELECT * FROM events WHERE seq>?", (tip,)).fetchone()
        if row:
            _require(row["seq"] == tip + 1)
            if row["op"] == "revoke":
                db.execute("INSERT INTO control.withdrawals VALUES(?,?)", (row["subject"], row["seq"]))
                db.execute("UPDATE control.log SET day_offset=NULL,phase=NULL WHERE subject=?", (row["subject"],))
            db.execute("INSERT INTO control.log SELECT * FROM events WHERE seq=?", (row["seq"],))
            db.execute("UPDATE control.owner SET tip=?", (row["seq"],))
        db.execute("DELETE FROM control.devices")
        db.execute("INSERT INTO control.devices SELECT * FROM device_state")

    @contextmanager
    def _operator(self):
        with closing(sqlite3.connect(_rw(self.journal), uri=True, timeout=2)) as db:
            with db:
                db.execute("BEGIN IMMEDIATE")
                _require(db.execute("SELECT cluster_id FROM owner").fetchall() == [(self.cluster_id,)])
                yield db

    def revoke(self, device):
        if device not in DEVICES:
            raise ValueError("unknown fixture")
        with self._operator() as db:
            db.execute("INSERT OR IGNORE INTO disabled VALUES(?)", (device,))

    def freeze(self, node, epoch):
        with self._operator() as db:
            changed = db.execute("""UPDATE owner SET frozen=1
                WHERE node=? AND epoch=? AND frozen=0""", (node, epoch))
            _require(changed.rowcount == 1, "wrong_primary")
            return db.execute("SELECT tip FROM owner").fetchone()[0]

    def promote(self, node, frozen_epoch):
        """Replay into the inactive node. A failed validation leaves both closed."""
        with self.open(node) as target:
            db = target.db
            db.execute("BEGIN IMMEDIATE")
            try:
                row = db.execute("""SELECT tip FROM control.owner WHERE cluster_id=?
                    AND node<>? AND epoch=? AND frozen=1""", (self.cluster_id, node, frozen_epoch)).fetchone()
                _require(row, "freeze_required")
                _require(db.execute("PRAGMA control.integrity_check").fetchone()[0] == "ok")
                self._rebuild(db, row[0])
                self._compare(db, row[0])
                epoch = uuid4().hex
                db.execute("UPDATE metadata SET epoch=?", (epoch,))
                db.execute("UPDATE control.owner SET node=?, epoch=?, frozen=0", (node, epoch))
                db.commit()
                return epoch
            except BaseException:
                db.rollback()
                raise

    @staticmethod
    def _rebuild(db, tip):
        _require(0 <= tip <= MAX_EVENTS)
        retired = dict(db.execute("SELECT subject,seq FROM control.withdrawals"))
        heads, counts, revocations = {}, dict.fromkeys(DEVICES, 0), {0}
        db.execute("DELETE FROM events")
        db.execute("DELETE FROM subjects")
        db.execute("DELETE FROM device_state")
        db.execute("INSERT INTO device_state SELECT * FROM control.devices")
        for index, row in enumerate(db.execute("SELECT * FROM control.log ORDER BY seq"), 1):
            seq, device, event, n, subject, base, rev, op, day, phase = row
            _require(seq == index and device in DEVICES and subject in SUBJECTS and _event_id(event))
            _require(n == counts[device] + 1 and rev == base + 1)
            _require(heads.get(subject, (0, False)) == (base, False))
            if op == "revoke":
                _require(base > 0 and retired.get(subject) == seq and day is None and phase is None)
                revocations.add(seq)
            else:
                _require(op == "put")
                if subject in retired:
                    _require(day is None and phase is None)
                else:
                    _require(type(day) is int and 0 <= day <= 31 and phase in PHASES)
            heads[subject] = (rev, op == "revoke")
            counts[device] = n
        _require(sum(counts.values()) == tip)
        states = db.execute("SELECT * FROM device_state").fetchall()
        _require({r[0] for r in states} == set(DEVICES))
        for device, n, ack, offered in states:
            _require(n == counts[device] and ack in revocations and offered in revocations)
            _require(not offered or offered > ack)
        db.executemany("INSERT INTO subjects VALUES(?,?,?)", [(key, *v) for key, v in heads.items()])
        db.execute("INSERT INTO events SELECT * FROM control.log")
