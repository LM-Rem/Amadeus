"""Synthetic-only, persistent s5 daily + exact peer mTLS control plane.

One existing WitnessBoundStore and one OS lease serve both interfaces. This is
not a deployment CLI, actual cutover authorization, TCP tunnel, remote pairing,
or independent cross-machine witness service. No production mode is implemented.
"""
from contextlib import contextmanager,ExitStack,closing
from dataclasses import dataclass,asdict
from hashlib import sha256
from pathlib import Path
from threading import Event,Thread,RLock,Lock
from http.client import HTTPException
import json,os,re,ssl,sqlite3,stat

from . import web_lan,web_private_tls as tls,web_memory_component_store as native
from .web_component_external_witness import ComponentExternalWitness,APP as WITNESS_APP,VERSION as WITNESS_VERSION
from .web_component_transport import ComponentLink,PeerReceipt,HOST,APP as RECEIPT_APP
from .web_component_persistent_host import (NodeSpec,validate_existing,_ServiceLease,WitnessBoundStore,
    _regular,_directory,_separate,_no_inspection,_guard_handler)
from .web_component_daily import Server,Daily,Handler
from .web_memory_component_index import ComponentMemoryIndex
from .p9_pilot import certificate_id

_PURPOSE="synthetic-persistent-sync-only"
_HEX=re.compile(r"[0-9a-f]{64}\Z")


@dataclass(frozen=True,repr=False)
class SyncSpec:
    pair:str
    node:str
    peer:str
    receipt:Path
    ca:Path
    cert:Path
    key:Path
    local_sha256:str
    peer_sha256:str
    port:int
    host:str=HOST
    poll_seconds:float|None=None


@dataclass(frozen=True)
class SyncPlan:
    digest:str
    purpose:str
    pair:str
    node:str
    peer:str
    local_sha256:str
    peer_sha256:str
    port:int
    head:int
    received:int
    revision:int
    remote_head:int
    peer_ack:int
    poll_seconds:float|None

    def report(self):
        return {**asdict(self),"host":HOST,"production_allowed":False,"actual_authorization_verified":False,
                "independent_physical_witness_proven":False}


@dataclass(frozen=True)
class FixtureApproval:
    """Local rehearsal instruction only, never a production permission or #258 review."""
    for_digest:str
    decision:str="start-synthetic"
    purpose:str=_PURPOSE


def _id(path):
    s=path.stat();return [str(path),s.st_dev,s.st_ino,s.st_size]


def _read_row(path,app,version,sql,args=()):
    with closing(sqlite3.connect(path.as_uri()+"?mode=ro",uri=True,timeout=1)) as db:
        if (db.execute("PRAGMA application_id").fetchone()[0]!=app or
                db.execute("PRAGMA user_version").fetchone()[0]!=version):
            raise ValueError("sync_start_schema")
        row=db.execute(sql,args).fetchall()
        if len(row)!=1:raise ValueError("sync_start_identity")
        return tuple(row[0])


def _inspect(node_spec,sync_spec):
    cfg=validate_existing(node_spec,synthetic_fixture=True)
    if (type(sync_spec) is not SyncSpec or sync_spec.pair!=cfg.pair or sync_spec.node!=cfg.node
            or sync_spec.peer not in native.NODES or sync_spec.peer==cfg.node or sync_spec.host!=HOST
            or type(sync_spec.port) is not int or not ((cfg.node=="cloud" and sync_spec.port==0)
                or 1024<=sync_spec.port<=65535)
            or any(type(x) is not str or not _HEX.fullmatch(x) for x in (sync_spec.local_sha256,sync_spec.peer_sha256))
            or sync_spec.local_sha256==sync_spec.peer_sha256):
        raise ValueError("fixed_synthetic_sync_config_required")
    poll=sync_spec.poll_seconds
    if poll is not None and (cfg.node!="pc" or type(poll) not in (int,float) or not 0.5<=poll<=60):
        raise ValueError("invalid_sync_poll")
    if sync_spec.port!=0 and cfg.port==sync_spec.port:raise ValueError("separate_sync_listener_required")
    receipt=_regular(sync_spec.receipt,protected=True)
    _directory(receipt.parent,protected=True);_no_inspection(receipt.parent)
    _separate(cfg.state,cfg.floor.parent,cfg.witness.parent,receipt.parent)
    ca=_regular(sync_spec.ca);cert=_regular(sync_spec.cert);key=_regular(sync_spec.key,protected=True)
    files=(cfg.data,cfg.index,cfg.floor,cfg.witness,cfg.cert,cfg.key,receipt,ca,cert,key)
    if len(files)!=len(set(files)):raise ValueError("separate_sync_and_browser_credentials_required")
    own=certificate_id(cert);browser=certificate_id(cfg.cert);anchor=certificate_id(ca)
    if (own!=sync_spec.local_sha256 or len({own,browser,anchor,sync_spec.peer_sha256})!=4):
        raise ValueError("fixed_sync_certificate_required")
    fields="pair,node,head,received,revision,stamp,events"
    main=_read_row(cfg.data,native.APP,native.VERSION,"SELECT "+fields+" FROM state WHERE one=1")
    floor=_read_row(cfg.floor,native.FLOOR,native.VERSION,"SELECT "+fields+" FROM state WHERE one=1")
    if main!=floor or main[:2]!=(cfg.pair,cfg.node):raise ValueError("sync_start_floor_mismatch")
    _,_,head,received,revision,stamp,events=main
    if (any(type(x) is not int or not 0<=x<=native.MAX_EVENTS for x in (head,received,events))
            or type(revision) is not int or revision<0 or events!=head+received):
        raise ValueError("sync_start_counters")
    r=_read_row(receipt,RECEIPT_APP,1,"SELECT pair,node,remote_head,peer_ack FROM receipt WHERE k=1")
    if r[:2]!=(cfg.pair,cfg.node) or any(type(x) is not int or not 0<=x<=native.MAX_EVENTS for x in r[2:]):
        raise ValueError("sync_receipt_binding")
    remote_head,peer_ack=r[2:]
    # Receipt can be lower after ingest then interruption; it may never attest
    # that the peer accepted local events newer than the current native head.
    if peer_ack>head:raise ValueError("sync_receipt_local_rollback")
    w=_read_row(cfg.witness,WITNESS_APP,WITNESS_VERSION,
        "SELECT pair,node,head,received,revision,stamp FROM state WHERE node=?",(cfg.node,))
    if (w[:2]!=(cfg.pair,cfg.node) or any(not isinstance(x,int) or x<0 for x in w[2:5]) or
            any(x>y for x,y in zip(w[2:5],(head,received,revision))) or (w[4]==revision and w[5]!=stamp)):
        raise ValueError("sync_external_witness_rollback")
    if os.path.lexists(cfg.witness.with_name(cfg.witness.name+"."+cfg.node+".ingress-pending")):
        raise ValueError("sync_ingress_pending")
    with closing(sqlite3.connect(cfg.witness.as_uri()+"?mode=ro",uri=True,timeout=1)) as db:
        if db.execute("SELECT 1 FROM intent WHERE node=? LIMIT 1",(cfg.node,)).fetchone():
            raise ValueError("sync_withdrawal_pending")
    proof={"files":[_id(f) for f in files],"state":str(cfg.state),"node":cfg.node,"pair":cfg.pair,"peer":sync_spec.peer,
           "native":main,"receipt":r,"witness":w,"poll":poll,"host":HOST,"port":sync_spec.port,"browser_port":cfg.port,
           "local_pin":own,"peer_pin":sync_spec.peer_sha256,"ca":anchor,"browser_pin":browser,"purpose":_PURPOSE}
    digest=sha256(json.dumps(proof,sort_keys=True,ensure_ascii=True,separators=(",",":"),allow_nan=False).encode("ascii")).hexdigest()
    return cfg,SyncPlan(digest,_PURPOSE,cfg.pair,cfg.node,sync_spec.peer,own,sync_spec.peer_sha256,sync_spec.port,
                        head,received,revision,remote_head,peer_ack,poll)


def prepare_fixture(node_spec,sync_spec,*,synthetic_fixture=False):
    """Read-only exact config+watermark plan. Real markers cannot be opened here."""
    if synthetic_fixture is not True:raise ValueError("synthetic_sync_only")
    return _inspect(node_spec,sync_spec)[1]


class _GuardedLink(ComponentLink):
    def __init__(self,store,receipt,lease,alive):
        super().__init__(store,receipt);self.lease=lease;self.alive=alive
        self.exchanged=Event()
    def attest(self):
        if not self.alive.is_set():raise ValueError("sync_host_stopped")
        self.lease.check();self.store.assert_ingress_resolved()
        self.store.external_witness.assess(self.store)
        _,ack=self.receipt.get()
        with self.store._tx() as (_,m):
            if ack>m["head"]:raise ValueError("sync_receipt_local_rollback")
            return {k:m[k] for k in ("head","received","revision")}
    def exchange(self,obj):
        result=super().exchange(obj);self.exchanged.set();return result
    def _offer(self,after):
        with self.store._lock:
            self.attest();return super()._offer(after)
    def _accept(self,obj):
        with self.store._lock:
            self.attest();out=super()._accept(obj);self.attest();return out


class _SyncedDaily(Daily):
    def __init__(self,link,index):
        self.link=link
        super().__init__(link.store,index)
    def check(self):
        # Missing local receipt/lease prevents new ordinary data from being
        # acknowledged. A failed remote connection alone does not affect this.
        super().check();self.link.attest()


class SyncController:
    """Trusted host control only; not a browser endpoint or a model tool."""
    def __init__(self,link,spec,port):
        self.link=link;self.spec=spec;self.port=port;self._lock=RLock()
        self._stop=Event();self._paused=False;self._worker=None;self._last="never";self._run=Lock()
        self._candidate=None;self._confirmed=None
        self._config={"ca":spec.ca,"cert":spec.cert,"key":spec.key,"peer_sha256":spec.peer_sha256}
    def status(self):
        m=self.link.attest();remote,ack=self.link.receipt.get()
        with self._lock:
            state=self._last;local_equal=m["head"]==ack and m["received"]==remote
            vector=(m["head"],m["received"],remote,ack)
            if self.spec.node=="cloud" and self.link.exchanged.is_set():state="settled" if local_equal else "progress"
            dual=state=="settled" and not self._paused and local_equal and (self.spec.node=="cloud" or self._confirmed==vector)
            return {"pair":self.spec.pair,"node":self.spec.node,"peer":self.spec.peer,
                "host":HOST,"port":self.port,**m,"remote_head":remote,"peer_ack":ack,
                "state":state,"paused":self._paused,"local_watermarks_equal":local_equal,"settled":dual,
                "fixture_only":True,"production_allowed":False}
    def once(self):
        if self.spec.node!="pc":raise ValueError("sync_pc_controller_required")
        if not self._run.acquire(False):raise ValueError("sync_busy")
        try:
            with self._lock:
                if self._stop.is_set() or self._paused:raise ValueError("sync_paused")
                if self._last=="blocked":raise ValueError("sync_operator_recheck_required")
            try:
                result=self.link.sync_once(port=self.port,config=self._config)
            except ssl.SSLError:
                with self._lock:self._last="blocked";self._candidate=None;self._confirmed=None
                raise ValueError("sync_tls_denied") from None
            except (ValueError,sqlite3.Error,TypeError,RecursionError):
                with self._lock:self._last="blocked";self._candidate=None;self._confirmed=None
                raise ValueError("sync_peer_denied") from None
            except (OSError,HTTPException):
                with self._lock:self._last="offline";self._candidate=None;self._confirmed=None
                raise ValueError("sync_offline") from None
            with self._lock:
                # The PC can locally catch up from a response the cloud has not
                # yet seen acknowledged. Require a second exchange of the SAME
                # settled vector (no new data in between). Its request carries
                # the final receipt back to the cloud; only then claim settled.
                vector=tuple(result[k] for k in ("head","received","peer_head","peer_ack"))
                stable=result["settled"] and vector==self._candidate
                self._confirmed=vector if stable else None
                self._candidate=vector if result["settled"] else None
                self._last="settled" if stable else "progress"
            return self.status()
        finally:self._run.release()
    def catch_up(self,*,rounds=32):
        if type(rounds) is not int or not 1<=rounds<=64:raise ValueError("sync_rounds")
        last=None
        for _ in range(rounds):
            last=self.once()
            if last["settled"]:return last
        return last
    def pause(self):
        if self.spec.node!="pc":raise ValueError("sync_pc_controller_required")
        with self._lock:
            self._paused=True;self._candidate=None;self._confirmed=None
            if self._last!="blocked":self._last="paused"
    def resume(self):
        if self.spec.node!="pc":raise ValueError("sync_pc_controller_required")
        with self._lock:
            if self._last=="blocked":raise ValueError("sync_operator_recheck_required")
            self._paused=False;self._candidate=None;self._confirmed=None
    def start(self):
        if self.spec.poll_seconds is None:return
        def poll():
            while not self._stop.wait(self.spec.poll_seconds):
                with self._lock:
                    if self._last=="blocked":return
                    paused=self._paused
                if paused:continue
                try:self.catch_up(rounds=4)
                except ValueError:
                    with self._lock:
                        if self._last=="blocked":return
                    # A lost connection is not a rollback; keep local daily service usable.
                    if self._stop.wait(min(5.,self.spec.poll_seconds*2)):return
        self._worker=Thread(target=poll,daemon=True,name="component-fixture-sync");self._worker.start()
    def stop(self):
        self._stop.set()
        if self._worker is not None:self._worker.join(5)
        # ComponentLink serializes inflight exchanges, including the final witness/receipt.
        with self.link._single:pass


@contextmanager
def synced_fixture_host(node_spec,sync_spec,password,*,plan,approval,synthetic_fixture=False):
    """Start two explicitly approved synthetic interfaces over one existing store only.
    No real activation, automatic pairing, SSH, public listener, or paid calls.
    """
    if (synthetic_fixture is not True or type(plan) is not SyncPlan or type(approval) is not FixtureApproval
            or plan.purpose!=_PURPOSE or approval!=FixtureApproval(plan.digest)
            or type(password) is not str or not 16<=len(password)<=128):
        raise ValueError("synthetic_sync_approval_required")
    cfg,observed=_inspect(node_spec,sync_spec)
    if plan!=observed:raise ValueError("sync_start_plan_stale")
    with ExitStack() as stack:
        lease=stack.enter_context(_ServiceLease(cfg.state))
        cfg,observed=_inspect(node_spec,sync_spec)
        if plan!=observed:raise ValueError("sync_start_plan_stale")
        # Validate the actual TLS CA/key pair and pin before any sockets bind.
        tls._credentials(sync_spec.ca,sync_spec.cert,sync_spec.key,sync_spec.peer_sha256,server=cfg.node=="cloud")
        witness=ComponentExternalWitness(cfg.witness,cfg.pair)
        db=WitnessBoundStore(cfg.data,cfg.floor,pair=cfg.pair,node=cfg.node,witness=witness);stack.callback(db.close)
        index=ComponentMemoryIndex(cfg.index,db);stack.callback(index.close)
        receipt=PeerReceipt(sync_spec.receipt,db)
        alive=Event();alive.set()
        link=_GuardedLink(db,receipt,lease,alive);link.attest()
        mtls_config={"ca":sync_spec.ca,"cert":sync_spec.cert,"key":sync_spec.key,"peer_sha256":sync_spec.peer_sha256}
        peer_listener=None
        if cfg.node=="cloud":
            peer_listener=link.listener(port=sync_spec.port,config=mtls_config);stack.callback(peer_listener.server_close)
        port=peer_listener.server_port if peer_listener is not None else sync_spec.port
        controller=SyncController(link,sync_spec,port)
        browser_tls=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        browser_tls.minimum_version=ssl.TLSVersion.TLSv1_2
        browser_tls.load_cert_chain(cfg.cert,cfg.key,password=web_lan._reject_encrypted_key)
        server=Server(cfg.port,password.encode("utf8"),address=HOST,tls=browser_tls);stack.callback(server.server_close)
        server.RequestHandlerClass=Handler;server.daily=_SyncedDaily(link,index);server.node=db.node
        server.daily.bind_witness(witness);_guard_handler(server,lease)
        # Both bindings and durable witness/receipt checks complete before either listens.
        lease.check();link.attest()
        daily_thread=Thread(target=server.serve_forever,kwargs={"poll_interval":.02},daemon=True)
        peer_thread=None
        try:
            if peer_listener is not None:
                peer_thread=Thread(target=peer_listener.serve_forever,kwargs={"poll_interval":.02},daemon=True);peer_thread.start()
            daily_thread.start();controller.start()
            yield server,controller
        finally:
            controller._stop.set();alive.clear()
            if peer_thread is not None and peer_thread.is_alive():
                peer_listener.shutdown();peer_thread.join(5)
            controller.stop()
            with server.gate:server.daily.clear()
            if daily_thread.is_alive():server.shutdown();daily_thread.join(5)
