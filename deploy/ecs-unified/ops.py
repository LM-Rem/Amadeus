"""Offline code slots + exact three-file inspection backup. Never modifies live records."""
import argparse
from contextlib import closing, contextmanager
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import sqlite3
import stat
import sys
import tempfile
import zipfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from tools import build_web_host_candidate as base, build_web_unified as bundle, check_web_restore as gate

# Private process specialization of the read-only checker; do not relax previous formats.
gate.MAIN_TYPES = {0x414D5531: {"cloud"}}
PIN = "816106f08da15cbaebafdf31f20252f43295291e11202c1d134aa2890721f3fe"
APP = Path("/opt/amadeus-unified60")
STATE = Path("/var/lib/private/amadeus-unified60")
BACKUPS = Path("/root/amadeus-unified60-backups")
ANCHORS = Path("/root/amadeus-unified60-anchors")
EMPTY_FLOOR = {"format": "ecs60-no-checkpoint"}
FILES = ("cloud.db", "cloud.db.sync.sqlite3", "budget.sqlite3")


def need(condition, reason):
    if not condition:
        raise ValueError(reason)


def digest(text):
    need(isinstance(text, str) and re.fullmatch("[a-f0-9]{64}", text), "expected_release_digest_required")
    return text


@contextmanager
def lock(app, exclusive=True):
    path = app / "maintenance.lock"
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW), "rb") as f:
        st = os.fstat(f.fileno())
        need(stat.S_ISREG(st.st_mode) and st.st_nlink == 1, "invalid_lock")
        try:
            fcntl.flock(f, (fcntl.LOCK_EX if exclusive else fcntl.LOCK_SH) | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ValueError("stop_service_before_maintenance") from None
        yield


def publish_json(path, value, mode):
    data = base._canonical(value)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        temp = Path(f.name)
        f.write(data)
        f.flush()
        os.fchmod(f.fileno(), mode)
        os.fsync(f.fileno())
    os.replace(temp, path)
    fd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
    try: os.fsync(fd)
    finally: os.close(fd)


def read_json(path):
    return json.loads(base._read(path, base.MAX_MEMBER))


def active(app):
    cfg = read_json(app / "active.json")
    need(isinstance(cfg, dict) and set(cfg) == {"active","previous"}, "invalid_active_record")
    digest(cfg["active"])
    if cfg["previous"] is not None: digest(cfg["previous"])
    return cfg


def verify_slot(app, sha):
    root = app / "releases" / digest(sha)
    archive, tree = root / bundle.BUNDLE, root / "app"
    bundle.check(archive, expected=sha)
    # Hash the *executed* files against the verified archive and reject extra modules,
    # links and bytecode (Python runs -I -B). Archive verification alone is insufficient.
    expected = set(bundle.MEMBERS) | {bundle.MANIFEST}
    need(tree.is_dir() and not tree.is_symlink(), "release_tree_required")
    found = set()
    with zipfile.ZipFile(archive) as z:
        for path in tree.rglob("*"):
            need(not path.is_symlink(), "linked_release_member")
            if path.is_dir(): continue
            name = path.relative_to(tree).as_posix()
            need(name in expected and base._read(path, base.MAX_MEMBER) == z.read(name), "installed_release_mismatch")
            found.add(name)
    need(found == expected, "incomplete_release")
    return tree


def stage(app, source, sha):
    digest(sha)
    bundle.check(source, expected=sha)
    releases = app / "releases"
    base._parents(releases / "member")
    folder = releases / sha
    if folder.exists():
        verify_slot(app, sha)
        return
    # A partial staged slot is never selected; do not repair it automatically.
    folder.mkdir(mode=0o755)
    folder.chmod(0o755)
    archived = folder / bundle.BUNDLE
    with archived.open("xb") as target:
        target.write(base._read(source, base.MAX_ZIP))
    archived.chmod(0o644)
    bundle.check(archived, expected=sha, extract=folder / "app")
    for path in (folder / "app").rglob("*"):
        path.chmod(0o755 if path.is_dir() else 0o644)
    (folder / "app").chmod(0o755)
    verify_slot(app, sha)


def switch(app, admit, expected, undo=False):
    with lock(app):
        record = None if expected == "none" else active(app)
        if record is None:
            need(not os.path.lexists(app / "active.json") and not undo, "initial_activation_only")
        else:
            need(expected == record["active"] and admit != expected, "stale_operator_selection")
            if undo: need(record["previous"] == admit, "not_the_previous_release")
        verify_slot(app, admit)
        publish_json(app / "active.json", {"active": admit, "previous": expected if record else None}, 0o644)


def snapshot(directory):
    files = [directory / n for n in FILES]
    business = gate.record(files[0], trusted_stopped_source=True)
    p = files[2]
    before = gate._file(p); gate._quiet(p)
    with closing(gate._open(p)) as db:
        need(gate._format(db) == (0x414D4231,1) and db.execute("PRAGMA quick_check(1)").fetchone() == ("ok",),
             "invalid_budget_ledger")
        policies = db.execute("SELECT id,daily,monthly FROM policy").fetchmany(2)
        need(len(policies) == 1 and policies[0][0] == 1 and
             all(type(v) is int for v in policies[0]) and 1 <= policies[0][1] <= policies[0][2] <= 1000000,
             "invalid_budget_policy")
        rows = db.execute("SELECT day,text_calls,tts_calls FROM usage ORDER BY day").fetchall()
        need(all(type(day) is str and re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", day) and
                 type(t) is int and type(s) is int and min(t,s) >= 0 for day,t,s in rows), "invalid_budget_usage")
    sha = gate._file_digest(p); gate._unchanged(p, before, sqlite=True)
    return {"format": "amadeus-unified60-offline-v1", "business": business, "policy": list(policies[0][1:]),
            "usage": {d:[t,s] for d,t,s in rows}, "budget_sha256": sha}


def compare_previous(previous, now):
    a, b = previous["business"], now["business"]
    need(all(a[k] == b[k] for k in gate._IDENTITY) and all(a[k] <= b[k] for k in (*gate._CURSORS, "withdrawal_count")),
         "state_rollback")
    if a["withdrawal_count"] == b["withdrawal_count"]:
        need(a["withdrawal_sha256"] == b["withdrawal_sha256"], "withdrawal_changed")
    need(previous["policy"] == now["policy"] and all(day in now["usage"] and
         all(old <= new for old,new in zip(pair,now["usage"][day], strict=True))
         for day,pair in previous["usage"].items()), "budget_rollback")


def copy_files(source, dest):
    for name in FILES:
        p = source / name
        before = gate._file(p); gate._quiet(p)
        with p.open("rb") as src, (dest / name).open("xb") as out:
            shutil.copyfileobj(src, out)
            os.fchmod(out.fileno(), 0o600)
            out.flush(); os.fsync(out.fileno())
        gate._unchanged(p, before, sqlite=True)


def owner_dir(path):
    if not os.path.lexists(path):
        path.mkdir(mode=0o700)
    base._parents(path / "file")
    st = path.stat()
    need(st.st_uid == os.geteuid() and stat.S_IMODE(st.st_mode) == 0o700, "private_operator_directory_required")


def backup(app, state, copies, anchors):
    with lock(app):
        owner_dir(copies); owner_dir(anchors)
        need(not os.path.lexists(state / "INSPECTION_ONLY"), "inspection_copy_cannot_be_trusted_source")
        value = snapshot(state)
        latest = anchors / "latest.json"
        old = read_json(latest)  # Installed once during staging; never reconstruct a lost latest anchor.
        if old != EMPTY_FLOOR:
            compare_previous(old["state"], value)
        else:
            need(not any(copies.iterdir()), "cannot_reinitialise_archive_floor")
        key = secrets.token_hex(16)
        dest = copies / key
        dest.mkdir(mode=0o700)
        copy_files(state, dest)
        need(snapshot(dest) == value, "backup_changed")
        publish_json(latest, {"id": key, "state": value}, 0o600)
        return key


def inspect(copies, anchors, key, target=None):
    need(type(key) is str and re.fullmatch("[0-9a-f]{32}", key), "invalid_copy_id")
    found = read_json(anchors / "latest.json")
    need(found["id"] == key and found["state"] == snapshot(copies / key), "not_latest_verified_copy")
    if target is not None:
        base._parents(target)
        target.mkdir(mode=0o700)  # exclusive, never restores over any existing directory
        (target / "INSPECTION_ONLY").touch(exist_ok=False, mode=0o600)
        copy_files(copies / key, target)
        need(snapshot(target) == found["state"], "restored_copy_changed")
    return {"status":"verified_inspection_only", "id":key}


def main():
    p = argparse.ArgumentParser(description="Offline service maintenance: no service start, API or data replacement")
    p.add_argument("--sandbox-root", type=Path, help="unprivileged Linux rehearsal under a private directory only")
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("stage"); s.add_argument("--bundle", type=Path, required=True); s.add_argument("--sha", required=True)
    for name in ("activate","rollback"):
        s = sub.add_parser(name); s.add_argument("--sha", required=True); s.add_argument("--expect", required=True)
    sub.add_parser("backup")
    s = sub.add_parser("inspect"); s.add_argument("--id", required=True); s.add_argument("--into", type=Path)
    a = p.parse_args()
    app, state, copies, anchors = APP, STATE, BACKUPS, ANCHORS
    if a.sandbox_root:
        need(os.geteuid() != 0 and a.sandbox_root.is_absolute(), "nonroot_sandbox_required")
        owner_dir(a.sandbox_root)
        app, state, copies, anchors = (a.sandbox_root / n for n in ("app","state","backups","anchors"))
    else:
        need(os.geteuid() == 0 and HERE == APP, "installed_operator_only")
    os.umask(0o077)
    if a.cmd == "stage": stage(app, a.bundle.absolute(), a.sha)
    elif a.cmd in ("activate","rollback"): switch(app,a.sha,a.expect,a.cmd=="rollback")
    elif a.cmd == "backup": print(json.dumps({"id":backup(app,state,copies,anchors)}))
    else:
        if a.into:
            # Never rebuild inside protected operational trees.
            target = a.into.absolute()
            need(not any(target.resolve().is_relative_to(d.resolve()) for d in (app,state,copies,anchors)),
                 "separate_inspection_directory_required")
        print(json.dumps(inspect(copies,anchors,a.id,a.into.absolute() if a.into else None)))


if __name__ == "__main__":
    try: main()
    except (OSError, ValueError, TypeError, KeyError, sqlite3.Error):
        sys.exit("Maintenance refused; no activation or live-data replacement was requested on failure.")
