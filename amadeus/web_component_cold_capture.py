"""Paired, offline AMF1 cold captures. Never stops services, reads credentials, or starts s5.

The operator separately closes/drains and inhibits ALL old writers, verifies private
ACLs and obtains actual authority. Neither UUIDs nor a successful capture confer
that authority. Transfer only the two small handshake files by a trusted channel;
they are consistency receipts, NOT signatures. Keep the two original cold copies
on different nodes and use separately approved, protected transfer for inspection.
"""
import argparse
from contextlib import ExitStack, closing, contextmanager
from datetime import datetime
from hashlib import sha256
import json
import multiprocessing as mp
import os
from pathlib import Path
import re
import sqlite3
import stat
import sys
from uuid import uuid4

from . import web_component_offline_migration as old
from . import web_component_migration_runbook as book
from .web_memory_preflight import inspect_local, _read, TZ

FORMAT = "amadeus-paired-cold-capture-v1"
RECEIPT = "PAIRED_COLD_CAPTURE.json"
OTHER = {"pc":"cloud", "cloud":"pc"}
QQ = {"inbox":"qq_inbox.sqlite3","dialogue":"qq_dialogue.sqlite3",
      "proactive":"qq_proactive.sqlite3","daily_cloud":"qq_cloud_daily.sqlite3"}
TIMEOUT = 900
need = old.need


def _dir(path, exists=True):
    p = Path(path)
    need(p.is_absolute() and p.resolve()==p and not any(
         x.is_symlink() or getattr(x.lstat(),"st_file_attributes",0)&0x400
         for x in (p,*p.parents) if x.exists()),"unsafe_capture_path")
    if exists: old._path(p,directory=True)
    else:
        need(not os.path.lexists(p),"new_output_required")
        old._path(p.parent,directory=True)
    return p


def _separate(*roots):
    need(all(a!=b and a not in b.parents and b not in a.parents for i,a in
             enumerate(roots) for b in roots[i+1:]),"separate_capture_roots_required")


def _paths(root, role, qq=None):
    out={role+"/business":root/(role+".db"),role+"/sync":root/(role+".db.sync.sqlite3")}
    if qq is not None: out.update({"qq/"+k:qq/v for k,v in QQ.items()})
    return out


def _sig(path):
    s=old._signature(path)
    need(100<=s[2]<=old.BYTES, "capture_size_limit")
    old._no_journal(path)
    return s


def _locker(pipe, files):
    # Dedicated process. On POSIX, closing ANY other descriptor for an inode in
    # this process can discard fcntl locks. All copying, SHA and preflight reads
    # happen in the parent, not here. Each SQLite inode must be unique.
    try:
        with ExitStack() as stack:
            for raw in files:
                p=Path(raw)
                db=stack.enter_context(closing(sqlite3.connect(
                    p.as_uri()+"?mode=rw",uri=True,timeout=0,isolation_level=None)))
                db.execute("PRAGMA trusted_schema=OFF")
                need(db.execute("PRAGMA journal_mode").fetchone()==("delete",),"unsupported_journal")
                db.execute("BEGIN IMMEDIATE")
            pipe.send("reserved")
            while pipe.poll(TIMEOUT):
                msg=pipe.recv()
                if msg=="close": break
                need(msg=="check","lock_message")
                pipe.send("reserved")
    except (ValueError,OSError,EOFError,sqlite3.Error):
        try: pipe.send("denied")
        except (OSError,EOFError): pass
    finally: pipe.close()


@contextmanager
def _reserve(files):
    sigs={p:_sig(p) for p in files}
    need(len({s[:2] for s in sigs.values()})==len(files),"distinct_old_files_required")
    for p in files:
        with p.open("rb") as f: h=f.read(100)
        need(h[:16]==b"SQLite format 3\0" and h[18:20]==b"\1\1","unsupported_journal")
    ctx=mp.get_context("spawn"); par,child=ctx.Pipe()
    proc=ctx.Process(target=_locker,args=(child,tuple(map(str,files))),daemon=True)
    try:
        proc.start();child.close()
        need(par.poll(30) and par.recv()=="reserved","old_writer_busy_or_lock_failed")
        def check():
            need(proc.is_alive(),"lost_old_writer_reservation")
            par.send("check")
            need(par.poll(10) and par.recv()=="reserved","lost_old_writer_reservation")
            need(all(_sig(p)==s for p,s in sigs.items()),"old_source_changed")
        check()
        yield check
        check()
    finally:
        try: par.send("close")
        except (OSError,EOFError): pass
        par.close();child.close()
        if proc.pid is not None:
            proc.join(4)
            if proc.is_alive(): proc.terminate();proc.join()


def _copy(a,b):
    s=_sig(a)
    with a.open("rb") as src,os.fdopen(os.open(b,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600),"wb") as dst:
        n=0; h=sha256()
        for block in iter(lambda:src.read(1024*1024),b""):
            n+=len(block);need(n<=s[2],"old_source_changed");h.update(block);dst.write(block)
        dst.flush();os.fsync(dst.fileno())
    digest=h.hexdigest()
    need(n==s[2] and _sig(a)==s and old._sha(a)==digest==old._sha(b),"copy_hash_mismatch")
    return digest


def _meta(role,state,qq):
    report=inspect_local(state,role,qq_root=qq)
    book._obs(report,role)
    need(not report["pair"]["paused"] and not report["pair"]["blockers"] and report["pair"]["local_watermarks_settled"],"old_node_not_settled")
    if role=="cloud":book._quiescent({"settled":True,"qq":book._qq(report)})
    with _read(state/(role+".db"),old.AMF1_APP,2) as (db,_):
        identity=old._uuid(db.execute("SELECT identity FROM replica WHERE one=1").fetchone()[0])
    with _read(state/(role+".db.sync.sqlite3"),old.SYNC_APP) as (db,_):
        peer=old._uuid(db.execute("SELECT peer FROM sync_receipt WHERE singleton=1").fetchone()[0])
    w=report["pair"]["watermarks"]
    return {"identity":identity,"peer":peer,"head":w["head"],"received":w["received"],"day":report["sampled_day"]}


def _ready(x):
    book._obj(x,("role","cold","freeze","nonce","identity","peer","head","received","day"))
    need(x["role"] in OTHER and len({old._uuid(x[k]) for k in ("cold","freeze","nonce","identity","peer")})==5,"bad_capture_identity")
    book._day(x["day"])
    need(all(type(x[k]) is int and 0<=x[k]<=old.LIMIT for k in ("head","received")),"bad_capture_position")
    return x


def _together(a,b):
    _ready(a);_ready(b)
    need(b["role"]==OTHER[a["role"]] and b["nonce"]!=a["nonce"] and a["cold"]==b["cold"] and a["freeze"]==b["freeze"]
         and a["day"]==b["day"] and a["identity"]==b["peer"] and a["peer"]==b["identity"] and
         a["head"]==b["received"] and a["received"]==b["head"],"pair_capture_mismatch")


def _prepare(x,role,sessions):
    book._obj(x,("role","sessions","files"));need(x["role"]==role and x["sessions"]==sessions,"stale_peer_capture")
    keys={role+"/business",role+"/sync"} | ({"qq/"+k for k in QQ} if role=="cloud" else set())
    book._obj(x["files"],keys)
    for h in x["files"].values():old._hex(h)
    return x


def _command(stream,expected):
    need(stream.readline(64)==expected+"\n","wrong_step_or_capture_aborted")


def _notice(status):
    print(json.dumps({"status":status,"service_started":False,"production_cutover_allowed":False}),flush=True)


def hold(role, state, qq_state, cold, exchange, freeze, approval, commands):
    need(role in OTHER and (qq_state is not None)==(role=="cloud"),"explicit_qq_root_required")
    old._uuid(approval);old._uuid(freeze);need(approval!=freeze,"separate_cold_approval_required")
    state=_dir(state);exchange=_dir(exchange);cold=_dir(cold,False)
    qq=_dir(qq_state) if qq_state is not None else None
    _separate(state,exchange,cold,*([qq] if qq else []))
    # A private, owner-verified exchange directory per ceremony; do not reuse stale files.
    mine=lambda suffix:exchange/(role+"."+suffix+".json")
    peer=lambda suffix:exchange/(OTHER[role]+"."+suffix+".json")
    need(not any(os.path.lexists(mine(s)) for s in ("ready","prepared")),"new_exchange_required")
    src=_paths(state,role,qq)
    with _reserve(list(src.values())) as check:
        ready=_ready({"role":role,"cold":approval,"freeze":freeze,"nonce":str(uuid4()),**_meta(role,state,qq)})
        check();old._write_new(mine("ready"),ready);_notice("waiting_for_peer_ready_then_capture")
        _command(commands,"capture")
        other=old._small_json(peer("ready"),4096);_together(ready,other);check()
        sessions={role:ready,OTHER[role]:other}
        cold.mkdir(mode=0o700)
        qdst=(cold/"qq") if qq else None
        if qdst:qdst.mkdir(mode=0o700)
        dst=_paths(cold,role,qdst)
        hashes={key:_copy(p,dst[key]) for key,p in src.items()}
        need(_meta(role,cold,qdst)=={k:ready[k] for k in ("identity","peer","head","received","day")},"cold_copy_metadata_changed")
        check()
        local={"role":role,"sessions":sessions,"files":hashes}
        old._write_new(mine("prepared"),local);_notice("waiting_for_peer_prepared_then_seal")
        _command(commands,"seal")
        remote=_prepare(old._small_json(peer("prepared"),16384),OTHER[role],sessions)
        need(ready["day"]==datetime.now(TZ).date().isoformat(),"capture_day_changed")
        check()
        need(all(old._sha(src[k])==v==old._sha(dst[k]) for k,v in hashes.items()),"old_or_copy_changed")
        receipt={"format":FORMAT,"prepared":{role:local,OTHER[role]:remote}}
        marker={"format":old.FORMAT,"purpose":"operator-approved-cold-backup","approval":approval,
                "node":role,"identity":ready["identity"],"stopped":True,
                "files":{k:hashes[role+"/"+k] for k in ("business","sync")}}
        check();old._write_new(cold/RECEIPT,receipt);old._write_new(cold/old.MARKER,marker)
    _notice("sealed_keep_all_old_services_stopped")


def verify_pair(cloud_cold,pc_cold,*,expected_approval):
    """Read immutable cold copy bytes/metadata only. Never classify old bodies."""
    approval=old._uuid(expected_approval)
    roots={"cloud":_dir(cloud_cold),"pc":_dir(pc_cold)}
    _separate(*roots.values())
    receipts=[old._small_json(d/RECEIPT,32768) for d in roots.values()]
    need(receipts[0]==receipts[1],"reciprocal_receipts_required")
    r=receipts[0];book._obj(r,("format","prepared"));need(r["format"]==FORMAT,"capture_version")
    prepared=book._obj(r["prepared"],("pc","cloud"))
    sessions=book._obj(prepared["pc"]["sessions"],("pc","cloud"))
    _together(sessions["pc"],sessions["cloud"])
    need(sessions["pc"]["cold"]==approval,"cold_approval_mismatch")
    allhash={};marks={}
    for role,d in roots.items():
        hashes=_prepare(prepared[role],role,sessions)["files"]
        s=old._shadow(d,role,old.Selection(approval,()))
        saved=sessions[role]
        need(s.identity==saved["identity"] and s.hashes==tuple(hashes[role+"/"+k] for k in ("business","sync")),
             "shadow_identity_or_digest_changed")
        with _read(s.files[0],old.AMF1_APP,2) as (db,_):
            row=db.execute("SELECT node,identity,head,received FROM replica WHERE one=1").fetchone()
            need(row==(role,saved["identity"],saved["head"],saved["received"]),"sealed_watermark_changed")
        with _read(s.files[1],old.SYNC_APP) as (db,_):
            row=db.execute("SELECT node,identity,peer,head_floor,confirmed,in_floor,remote_head,paused FROM sync_receipt WHERE singleton=1").fetchone()
            need(row==(role,saved["identity"],saved["peer"],saved["head"],saved["head"],saved["received"],
                       saved["received"],0),"sealed_pair_or_watermark_changed")
        qq=(d/"qq") if role=="cloud" else None
        # Current-day budget may change across dates; do NOT re-evaluate active
        # quota at verification time. SHA covers its exact old history.
        for k,p in _paths(d,role,qq).items():
            old._no_journal(p);need(old._sha(p)==hashes[k],"sealed_copy_changed")
        allhash.update(hashes);marks[role]=s.marker_hash
    return {"format":FORMAT,"cold_approval":approval,"pair_capture_sha256":book.digest(r),
            "files_sha256":allhash,"shadow_markers":marks,"production_cutover_allowed":False}


def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__);sub=p.add_subparsers(dest="action",required=True)
    a=sub.add_parser("hold");a.add_argument("--role",choices=("pc","cloud"),required=True)
    for flag in ("state","cold","exchange","freeze-decision","cold-approval"):a.add_argument("--"+flag,required=True)
    a.add_argument("--qq-state")
    for flag in ("ack-existing-writers-stopped","ack-private-paths-and-approved-copy"):
        a.add_argument("--"+flag,action="store_true",required=True)
    b=sub.add_parser("verify")
    for flag in ("cloud-shadow","pc-shadow","cold-approval"):b.add_argument("--"+flag,required=True)
    b.add_argument("--ack-verify-cold-copies",required=True,action="store_true")
    q=p.parse_args(argv)
    try:
        if q.action=="hold":hold(q.role,q.state,q.qq_state,q.cold,q.exchange,q.freeze_decision,q.cold_approval,sys.stdin)
        else:
            verify_pair(q.cloud_shadow,q.pc_shadow,expected_approval=q.cold_approval)
            _notice("pair_capture_verified_inspection_only")
        return 0
    except Exception as e:
        code=str(e)
        if type(e) is not ValueError or not re.fullmatch("[a-z0-9_]{1,80}",code):code="cold_capture_refused"
        print(json.dumps({"error":code,"service_started":False,"production_cutover_allowed":False}),flush=True)
        return 1

if __name__=="__main__":raise SystemExit(main())
