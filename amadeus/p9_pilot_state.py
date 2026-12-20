"""Synthetic TLS pilot workspace and offline copy drill (never promotes recovery)."""
from contextlib import closing, contextmanager
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import sqlite3

from .p9_ledger import APP_ID, DB_NAME, DEVICES, MAX_EVENTS, SCHEMA, SCHEMA_VERSION, SUBJECTS, PHASES, Ledger, LedgerError, _event_id
from .p9_workspace import WorkspaceError, _plain, _root

MARK=".amadeus-p9-tls-pilot.json"
LEASE="p9-tls-writer.sqlite3"
BACKUP=".amadeus-p9-tls-snapshot.json"
RECOVERY=".amadeus-p9-tls-recovery-inspection.json"
MAX_DB=16*1024*1024
TABLES=(("metadata","epoch"),("device_state","device"),("subjects","subject"),("events","seq"))


def _location(any_path):
    root=_root(any_path)
    for key in ("APPDATA","LOCALAPPDATA"):
        if os.environ.get(key):
            forbidden=Path(os.environ[key]).absolute()/"Amadeus"
            if root==forbidden or root.is_relative_to(forbidden):
                raise WorkspaceError("Ordinary Amadeus profiles are not a pilot state.")
    return root


def _files(root, expected, *, writable=False):
    if not _plain(root,directory=True):
        raise WorkspaceError("Pilot directory does not exist.")
    names={item.name for item in root.iterdir()}
    # A rollback journal may accompany a live writer. Never accept WAL or nested files.
    allowed=expected|({DB_NAME+"-journal",LEASE+"-journal"} if writable else set())
    if not expected<=names<=allowed:
        raise WorkspaceError("Unknown or missing pilot files; nothing imported.")
    for name in names:
        path=root/name
        if not _plain(path,directory=False) or path.lstat().st_nlink!=1:
            raise WorkspaceError("Pilot files may not be links.")
    return names


def _prepare(root):
    root.mkdir(exist_ok=True)
    _location(root)
    if any(root.iterdir()):
        raise WorkspaceError("Destination must be new or empty.")


def _write(path,value):
    with path.open("xb") as stream:
        stream.write(json.dumps(value,separators=(",",":"),sort_keys=True).encode("ascii"))
        stream.flush()
        os.fsync(stream.fileno())


def _read(path):
    with path.open("rb") as stream:
        raw=stream.read(1025)
    if len(raw)>1024:
        raise WorkspaceError("Invalid fixture marker.")
    try:
        obj=json.loads(raw)
        if not isinstance(obj,dict) or raw!=json.dumps(obj,separators=(",",":"),sort_keys=True).encode("ascii"):
            raise ValueError
        return obj
    except (ValueError,UnicodeError,TypeError):
        raise WorkspaceError("Invalid fixture marker.") from None


def _schema(db):
    return db.execute("SELECT type,name,sql FROM sqlite_master ORDER BY name").fetchall()


def _validated(db):
    if (db.execute("PRAGMA application_id").fetchone()!=(APP_ID,)
            or db.execute("PRAGMA user_version").fetchone()!=(SCHEMA_VERSION,)):
        raise WorkspaceError("Not a synthetic P9 database.")
    with closing(sqlite3.connect(":memory:")) as expected:
        expected.executescript(SCHEMA)
        if _schema(db)!=_schema(expected):
            raise WorkspaceError("Unexpected pilot schema.")
    if db.execute("PRAGMA quick_check").fetchall()!=[("ok",)] or db.execute("PRAGMA foreign_key_check").fetchone():
        raise WorkspaceError("Damaged pilot database.")
    tables=[]
    for table,key in TABLES:
        rows=db.execute(f"SELECT * FROM {table} ORDER BY {key} LIMIT ?",(MAX_EVENTS+1,)).fetchall()
        if len(rows)>MAX_EVENTS:
            raise WorkspaceError("Pilot ledger exceeds limit.")
        tables.append(rows)
    meta,devices,subjects,events=tables
    if (len(meta)!=1 or not isinstance(meta[0][0],str) or not re.fullmatch(r"[0-9a-f]{32}",meta[0][0])
            or {row[0] for row in devices}!=set(DEVICES)):
        raise WorkspaceError("Invalid pilot identity.")
    counter=lambda value: type(value) is int and 0<=value<=MAX_EVENTS
    if (any(not all(counter(value) for value in row[1:]) for row in devices)
            or any(key not in SUBJECTS or not counter(revision) or type(retired) is not int or retired not in (0,1)
                   for key,revision,retired in subjects)):
        raise WorkspaceError("Invalid fixture scope or revision.")
    retired_subjects={row[0] for row in subjects if row[2]}
    for seq,device,event_id,client_seq,key,expected,rev,op,day,phase in events:
        if (not all(map(counter,(seq,client_seq,expected,rev))) or not _event_id(event_id)
                or device not in DEVICES or key not in SUBJECTS or op not in ("put","revoke")):
            raise WorkspaceError("Invalid synthetic event.")
        erased=day is None and phase is None and key in retired_subjects
        if (op=="revoke" and (day is not None or phase is not None)) or (
                op=="put" and not erased and (type(day) is not int or not 0<=day<=31 or phase not in PHASES)):
            raise WorkspaceError("Unexpected pilot payload.")
    encoded=json.dumps(tables,separators=(",",":"),ensure_ascii=True,allow_nan=False)
    return {"epoch":meta[0][0],"state_sha256":sha256(encoded.encode("ascii")).hexdigest(),
            "events":len(events),"retired":sum(row[2]==1 for row in subjects)}


def _describe(path):
    if path.stat().st_size>MAX_DB:
        raise WorkspaceError("Pilot database exceeds size bound.")
    with closing(sqlite3.connect(path.as_uri()+"?mode=ro",uri=True,timeout=.2)) as db:
        db.execute("PRAGMA trusted_schema=OFF")
        return _validated(db)


@contextmanager
def _lease(root):
    names={MARK,LEASE,DB_NAME}
    _files(root,names,writable=True)
    with closing(sqlite3.connect((root/LEASE).as_uri()+"?mode=rw",uri=True,
                                 isolation_level=None,timeout=.2)) as owner:
        try:
            owner.execute("BEGIN IMMEDIATE")
        except sqlite3.Error:
            raise WorkspaceError("Pilot state is in use or its lease is damaged.") from None
        try:
            _files(root,names,writable=True)
            yield
        finally:
            owner.rollback()


def init_state(root):
    root=_location(root)
    _prepare(root)
    with (root/LEASE).open("xb"):
        pass
    with Ledger(root/DB_NAME) as ledger:
        epoch=ledger.epoch
        ledger.db.execute("PRAGMA synchronous=FULL")
    _write(root/MARK,{"mode":"p9-tls-pilot","schema":1,"epoch":epoch})


def _inspect_authority(root):
    marker=_read(root/MARK)
    if marker.get("mode")!="p9-tls-pilot" or marker.get("schema")!=1:
        raise WorkspaceError("Pilot epoch or marker mismatch.")
    state=_describe(root/DB_NAME)
    if marker!={"mode":"p9-tls-pilot","schema":1,"epoch":state["epoch"]}:
        raise WorkspaceError("Pilot epoch or marker mismatch.")
    return state


@contextmanager
def open_state(root):
    root=_location(root)
    entered=False
    try:
        with _lease(root):
            _inspect_authority(root)
            with Ledger(root/DB_NAME,require_existing=True) as ledger:
                entered=True
                yield ledger
    except (OSError,sqlite3.Error,LedgerError,ValueError) as exc:
        if entered:
            raise
        raise WorkspaceError("Cannot validate or open synthetic pilot state.") from exc


def _separate(a,b):
    if a==b or a.is_relative_to(b) or b.is_relative_to(a):
        raise WorkspaceError("Authority, snapshots, and recovery must be separate.")


def _copy_sqlite(src,dst):
    with dst.open("xb"):
        pass
    with closing(sqlite3.connect(src.as_uri()+"?mode=ro",uri=True,timeout=.2)) as source:
        with closing(sqlite3.connect(dst.as_uri()+"?mode=rw",uri=True,timeout=.2)) as target:
            target.execute("PRAGMA synchronous=FULL")
            source.backup(target)


def backup_state(root,destination):
    root,destination=map(_location,(root,destination))
    _separate(root,destination)
    with _lease(root):
        state=_inspect_authority(root)
        _prepare(destination)
        _copy_sqlite(root/DB_NAME,destination/DB_NAME)
        if _describe(destination/DB_NAME)!=state:
            raise WorkspaceError("Backup did not capture the verified state.")
        _write(destination/BACKUP,{"schema":1,"mode":"offline-p9-pilot-backup",**state})
        return state


def _verify(root,backup):
    _files(backup,{BACKUP,DB_NAME})
    marker=_read(backup/BACKUP)
    if marker.get("mode")!="offline-p9-pilot-backup" or marker.get("schema")!=1:
        raise WorkspaceError("Invalid offline snapshot marker.")
    state=_describe(backup/DB_NAME)
    if marker!={"schema":1,"mode":"offline-p9-pilot-backup",**state}:
        raise WorkspaceError("Backup marker and archive disagree.")
    if _inspect_authority(root)!=state:
        raise WorkspaceError("Backup is stale or has a different authority; no recovery copy made.")
    return state


def verify_backup(root,backup_directory):
    root,backup=map(_location,(root,backup_directory))
    _separate(root,backup)
    with _lease(root):
        return _verify(root,backup)


def rebuild_state(root,backup_directory,destination):
    root,backup,destination=map(_location,(root,backup_directory,destination))
    _separate(root,backup)
    _separate(root,destination)
    _separate(backup,destination)
    with _lease(root):
        state=_verify(root,backup)
        _prepare(destination)
        _copy_sqlite(backup/DB_NAME,destination/DB_NAME)
        if _describe(destination/DB_NAME)!=state:
            raise WorkspaceError("Recovery inspection did not match verified archive.")
        _write(destination/RECOVERY,{"schema":1,"mode":"inspection-only-never-active",**state})
        return {**state,"inspection_only":True}

