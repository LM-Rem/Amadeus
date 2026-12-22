"""Read-only, exact-pair restore gate for explicitly supplied Web replica snapshots.

The check point is an operator trust anchor, not a signature or authorization.
No data is restored, opened to a service, repaired, enumerated or uploaded.
"""
import argparse
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import stat
import sys


FORMAT = "amadeus-web-restore-checkpoint-v1"
# Explicit file-format contract: never accept W1 or a different version implicitly.
MAIN_TYPES = {0x414D5736: {"cloud", "pc"}, 0x414D4831: {"pc"}}  # W6, isolated host candidate
MAIN_VERSION = 2
LEDGER_TYPE = 0x41575331
LEDGER_VERSION = 0
_NODES = {"cloud", "pc"}
_DIGEST = re.compile(r"[0-9a-f]{64}\Z")
_ID = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}\Z")
_INT63 = (1 << 63) - 1
_LIMIT = 16 * 1024
_CURSORS = ("head", "received", "revision", "head_floor", "in_floor", "remote_head", "confirmed")
_IDENTITY = ("main_application_id", "main_user_version", "ledger_application_id",
             "ledger_user_version", "node", "identity", "peer")
_KEYS = frozenset(("format", "withdrawal_count", "withdrawal_sha256", "main_sha256",
                   "ledger_sha256", *_CURSORS, *_IDENTITY))
_AUX = ("-journal", "-wal", "-shm")


class RestoreRefusal(ValueError):
    """Stable code only: no user paths, data, IDs, passwords or SQLite exception text."""


def _need(condition, code):
    if not condition:
        raise RestoreRefusal(code)


def _unaliased(path):
    value = Path(path).absolute()
    _need(not str(value).startswith(("\\\\", "//")), "local_file_required")
    return value


def _file(path):
    info = path.lstat()
    _need(stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and not (
        getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT), "regular_file_required")
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


def _quiet(path):
    for suffix in _AUX:
        try:
            path.with_name(path.name + suffix).lstat()
        except FileNotFoundError:
            continue
        raise RestoreRefusal("sqlite_auxiliary_present")


def _unchanged(path, before, *, sqlite=False):
    if sqlite:
        _quiet(path)
    _need(_file(path) == before, "input_changed")


def _number(value):
    return type(value) is int and 0 <= value <= _INT63


def _ident(value):
    return type(value) is str and _ID.fullmatch(value) is not None


def _digest(value):
    return type(value) is str and _DIGEST.fullmatch(value) is not None


def _fields(report):
    _need(type(report) is dict and report.keys() == _KEYS and report["format"] == FORMAT,
          "invalid_checkpoint_format")
    kind, node = report["main_application_id"], report["node"]
    _need(type(kind) is int and kind in MAIN_TYPES and type(node) is str and node in MAIN_TYPES[kind]
          and type(report["main_user_version"]) is int and report["main_user_version"] == MAIN_VERSION
          and type(report["ledger_application_id"]) is int and report["ledger_application_id"] == LEDGER_TYPE
          and type(report["ledger_user_version"]) is int and report["ledger_user_version"] == LEDGER_VERSION,
          "unsupported_replica_format")
    identity, peer = report["identity"], report["peer"]
    _need(_ident(identity) and (peer is None or _ident(peer) and peer != identity), "identity_mismatch")
    _need(all(_number(report[name]) for name in (*_CURSORS, "withdrawal_count"))
          and all(_digest(report[name]) for name in ("withdrawal_sha256", "main_sha256", "ledger_sha256")),
          "invalid_checkpoint_fields")
    _need(report["head_floor"] == report["head"] and report["in_floor"] == report["received"]
          and report["confirmed"] <= report["head"] and report["received"] <= report["remote_head"],
          "incomplete_replica_watermarks")
    if peer is None:
        _need(not (report["received"] or report["remote_head"] or report["confirmed"]),
              "identity_mismatch")


def _one(db, statement):
    records = db.execute(statement).fetchmany(2)
    _need(len(records) == 1, "incomplete_replica_metadata")
    return records[0]


def _open(path):
    db = sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True, timeout=1)
    try:
        db.execute("PRAGMA query_only=ON")
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("PRAGMA temp_store=MEMORY")
        return db
    except BaseException:
        db.close()
        raise


def _format(db):
    return (db.execute("PRAGMA application_id").fetchone()[0],
            db.execute("PRAGMA user_version").fetchone()[0])


def _file_digest(path):
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def _state(path):
    side = path.with_name(path.name + ".sync.sqlite3")
    try:
        main_before = _file(path)
        side_before = _file(side)
    except FileNotFoundError:
        raise RestoreRefusal("candidate_pair_required") from None
    _need(main_before[:2] != side_before[:2], "candidate_pair_required")
    for item in (path, side):
        _quiet(item)
    with closing(_open(path)) as db, closing(_open(side)) as ledger:
        kind, version = _format(db)
        side_kind, side_version = _format(ledger)
        _need(kind in MAIN_TYPES and version == MAIN_VERSION
              and side_kind == LEDGER_TYPE and side_version == LEDGER_VERSION,
              "unsupported_replica_format")
        # Only verify the two recognized replica formats, and never emit integrity diagnostics.
        _need(all(f.execute("PRAGMA quick_check(1)").fetchone() == ("ok",) for f in (db, ledger)),
              "sqlite_integrity_refused")
        one, identity, node, head, received, rev = _one(
            db, "SELECT one,identity,node,head,received,revision FROM replica")
        singleton, role, same_id, peer, head_floor, in_floor, remote_head, confirmed = _one(
            ledger, "SELECT singleton,node,identity,peer,head_floor,in_floor,remote_head,confirmed FROM sync_receipt")
        _need(one == singleton == 1 and type(node) is str and node in _NODES and role == node and same_id == identity,
              "identity_mismatch")
        peer_node = "pc" if node == "cloud" else "cloud"
        events = {r[0]: r[1:] for r in db.execute(
            "SELECT node,COUNT(*),MIN(seq),MAX(seq) FROM events GROUP BY node")}
        _need(all(_number(cursor) for cursor in (head, received))
              and events == {n: (s, 1, s) for n, s in ((node, head), (peer_node, received)) if s},
              "non_contiguous_replica_events")
        withdrawn = hashlib.sha256(b"amadeus-web-withdrawals-v1\n")
        count = 0
        for (record,) in db.execute("SELECT id FROM tombstones ORDER BY id COLLATE BINARY"):
            _need(_ident(record), "invalid_withdrawal_state")
            withdrawn.update(record.encode("ascii") + b"\n")
            count += 1
        _need(not db.execute("SELECT 1 FROM events AS e LEFT JOIN tombstones AS t ON e.id=t.id "
                             "WHERE (e.action='delete' AND t.id IS NULL) OR "
                             "(e.action='agenda' AND ((e.body IS NULL AND t.id IS NULL) OR "
                             "(e.body IS NOT NULL AND t.id IS NOT NULL))) LIMIT 1").fetchone(),
              "inconsistent_withdrawal_state")
    report = {
        "format": FORMAT, "main_application_id": kind, "main_user_version": version,
        "ledger_application_id": side_kind, "ledger_user_version": side_version,
        "node": node, "identity": identity, "peer": peer, "head": head, "received": received, "revision": rev,
        "head_floor": head_floor, "in_floor": in_floor, "remote_head": remote_head, "confirmed": confirmed,
        "withdrawal_count": count, "withdrawal_sha256": withdrawn.hexdigest(),
        "main_sha256": _file_digest(path), "ledger_sha256": _file_digest(side),
    }
    _unchanged(side, side_before, sqlite=True)
    _unchanged(path, main_before, sqlite=True)
    _fields(report)
    return report


def _no_duplicate(pairs):
    result = {}
    for key, value in pairs:
        _need(key not in result, "invalid_checkpoint_format")
        result[key] = value
    return result


def _load_anchor(checkpoint, db):
    _need(checkpoint is not None, "trusted_checkpoint_required")
    path = _unaliased(checkpoint)
    try:
        before = _file(path)
    except FileNotFoundError:
        raise RestoreRefusal("trusted_checkpoint_required") from None
    _need(not path.resolve().is_relative_to(db.parent.resolve()), "checkpoint_not_separate")
    _need(before[2] <= _LIMIT, "invalid_checkpoint_format")
    with path.open("rb") as handle:
        source = handle.read(_LIMIT + 1)
    _need(len(source) <= _LIMIT, "invalid_checkpoint_format")
    try:
        value = json.loads(source, object_pairs_hook=_no_duplicate)
    except (UnicodeError, json.JSONDecodeError, RecursionError, OverflowError):
        raise RestoreRefusal("invalid_checkpoint_format") from None
    _unchanged(path, before)
    _fields(value)
    return value, path, before


def record(db, *, trusted_stopped_source=False):
    _need(trusted_stopped_source is True, "trusted_stopped_source_required")
    return _state(_unaliased(db))


def check(db, checkpoint):
    path = _unaliased(db)
    anchor, anchor_path, anchor_before = _load_anchor(checkpoint, path)
    actual = _state(path)
    _unchanged(anchor_path, anchor_before)
    _need(all(actual[key] == anchor[key] for key in _IDENTITY), "checkpoint_identity_mismatch")
    _need(all(actual[key] >= anchor[key] for key in (*_CURSORS, "withdrawal_count")),
          "candidate_older_than_checkpoint")
    _need(all(actual[key] == anchor[key] for key in ("withdrawal_count", "withdrawal_sha256")),
          "known_withdrawal_state_mismatch")
    _need(actual == anchor, "candidate_not_checkpointed")
    return {"status": "verified_offline_candidate", "format": FORMAT}


def main(argv=None):
    parser = argparse.ArgumentParser(description="Offline, read-only exact-pair gate for the Web replica")
    command = parser.add_subparsers(dest="action", required=True)
    make = command.add_parser("record", help="write a checkpoint JSON to stdout from a known healthy stopped source")
    make.add_argument("--db", required=True)
    make.add_argument("--trusted-stopped-source", action="store_true")
    verify = command.add_parser("check", help="read only; no permission to start or alter a service")
    verify.add_argument("--db", required=True)
    verify.add_argument("--checkpoint")
    args = parser.parse_args(argv)
    try:
        if args.action == "record":
            result = record(args.db, trusted_stopped_source=args.trusted_stopped_source)
        else:
            result = check(args.db, args.checkpoint)
    except RestoreRefusal as err:
        print(json.dumps({"status": "refused", "reason": str(err)}, separators=(",", ":")), file=sys.stderr)
        return 2
    except (OSError, sqlite3.Error, ValueError, OverflowError):
        print('{"status":"refused","reason":"input_unreadable_or_invalid"}', file=sys.stderr)
        return 2
    print(json.dumps(result, separators=(",", ":"), sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
