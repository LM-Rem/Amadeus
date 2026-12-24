"""Explicit existing-component persistent host candidate; never auto-initialize.

Trusted operator API only. No legacy fallback, inspection-candidate promotion,
server deployment, model discovery/pull, remote bind, or production path scan.
Caller must separately authorize actual activation and independent failure domain.
"""
from __future__ import annotations

from contextlib import contextmanager,ExitStack,closing
from dataclasses import dataclass
import json
import os
from pathlib import Path
import ssl
import stat
from threading import Thread
from uuid import UUID

from . import web,web_lan
from .web_amf2_runtime import LoopbackModel
from .web_component_daily import Server,Daily,Handler,_MediaPolicy
from .web_component_external_witness import ComponentExternalWitness
from .web_memory_component_store import ComponentStore,NODES,MAX_BATCH,_wire,_json
from .web_memory_component_index import ComponentMemoryIndex

MARKER="COMPONENT_DAILY_READY.json"
FORMAT="amadeus-component-daily-candidate-v1"
DATA="native.db"
INDEX="search.db"
ADMIN="admin"


def _unique(items):
    out={}
    for k,v in items:
        if k in out:raise ValueError("component_ready_marker")
        out[k]=v
    return out


def _uuid(x):
    try:
        if type(x) is str and str(UUID(x))==x:return x
    except ValueError:pass
    raise ValueError("component_ready_identity")


def _explicit(p):
    path=Path(p)
    if not path.is_absolute() or path.resolve()!=path:
        raise ValueError("explicit_component_path_required")
    return path


def _directory(p,*,protected=False):
    p=_explicit(p)
    if not p.is_dir():raise ValueError("component_directory_missing")
    st=p.lstat()
    if not stat.S_ISDIR(st.st_mode) or protected and os.name=="posix" and st.st_mode&0o077:
        raise ValueError("component_directory_unprotected")
    return p


def _regular(p,*,protected=False):
    p=_explicit(p)
    if not p.is_file():raise ValueError("component_file_missing")
    st=p.lstat()
    if not stat.S_ISREG(st.st_mode) or st.st_nlink!=1 or protected and os.name=="posix" and st.st_mode&0o077:
        raise ValueError("component_file_unprotected")
    return p


def _separate(*dirs):
    if any(a==b or a in b.parents or b in a.parents for pos,a in enumerate(dirs) for b in dirs[pos+1:]):
        raise ValueError("independent_component_witness_locations")


def _no_inspection(p):
    # Even a nested directory of a synthetic inspection conversion must not
    # become a service merely by adding a marker in a child.
    for folder in (p,*p.parents):
        if os.path.lexists(folder/"INSPECTION_ONLY"):
            raise ValueError("component_inspection_only")


@dataclass(frozen=True,repr=False)
class NodeSpec:
    state:Path
    floor:Path
    witness:Path
    cert:Path
    key:Path
    pair:str
    node:str
    port:int=0


@dataclass(frozen=True,repr=False)
class _Validated:
    state:Path
    data:Path
    index:Path
    admin:Path
    floor:Path
    witness:Path
    cert:Path
    key:Path
    pair:str
    node:str
    port:int
    synthetic:bool


def validate_existing(spec,*,synthetic_fixture=False):
    """Metadata/path gate only. No business body or auto-created file."""
    if type(spec) is not NodeSpec or type(synthetic_fixture) is not bool:
        raise ValueError("explicit_component_config_required")
    _uuid(spec.pair)
    if spec.node not in NODES or type(spec.port) is not int or not 0<=spec.port<=65535:
        raise ValueError("component_ready_identity")
    state=_directory(spec.state,protected=True)
    _no_inspection(state)
    if any(os.path.lexists(state/name) for name in (".git","AGENTS.md","web-state.sqlite3")):
        raise ValueError("component_dedicated_directory_required")
    floor=_regular(spec.floor,protected=True);witness=_regular(spec.witness,protected=True)
    _directory(floor.parent,protected=True);_directory(witness.parent,protected=True)
    _no_inspection(floor.parent);_no_inspection(witness.parent)
    _separate(state,floor.parent,witness.parent)
    marker=_regular(state/MARKER,protected=True)
    if marker.stat().st_size>1024:raise ValueError("component_ready_marker")
    try:
        obj=json.loads(marker.read_text(encoding="utf8"),object_pairs_hook=_unique)
    except (UnicodeError,ValueError):
        raise ValueError("component_ready_marker") from None
    expected={"format":FORMAT,"pair":spec.pair,"node":spec.node,
              "purpose":"synthetic-fixture" if synthetic_fixture else "operator-candidate"}
    if obj!=expected:raise ValueError("component_ready_marker")
    data=_regular(state/DATA,protected=True)
    index=_regular(state/INDEX,protected=True)
    admin=_directory(state/ADMIN,protected=True)
    cert=_regular(spec.cert);key=_regular(spec.key,protected=True)
    items=(marker,data,index,floor,witness,cert,key)
    if len(set(items))!=len(items):raise ValueError("component_path_collision")
    # Existing business state and derived index are both explicitly prepared;
    # a missing file is never treated as a reason to recreate a working store.
    return _Validated(state,data,index,admin,floor,witness,cert,key,spec.pair,spec.node,spec.port,synthetic_fixture)


class _ServiceLease:
    """OS lifetime lock, shared by independent processes. No PID heuristics,
    forced kill, lock deletion or automatic stale-owner takeover."""
    def __init__(self,state):
        self.path=state/"component-host.lock";self.handle=None
    def __enter__(self):
        if os.path.lexists(self.path):_regular(self.path,protected=True)
        fd=os.open(self.path,os.O_RDWR|os.O_CREAT|getattr(os,"O_NOFOLLOW",0),0o600)
        try:
            actual=os.fstat(fd);named=_regular(self.path,protected=True).stat()
            if (actual.st_dev,actual.st_ino)!=(named.st_dev,named.st_ino):raise ValueError("component_host_lease_replaced")
            if actual.st_size==0:
                os.write(fd,b"\0");os.fsync(fd)
            os.lseek(fd,0,os.SEEK_SET)
            if os.name=="nt":
                import msvcrt
                msvcrt.locking(fd,msvcrt.LK_NBLCK,1)
            else:
                import fcntl
                fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
            self.handle=fd;self.check()
            return self
        except OSError:
            os.close(fd);self.handle=None
            raise ValueError("component_host_in_use") from None
        except BaseException:
            os.close(fd);self.handle=None;raise
    def check(self):
        if self.handle is None:raise ValueError("component_host_lease_unavailable")
        path=_regular(self.path,protected=True);a=os.fstat(self.handle);b=path.stat()
        if (a.st_dev,a.st_ino)!=(b.st_dev,b.st_ino):raise ValueError("component_host_lease_replaced")
    def __exit__(self,*_):
        if self.handle is not None:
            os.close(self.handle);self.handle=None


def _fsync_dir(path):
    if os.name=="posix":
        fd=os.open(path,os.O_RDONLY|getattr(os,"O_DIRECTORY",0))
        try:os.fsync(fd)
        finally:os.close(fd)


class WitnessBoundStore(ComponentStore):
    """Native public mutators all pass the independent witness, including admin.
    No change to ledger schema or to old ComponentStore/241/242 source.
    """
    @classmethod
    def initialize(cls,*args,**kwargs):raise ValueError("existing_component_store_required")

    def __init__(self,data,floor,*,pair,node,witness):
        if type(witness) is not ComponentExternalWitness or witness.pair!=pair:
            raise ValueError("external_component_witness_required")
        self.external_witness=witness;self._semantic_overlay=None;self._semantic_maintenance=None
        self.ingress_pending=witness.path.with_name(witness.path.name+"."+node+".ingress-pending")
        self.assert_ingress_resolved()
        super().__init__(data,floor,pair=pair,node=node)
        try:witness.assess(self)
        except BaseException:self.close();raise

    def bind_semantic_projection(self,overlay,maintenance=None):
        from .web_component_multilingual_semantic import PersistentSemanticMemory
        from .web_component_semantic_idle import IdleSemanticMaintenance
        if (type(overlay) is not PersistentSemanticMemory or overlay.store is not self or self._semantic_overlay is not None or
            maintenance is not None and (type(maintenance) is not IdleSemanticMaintenance or maintenance.overlay is not overlay)):
            raise ValueError("trusted_semantic_projection_required")
        self._semantic_overlay=overlay;self._semantic_maintenance=maintenance

    def _semantic_changed(self):
        if self._semantic_overlay is None:return
        from .web_component_semantic_idle import native_projection_changed
        if self._semantic_maintenance is not None:self._semantic_maintenance.native_changed()
        else:native_projection_changed(self._semantic_overlay)

    def assert_ingress_resolved(self):
        if os.path.lexists(self.ingress_pending):raise ValueError("external_ingress_pending")

    def _write(self,method,*args,**kw):
        with self._lock:
            self.assert_ingress_resolved()
            self.external_witness.assess(self)
            result=method(*args,**kw)
            # A failed advance is a failure to acknowledge, not rollback or
            # permission to retry this operation under a different ID.
            self.external_witness.assess(self,advance=True)
            return result

    def append_turn(self,*args,**kw):
        return self._write(super().append_turn,*args,**kw)
    def append_derived(self,*args,**kw):
        return self._write(super().append_derived,*args,**kw)
    def append_agenda(self,*args,**kw):
        with self._lock:
            try:return self._write(super().append_agenda,*args,**kw)
            finally:self._semantic_changed()
    def _ingress_intent(self,batch):
        # Remote withdrawals and trusted body-free erasure markers may both
        # invalidate old data. A body-free marker need not be a logical dead
        # target, so do not fabricate a local withdrawal merely to reserve it.
        targets=[{k:e[k] for k in ("id","node","seq","action","component","target","seal")}
                 for e in batch if e["action"]=="withdraw" or e["body"] is None]
        if not targets:return None
        path=self.ingress_pending
        raw=json.dumps({"pair":self.pair,"node":self.node,"targets":targets},
                       sort_keys=True,separators=(",",":"),ensure_ascii=True).encode("ascii")
        fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL|getattr(os,"O_NOFOLLOW",0),0o600)
        with os.fdopen(fd,"wb") as stream:
            stream.write(raw);stream.flush();os.fsync(stream.fileno())
            st=os.fstat(stream.fileno())
        _fsync_dir(path.parent)
        return (st.st_dev,st.st_ino)

    def ingest(self,events,*,authenticated_peer,mode):
        self._normal(mode)
        if authenticated_peer!=self.peer:raise ValueError("component_peer_or_protocol")
        if type(events) not in (tuple,list) or not 1<=len(events)<=MAX_BATCH:
            raise ValueError("invalid_component_batch")
        batch=[_wire(json.loads(_json(e)),self.pair,self.peer) for e in events]
        with self._lock,self.external_witness._lock:
            self.assert_ingress_resolved()
            self.external_witness.assess(self)
            pending=self._ingress_intent(batch)
            # The native packet is atomic. A crash/failed batch leaves the
            # independent ingress intent pending until explicit recovery.
            try:
                result=super().ingest(batch,authenticated_peer=authenticated_peer,mode=mode)
                self.external_witness.assess(self,advance=True)
                if pending is not None:
                    path=_regular(self.ingress_pending,protected=True);st=path.stat()
                    if (st.st_dev,st.st_ino)!=pending:raise ValueError("external_ingress_pending")
                    path.unlink();_fsync_dir(path.parent)
                return result
            finally:self._semantic_changed()

    def rebuild(self,*args,**kw):
        with self._lock:
            try:return self._write(super().rebuild,*args,**kw)
            finally:self._semantic_changed()

    def _read_guard(self,method,*args,attest=False,**kw):
        with self._lock:
            self.assert_ingress_resolved()
            if attest:self.external_witness.assess(self)
            return method(*args,**kw)

    def read(self,*args,**kw):return self._read_guard(super().read,*args,**kw)
    def describe(self,*args,**kw):return self._read_guard(super().describe,*args,**kw)
    def references(self,*args,**kw):return self._read_guard(super().references,*args,**kw)
    def recent_turns(self,*args,**kw):return self._read_guard(super().recent_turns,*args,**kw)
    def agenda_versions(self,*args,**kw):return self._read_guard(super().agenda_versions,*args,**kw)
    def inspect_agenda_version(self,*args,**kw):return self._read_guard(super().inspect_agenda_version,*args,**kw)
    def status(self,*args,**kw):return self._read_guard(super().status,*args,**kw)
    def freeze(self,*args,**kw):return self._read_guard(super().freeze,*args,attest=True,**kw)
    def export(self,*args,**kw):return self._read_guard(super().export,*args,attest=True,**kw)

    def withdraw(self,event_id,kind,operation,*,mode):
        if mode!="normal":return super().withdraw(event_id,kind,operation,mode=mode)
        with self._lock,self.external_witness._lock:
            self.assert_ingress_resolved()
            # Intentionally reserve before mutation. If interrupted, unresolved
            # intent blocks all later service starts until an authorized recovery
            # completes exactly this operation. No automatic repair here.
            w=self.external_witness
            with closing(w._connect(False)) as handle:
                existing=handle.execute("SELECT event,kind,op FROM intent WHERE node=?",(self.node,)).fetchall()
            if existing!=[(event_id,kind,operation)]:w.reserve_withdrawal(self,event_id,kind,operation)
            try:
                result=super().withdraw(event_id,kind,operation,mode=mode)
                w.assess(self,advance=True)
                return result
            finally:self._semantic_changed()


def _guard_handler(server,lease):
    """Outermost gate, even on mounted management paths and login.
    No network/model/long request while holding server gate.
    """
    base=server.RequestHandlerClass
    class Guarded(base):
        def _persistent_guard(self):
            try:
                with self.server.gate:
                    lease.check();self.server.daily.store.assert_ingress_resolved();self.server.daily.check()
            except web._Problem:raise
            except (OSError,ValueError):raise web._Problem(409,"persistent_gate_unavailable") from None
        def _get(self):
            self._persistent_guard()
            return super()._get()
        def _post(self):
            self._persistent_guard()
            return super()._post()
    server.RequestHandlerClass=Guarded


@contextmanager
def persistent_host(spec,password,*,allow_start=False,synthetic_fixture=False,models=None,
                    voice_backend=None,runtime_options=None,mount_admin=True,memory_planner_models=(),avatar_backend=None,memory_summary_models=(),semantic_config=None,token_meters=(),semantic_maintenance=None):
    """Open an existing explicit candidate only. No service/port exposure other
    than trusted 127.0.0.1 TLS. No model launch/purchase, automatic migration,
    production fallback or persistent login/session import. A local trusted
    adapter supplied by the operator owns model verification.
    """
    if (allow_start is not True or type(synthetic_fixture) is not bool or type(mount_admin) is not bool or
            type(password) is not str or not 16<=len(password)<=128 or
            (synthetic_fixture and (models is not None or voice_backend is not None or runtime_options is not None or memory_planner_models!=() or memory_summary_models!=() or token_meters!=())) or
            (not synthetic_fixture and (type(models) not in (tuple,list) or not models or
             any(not isinstance(m,LoopbackModel) for m in models)))):
        raise ValueError("explicit_component_start_required")
    if avatar_backend is not None:
        from .web_component_avatar import ComponentAvatar
        # A synthetic-ready marker cannot authorize a real user's role archive; a
        # production-like host also must not silently select a diagnostic fixture.
        if type(avatar_backend) is not ComponentAvatar or avatar_backend.fixture!=synthetic_fixture:
            raise ValueError("explicit_component_avatar_required")
    cfg=validate_existing(spec,synthetic_fixture=synthetic_fixture)
    with ExitStack() as stack:
        lease=stack.enter_context(_ServiceLease(cfg.state))
        witness=ComponentExternalWitness(cfg.witness,cfg.pair)
        db=WitnessBoundStore(cfg.data,cfg.floor,pair=cfg.pair,node=cfg.node,witness=witness)
        stack.callback(db.close)
        # Validate independent witness BEFORE binding any socket or loading any
        # potentially restored candidate body into an adapter.
        witness.assess(db)
        idx=ComponentMemoryIndex(cfg.index,db);stack.callback(idx.close)
        tls=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER);tls.minimum_version=ssl.TLSVersion.TLSv1_2
        tls.load_cert_chain(cfg.cert,cfg.key,password=web_lan._reject_encrypted_key)
        server=Server(cfg.port,password.encode("utf8"),address="127.0.0.1",tls=tls)
        stack.callback(server.server_close)
        server.RequestHandlerClass=Handler
        server.daily=Daily(db,idx,models=models,voice_backend=voice_backend,runtime_options=runtime_options,
                           memory_planner_models=memory_planner_models,avatar_backend=avatar_backend,memory_summary_models=memory_summary_models,token_meters=token_meters)
        server.node=db.node
        server.daily.bind_witness(witness)
        if server.daily.speech is not None or server.daily.avatar is not None:server.voice=_MediaPolicy(server)
        if mount_admin:
            from .web_component_admin import mount
            mount(server,cfg.admin)
        if semantic_maintenance is not None and semantic_config is None:raise ValueError("explicit_semantic_maintenance_required")
        if semantic_config is not None:server.daily.bind_semantic_config(semantic_config,maintenance=semantic_maintenance)
        _guard_handler(server,lease)
        lease.check();server.daily.check()
        worker=Thread(target=server.serve_forever,kwargs={"poll_interval":.02},daemon=True)
        worker.start()
        try:yield server
        finally:
            try:
                with server.gate:
                    if getattr(server,"component_admin",None) is not None:server.component_admin.unlocks.clear()
                    server.daily.clear(preserve_semantic=True)
                server.shutdown();worker.join(5)
            finally:server.daily.close_idle()

