"""AMF1 metadata-only local cutover assessment; never initializes, migrates or starts services.

Run only on an explicitly authorized local directory; this is an observation, not a freeze.
No event body, user name, credential, raw identity, identifier digest, path or SQL error leaves.
"""
from __future__ import annotations

import argparse
from contextlib import ExitStack, contextmanager
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import sqlite3
import stat

AMF1_APP = 0x414D4631
SYNC_APP = 0x41575331
MAX_REHEARSAL_EVENTS = 2048
MAX_REHEARSAL_FILE_BYTES = 64 * 1024 * 1024
SIDECARS = ("-wal", "-shm", "-journal")
ROLES = ("pc", "cloud")
TZ = timezone(timedelta(hours=8))
EVENT_ACTIONS = ("agenda", "delete", "chat")


class Refused(Exception):
    def __init__(self, code):
        self.code = code
        super().__init__(code)


def _guard(ok, code):
    if not ok:
        raise Refused(code)


def _signature(path):
    try:
        s = path.lstat()
    except FileNotFoundError:
        raise Refused("missing") from None
    _guard(stat.S_ISREG(s.st_mode) and s.st_nlink == 1 and path.resolve() == path, "unsafe_file")
    return (s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns)


def _sidecars(path):
    return {s[1:]: Path(str(path) + s).exists() or Path(str(path) + s).is_symlink()
            for s in SIDECARS}


def _file_meta(path):
    try:
        sig = _signature(path)
        return {"present": True, "bytes": sig[2], "sidecars": _sidecars(path), "status": "present"}
    except Refused as e:
        return {"present": False, "status": e.code}
    except OSError:
        return {"present": False, "status": "unreadable"}


@contextmanager
def _read(path, app=None, schema=None):
    initial = _signature(path)
    _guard(not any(_sidecars(path).values()), "journal_sidecar_present")
    # Header bytes 18 and 19 identify rollback vs WAL. Do not open WAL databases at all:
    # even some read-only connection configurations may create/read a shared memory file.
    with path.open("rb") as f:
        header = f.read(100)
    _guard(len(header) == 100 and header[:16] == b"SQLite format 3\x00", "not_sqlite")
    _guard(header[18:20] == b"\x01\x01", "non_delete_journal")
    db = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=0.1)
    try:
        db.execute("PRAGMA query_only=ON")
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("BEGIN")
        actual_app = db.execute("PRAGMA application_id").fetchone()[0]
        actual_schema = db.execute("PRAGMA user_version").fetchone()[0]
        journal = db.execute("PRAGMA journal_mode").fetchone()[0]
        _guard(journal == "delete", "non_delete_journal")
        _guard(app is None or actual_app == app, "wrong_application")
        _guard(schema is None or actual_schema == schema, "wrong_schema")
        yield db, {"application_id": actual_app, "schema": actual_schema, "journal_mode": journal}
        _guard(_signature(path) == initial and not any(_sidecars(path).values()), "changed_during_read")
    finally:
        db.close()


def _one(db, sql, args=()):
    cur = db.execute(sql, args)
    row = cur.fetchone()
    _guard(row is not None and cur.fetchone() is None, "unexpected_metadata_rows")
    return row


def _count(db, sql, args=()):
    value, = _one(db, sql, args)
    _guard(type(value) is int and value >= 0, "invalid_metadata")
    return value


def _states(db, table, col, values):
    # All SQL identifiers and values originate from fixed code constants below.
    result = {v: _count(db, f"SELECT count(*) FROM {table} WHERE {col}=?", (v,)) for v in values}
    result["other"] = _count(db, f"SELECT count(*) FROM {table}") - sum(result.values())
    return result


def _pair(root, role):
    db_path = root / (role + ".db")
    sync_path = root / (role + ".db.sync.sqlite3")
    result = {"business": _file_meta(db_path), "sync": _file_meta(sync_path)}
    blockers = []
    try:
        with ExitStack() as stack:
            db, meta = stack.enter_context(_read(db_path, AMF1_APP, 2))
            ledger, lm = stack.enter_context(_read(sync_path, SYNC_APP))
            result["business"].update(meta)
            result["sync"].update(lm)
            # Identity values only compared inside this process; never serialized or hashed.
            dnode, did, head, received, revision = _one(db, "SELECT node,identity,head,received,revision FROM replica WHERE one=1")
            lnode, lid, bound, hfloor, ifloor, remote, confirmed, paused = _one(
                ledger, "SELECT node,identity,peer IS NOT NULL,head_floor,in_floor,remote_head,confirmed,paused FROM sync_receipt WHERE singleton=1")
            numbers = (head,received,revision,hfloor,ifloor,remote,confirmed)
            _guard(all(type(n) is int and n >= 0 for n in numbers), "invalid_watermarks")
            _guard(bound in (0,1) and paused in (0,1), "invalid_metadata")
            binding_ok = dnode == lnode == role and isinstance(did,str) and did == lid and bool(did)
            not_rollback = head >= max(hfloor, confirmed) and received >= ifloor
            settled = bool(bound) and head == hfloor == confirmed and received == ifloor == remote
            result["binding_matches_local"] = binding_ok
            result["paired"] = bool(bound)
            result["paused"] = bool(paused)
            result["watermarks"] = dict(zip(("head","received","revision","head_floor","in_floor","remote","confirmed"), numbers))
            result["local_watermarks_settled"] = settled
            result["rollback_floor_satisfied"] = not_rollback
            events = _count(db, "SELECT count(*) FROM events")
            kinds = _states(db, "events", "action", EVENT_ACTIONS)
            held = _count(db, "SELECT count(*) FROM events WHERE held<>0")
            unstable = _count(db, "SELECT count(*) FROM events WHERE unstable<>0")
            tombstones = _count(db, "SELECT count(*) FROM tombstones")
            operations = _count(db, "SELECT count(*) FROM operations")
            sequence_ok = True
            for r, top in ((role,head),("cloud" if role=="pc" else "pc",received)):
                n, lo, hi = _one(db, "SELECT count(*),min(seq),max(seq) FROM events WHERE node=?", (r,))
                sequence_ok &= n == top and (lo,hi) == ((1,top) if top else (None,None))
            sequence_ok &= events == head+received
            result["events"] = {"total":events,"kinds":kinds,"held":held,"unstable":unstable,
                                "tombstones":tombstones,"operations":operations,"sequence_counts_match":sequence_ok}
            if not binding_ok: blockers.append("local_binding_mismatch")
            if not not_rollback: blockers.append("rollback_floor_unsatisfied")
            if not settled: blockers.append("watermarks_not_settled")
            if not sequence_ok: blockers.append("sequence_metadata_gap")
            if held or unstable: blockers.append("held_or_unstable_events")
            if kinds["other"]: blockers.append("unknown_event_kind")
            if max(head,received,events)>MAX_REHEARSAL_EVENTS or operations>2*MAX_REHEARSAL_EVENTS:
                blockers.append("rehearsal_event_limit")
            if max(result["business"]["bytes"],result["sync"]["bytes"])>MAX_REHEARSAL_FILE_BYTES:
                blockers.append("rehearsal_file_limit")
        result["metadata_complete"] = True
    except Refused as e:
        blockers.append(e.code)
        result["metadata_complete"] = False
    except (OSError, sqlite3.Error, ValueError, RuntimeError):
        blockers.append("metadata_unavailable")
        result["metadata_complete"] = False
    result["blockers"] = blockers
    return result


def _sidecar(path, kind, now):
    result = _file_meta(path)
    try:
        app, schema = {
            "inbox": (0x41514931, None),
            "dialogue": (0x41515131, None),
            "proactive": (0, None),
            "daily_cloud": (0x51514231, 1),
            "proposals": (0x4D413935, 1),
        }[kind]
        with _read(path, app, schema) as (db, meta):
            result.update(meta)
            if kind == "inbox":
                result["counts"] = _states(db, "inbox", "state", ("pending","claimed","done","uncertain","expired"))
            elif kind == "dialogue":
                result["counts"] = _states(db, "receipt", "state", ("reserved","held","done"))
            elif kind == "proactive":
                result["counts"] = _states(db, "intents", "status", ("queued","approved","evaluating","reserved","sent","uncertain","cancelled","expired","denied","failed"))
                midnight = int(now.replace(hour=0,minute=0,second=0,microsecond=0).timestamp())
                result["attempted_today"] = _count(db, "SELECT count(*) FROM intents WHERE attempted>=?", (midnight,))
            elif kind == "daily_cloud":
                cap, live = _one(db, "SELECT cap,live FROM policy WHERE k=1")
                _guard(type(cap) is int and 1<=cap<=16 and live in (0,1), "invalid_metadata")
                used = _count(db,"SELECT count(*) FROM spent WHERE day=?", (now.date().isoformat(),))
                result.update(cap=cap, enabled=bool(live), used_today=used, remaining=max(0,cap-used))
            else:
                result["counts"] = _states(db,"proposals","state",("pending","approved","rejected","invalid"))
        result["status"] = "observed"
    except Refused as e:
        result["status"] = e.code
    except (OSError,sqlite3.Error,ValueError,RuntimeError):
        result["status"] = "metadata_unavailable"
    return result


def inspect_local(root, role, *, qq_root=None, proposal_path=None, now=None):
    """Return only bounded aggregate observations. Never infer migration approval or equality."""
    _guard(role in ROLES, "invalid_role")
    root = Path(root).absolute()
    _guard(root.is_dir() and root.resolve()==root, "unsafe_root")
    now = datetime.now(TZ) if now is None else now.astimezone(TZ)
    result = {"role":role,"sampled_day":now.date().isoformat(), "observation_only":True,
              "production_cutover_allowed":False, "cross_node_identity_verified":False,
              "pair":_pair(root,role)}
    if qq_root is not None:
        qp = Path(qq_root).absolute()
        _guard(role=="cloud" and qp.is_dir() and qp.resolve()==qp,"unsafe_qq_root")
        result["qq"] = {kind:_sidecar(qp/name,kind,now) for kind,name in (
            ("inbox","qq_inbox.sqlite3"),("dialogue","qq_dialogue.sqlite3"),
            ("proactive","qq_proactive.sqlite3"),("daily_cloud","qq_cloud_daily.sqlite3"))}
    if proposal_path is not None:
        result["proposals"] = _sidecar(Path(proposal_path).absolute(),"proposals",now)
    return result


def compare_observations(cloud, pc):
    """Numbers alone can disprove settled state, never prove cross-node equality."""
    left,right=cloud["pair"],pc["pair"]
    match=False
    if cloud["role"]=="cloud" and pc["role"]=="pc" and left["metadata_complete"] and right["metadata_complete"]:
        a,b=left["watermarks"],right["watermarks"]
        match=(a["head"]==b["received"] and b["head"]==a["received"] and
               a["confirmed"]==a["head"] and b["confirmed"]==b["head"])
    return {"numeric_cross_watermarks_match":match,"both_locally_unblocked":not left["blockers"] and not right["blockers"],
            "identity_and_event_equality_verified":False,"production_cutover_allowed":False}


def main(argv=None):
    p=argparse.ArgumentParser(description="Explicit metadata-only AMF1 observation. Not a migrator.")
    p.add_argument("--state",required=True)
    p.add_argument("--role",choices=ROLES,required=True)
    p.add_argument("--qq-state")
    p.add_argument("--proposal-db")
    p.add_argument("--acknowledge-metadata-only",action="store_true",required=True)
    a=p.parse_args(argv)
    try:
        report=inspect_local(a.state,a.role,qq_root=a.qq_state,proposal_path=a.proposal_db)
        print(json.dumps(report,ensure_ascii=False,sort_keys=True))
        return 0 if report["pair"]["metadata_complete"] else 2
    except (Refused,OSError,ValueError,sqlite3.Error):
        print(json.dumps({"error":"observation_refused","production_cutover_allowed":False}))
        return 2


if __name__=="__main__":
    raise SystemExit(main())
