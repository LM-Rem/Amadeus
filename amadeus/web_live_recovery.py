"""Offline AMF1 recovery (Linux, stopped service, local host only).

Vault contains CMS-encrypted business databases only. The independent witness is
invalidated on every enrolled service start; it is never reconstructed from a backup.
No attachment/settings/provider credentials, sessions, or original secrets are copied.
"""
import argparse
from contextlib import closing, contextmanager
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import stat
import subprocess
import sys
import tempfile
from uuid import uuid4

PAIR = ("cloud.db", "cloud.db.sync.sqlite3")
MARK = "recovery119.binding"
SEAL = "latest119.json"
BLOCK = "INSPECTION_ONLY"
MAX_BYTES = 128 * 1024 * 1024
HEX = re.compile(r"[0-9a-f]{64}\Z")
UUID = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}\Z")


class Refused(ValueError):
    """Safe public error code only."""


def need(ok, code):
    if not ok:
        raise Refused(code)


def _linux():
    need(sys.platform.startswith("linux") and os.geteuid() != 0, "requires_nonroot_linux")


def _path(value):
    raw = Path(value)
    need(raw.is_absolute() and ".." not in raw.parts and raw.resolve(strict=False) == raw,
         "absolute_direct_path_required")
    return raw


def _owner(p, *, directory=False, public=False):
    s = p.lstat()
    need((stat.S_ISDIR(s.st_mode) if directory else stat.S_ISREG(s.st_mode) and s.st_nlink == 1)
         and s.st_uid in ((0, os.geteuid()) if public else (os.geteuid(),))
         and s.st_mode & (0o022 if public else 0o077) == 0, "unsafe_path_permissions")
    return s


def _dir(p):
    p = _path(p)
    _owner(p, directory=True)
    return p


def _separate(*ps):
    for n, p in enumerate(ps):
        for q in ps[n+1:]:
            need(p != q and p not in q.parents and q not in p.parents, "overlapping_locations")


@contextmanager
def _lock(path):
    import fcntl
    fd = os.open(_dir(path), os.O_RDONLY | os.O_NOFOLLOW | os.O_DIRECTORY)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise Refused("live_or_busy") from None
        yield
    finally:
        os.close(fd)


def _syncdir(p):
    fd = os.open(p, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _write(path, obj):
    raw = json.dumps(obj, separators=(",", ":"), sort_keys=True, ensure_ascii=True).encode()+b"\n"
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".119-")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(raw)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
        _syncdir(path.parent)
    finally:
        Path(tmp).unlink(missing_ok=True)


def _read(path):
    need(os.path.lexists(path), "missing_binding_or_witness")
    need(0 < _owner(path).st_size <= 16384, "bad_witness")
    with path.open("rb") as f:
        raw = f.read(16385)
    try:
        out = json.loads(raw)
    except (ValueError, RecursionError):
        raise Refused("bad_witness") from None
    need(type(out) is dict, "bad_witness")
    return out


def _binding(state):
    bind = _read(state/MARK)
    need(set(bind) == {"id", "witness"} and type(bind["id"]) is str and UUID.fullmatch(bind["id"])
         and type(bind["witness"]) is str, "bad_binding")
    w = _dir(bind["witness"])
    _separate(state, w)
    return w, bind["id"]


_WATER = ("head", "received", "revision", "outfloor", "infloor", "remote", "confirmed", "withdrawals")


def _seal(w):
    seal = _read(w/SEAL)
    need(set(seal) == {"version","id","owner","phase","generation","db","files"}
         and seal["version"] == 1 and type(seal["id"]) is str and UUID.fullmatch(seal["id"])
         and type(seal["owner"]) is str and Path(seal["owner"]).is_absolute()
         and seal["phase"] in ("sealed","opened") and type(seal["generation"]) is int and seal["generation"] > 0
         and type(seal["files"]) is dict and set(seal["files"]) == set(PAIR)
         and all(type(v) is str and HEX.fullmatch(v) for v in seal["files"].values()), "bad_witness")
    db = seal["db"]
    need(type(db) is dict and set(db)=={"identity","peer","lineage",*_WATER} and
         type(db["identity"]) is str and UUID.fullmatch(db["identity"]) and
         (db["peer"] is None or type(db["peer"]) is str and UUID.fullmatch(db["peer"])) and
         all(type(db[k]) is int and db[k]>=0 for k in _WATER) and
         type(db["lineage"]) is str and HEX.fullmatch(db["lineage"]), "bad_witness")
    return seal


def _hash(path, limit):
    size = _owner(path).st_size
    need(0 < size <= limit, "file_size_out_of_range")
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def _connect(path):
    db = sqlite3.connect(path.as_uri()+"?mode=ro", uri=True, timeout=0.1)
    db.execute("PRAGMA query_only=ON")
    db.execute("PRAGMA trusted_schema=OFF")
    db.execute("PRAGMA temp_store=MEMORY")
    return db


def _one(db, sql):
    rows = db.execute(sql).fetchmany(2)
    need(len(rows) == 1, "invalid_pair")
    return rows[0]


def _lineage(db, head, recv):
    h=hashlib.sha256()
    for n,s in (("cloud",head),("pc",recv)):
        rows=db.execute("SELECT node,seq,action,id,op_id,request_hash,body_hash FROM events "
                        "WHERE node=? AND seq<=? ORDER BY seq", (n,s))
        # Stable IDs/hashes only, never chat or agenda bodies. A later deletion legitimately redacts bodies.
        for i,row in enumerate(rows,1):
            need(row[1]==i, "event_gap")
            h.update(json.dumps(row,separators=(",",":"),ensure_ascii=True).encode()+b"\n")
    return h.hexdigest()


def _pair(state, *, full=False, floor=None):
    for name in PAIR:
        path=state/name
        need(os.path.lexists(path), "business_pair_missing")
        need(0 < _owner(path).st_size, "business_pair_empty")
        for suffix in ("-wal","-shm","-journal"):
            need(not os.path.lexists(state/(name+suffix)), "sqlite_recovery_required")
    with closing(_connect(state/PAIR[0])) as db, closing(_connect(state/PAIR[1])) as ledger:
        for conn,aid,version in ((db,0x414D4631,2),(ledger,0x41575331,0)):
            need(_one(conn,"PRAGMA application_id")==(aid,) and _one(conn,"PRAGMA user_version")==(version,),
                 "wrong_business_format")
            if full:
                need(_one(conn,"PRAGMA quick_check(1)")==("ok",) and
                     conn.execute("PRAGMA foreign_key_check").fetchone() is None, "sqlite_integrity_refused")
        role,identity,head,recv,rev=_one(db,"SELECT node,identity,head,received,revision FROM replica")
        peerrole,other,peer,outfloor,infloor,remote,confirmed=_one(ledger,
            "SELECT node,identity,peer,head_floor,in_floor,remote_head,confirmed FROM sync_receipt")
        need(role==peerrole=="cloud" and identity==other and type(identity) is str and UUID.fullmatch(identity)
             and (peer is None or type(peer) is str and UUID.fullmatch(peer) and peer != identity),"wrong_pair_identity")
        nums=(head,recv,rev,outfloor,infloor,remote,confirmed)
        need(all(type(v) is int and v>=0 for v in nums) and head>=max(outfloor,confirmed)
             and recv>=infloor and (peer is not None or not (recv or remote or confirmed)), "rollback_watermark")
        if not full and floor is None:
            return {"identity":identity,"head":head,"received":recv,"revision":rev}
        counts={n:(c,lo,hi) for n,c,lo,hi in db.execute("SELECT node,count(*),min(seq),max(seq) FROM events GROUP BY node")}
        need(counts=={n:(v,1,v) for n,v in (("cloud",head),("pc",recv)) if v},"event_gap")
        need(not db.execute("SELECT 1 FROM events e LEFT JOIN tombstones t ON e.id=t.id "
                            "WHERE (e.action='delete' AND t.id IS NULL) OR "
                            "(e.action='agenda' AND ((e.body IS NULL)<>(t.id IS NOT NULL))) LIMIT 1").fetchone(),
             "withdrawal_mismatch")
        withdrawals, = _one(db,"SELECT count(*) FROM tombstones")
        snap=dict(zip(_WATER,(*nums,withdrawals)), identity=identity,peer=peer,lineage=_lineage(db,head,recv))
        if floor is not None:
            need(identity==floor["identity"] and (floor["peer"] is None or peer==floor["peer"]) and
                 all(snap[k]>=floor[k] for k in _WATER) and
                 _lineage(db,floor["head"],floor["received"])==floor["lineage"], "older_or_diverged_state")
        return snap


def _exact(state, seal):
    # Check independent sealed bytes before asking SQLite to parse a restored candidate.
    need({n:_hash(state/n,MAX_BYTES) for n in PAIR}==seal["files"],"not_latest_snapshot")
    need(_pair(state,full=True)==seal["db"],"not_latest_snapshot")


def _owner_seal(s,state,ident):
    need(s["id"]==ident and s["owner"]==str(state),"not_current_owner")


def guard_live_start(state):
    """Call *under the service's state directory flock*, before opening/creating any database.
    Existing unenrolled installations are checked but not enrolled or backed up.
    """
    _linux()
    state=_dir(state)
    need(not os.path.lexists(state/BLOCK),"inspection_only")
    _pair(state)
    if not os.path.lexists(state/MARK):
        return
    w,ident=_binding(state)
    with _lock(w):
        s=_seal(w)
        _owner_seal(s,state,ident)
        if s["phase"]=="sealed":
            _exact(state,s)
        else:
            _pair(state,full=True,floor=s["db"])
        s["phase"]="opened"
        _write(w/SEAL,s)


def diagnose(state):
    _linux()
    state=_dir(state)
    with _lock(state):
        need(not os.path.lexists(state/BLOCK),"inspection_only")
        _pair(state,full=True)
        phase="not_enrolled"
        if os.path.lexists(state/MARK):
            w,ident=_binding(state)
            with _lock(w):
                s=_seal(w)
                _owner_seal(s,state,ident)
                if s["phase"]=="sealed":
                    _exact(state,s)
                else:
                    _pair(state,full=True,floor=s["db"])
                phase=s["phase"]
    return {"status":"business_pair_ok","witness":phase,"scope":"amf1-cloud-only"}


def checkpoint(state, witness=None):
    _linux()
    state=_dir(state)
    with _lock(state):
        need(not os.path.lexists(state/BLOCK),"inspection_only")
        init=witness is not None
        if init:
            w=_dir(witness)
            _separate(state,w)
            ident=str(uuid4())
        else:
            w,ident=_binding(state)
        with _lock(w):
            if init:
                need(not os.path.lexists(state/MARK) and not any(w.iterdir()),"already_enrolled_or_nonempty_witness")
                prev=None
            else:
                prev=_seal(w)
                _owner_seal(prev,state,ident)
                if prev["phase"]=="sealed":
                    _exact(state,prev)
            snap=_pair(state,full=True,floor=None if prev is None else prev["db"])
            seal={"version":1,"id":ident,"owner":str(state),"generation":1 if not prev else prev["generation"]+1,
                  "phase":"sealed","db":snap,"files":{n:_hash(state/n,MAX_BYTES) for n in PAIR}}
            if init:
                _write(state/MARK,{"witness":str(w),"id":ident})
            _write(w/SEAL,seal)
    return {"status":"current_checkpoint","generation":seal["generation"]}


def _openssl(src,dest,cert,key=None):
    app="/usr/bin/openssl"
    need(Path(app).is_file(),"openssl_required")
    cmd=[app,"cms","-binary"]
    if key is None:
        cmd+=["-encrypt","-aes-256-gcm","-outform","DER","-recip",str(cert),
              "-keyopt","rsa_padding_mode:oaep","-keyopt","rsa_oaep_md:sha256"]
    else:
        cmd+=["-decrypt","-inform","DER","-recip",str(cert),"-inkey",str(key),"-passin","stdin"]
    # Existing CLI only; inputs are paths/streams, no password or private key in argv/env/logs.
    if key is not None:
        cmd += ["-in", str(src)]
    with src.open("rb") as inp, open(dest,"xb",opener=lambda p, flags: os.open(p,flags,0o600)) as out:
        p=subprocess.run(cmd,stdin=inp if key is None else None,input=None if key is None else b"\n",
                         stdout=out,stderr=subprocess.DEVNULL,env={"LC_ALL":"C","PATH":"/usr/bin:/bin"},
                         timeout=120,check=False)
        need(p.returncode==0,"cms_operation_failed")
        out.flush()
        os.fsync(out.fileno())


def _cred(path, *, public=False):
    p=_path(path)
    need(_owner(p,public=public).st_size<=128*1024,"credential_size")
    return p


def _target(value):
    p=_path(value)
    _dir(p.parent)
    need(not os.path.lexists(p),"new_destination_required")
    return p


def _make(state, dest, witness, cert, key, *, check_only=False):
    restoring=key is not None
    source=_dir(state)
    dest=_target(dest)
    cert=_cred(cert,public=True)
    key=_cred(key) if restoring else None
    _separate(source,dest,witness,cert,*([key] if key else []))
    with _lock(witness), _lock(source):
        s=_seal(witness)
        need(s["phase"]=="sealed","newer_uncheckpointed_run")
        if restoring:
            need({f.name for f in source.iterdir()}=={n+".cms" for n in PAIR},"not_business_backup")
            for n in PAIR:
                need(0 < _owner(source/(n+".cms")).st_size <= MAX_BYTES+1024*1024, "file_size_out_of_range")
        else:
            w,ident=_binding(source)
            need(w==witness,"wrong_witness")
            _owner_seal(s,source,ident)
            _exact(source,s)
        # Publish only a fully verified directory. A sibling staging path is private and
        # always blocked from service start until its binding selects the final destination.
        with tempfile.TemporaryDirectory(dir=dest.parent,prefix=".build119-") as temp:
            stage=Path(temp)/"data"
            stage.mkdir(mode=0o700)
            (stage/BLOCK).touch(mode=0o600)
            for n in PAIR:
                _openssl(source/(n+".cms" if restoring else n),stage/(n if restoring else n+".cms"),cert,key)
            if restoring:
                _exact(stage,s)
                if check_only:
                    return {"status":"encrypted_snapshot_verified","files":2,"generation":s["generation"]}
                _write(stage/MARK,{"witness":str(witness),"id":s["id"]})
            else:
                _exact(source,s)
            (stage/BLOCK).unlink()
            _syncdir(stage)
            # Never replace even an empty destination. Reserve the name with mkdir
            # under its owner-only parent lock, then publish by rename over OUR reservation.
            with _lock(dest.parent):
                dest.mkdir(mode=0o700)
                try:
                    os.replace(stage,dest)
                except BaseException:
                    dest.rmdir()
                    raise
                _syncdir(dest.parent)
            if restoring:
                # Until this switch, the candidate's binding refuses startup. The old
                # owner's binding now rejects it without touching that source's files.
                s["owner"]=str(dest)
                _write(witness/SEAL,s)
    return {"status":"new_owner_reauthentication_required" if restoring else "encrypted_business_backup",
            "files":2,"generation":s["generation"]}


def backup(state, dest, cert):
    _linux()
    w,_=_binding(_dir(state))
    return _make(state,dest,w,cert,None)


def restore(archive, dest, witness, cert, key):
    _linux()
    return _make(archive,dest,_dir(witness),cert,key)


def verify(archive, scratch, witness, cert, key):
    """Decrypt and validate a snapshot without transferring service ownership."""
    _linux()
    scratch=_dir(scratch)
    _separate(scratch,_dir(archive),_dir(witness),_path(cert),_path(key))
    with tempfile.TemporaryDirectory(dir=scratch,prefix=".verify119-") as td:
        return _make(archive,Path(td)/"unused",_dir(witness),cert,key,check_only=True)


def _failure(e):
    if isinstance(e,Refused):
        return str(e)
    if isinstance(e,sqlite3.Error):
        return "sqlite_unreadable"
    if isinstance(e,subprocess.TimeoutExpired):
        return "openssl_timeout"
    if isinstance(e,PermissionError):
        return "permission_denied"
    if isinstance(e,FileNotFoundError):
        return "required_path_missing"
    if isinstance(e,OSError) and e.errno==28:
        return "insufficient_disk_space"
    return "local_io_failure"


def main(argv=None):
    parser=argparse.ArgumentParser(description="Stopped, non-root Linux live business recovery; never starts services.")
    sub=parser.add_subparsers(dest="cmd",required=True)
    for name,params in (("diagnose",("state",)),("enroll",("state","witness")),("checkpoint",("state",)),
                        ("backup",("state","dest","cert")),("verify",("archive","scratch","witness","cert","key")),("restore",("archive","dest","witness","cert","key"))):
        p=sub.add_parser(name)
        for arg in params:
            p.add_argument("--"+arg,required=True)
    args=vars(parser.parse_args(argv))
    cmd=args.pop("cmd")
    try:
        result={"diagnose":diagnose,"enroll":checkpoint,"checkpoint":checkpoint,"backup":backup,"verify":verify,"restore":restore}[cmd](**args)
    except (Refused,OSError,sqlite3.Error,subprocess.SubprocessError,ValueError) as e:
        result={"status":"refused","code":_failure(e)}
        print(json.dumps(result))
        return 2
    print(json.dumps(result))
    return 0


if __name__=="__main__":
    raise SystemExit(main())

