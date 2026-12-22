"""AMF1 stopped-state maintenance. No live restore, no credential reads, no network."""
import argparse
import contextlib
import fcntl
import json
import os
from pathlib import Path
import secrets
import shutil
import sqlite3
import sys
import zipfile

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
from ops79 import ops
from tools import daily_bundle85
import cost_floor88 as cost

FORMAT="amadeus-private-stopped88-v1"
LEGACY_FORMAT="amadeus-unified60-offline-v1"
BUSINESS_FILES=("cloud.db","cloud.db.sync.sqlite3","budget.sqlite3")
ops.bundle=daily_bundle85
need=ops.need


def snapshot(folder):
    return {"business79":ops.snapshot(folder),"costs":cost.capture(folder)}


def compare(old,now,*,permit_new=False):
    need(type(old) is dict and set(old)=={"business79","costs"} and type(old["costs"]) is dict
         and set(old["costs"])<={cost.STRICT,cost.SOFT},"unknown_floor")
    ops.compare_previous(old["business79"],now["business79"])
    cost.compare(old["costs"],now["costs"],permit_new=permit_new)


def current(f,now,*,permit_new=False):
    need(type(f) is dict and set(f)=={"format","id","state"} and f["format"]==FORMAT and
         type(f["id"]) is str and ops.re.fullmatch("[a-f0-9]{32}",f["id"]),"first_or_migrated_backup_required")
    compare(f["state"],now,permit_new=permit_new)


@contextlib.contextmanager
def state_lock(state):
    # Also exclude a service started directly through the product factory (without service88).
    fd=os.open(state,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    try:
        try: fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError: raise ValueError("stop_service_before_maintenance") from None
        yield
    finally:os.close(fd)


def copy_files(source,dest,view):
    for name in (*BUSINESS_FILES,*view["costs"]):
        p=source/name
        before=ops.gate._file(p);ops.gate._quiet(p)
        with p.open("rb") as src,(dest/name).open("xb") as out:
            shutil.copyfileobj(src,out);os.fchmod(out.fileno(),0o600);out.flush();os.fsync(out.fileno())
        ops.gate._unchanged(p,before,sqlite=True)
    fd=os.open(dest,os.O_RDONLY|os.O_DIRECTORY)
    try:os.fsync(fd)
    finally:os.close(fd)


def checkpoint_file(folder):
    p=folder/"latest.json"
    st=p.lstat()
    need(ops.stat.S_ISREG(st.st_mode) and st.st_uid==os.geteuid() and st.st_nlink==1 and
         ops.stat.S_IMODE(st.st_mode)==0o600,"private_existing_anchor_required")
    return p


def backup(app,state,copies,anchors):
    with ops.lock(app),state_lock(state):
        ops.owner_dir(copies);ops.owner_dir(anchors)
        need(not os.path.lexists(state/"INSPECTION_ONLY"),"inspection_copy_cannot_be_trusted_source")
        now=snapshot(state);latest=checkpoint_file(anchors);old=ops.read_json(latest)
        if old==ops.EMPTY_FLOOR:
            need(not any(copies.iterdir()),"cannot_reinitialise_archive_floor")
        elif type(old) is dict and set(old)=={"id","state"}:
            # Only a valid #79 operator checkpoint and its matching retained archive may migrate.
            need(type(old["id"]) is str and ops.re.fullmatch("[a-f0-9]{32}",old["id"]) and
                 old["state"].get("format")==LEGACY_FORMAT,"unknown_legacy_floor")
            archived=copies/old["id"]
            ops.base._parents(archived/"member")
            need(ops.snapshot(archived)==old["state"],"legacy_archive_not_verified")
            ops.compare_previous(old["state"],now["business79"])
        else: current(old,now,permit_new=True)
        key=secrets.token_hex(16);dest=copies/key
        dest.mkdir(mode=0o700);copy_files(state,dest,now)
        need(snapshot(dest)==now and snapshot(state)==now,"stopped_source_changed")
        # fsync entry in the parent before publishing the independently held floor.
        fd=os.open(copies,os.O_RDONLY|os.O_DIRECTORY)
        try:os.fsync(fd)
        finally:os.close(fd)
        ops.publish_json(latest,{"format":FORMAT,"id":key,"state":now},0o600)
        return key


def inspect(copies,anchors,key,target=None):
    need(type(key) is str and ops.re.fullmatch("[a-f0-9]{32}",key),"invalid_copy_id")
    saved=ops.read_json(checkpoint_file(anchors))
    need(type(saved) is dict and saved.get("format")==FORMAT and saved.get("id")==key,"not_latest_88_copy")
    source=copies/key;ops.base._parents(source/"member")
    view=snapshot(source)
    need(saved["state"]==view and {p.name for p in source.iterdir()}==set(BUSINESS_FILES)|set(view["costs"]),"not_exact_verified_archive")
    if target is not None:
        ops.base._parents(target)
        target.mkdir(mode=0o700)
        (target/"INSPECTION_ONLY").touch(mode=0o600,exist_ok=False)
        copy_files(source,target,view)
        need(snapshot(target)==view,"inspection_copy_changed")
    need(ops.read_json(checkpoint_file(anchors))==saved,"checkpoint_changed_during_inspection")
    return {"status":"verified_inspection_only","id":key}


def main():
    p=argparse.ArgumentParser(description="Offline AMF1 switch/backup/inspection; never starts or restores a service")
    p.add_argument("--sandbox-root",type=Path);sub=p.add_subparsers(dest="cmd",required=True)
    q=sub.add_parser("stage");q.add_argument("--bundle",type=Path,required=True);q.add_argument("--sha",required=True)
    for n in ("activate","rollback"):
        q=sub.add_parser(n);q.add_argument("--sha",required=True);q.add_argument("--expect",required=True)
    sub.add_parser("backup")
    q=sub.add_parser("inspect");q.add_argument("--id",required=True);q.add_argument("--into",type=Path)
    a=p.parse_args();app,state,copies,anchors=ops.APP,ops.STATE,ops.BACKUPS,ops.ANCHORS
    if a.sandbox_root:
        need(os.geteuid()!=0 and a.sandbox_root.is_absolute(),"unprivileged_sandbox_required")
        ops.owner_dir(a.sandbox_root)
        app,state,copies,anchors=(a.sandbox_root/n for n in ("app","state","backups","anchors"))
    else: need(os.geteuid()==0 and HERE==app,"fixed_operator_path_required")
    os.umask(0o077)
    if a.cmd=="stage": ops.stage(app,a.bundle.absolute(),a.sha)
    elif a.cmd in ("activate","rollback"):
        # Only #85-compatible slots pass its full allowlist and individual content verification.
        # An old #79 verifier cannot be used to process a v88 floor.
        with state_lock(state):
            f=ops.read_json(checkpoint_file(anchors))
            if a.expect=="none":
                need(f==ops.EMPTY_FLOOR and not any(state.iterdir()),"new_slot_requires_new_empty_state")
            elif type(f) is dict and set(f)=={"id","state"}:
                need(f["state"].get("format")==LEGACY_FORMAT and not cost.capture(state),"legacy_migration_requires_known_no_cost_state")
                ops.compare_previous(f["state"],ops.snapshot(state))
            else:
                need(not os.path.lexists(state/"INSPECTION_ONLY"),"inspection_copy_cannot_be_active")
                current(f,snapshot(state))
            ops.switch(app,a.sha,a.expect,a.cmd=="rollback")
    elif a.cmd=="backup":print(json.dumps({"id":backup(app,state,copies,anchors)}))
    else:
        if a.into:
            a.into=a.into.absolute()
            need(not any(a.into.resolve().is_relative_to(d.resolve()) for d in (app,state,copies,anchors)),
                 "separate_inspection_directory_required")
        with ops.lock(app,exclusive=False):
            print(json.dumps(inspect(copies,anchors,a.id,a.into)))


if __name__=="__main__":
    try: main()
    except (OSError,ValueError,KeyError,TypeError,RuntimeError,sqlite3.Error,zipfile.BadZipFile):
        sys.exit("Daily88 maintenance refused; no live restore.")

