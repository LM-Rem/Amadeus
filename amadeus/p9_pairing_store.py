"""Durable synthetic P9 grants; assumes the enclosing workspace writer lease.

The persisted wall watermark detects observed clock regressions, not OS/file
snapshot rollback. Pending invitations and checkpoint status are process-only.
"""
from contextlib import contextmanager
from dataclasses import dataclass
from hashlib import sha256
import math
import os
from pathlib import Path
import secrets
import sqlite3
import stat
from time import monotonic, time

from .p9_ledger import DEVICES
from .p9_pairing import PairingController, PairingError, SCOPES, SESSION_SECONDS, _TOKEN

APP_ID=0x41395047
VERSION=1
SCALE=1_000_000
LIMIT=2**62
META="CREATE TABLE metadata(id INTEGER PRIMARY KEY CHECK(id=1), epoch TEXT NOT NULL, watermark INTEGER NOT NULL)"
SLOTS="CREATE TABLE slots(device TEXT PRIMARY KEY, state TEXT NOT NULL, scope TEXT, expires INTEGER, verifier BLOB)"


@dataclass
class DurableGrant:
    scope: str
    expires: int
    verifier: bytes
    checkpointed: bool = False


def _ticks(clock):
    try:
        at=clock()
        if type(at) not in (int,float) or not math.isfinite(at) or not 0 <= at < LIMIT/SCALE-SESSION_SECONDS:
            raise ValueError
        return int(at*SCALE)
    except (TypeError,ValueError,OverflowError):
        raise PairingError(503,"pairing_clock_invalid") from None


class DurablePairingController(PairingController):
    recoverable = True

    def __init__(self, path, *, epoch, create=False, clock=monotonic, wall=time):
        super().__init__(clock=clock)
        self._wall=wall
        self._db=None
        if type(epoch) is not str or not 1 <= len(epoch) <= 128 or not epoch.isascii() or not epoch.isprintable():
            raise PairingError(503,"pairing_epoch_invalid")
        path=Path(path).absolute()
        try:
            created=False
            if create:
                try:
                    fd=os.open(path,os.O_CREAT|os.O_EXCL|os.O_WRONLY|getattr(os,"O_BINARY",0),0o600)
                except FileExistsError:
                    raise PairingError(503,"pairing_store_exists") from None
                else:
                    os.close(fd)
                    created=True
            # The enclosing lease validates the workspace path. Never follow a
            # symlink or reparse point at the durable store itself.
            entry=path.lstat()
            if not stat.S_ISREG(entry.st_mode) or getattr(entry,"st_file_attributes",0)&0x400:
                raise PairingError(503,"pairing_store_unavailable")
            for suffix in ("-journal","-wal","-shm"):
                try:
                    sidecar=path.with_name(path.name+suffix).lstat()
                except FileNotFoundError:
                    continue
                if not stat.S_ISREG(sidecar.st_mode) or getattr(sidecar,"st_file_attributes",0)&0x400:
                    raise PairingError(503,"pairing_store_unavailable")
            db=self._db=sqlite3.connect(path.as_uri()+"?mode=rw",uri=True,timeout=1,
                                        check_same_thread=False,isolation_level="IMMEDIATE")
            db.execute("PRAGMA trusted_schema=OFF")
            db.execute("PRAGMA synchronous=FULL")
            if db.execute("PRAGMA journal_mode").fetchone()!=("delete",):
                raise PairingError(503,"pairing_store_invalid")
            if created:
                with db:
                    db.execute("BEGIN IMMEDIATE")
                    db.execute(f"PRAGMA application_id={APP_ID}")
                    db.execute(f"PRAGMA user_version={VERSION}")
                    db.execute(META)
                    db.execute(SLOTS)
                    db.execute("INSERT INTO metadata VALUES (1,?,?)",(epoch,_ticks(wall)))
                    db.executemany("INSERT INTO slots VALUES (?,'empty',NULL,NULL,NULL)",((d,) for d in DEVICES))
            self._validate(epoch)
            self._observe()
        except (OSError,sqlite3.Error,PairingError) as exc:
            self.close_store()
            if isinstance(exc,PairingError):
                raise
            raise PairingError(503,"pairing_store_unavailable") from None

    def _validate(self, epoch):
        db=self._db
        expected=[("table","metadata",META),("table","slots",SLOTS),("index","sqlite_autoindex_slots_1",None)]
        if (db.execute("PRAGMA application_id").fetchone()!=(APP_ID,)
                or db.execute("PRAGMA user_version").fetchone()!=(VERSION,)
                or db.execute("PRAGMA integrity_check").fetchall()!=[("ok",)]
                or db.execute("SELECT type,name,sql FROM sqlite_master ORDER BY name").fetchall()!=expected):
            raise PairingError(503,"pairing_store_invalid")
        meta=db.execute("SELECT id,epoch,watermark FROM metadata").fetchall()
        if len(meta)!=1 or meta[0][0]!=1 or type(meta[0][2]) is not int or not 0<=meta[0][2]<LIMIT:
            raise PairingError(503,"pairing_store_invalid")
        if meta[0][1]!=epoch:
            raise PairingError(503,"pairing_epoch_mismatch")
        self._watermark=meta[0][2]
        rows=db.execute("SELECT device,state,scope,expires,verifier FROM slots").fetchall()
        if len(rows)!=len(DEVICES) or {row[0] for row in rows}!=set(DEVICES):
            raise PairingError(503,"pairing_store_invalid")
        for key,state,scope,expires,verifier in rows:
            if state in ("empty","revoked") and (scope,expires,verifier)==(None,None,None):
                continue
            if (state not in ("active","revoked","expired") or scope not in SCOPES
                    or type(expires) is not int or not 0 < expires <= self._watermark+SESSION_SECONDS*SCALE):
                raise PairingError(503,"pairing_store_invalid")
            if state=="active" and type(verifier) is bytes and len(verifier)==32:
                self._grants[key]=DurableGrant(scope,expires,verifier)
            elif state=="active" or verifier is not None:
                raise PairingError(503,"pairing_store_invalid")

    def close_store(self):
        with self._lock:
            self._closed=True
            self._invites.clear()
            self._pending.clear()
            self._grants.clear()
            db,self._db=self._db,None
            if db is not None:
                db.close()

    def _commit(self, statements):
        try:
            with self._db:
                for sql,args in statements:
                    if self._db.execute(sql,args).rowcount!=1:
                        raise PairingError(503,"pairing_store_invalid")
        except (sqlite3.Error,PairingError):
            self.close_store()
            raise PairingError(503,"pairing_store_failed") from None

    def _observe(self):
        if self._closed:
            raise PairingError(410,"controller_closed")
        try:
            now=_ticks(self._wall)
            if now<self._watermark:
                raise PairingError(503,"pairing_clock_regressed")
        except PairingError:
            self.close_store()
            raise
        expired=[key for key,row in self._grants.items() if row.expires<=now]
        statements=[]
        if now!=self._watermark:
            statements.append(("UPDATE metadata SET watermark=? WHERE id=1",(now,)))
        statements.extend(("UPDATE slots SET state='expired',verifier=NULL WHERE device=?",(key,))
                          for key in expired)
        if statements:
            self._commit(statements)
        self._watermark=now
        for key in expired:
            del self._grants[key]

    def _purge(self):
        self._observe()
        now=self._clock()
        for collection in self._invites,self._pending:
            for device in tuple(collection):
                if collection[device].expires<=now:
                    del collection[device]
        return now

    def finish(self, claim):
        with self._lock:
            self._purge()
            device=self._match(self._pending,claim)
            if device is None:
                raise PairingError(401,"pairing_unavailable")
            request=self._pending[device]
            if not request.approved:
                raise PairingError(409,"approval_pending")
            token=secrets.token_urlsafe(32)
            verifier=sha256(token.encode("ascii")).digest()
            expires=self._watermark+SESSION_SECONDS*SCALE
            self._commit([("UPDATE slots SET state='active',scope=?,expires=?,verifier=? WHERE device=?",
                           (request.scope,expires,verifier,device))])
            del self._pending[device]
            self._grants[device]=DurableGrant(request.scope,expires,verifier)
            return {"token":token,"device":device,"scope":request.scope}

    def grants(self):
        with self._lock:
            self._purge()
            return tuple({"device":key,"scope":g.scope,"expires_in":(g.expires-self._watermark)//SCALE}
                         for key,g in self._grants.items())

    def revoke(self, device):
        if device not in DEVICES:
            raise PairingError(400,"invalid_device_scope")
        with self._lock:
            self._purge()
            self._commit([("UPDATE slots SET state='revoked',verifier=NULL WHERE device=?",(device,))])
            for collection in self._invites,self._pending,self._grants:
                collection.pop(device,None)

    @contextmanager
    def authorized(self, candidate, route):
        with self._lock:
            self._purge()
            if type(candidate) is not str or not _TOKEN.fullmatch(candidate):
                raise PairingError(401,"credential_required")
            digest=sha256(candidate.encode("ascii")).digest()
            device=next((key for key,g in self._grants.items() if secrets.compare_digest(g.verifier,digest)),None)
            if device is None:
                raise PairingError(401,"credential_required")
            grant=self._grants[device]
            if route=="/events" and grant.scope!="read-write":
                raise PairingError(403,"capability_required")
            if route!="/checkpoint" and not grant.checkpointed:
                raise PairingError(409,"checkpoint_required")
            yield device
            if route=="/checkpoint":
                grant.checkpointed=True

