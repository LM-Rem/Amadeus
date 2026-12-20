"""Offline lost-phone replacement for the isolated synthetic private trial."""
from contextlib import closing, contextmanager
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys

from . import p9_private_lifecycle as v2
from . import p9_private_editor as base
from .p9_pilot import HEX, certificate_id, preferred_directory, regular
from .p9_pilot_state import _location, init_state, open_state


MARK = ".p9-private-replacement.json"
TAG = {"schema": 3, "mode": "p9-synthetic-private-device-replacement"}
APP_ID = 0x50395250
MAX_GENERATION = 32
FILE = v2.AUTH
DESK, PHONE = v2.DESK, v2.PHONE
SCHEMA = """
CREATE TABLE binding(lineage TEXT PRIMARY KEY, config_sha256 TEXT, desktop_key_sha256 TEXT);
CREATE TABLE transition(generation INTEGER PRIMARY KEY, operation TEXT NOT NULL,
                        cert TEXT NOT NULL, public_key TEXT NOT NULL, peer TEXT NOT NULL);
"""


def _hex(value):
    return type(value) is str and bool(HEX.fullmatch(value))


def workspace(path):
    root = preferred_directory(_location(path))
    expected = {MARK, "server", "state", FILE}
    if ({entry.name for entry in root.iterdir()} not in (expected, expected | {FILE + "-journal"})
            or base._read(root / MARK) != TAG):
        raise ValueError("Expected the independent replacement trial")
    preferred_directory(root / "server")
    preferred_directory(root / "state")
    return root


def _sequence(rows, initial=None):
    if not 1 <= len(rows) <= MAX_GENERATION or (initial is not None and rows[0][2:] != initial):
        raise ValueError("Device authorization order differs")
    known_keys, known_certs = set(), set()
    for idx, row in enumerate(rows, 1):
        seq, operation, cert, key, peer = row
        if (seq != idx or not _hex(cert) or not _hex(key) or base.private_ip(peer) != peer
                or operation != ("approve" if idx % 2 else "revoke")):
            raise ValueError("Invalid device authorization event")
        if operation == "approve":
            if key in known_keys or cert in known_certs:
                raise ValueError("A retired phone cannot be approved again")
            known_keys.add(key)
            known_certs.add(cert)
        elif row[2:] != rows[idx - 2][2:]:
            raise ValueError("The retired identity does not match")
    return known_keys, known_certs


@contextmanager
def _state(root, ledger):
    capture = regular(root / FILE, 128 * 1024)
    journal = root / (FILE + "-journal")
    if journal.exists() or journal.is_symlink():
        regular(journal, 128 * 1024)
    with closing(sqlite3.connect(capture.as_uri() + "?mode=rw", uri=True, isolation_level=None,
                                 timeout=.3)) as db, closing(sqlite3.connect(":memory:")) as schema:
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("PRAGMA synchronous=FULL")
        schema.executescript(SCHEMA)
        if (db.execute("PRAGMA application_id").fetchone() != (APP_ID,)
                or db.execute("PRAGMA user_version").fetchone() != (1,)
                or db.execute("PRAGMA journal_mode").fetchone() != ("delete",)
                or v2._schema(db) != v2._schema(schema)
                or db.execute("PRAGMA quick_check").fetchall() != [("ok",)]):
            raise ValueError("Replacement authority unavailable")
        rows = db.execute("SELECT lineage,config_sha256,desktop_key_sha256 FROM binding LIMIT 2").fetchall()
        if len(rows) != 1 or rows[0][0] != ledger.epoch:
            raise ValueError("Device authority and ledger disagree")
        _, conf, desktop_key = rows[0]
        history = db.execute("SELECT * FROM transition ORDER BY generation LIMIT ?", (MAX_GENERATION + 1,)).fetchall()
        if conf is None:
            if desktop_key is not None or history:
                raise ValueError("Unprovisioned authority contains identity records")
        else:
            if not _hex(conf) or not _hex(desktop_key):
                raise ValueError("Invalid device settings")
            known, _ = _sequence(history)
            if desktop_key in known:
                raise ValueError("Desktop and phone must have distinct keys")
        yield db, conf, desktop_key, history


def init(path):
    root = _location(path)
    preferred_directory(root.parent)
    root.mkdir(mode=0o700, exist_ok=True)
    preferred_directory(root)
    if any(root.iterdir()):
        raise ValueError("Replacement trial requires a fresh workspace")
    (root / "server").mkdir(mode=0o700)
    init_state(root / "state")
    with (root / FILE).open("xb"):
        pass
    with open_state(root / "state") as ledger, closing(sqlite3.connect(root / FILE)) as db:
        db.execute("PRAGMA synchronous=FULL")
        db.execute(f"PRAGMA application_id={APP_ID}")
        db.execute("PRAGMA user_version=1")
        db.executescript(SCHEMA)
        db.execute("INSERT INTO binding VALUES (?, NULL, NULL)", (ledger.epoch,))
        db.commit()
    base._write(root / MARK, TAG)


def _openssl(exe, *args, data=b""):
    if exe is None:
        default = Path("D:/Code/Git/mingw64/bin/openssl.exe") if os.name == "nt" else Path("/usr/bin/openssl")
        exe = default if default.is_file() else shutil.which("openssl")
    if not exe:
        raise ValueError("A trusted local OpenSSL is required")
    from stat import S_ISREG

    path = Path(exe).absolute()
    st = path.lstat()
    if not S_ISREG(st.st_mode) or getattr(st, "st_file_attributes", 0) & 0x400:
        raise ValueError("Expected an installed OpenSSL executable")
    env = {k: v for k, v in os.environ.items() if k not in
           ("SSLKEYLOGFILE", "OPENSSL_CONF", "OPENSSL_MODULES", "SSL_CERT_FILE", "SSL_CERT_DIR")}
    try:
        call = subprocess.run([str(path), *map(str, args)], capture_output=True, input=data,
                              env=env, timeout=12)
    except subprocess.SubprocessError as exc:
        raise ValueError("OpenSSL did not complete") from exc
    if call.returncode or len(call.stdout) > 16384:
        raise ValueError("OpenSSL rejected the synthetic identity")
    return call.stdout


def _identity(root, exe, certificate):
    leaf = regular(certificate, 32768)
    fp = certificate_id(leaf)
    ca = regular(root / "server" / "client-ca.pem", 32768)
    _openssl(exe, "verify", "-purpose", "sslclient", "-verify_depth", "0", "-trusted", ca, leaf)
    public = _openssl(exe, "x509", "-pubkey", "-noout", "-in", leaf)
    der = _openssl(exe, "pkey", "-pubin", "-outform", "DER", data=public)
    if not der or fp != certificate_id(leaf):
        raise ValueError("Certificate unavailable")
    return fp, sha256(der).hexdigest()


def configure(root, args):
    with open_state(root / "state") as ledger, _state(root, ledger) as (db, saved, _, _):
        if saved is not None:
            raise ValueError("Existing device authority cannot be reprovisioned")
        desktop_pin, desktop_key = _identity(root, args.openssl, args.desktop_cert)
        phone_pin, phone_key = _identity(root, args.openssl, args.editor_cert)
        if desktop_key == phone_key:
            raise ValueError("The mobile key must be distinct")
        base.make_config(root, args.address, args.port, args.desktop_ip, args.editor_ip,
                         args.desktop_cert, args.editor_cert)
        _, _, pins, _, _ = base._provision(root)
        if pins != {DESK: desktop_pin, PHONE: phone_pin}:
            raise ValueError("The initial TLS identity changed")
        db.execute("BEGIN IMMEDIATE")
        db.execute("UPDATE binding SET config_sha256=?, desktop_key_sha256=?", (v2._config_sha(root), desktop_key))
        db.execute("INSERT INTO transition VALUES (1, 'approve', ?, ?, ?)", (phone_pin, phone_key, args.editor_ip))
        db.commit()


@contextmanager
def _verified(root, ledger):
    with _state(root, ledger) as (db, saved, _, history):
        if saved is None or saved != v2._config_sha(root):
            raise ValueError("The original TLS authority is unavailable")
        address, port, pins, peers, tls = base._provision(root)
        if history[0][2] != pins[PHONE] or history[0][4] != peers[PHONE]:
            raise ValueError("Initial mobile role no longer matches")
        if any(event[4] == peers[DESK] or event[2] == pins[DESK] for event in history):
            raise ValueError("Roles must have independent credentials and peers")
        yield db, address, port, pins, peers, tls, history


def device_status(history):
    generation, action, fingerprint, _, peer = history[-1]
    return {"authority_generation": generation, "phone": ("active" if action == "approve" else "revoked"),
            "phone_certificate_sha256": fingerprint, "phone_ip": peer, "desktop": "retained"}


def revoke(root, confirmed):
    if not _hex(confirmed):
        raise ValueError("Enter the exact mobile certificate identity")
    with open_state(root / "state") as ledger, _verified(root, ledger) as values:
        db, *_, history = values
        generation, action, pin, key, peer = history[-1]
        if confirmed != pin:
            raise ValueError("The currently selected identity was not approved")
        repeat = action == "revoke"
        if not repeat:
            if generation >= MAX_GENERATION:
                raise ValueError("This short-lived trial exceeded its lifecycle limit")
            row = (generation + 1, "revoke", pin, key, peer)
            db.execute("BEGIN IMMEDIATE")
            db.execute("INSERT INTO transition VALUES (?, ?, ?, ?, ?)", row)
            db.commit()
            history.append(row)
        return {**device_status(history), "repeated": repeat, "network_checked": False}


def rotate(root, args):
    # Rotation cannot consume the final reserved slot; device revocation must remain possible.
    if (not 2 <= args.confirm_revoked_generation <= MAX_GENERATION - 2
            or args.confirm_revoked_generation % 2 or not _hex(args.confirm_certificate_sha256)):
        raise ValueError("A held revoked generation and matched new leaf are required")
    peer = base.private_ip(args.editor_ip)
    with open_state(root / "state") as ledger, _verified(root, ledger) as values:
        db, _, _, pins, peers, _, history = values
        if peer == peers[DESK]:
            raise ValueError("The replacement must not share the desktop peer")
        pin, key = _identity(root, args.openssl, args.editor_cert)
        desk_key = db.execute("SELECT desktop_key_sha256 FROM binding").fetchone()[0]
        if pin != args.confirm_certificate_sha256 or pin == pins[DESK] or key == desk_key:
            raise ValueError("Replacement device must match the independently reviewed leaf")
        current = history[-1]
        row = (args.confirm_revoked_generation + 1, "approve", pin, key, peer)
        repeat = current == row
        if not repeat:
            if current[0] != args.confirm_revoked_generation or current[1] != "revoke":
                raise ValueError("Phone replacement requires a current explicit revocation")
            seen_keys, seen_certs = _sequence(history)
            if key in seen_keys or pin in seen_certs:
                raise ValueError("Cannot restore a previously retired mobile identity")
            db.execute("BEGIN IMMEDIATE")
            db.execute("INSERT INTO transition VALUES (?, ?, ?, ?, ?)", row)
            db.commit()
            history.append(row)
        return {**device_status(history), "repeated": repeat, "network_checked": False}


def serve(root):
    with open_state(root / "state") as ledger, _verified(root, ledger) as values:
        _, address, port, initial, peers, tls, history = values
        _, action, pin, _, peer = history[-1]
        active_pins, allowed_peers = {DESK: initial[DESK]}, {DESK: peers[DESK]}
        if action == "approve":
            active_pins[PHONE], allowed_peers[PHONE] = pin, peer
        with base.PrivateHTTP((address, port), base.PrivateHandler) as server:
            server.context = tls
            server.client_pins = active_pins
            server.peer_by_role = allowed_peers
            server.allowed_peers = frozenset(allowed_peers.values())
            server.checked_devices = set()
            server.pairing = None
            server.recoverable = True
            server.ledger = ledger
            server.lineage = ledger.epoch
            print(json.dumps({"ready": "private-tls-replacement-fixture", "host": address, "port": port,
                              "mode": base.MODE, "scope": base.SCOPE, "production_ready": False,
                              "phone": device_status(history)["phone"]}), flush=True)
            server.serve_forever(poll_interval=.14)


def main(argv=None):
    return v2.main(argv, implementation=sys.modules[__name__])


if __name__ == "__main__":
    raise SystemExit(main())
