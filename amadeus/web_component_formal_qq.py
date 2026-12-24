"""Owner-signed, default-closed QQ text cutover for the same formal native runtime.

This does not install a service, choose credentials/network, activate cloud/voice
or proactive functions, or detach the old writer fence. All paths are trusted
installed inputs, not HTTP or model data. A dirty checkpoint is NOT a recoverable
queue: stop and ask a trusted operator. Cold copies are never live ledgers.
"""
from contextlib import contextmanager, closing, ExitStack
from copy import deepcopy
from hashlib import sha256
from pathlib import Path, PurePosixPath, PureWindowsPath
import json
import os
import re
import sqlite3
from threading import RLock, Lock, Event, Thread
import time
from uuid import uuid4

from . import web_component_formal_activation as a, web_component_formal_dual as f
from . import web_component_cold_capture as cold
from . import web_component_offline_migration as old
from . import web_memory_preflight as meta, web_component_migration_runbook as book
from .web_component_persistent_host import _ServiceLease, _no_inspection, _fsync_dir
from .web_amf2_runtime import LoopbackModel
from .web_component_bridge_model import ComponentBridgeModel
from .web_component_qq_dialogue import ComponentQQDialogue
from .web_component_evidence_reply import ComponentEvidenceReply
from .web_memory_plan import local_model
from .qq_channel import QQInbox, ChannelError, _digest
from .qq_core import QQConversation, _binding
from .qq_cloud_budget import DailyQQCloudBudget, _owner_digest
from .qq_transport import QQTransport, QQGateway, QQInbound

FORMAT="amadeus-formal-qq-takeover-v1"
SCOPE="owner-c2c-local-text-only"
APP=0x41515435
MAX_OLD_IDS=QQInbox.MAX_ROWS


def need(ok,code):
    if not ok:raise ValueError(code)


def message(p):
    return b"Amadeus/s5/formal-qq/v1\0owner-c2c-local-text-only\0"+a._json(p).encode("ascii")


def _route(model):
    if type(model) is ComponentBridgeModel:return "pc-bridge"
    if type(model) is LoopbackModel:return "loopback"
    raise ValueError("qq_trusted_local_model_required")


def _layout(cl,pc,active,anchor,*,new=False):
    cl=cold._dir(cl);pc=cold._dir(pc)
    active=cold._dir(active,not new);anchor=cold._dir(anchor,not new)
    cold._separate(cl,pc,active,anchor)
    for p in (active,anchor):_no_inspection(p)
    return cl,pc,active,anchor


def _payload(profile,p):
    need(type(profile) is f.FormalDualProfile,"qq_installed_profile_required")
    e,g,binding=profile.validate()
    keys=("format","scope","profile","pair","epoch","approval","from_ms","until_ms","cold_approval",
              "capture_sha256","files_sha256","cloud_shadow","pc_shadow","active","checkpoint","owner","app_id",
              "route","model")
    a._obj(p,keys+(("live_config_sha256","pc_retention_sha256") if "live_config_sha256" in p else ()))
    if "live_config_sha256" in p:a._hex(p["live_config_sha256"]);a._hex(p["pc_retention_sha256"])
    need((p["format"],p["scope"],p["profile"],p["pair"],p["epoch"])==(FORMAT,SCOPE,binding,e["pair"],e["epoch"]),"qq_profile_binding")
    need(len({a._uuid(p[k]) for k in ("approval","cold_approval")}|{g["approval"]})==3,"qq_separate_approval")
    f._window(p,f._now())
    need(g["from_ms"]<=p["from_ms"] and p["until_ms"]<=g["until_ms"],"qq_approval_window")
    a._hex(p["capture_sha256"])
    for x in a._obj(p["files_sha256"],cold.QQ).values():a._hex(x)
    need(p["route"] in ("pc-bridge","loopback") and local_model(p["model"]),"qq_local_route")
    for k in ("owner","app_id"):
        need(type(p[k]) is str and re.fullmatch(r"[A-Za-z0-9_-]{1,128}",p[k]),"qq_owner_or_app")
    for k in ("cloud_shadow","pc_shadow","active","checkpoint"):
        need(type(p[k]) is str and len(p[k])<=1024 and p[k].isprintable(),"qq_explicit_paths")
        v=(PureWindowsPath(p[k]) if PureWindowsPath(p[k]).drive else PurePosixPath(p[k]))
        need(v.is_absolute() and str(v)==p[k] and '..' not in v.parts,"qq_explicit_paths")
    return e


def sign_review(profile,payload,signer,*,confirmed_digest):
    """Trusted explicit operator helper. Caller separately verifies the actual
    user's authorization; no CLI or receiver ever signs on its own.
    """
    p=deepcopy(payload);e=_payload(profile,p)
    need(confirmed_digest==a.digest(p) and callable(signer),"qq_confirmation_required")
    sig=signer(message(p));profile.crypto.verify(e["roles"]["owner"]["key"],message(p),sig)
    return {"payload":p,"signature":sig}


def sign_enrolled_owner(profile,payload,owner_directory,secret,*,confirmed_digest):
    """Explicit owner ceremony using the existing encrypted #280 key format.
    Passphrase is supplied only by the trusted operator; do not use the Web
    route or environment, persist no unencrypted key, print no private data.
    """
    from tempfile import TemporaryDirectory
    from tools import component_owner_identity280 as ids
    p=deepcopy(payload);e=_payload(profile,p)
    need(confirmed_digest==a.digest(p) and callable(secret),"qq_confirmation_required")
    folder=cold._dir(owner_directory)
    identity=ids.identity(folder/"public.json","owner")
    enrolled=e["roles"]["owner"]
    need((identity["public_key"],identity["authority"],identity["domain"])==
         (enrolled["key"],enrolled["authority"],enrolled["domain"]),"qq_enrolled_owner_required")
    key=old._path(folder/"private.pk8")
    need(key.stat().st_size<=8192 and key.read_bytes().startswith(b"-----BEGIN " + b"ENCRYPTED PRIVATE KEY-----"),"qq_owner_key_encrypted_required")
    def signer(data):
        with TemporaryDirectory(prefix="amadeus-qq-owner-proof-") as temp:
            d=Path(temp);m=d/"message";m.write_bytes(data)
            return ids._run(profile.crypto,("pkeyutl","-sign","-inkey",key,"-passin","stdin","-rawin","-in",m),
                            folder=d,secret=secret()).hex()
    return sign_review(profile,p,signer,confirmed_digest=confirmed_digest)


def validated(profile,envelope):
    ecopy=deepcopy(envelope);p=a._envelope(ecopy);e=_payload(profile,p)
    profile.crypto.verify(e["roles"]["owner"]["key"],message(p),ecopy["signature"])
    return p,a.digest(ecopy)


def _files(root):return {k:root/v for k,v in cold.QQ.items()}


def _hashes(root):
    return {k:old._sha(p) for k,p in _files(root).items()}


def _source(profile,grant,gate,new,cold_review):
    p,binding=validated(profile,grant)
    need(type(gate) is f.FormalDualGate and gate.binding==p["profile"] and gate.node=="cloud","qq_formal_cloud_gate_required")
    gate.require_ready()
    cl,pc,active,anchor=_layout(p["cloud_shadow"],p["pc_shadow"],p["active"],p["checkpoint"],new=new)
    _locations=[gate.store.path.parent,gate.store.floor.parent,gate.witness.path.parent,gate.ledger.path.parent,gate.ledger.floor.parent]
    cold._separate(active,anchor,*_locations,cl,pc)
    review=cold.verify_pair(cl,pc,expected_approval=p["cold_approval"])
    src=cl/"qq";cold._dir(src)
    need(type(cold_review) is dict and cold_review.get("capture")==review["pair_capture_sha256"] and cold_review.get("pair")==p["pair"]
         and cold_review.get("file_hashes")==review["files_sha256"],"qq_installed_prepared_review_required")
    need(review["pair_capture_sha256"]==p["capture_sha256"] and {k:review["files_sha256"]["qq/"+k] for k in cold.QQ}==p["files_sha256"],"qq_actual_cold_binding")
    # Check exact old owner and ledger authorization without opening the QQ
    # mutating APIs on the frozen source, and collect only opaque old inbox IDs.
    fs=_files(src);owner=p["owner"]
    q=meta.inspect_local(cl,"cloud",qq_root=src)
    book._quiescent({"settled":True,"qq":book._qq(q)})
    with old._ro(fs["inbox"],QQInbox.APP_ID) as db:
        need([tuple(x) for x in db.execute("SELECT owner FROM identity")]==[(owner,)],"qq_old_owner_mismatch")
        ids={v[0] for v in db.execute("SELECT digest FROM inbox")}
        need(len(ids)<=MAX_OLD_IDS and all(type(v) is str and a.HEX.fullmatch(v) for v in ids),"qq_old_inbox_ids")
    with old._ro(fs["dialogue"],0x41515131,1) as db:
        need([tuple(x) for x in db.execute("SELECT digest FROM owner WHERE k=1")]==[(_binding(owner),)],"qq_old_owner_mismatch")
    with old._ro(fs["proactive"],0) as db:
        need([tuple(x) for x in db.execute("SELECT owner FROM config")]==[(sha256(owner.encode("ascii")).hexdigest(),)],"qq_old_owner_mismatch")
    with old._ro(fs["daily_cloud"],0x51514231,1) as db:
        need([tuple(x) for x in db.execute("SELECT owner,cap FROM policy WHERE k=1")]==[(_owner_digest(owner),16)],"qq_old_budget_binding")
    need(_hashes(src)==p["files_sha256"],"qq_frozen_source_changed")
    return p,binding,src,active,anchor,frozenset(ids)


class _Ledger:
    """One live copy, with separately located monotone checkpoint. Dirty state
    (including crash after actual send) is fail-closed. No reset, refund, merge,
    load from an old cold backup or automatic recreation.
    """
    def __init__(self,active,anchor,binding):
        self.active,self.anchor,self.binding=active,anchor,binding
        self.path=anchor/"qq-checkpoint.sqlite3"
        self.lease=_ServiceLease(anchor);self.lock=RLock();self.depth=0;self.failed=False
        self.identities=None;self.checkpoint_id=None

    @contextmanager
    def _db(self):
        p=old._signature(self.path);old._no_journal(self.path)
        if self.checkpoint_id is not None:need(p[:2]==self.checkpoint_id,"qq_checkpoint_replaced")
        with closing(sqlite3.connect(self.path.as_uri()+"?mode=rw",uri=True,timeout=3,isolation_level=None)) as db:
            db.execute("PRAGMA trusted_schema=OFF");db.execute("PRAGMA synchronous=FULL")
            need(db.execute("PRAGMA application_id").fetchone()==(APP,),"qq_checkpoint_corrupt")
            try:
                db.execute("BEGIN IMMEDIATE");yield db;db.execute("COMMIT")
            except BaseException:
                db.execute("ROLLBACK");raise
        need(old._signature(self.path)[:2]==p[:2],"qq_checkpoint_replaced")

    @staticmethod
    def initialize(active,anchor,binding,hashes):
        p=anchor/"qq-checkpoint.sqlite3"
        os.close(os.open(p,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600))
        with closing(sqlite3.connect(p,isolation_level=None)) as db:
            db.execute("PRAGMA synchronous=FULL");db.execute("BEGIN IMMEDIATE")
            db.execute("PRAGMA application_id="+str(APP))
            db.execute("CREATE TABLE state(k INTEGER PRIMARY KEY CHECK(k=1),binding TEXT NOT NULL,seq INTEGER NOT NULL,dirty INTEGER NOT NULL,hashes TEXT NOT NULL)")
            db.execute("INSERT INTO state VALUES(1,?,0,0,?)",(binding,a._json(hashes)))
            db.execute("COMMIT")
        _fsync_dir(anchor);_fsync_dir(active)

    def _ids(self):
        return {k:old._signature(v)[:2] for k,v in _files(self.active).items()}

    def _row(self,db):
        rows=db.execute("SELECT binding,seq,dirty,hashes FROM state WHERE k=1").fetchall()
        need(len(rows)==1,"qq_checkpoint_corrupt")
        b,seq,dirty,s=rows[0]
        need(b==self.binding and type(seq) is int and seq>=0 and dirty in (0,1),"qq_checkpoint_binding")
        h=a._obj(json.loads(s),cold.QQ)
        for v in h.values():a._hex(v)
        return seq,dirty,h

    def check(self):
        self.lease.check()
        need(not self.failed and self.checkpoint_id==old._signature(self.path)[:2] and self._ids()==self.identities,"qq_ledger_fence_lost")

    def __enter__(self):
        # Missing state is fatal before opening/creating the process lease.
        old._signature(self.path)
        self.lease.__enter__()
        try:
            self.identities=self._ids();self.checkpoint_id=old._signature(self.path)[:2]
            with self._db() as db:
                seq,dirty,h=self._row(db)
                need(not dirty and h==_hashes(self.active),"qq_dirty_or_rollback")
            return self
        except BaseException:
            self.lease.__exit__(None,None,None);raise

    def __exit__(self,*_):
        self.lease.__exit__(None,None,None)

    def committed(self):
        """Only committed clean checkpoint; no plaintext, ids, file hashes,
        raw owner binding or credentials leave the peer metadata adapter."""
        with self.lock:
            self.check();need(self.depth==0,"qq_checkpoint_inflight")
            with self._db() as db:
                seq,dirty,h=self._row(db)
                need(not dirty and h==_hashes(self.active),"qq_dirty_or_rollback")
                return seq,a.digest({"sequence":seq,"files":h,"grant":self.binding})

    @contextmanager
    def operation(self):
        # More than one active action is permitted (gateway admissions while
        # the foreground worker awaits a local response). First marks dirty;
        # last records all completed durable writes. RLock protects counter,
        # not provider/model waits. Any exception poisons the entire batch.
        with self.lock:
            self.check()
            if self.depth==0:
                with self._db() as db:
                    seq,dirty,h=self._row(db)
                    need(not dirty and h==_hashes(self.active),"qq_dirty_or_rollback")
                    db.execute("UPDATE state SET dirty=1 WHERE k=1")
            self.depth+=1
        try:
            yield
        except BaseException:
            with self.lock:self.failed=True
            raise
        finally:
            with self.lock:
                self.depth-=1
                if not self.depth and not self.failed:
                    try:
                        self.check();h=_hashes(self.active)
                        with self._db() as db:
                            seq,dirty,_=self._row(db)
                            need(dirty==1,"qq_dirty_checkpoint_lost")
                            db.execute("UPDATE state SET seq=?,dirty=0,hashes=? WHERE k=1",(seq+1,a._json(h)))
                    except BaseException:
                        self.failed=True;raise


def provision(profile,grant,gate,*,cold_review):
    """Explicit first installation. Caller independently authorizes private
    copies of the four verified old ledgers. No connection, no real credentials.
    """
    p,b,src,active,anchor,ids=_source(profile,grant,gate,True,cold_review)
    # Exclusive mkdir with no replacement: a crash leaves incomplete files
    # that cannot be silently repaired or resumed as a fresh account.
    active.mkdir(mode=0o700);anchor.mkdir(mode=0o700)
    h={k:cold._copy(path,_files(active)[k]) for k,path in _files(src).items()}
    need(h==p["files_sha256"]==_hashes(src),"qq_cold_copy_mismatch")
    gate.require_ready()
    _Ledger.initialize(active,anchor,b,h)
    return {"copied":4,"transport_started":False,"production_channel_started":False}


class FormalQQ:
    """Mount trusted reviewed QQ transport onto the exact native host runtime.
    User-supplied messages cannot choose any transport/routing/credentials.
    """
    def __init__(self,server,gate,profile,grant,ledger,prepared,*,secret_source,request,connect,live,still_granted):
        self.server=server;self.gate=gate;self.profile=profile;self.grant=deepcopy(grant);self.ledger=ledger
        p,b,_,_,_,ids=prepared
        self.owner=p["owner"];self._p=p;self._binding=b;self._old_ids=ids
        self.run=server.daily.run
        need(server.daily.store is gate.store and self.run.store is gate.store and type(self.run) is ComponentEvidenceReply
             and self.run.backend.model==p["model"] and _route(self.run.backend)==p["route"]
             and callable(still_granted) and callable(secret_source) and callable(request) and callable(connect) and type(live) is bool,
             "qq_host_model_or_transport_binding")
        # Only trusted launch can set the pinned transport callbacks. No default
        # network, no allow_proactive, no cloud provider, no media adapters.
        self.still_granted=still_granted;self.raw_request=request;self.raw_connect=connect;self._enabled=False;self._stop=Event();self._wake=Event()
        self._peer=None;self._peer_port=None;self._peer_lane=None;self._peer_actions=Lock();self._live=live
        self.features=None;self.live_config=None;self._qq_ready=False
        def protected_secret():
            self._egress();return secret_source()
        self.transport=QQTransport(owner_openid=self.owner,app_id=p["app_id"],secret_source=protected_secret,
                                  request=self._request,live=live,allow_proactive=False)
        self.gateway=QQGateway(self.transport,connect=self._connect,status_observer=lambda stage:setattr(self,"_qq_ready",stage=="ready"))
        paths=_files(ledger.active)
        # Cold boot must NOT increment/repair the sequence before the
        # independent PC compares it to its own highest retained checkpoint.
        self.inbox=QQInbox(paths["inbox"],self.owner)
        self.budget=DailyQQCloudBudget(paths["daily_cloud"],self.owner)
        need(self.budget.status()["cap"]==16,"qq_budget_binding")
        self.dialogue=ComponentQQDialogue(owner_id=self.owner,inbox=self.inbox,receipt_db=paths["dialogue"],
            runtime=self.run,transport=self.transport,guard=self.guard,permission_stamp=self.permission,
            enabled=False,resume_pending=None)

    def _grant_check(self):
        self.ledger.check()
        need(self.still_granted() is True,"qq_approval_revoked")
        p,b=validated(self.profile,self.grant)
        need(b==self._binding and p==self._p and self.gate.binding==p["profile"],"qq_grant_changed")
        self.gate.require_ready()
        need(self.run is self.server.daily.run and self.run.backend.model==p["model"],"qq_model_changed")

    def _private(self):
        return any(x.get("private") for k,x in self.server.daily.sessions.items() if k in self.server.sessions)

    def permission(self,owner):
        try:
            self._grant_check()
            if self._peer is not None:self._peer.require_continuing()
            if self._enabled and owner==self.owner and not self._private():return self._binding
        except Exception:pass
        return None

    @contextmanager
    def guard(self):
        with self.server.gate,self.gate.admitted():
            self._grant_check()
            yield

    def _egress(self):
        with self.guard():
            need(self.permission(self.owner) is not None and (self.features is None or self.features.external_permitted()),"qq_external_disabled")

    def _request(self,*args):
        self._egress()
        return self.raw_request(*args)

    def _connect(self,url):
        self._egress()
        return self.raw_connect(url)

    def checkpoint_observation(self):
        """For a future signed #280 peer state extension; not independent
        retention by itself and never an HTTP route or activation grant."""
        with self.guard():
            seq,checksum=self.ledger.committed()
            return {"format":FORMAT,"pair":self._p["pair"],"epoch":self._p["epoch"],
                    "approval":self._p["approval"],"sequence":seq,"digest":checksum}

    def attach_peer(self,port,config):
        from .web_component_qq_peer_checkpoint import CloudCheckpoint
        need(not self._enabled and self._peer is None,"qq_peer_attach_order")
        if self._live:
            need(type(port) is int and type(config) is dict,"qq_live_peer_checkpoint_unavailable")
        client=CloudCheckpoint(self.gate,self.profile,self.grant,self.checkpoint_observation)
        client.reconcile(port,config)
        self._peer=client;self._peer_port=port;self._peer_lane=deepcopy(config)

    @contextmanager
    def _peer_operation(self):
        if self._peer is None:
            need(not self._live,"qq_live_peer_checkpoint_unavailable")
            yield;return
        if not self._peer_actions.acquire(False):raise ChannelError("qq_peer_lane_busy")
        try:
            self._peer.require_ready()
            yield
            try:self._peer.reconcile(self._peer_port,self._peer_lane)
            except OSError:
                # A running, still-valid local authority may continue when PC
                # unavailable. A crypto refusal closes this path even if OSError.
                self._peer.require_continuing()
        finally:self._peer_actions.release()

    def enable(self):
        with self._peer_operation(),self.ledger.operation(),self.guard():
            need(not self._enabled and self.run.backend.ready(),"qq_local_model_not_ready")
            # Terminal old pending records are preserved, never resumed.
            self.inbox.cancel_pending()
            if self.features is not None:self.features.enable()
            self._enabled=True;self.dialogue.configure(True)

    def on_message(self,inbound):
        if self.permission(self.owner) is None:return "disabled"
        if type(inbound) is not QQInbound or inbound.sender_id!=self.owner:return "ignored"
        # Preserve every old digest even after normal inbox age pruning.
        if _digest(self.owner,inbound.message_id) in self._old_ids:return "duplicate"
        with self._peer_operation(),self.ledger.operation():
            status=self.dialogue.on_message(inbound)
            if status=="accepted":self._wake.set()
            return status

    def process_once(self):
        if self.permission(self.owner) is None:return "disabled"
        try:
            with self._peer_operation(),self.ledger.operation():
                return self.dialogue.process_once()
        except ChannelError as e:
            if str(e)=="qq_peer_lane_busy":return "busy"
            raise

    def serve(self,stop,*,max_reconnects=5):
        """Explicit approved lifecycle; one worker + original QQ gateway. No
        background starts in construction, no automatic authority extension.
        """
        need(self._enabled and isinstance(stop,Event),"qq_explicit_enable_required")
        def work():
            while not stop.is_set() and not self._stop.is_set():
                try:
                    if self.permission(self.owner) is None:stop.set();return
                    if self._wake.wait(.4):
                        self._wake.clear()
                        while not stop.is_set() and not self._stop.is_set():
                            status=self.process_once()
                            if status=='busy':self._wake.set();stop.wait(.1);break
                            if status in ('empty','disabled'):break
                    if self._qq_ready and not self._wake.is_set() and self.features is not None:self.features.due_tick()
                except Exception:
                    stop.set();return
        worker=Thread(target=work,daemon=True);worker.start()
        try:return self.gateway.run(self.on_message,stop,max_reconnects=max_reconnects)
        finally:
            stop.set();self._stop.set();worker.join(15)
            if worker.is_alive():
                self.ledger.failed=True
                raise ValueError("qq_worker_stop_uncertain")

    def close(self):
        self._enabled=False;self._stop.set()
        if self.features is not None:self.features.close()
        if not self.ledger.failed:
            with self.ledger.operation():
                self.dialogue.invalidate(disable=True)


def checkpoint_later(previous,current):
    """The exact monotonicity comparison to be used on authenticated peer
    observations; an unsigned observation is not a witness.
    """
    for obj in (previous,current):
        a._obj(obj,("format","pair","epoch","approval","sequence","digest"))
        need(obj["format"]==FORMAT,"qq_checkpoint_format")
        for k in ("pair","epoch","approval"):a._uuid(obj[k])
        a._n(obj["sequence"]);a._hex(obj["digest"])
    need(all(previous[k]==current[k] for k in ("pair","epoch","approval")) and
         (current["sequence"]>previous["sequence"] or current==previous),"qq_peer_checkpoint_rollback")
    return True


@contextmanager
def mount(server,gate,profile,grant,*,cold_review,still_granted,secret_source=None,request=None,connect=None,
          live=False,live_spec=None):
    """Explicit trusted install. No default external network. A live grant
    must pin its exact configuration and old owner/app, have a local PC bridge,
    and obtain fresh PC checkpoint proof before any QQ credential/egress call.
    Fake protocol tests use injected callbacks, never the real transport.
    """
    need(type(live) is bool and (not live or live_spec is not None),"qq_live_peer_checkpoint_unavailable")
    need(callable(still_granted) and still_granted() is True,"qq_approval_revoked")
    prepared=_source(profile,grant,gate,False,cold_review);p,b,_,active,anchor,_=prepared
    if live:
        a._obj(live_spec,("credentials_dir","network_pins","peer_port","peer_lane"))
        need(p.get("live_config_sha256")==a.digest(live_spec) and p["route"]=="pc-bridge" and
             type(server.daily.run.backend) is ComponentBridgeModel and
             server.daily.run.backend.model==p["model"] and
             all(x is None for x in (secret_source,request,connect)),"qq_signed_live_configuration_required")
        from .qq_runtime import read_config,secret_reader
        from .qq_pinned_egress import make_pinned_transport
        creds=cold._dir(live_spec["credentials_dir"]);cfg=read_config(creds/"qq-config.json")
        need((cfg["owner_openid"],cfg["app_id"],cfg["enabled"])==(p["owner"],p["app_id"],True),"qq_old_identity_configuration")
        check=still_granted
        def still_granted():
            try:return check() is True and read_config(creds/"qq-config.json")==cfg
            except Exception:return False
        secret_source=secret_reader(creds/"qq-app-secret")
        request,connect=make_pinned_transport(live_spec["network_pins"])
    else:
        need(live_spec is None and p.get("live_config_sha256") is None,"qq_live_config_without_authorization")
    with _Ledger(active,anchor,b) as ledger:
        lane=FormalQQ(server,gate,profile,grant,ledger,prepared,secret_source=secret_source,request=request,connect=connect,live=live,still_granted=still_granted)
        if live:
            lane.live_config=deepcopy(cfg);lane.attach_peer(live_spec['peer_port'],live_spec['peer_lane'])
        try:yield lane
        finally:lane.close()
