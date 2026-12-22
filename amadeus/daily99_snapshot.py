"""Stopped inspection only. A fingerprint supplied independently of the snapshot is mandatory.
This is a read-only verifier, not a production upgrade, a repair, or a trust-on-first-use backup."""
import hashlib
import json
import os
from pathlib import Path
import stat
import sqlite3
from contextlib import closing

from . import web_successor_budget as money

MIN={"cloud.db","cloud.db.sync.sqlite3","budget.sqlite3","cost-soft.sqlite3",money.NAME}
EXTRA="cost-strict.sqlite3"
FORMAT="daily99-stopped-entire-state-v1"


def refuse():
    raise ValueError("daily99_unverified_stopped_state")


def _safe(p):
    if type(p) is not type(Path()) or not p.is_absolute() or p.resolve(strict=True)!=p:refuse()
    s=p.lstat()
    if getattr(s,"st_file_attributes",0)&0x400 or stat.S_ISLNK(s.st_mode):refuse()
    return s


def _folder(p):
    s=_safe(p)
    if not stat.S_ISDIR(s.st_mode) or os.name=="posix" and (s.st_uid not in (os.getuid(),0) or s.st_mode&0o077):refuse()


def _read(p,limit,*,payload=False):
    before=_safe(p)
    if (not stat.S_ISREG(before.st_mode) or before.st_nlink!=1 or not 0<before.st_size<=limit or
          os.name=="posix" and (before.st_uid not in (os.getuid(),0) or before.st_mode&0o077)):refuse()
    fd=os.open(p,os.O_RDONLY|getattr(os,"O_BINARY",0)|getattr(os,"O_NOFOLLOW",0))
    with os.fdopen(fd,"rb") as f:
        def key(v):return (v.st_dev,v.st_ino,v.st_nlink,v.st_size,v.st_mtime_ns,v.st_mode)
        if key(os.fstat(f.fileno()))!=key(before):refuse()
        got=f.read(limit+1) if payload else hashlib.file_digest(f,"sha256").hexdigest()
        if key(os.fstat(f.fileno()))!=key(before) or key(_safe(p))!=key(before):refuse()
    return got


def _canon(x):return (json.dumps(x,sort_keys=True,separators=(",",":"),ensure_ascii=True,allow_nan=False)+"\n").encode()


def _files(state,*,for_start):
    _folder(state);names={x.name for x in state.iterdir()}
    if "INSPECTION_ONLY" in names:
        s=_safe(state/"INSPECTION_ONLY")
        if for_start or not stat.S_ISREG(s.st_mode) or s.st_size or s.st_nlink!=1:refuse()
        names.remove("INSPECTION_ONLY")
    if names not in (MIN,MIN|{EXTRA}):refuse()
    return {n:_read(state/n,64*1024*1024) for n in sorted(names)}


def _business(state):
    pair=[]
    for name,aid,version,sql in (
            ("cloud.db",0x414D4631,2,"SELECT node,identity FROM replica WHERE one=1"),
            ("cloud.db.sync.sqlite3",0x41575331,0,"SELECT node,identity FROM sync_receipt WHERE singleton=1")):
        with closing(sqlite3.connect((state/name).as_uri()+"?mode=ro&immutable=1",uri=True,timeout=2)) as db:
            db.execute("PRAGMA query_only=ON");db.execute("PRAGMA trusted_schema=OFF")
            if (db.execute("PRAGMA application_id").fetchone()!=(aid,) or
                    db.execute("PRAGMA user_version").fetchone()!=(version,) or
                    db.execute("PRAGMA quick_check(1)").fetchone()!=("ok",)):refuse()
            rows=db.execute(sql).fetchall()
            if len(rows)!=1 or rows[0][0]!="cloud" or not isinstance(rows[0][1],str) or not rows[0][1]:refuse()
            pair.append(rows[0])
    if pair[0]!=pair[1]:refuse()


def _capture_stopped(state):
    # Caller is the owner of a NEW synthetic runtime or a stopped operator with its own independent lock.
    # Never obtain expected by opening an unidentified incoming archive.
    first=_files(state,for_start=True);_business(state)
    head=money.inspect_checkpoint(state/money.NAME)
    if first!=_files(state,for_start=True):refuse()
    return _canon({"format":FORMAT,"files":first,"floor":head})


def inspect(state,*,anchor,expected,for_start=False):
    if type(for_start) is not bool or type(expected) is not str or len(expected)!=64 or any(c not in "0123456789abcdef" for c in expected):refuse()
    state,anchor=Path(state).absolute(),Path(anchor).absolute()
    _folder(state);_folder(anchor.parent)
    if (state in anchor.parents or anchor.parent==state or anchor==state or
           anchor.parent in state.parents):refuse()
    raw=_read(anchor,16384,payload=True)
    if hashlib.sha256(raw).hexdigest()!=expected:refuse()
    seal=json.loads(raw)
    if type(seal) is not dict or set(seal)!={"format","files","floor"} or seal["format"]!=FORMAT or _canon(seal)!=raw:refuse()
    actual=_files(state,for_start=for_start)
    if actual!=seal["files"]:refuse()
    _business(state)
    head=money.inspect_checkpoint(state/money.NAME,floor=seal["floor"])
    if head!=seal["floor"] or actual!=_files(state,for_start=for_start):refuse()
    return {"status":"stopped-state-verified","files":len(actual),"inspectionOnly":(state/"INSPECTION_ONLY").is_file(),
            "canDeploy":False,"revision":head["revision"]}
