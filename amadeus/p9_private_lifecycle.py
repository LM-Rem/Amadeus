"""Local operator authority for the separate synthetic private device lifecycle trial."""
import argparse
from contextlib import closing, contextmanager
from hashlib import sha256
import json
from pathlib import Path
import signal
import sqlite3
import sys

from . import p9_private_editor as base
from .p9_ledger import DEVICES
from .p9_pilot import CONFIG, HEX, bounded, on_term, preferred_directory, regular
from .p9_pilot_state import _location, backup_state, init_state, open_state, rebuild_state, verify_backup


WORK_MARK = ".p9-private-lifecycle.json"
WORK_TAG = {"schema": 2, "mode": "p9-synthetic-private-device-lifecycle"}
AUTH = "device-authority.sqlite3"
DESK, PHONE = DEVICES
APP_ID = 0x50394155
LIMIT = 64 * 1024
SCHEMA = """
CREATE TABLE binding(lineage TEXT PRIMARY KEY, configured_sha256 TEXT);
CREATE TABLE transition(generation INTEGER PRIMARY KEY, operation TEXT NOT NULL, certificate_sha256 TEXT NOT NULL);
"""


def workspace(path):
    root = preferred_directory(_location(path))
    names = {p.name for p in root.iterdir()}
    expected = {WORK_MARK, "server", "state", AUTH}
    # SQLite's normal rollback journal may exist after an interrupted operation.
    if names not in (expected, expected | {AUTH + "-journal"}) or base._read(root / WORK_MARK) != WORK_TAG:
        raise ValueError("Not a private lifecycle workspace")
    preferred_directory(root / "server")
    preferred_directory(root / "state")
    return root


def _schema(db):
    return db.execute("SELECT name, type, sql FROM sqlite_master ORDER BY name").fetchall()


@contextmanager
def _authority(root, lineage):
    dest = regular(root / AUTH, LIMIT)
    if dest.stat().st_nlink != 1:
        raise ValueError("Device authority cannot be linked")
    journal = root / (AUTH + "-journal")
    if journal.exists() or journal.is_symlink():
        if regular(journal, LIMIT).stat().st_nlink != 1:
            raise ValueError("Device authority journal cannot be linked")
    with closing(sqlite3.connect(dest.as_uri() + "?mode=rw", uri=True, isolation_level=None,
                                 timeout=.3)) as db, closing(sqlite3.connect(":memory:")) as clean:
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("PRAGMA synchronous=FULL")
        clean.executescript(SCHEMA)
        if (db.execute("PRAGMA application_id").fetchone() != (APP_ID,) or
                db.execute("PRAGMA user_version").fetchone() != (1,) or
                db.execute("PRAGMA journal_mode").fetchone() != ("delete",) or
                _schema(db) != _schema(clean) or db.execute("PRAGMA quick_check").fetchall() != [("ok",)]):
            raise ValueError("Device authority unavailable")
        fields = db.execute("SELECT lineage, configured_sha256 FROM binding LIMIT 2").fetchall()
        if len(fields) != 1 or fields[0][0] != lineage:
            raise ValueError("Device authority belongs to another ledger")
        conf = fields[0][1]
        events = db.execute("SELECT generation,operation,certificate_sha256 FROM transition ORDER BY generation LIMIT 3").fetchall()
        if conf is None:
            if events:
                raise ValueError("Unexpected initial device authority")
        elif (type(conf) is not str or not HEX.fullmatch(conf) or len(events) not in (1, 2) or
              type(events[0][2]) is not str or not HEX.fullmatch(events[0][2]) or
              events[0][:2] != (1, "approve") or (len(events) == 2 and events[1] != (2, "revoke", events[0][2]))):
            raise ValueError("Invalid device authority generation")
        yield db, conf, events


def init(path):
    root = _location(path)
    preferred_directory(root.parent)
    root.mkdir(mode=0o700, exist_ok=True)
    preferred_directory(root)
    if any(root.iterdir()):
        raise ValueError("Private lifecycle workspace must be new")
    (root / "server").mkdir(mode=0o700)
    init_state(root / "state")
    with (root / AUTH).open("xb"):
        pass
    with open_state(root / "state") as ledger, closing(sqlite3.connect(root / AUTH)) as db:
        db.execute("PRAGMA synchronous=FULL")
        db.execute(f"PRAGMA application_id={APP_ID}")
        db.execute("PRAGMA user_version=1")
        db.executescript(SCHEMA)
        db.execute("INSERT INTO binding VALUES (?, NULL)", (ledger.epoch,))
        db.commit()
    base._write(root / WORK_MARK, WORK_TAG)


def _config_sha(root):
    file = root / "server" / "private.json"
    return sha256(bounded(regular(file, CONFIG), CONFIG)).hexdigest()


def configure(root, args):
    with open_state(root / "state") as ledger, _authority(root, ledger.epoch) as (db, saved, _):
        if saved is not None:
            raise ValueError("An existing authority cannot be reprovisioned")
        base.make_config(root, args.address, args.port, args.desktop_ip, args.editor_ip,
                         args.desktop_cert, args.editor_cert)
        _, _, pins, _, _ = base._provision(root)
        db.execute("BEGIN IMMEDIATE")
        db.execute("UPDATE binding SET configured_sha256=?", (_config_sha(root),))
        db.execute("INSERT INTO transition VALUES (1, 'approve', ?)", (pins[PHONE],))
        db.commit()


@contextmanager
def _verified(root, ledger):
    with _authority(root, ledger.epoch) as (db, saved, history):
        if saved is None or saved != _config_sha(root):
            raise ValueError("The expected original TLS policy is unavailable")
        address, port, pins, peers, tls = base._provision(root)
        if not history or history[0][2] != pins[PHONE]:
            raise ValueError("The mobile certificate binding has changed")
        yield db, address, port, pins, peers, tls, history


def device_status(history):
    return {"authority_generation": history[-1][0], "phone": ("active" if len(history) == 1 else "revoked"),
            "phone_certificate_sha256": history[0][2], "desktop": "retained"}


def revoke(root, confirmed):
    if not HEX.fullmatch(confirmed):
        raise ValueError("Enter the full current mobile certificate digest")
    # The same single-writer lease is held for the entire service lifetime.
    with open_state(root / "state") as ledger, _verified(root, ledger) as values:
        db, _, _, pins, _, _, history = values
        if confirmed != pins[PHONE]:
            raise ValueError("The reviewed mobile identity differs")
        repeated = len(history) == 2
        if not repeated:
            db.execute("BEGIN IMMEDIATE")
            db.execute("INSERT INTO transition VALUES (2, 'revoke', ?)", (confirmed,))
            db.commit()
            history.append((2, "revoke", confirmed))
        return {**device_status(history), "repeated": repeated, "network_checked": False}


def serve(root):
    with open_state(root / "state") as ledger, _verified(root, ledger) as values:
        _, address, port, pins, peers, tls, history = values
        allowed = {DESK, PHONE} if len(history) == 1 else {DESK}
        with base.PrivateHTTP((address, port), base.PrivateHandler) as server:
            server.context = tls
            server.client_pins = {device: pins[device] for device in allowed}
            server.peer_by_role = {device: peers[device] for device in allowed}
            server.allowed_peers = frozenset(server.peer_by_role.values())
            server.checked_devices = set()
            server.pairing = None
            server.recoverable = True
            server.ledger = ledger
            server.lineage = ledger.epoch
            print(json.dumps({"ready": "private-tls-lifecycle-fixture", "host": address, "port": port,
                              "mode": base.MODE, "scope": base.SCOPE, "production_ready": False,
                              "phone": device_status(history)["phone"]}), flush=True)
            server.serve_forever(poll_interval=.14)


def main(argv=None, *, implementation=None):
    operations = implementation or sys.modules[__name__]
    actions = ("init", "make-config", "device-status", "revoke-phone", "preflight", "serve",
               "export-profile", "backup", "verify-backup", "rebuild")
    if implementation is not None:
        actions += ("rotate-phone",)
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    for name in actions:
        cmd = sub.add_parser(name)
        cmd.add_argument("--workspace", type=Path, required=True)
        if name == "make-config":
            for value in ("address", "desktop-ip", "editor-ip"):
                cmd.add_argument("--" + value, required=True)
            cmd.add_argument("--port", type=int, required=True)
            for value in ("desktop-cert", "editor-cert"):
                cmd.add_argument("--" + value, type=Path, required=True)
            if implementation is not None:
                cmd.add_argument("--openssl", type=Path)
        if name == "rotate-phone":
            cmd.add_argument("--openssl", type=Path)
            cmd.add_argument("--editor-cert", type=Path, required=True)
            cmd.add_argument("--editor-ip", required=True)
            cmd.add_argument("--confirm-certificate-sha256", required=True)
            cmd.add_argument("--confirm-revoked-generation", type=int, required=True)
        if name == "revoke-phone":
            cmd.add_argument("--confirm-certificate-sha256", required=True)
        if name == "serve":
            cmd.add_argument("--enable-private-fixture", action="store_true")
        if name == "export-profile":
            cmd.add_argument("--server-ca", type=Path, required=True)
        if name in ("export-profile", "backup", "rebuild"):
            cmd.add_argument("--output", type=Path, required=True)
        if name in ("rebuild", "verify-backup"):
            cmd.add_argument("--backup", type=Path, required=True)
    args = parser.parse_args(argv)
    result = {"production_ready": False, "mode": base.MODE, "device_lifecycle": True}
    try:
        if args.action == "init":
            operations.init(args.workspace)
            result["initialized"] = True
        elif args.action == "serve" and not args.enable_private_fixture:
            raise ValueError("Explicit synthetic trial consent is required")
        else:
            root = operations.workspace(args.workspace)
            state = root / "state"
            if args.action == "make-config":
                operations.configure(root, args)
                result["created_config"] = True
            elif args.action == "revoke-phone":
                result.update(operations.revoke(root, args.confirm_certificate_sha256))
            elif args.action == "rotate-phone":
                result.update(operations.rotate(root, args))
            elif args.action == "serve":
                old = signal.signal(signal.SIGTERM, on_term)
                try:
                    operations.serve(root)
                except KeyboardInterrupt:
                    result["stopped"] = True
                finally:
                    signal.signal(signal.SIGTERM, old)
            else:
                with open_state(state) as ledger, operations._verified(root, ledger) as values:
                    _, address, port, _, _, _, history = values
                    if args.action == "export-profile":
                        output = base._destination(root, args.output, file=True)
                        base._write(output, {"schema": 1, "mode": base.PROFILE_MODE, "server_name": base.NAME,
                                            "address": address, "port": port, "lineage": ledger.epoch,
                                            "ca_sha256": base._ca_fingerprint(args.server_ca)})
                        result["exported_profile"] = True
                    elif args.action in ("device-status", "preflight"):
                        result.update(operations.device_status(history), network_checked=False, state_checked=True)
                        if args.action == "preflight":
                            result["preflight"] = "passed"
                # These operations acquire their own state lease and never consume or expose device authority.
                if args.action == "backup":
                    result["backup"] = backup_state(state, base._destination(root, args.output))
                elif args.action == "verify-backup":
                    result["backup"] = verify_backup(state, args.backup)
                elif args.action == "rebuild":
                    result["rebuild"] = rebuild_state(state, args.backup, base._destination(root, args.output))
        print(json.dumps(result, ensure_ascii=True), flush=True)
        return 0
    except (OSError, RuntimeError, ValueError, RecursionError, sqlite3.Error):
        print('{"error":"private_lifecycle_refused","production_ready":false}', flush=True)
        return 3


if __name__ == "__main__":
    raise SystemExit(main())
