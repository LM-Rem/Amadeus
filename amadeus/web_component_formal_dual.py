"""Owner-enrolled two-domain boot gate; not a migration or deployment command.

The trusted host supplies the installed (out-of-band) control-root pin, resolved
local launch/verified preparation digests and a continuously held writer fence.
Never accept these trust inputs from a browser, peer or a candidate package.
A peer proof is not first-activation authorization. This module cannot provision
credentials, open delivery/model routes, elect history or release old writers.
"""
from collections import OrderedDict
from contextlib import closing, contextmanager
from copy import deepcopy
from dataclasses import dataclass
from pathlib import Path
from threading import RLock
from time import time, monotonic
import os
import sqlite3

from . import web_component_dual_witness as dual, web_component_formal_activation as a
from . import web_private_tls as tls
from .p9_pilot import certificate_id
from .web_component_online_witness import _path
from .web_component_external_witness import ComponentExternalWitness
from .web_component_persistent_host import WitnessBoundStore, _separate, _no_inspection, _directory

FORMAT = "amadeus-s5-enrolled-dual-runtime-v1"
PURPOSE = "formal-production"
SCOPE = "run-prepared-two-domain-local-slot"
# Bounded remote clock skew only; past freshness and local grant windows stay strict.
PEER_FUTURE_SKEW_MS = 2_000
GRANT_KEYS = ("format","purpose","enrollment","pair","epoch","approval","scope","risk_text",
              "config_sha256","evidence_sha256","from_ms","until_ms","channels","migration")
def _now(): return int(time()*1000)
def _need(ok, code):
    if not ok: raise ValueError(code)
def _window(p,now):
    _need(a._n(p["from_ms"]) <= a._n(now) <= a._n(p["until_ms"]) and p["from_ms"]<p["until_ms"],"enrolled_dual_expired")
def message(kind,payload):
    _need(kind in ("enrollment","boot-grant","hello","hello-reply","confirm","confirmed"),"enrolled_dual_kind")
    return b"Amadeus/s5/enrolled-dual-runtime/v1\0formal-production\0"+kind.encode("ascii")+b"\0"+a._json(payload).encode("ascii")
def _field_digests(d):
    a._obj(d,dual.NODES)
    for v in d.values(): a._hex(v)
def _copies(env): return deepcopy(env)

def enrollment_shape(anchor,e,now):
    a._obj(e,("format","purpose","root","pair","epoch","roles","lanes","initial","from_ms","until_ms"))
    _need((e["format"],e["purpose"],e["root"])==(FORMAT,PURPOSE,anchor.authority) and a._uuid(e["pair"])!=a._uuid(e["epoch"]),"enrolled_dual_enrollment")
    _window(e,now)
    roles=a._obj(e["roles"],("owner","pc","cloud"))
    ids={anchor.authority}; keys={anchor.pinned_sha256}
    for v in roles.values():
        a._obj(v,("authority","domain","key"))
        _need(a._uuid(v["authority"]) not in ids and a._pin(v["key"]) not in keys,"enrolled_dual_roles")
        ids.add(v["authority"]);keys.add(a._pin(v["key"]));a._uuid(v["domain"])
    _need(roles["pc"]["domain"]!=roles["cloud"]["domain"],"enrolled_dual_domains")
    pins=set()
    for lane in a._obj(e["lanes"],dual.NODES).values():
        a._obj(lane,("ca_pin","server_pin","client_pin"))
        for x in lane.values():
            _need(a._hex(x) not in pins,"enrolled_dual_reused_lane_identity");pins.add(x)
    ini=a._obj(e["initial"],dual.NODES)
    for s in ini.values(): dual._state(s)
    _need(dual._settled(ini["pc"],ini["cloud"]),"enrolled_dual_initial_unsettled")


@dataclass(frozen=True,repr=False)
class FormalDualProfile:
    anchor:a.TrustAnchor
    enrollment:dict
    boot_grant:dict
    crypto:a.OpenSSLVerifier
    def validate(self,now_ms=None):
        # Capture one immutable signature input, not a view into a caller's
        # mutable mapping. The boot gate keeps its own copy of the result.
        anchor=self.anchor
        _need(type(anchor) is a.TrustAnchor and anchor.purpose==PURPOSE and
              type(self.crypto) is a.OpenSSLVerifier,"enrolled_dual_installed_anchor_required")
        en,grant=_copies(self.enrollment),_copies(self.boot_grant)
        e=a._obj(a._envelope(en),("format","purpose","root","pair","epoch","roles","lanes","initial","from_ms","until_ms"))
        now=_now() if now_ms is None else now_ms
        _need((e["format"],e["purpose"],e["root"])==(FORMAT,PURPOSE,anchor.authority) and
              a._uuid(e["pair"])!=a._uuid(e["epoch"]),"enrolled_dual_enrollment")
        _window(e,now)
        self.crypto.verify(anchor.public_key,message("enrollment",e),en["signature"])
        enrollment_shape(anchor,e,now)
        g=a._obj(a._envelope(grant),GRANT_KEYS)
        _need((g["format"],g["purpose"],g["enrollment"],g["pair"],g["epoch"],g["scope"],g["risk_text"])==
              (FORMAT,PURPOSE,a.digest(en),e["pair"],e["epoch"],SCOPE,dual.RISK_STATEMENT)
              and g["migration"] is False and g["channels"]==[],"enrolled_dual_owner_scope")
        a._uuid(g["approval"]);_field_digests(g["config_sha256"]);_field_digests(g["evidence_sha256"])
        _window(g,now)
        _need(e["from_ms"]<=g["from_ms"] and g["until_ms"]<=e["until_ms"],"enrolled_dual_grant_window")
        self.crypto.verify(e["roles"]["owner"]["key"],message("boot-grant",g),grant["signature"])
        return e,g,a.digest({"enrollment":en,"boot_grant":grant})

class FormalPeerLedger(dual.DualLedger):
    """An explicit first install is separate from opening. Missing files on
    restart are fatal. Never use provision as a backup-recovery operation.
    """
    @staticmethod
    def _paths(path,floor,exists):
        paths=tuple(_path(x,exists) for x in (path,floor))
        for p in paths:
            _no_inspection(p.parent);_directory(p.parent,protected=True)
        _separate(*(p.parent for p in paths));return paths
    @classmethod
    def provision(cls,path,floor,*,profile,node,store,witness,config_sha256,evidence_sha256,fence_check):
        _need(type(profile) is FormalDualProfile and node in dual.NODES,"enrolled_dual_boot_binding")
        e,g,b=profile.validate()
        _need((a._hex(config_sha256),a._hex(evidence_sha256))==(g["config_sha256"][node],g["evidence_sha256"][node])
              and type(store) is WitnessBoundStore and store.external_witness is witness
              and store.node==node and store.pair==e["pair"],"enrolled_dual_boot_binding")
        _need(callable(fence_check) and fence_check() is None,"enrolled_dual_fence_required")
        path,floor=cls._paths(path,floor,False)
        _separate(*(p.parent for p in (path,floor,store.path,store.floor,witness.path)))
        for p in (store.path,store.floor,witness.path): _no_inspection(p.parent)
        _need(a._same(dual.native_snapshot(store,witness,e["epoch"]),e["initial"][node]),"enrolled_dual_initial_drift")
        peer="pc" if node=="cloud" else "cloud"
        d={"binding":b,"pair":e["pair"],"epoch":e["epoch"],"node":node,"peer":peer,"sequence":0,"retained":e["initial"][peer]}
        for p in (path,floor):
            fd=os.open(p,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600);os.close(fd)
        # If power is lost during first install, leave incomplete artifacts
        # denied. An operator, not a normal startup, must assess them.
        with closing(sqlite3.connect(path.as_uri()+"?mode=rw",uri=True,isolation_level=None)) as db:
            db.execute("ATTACH DATABASE ? AS floor",(floor.as_uri()+"?mode=rw",))
            for name in ("main","floor"): db.execute("PRAGMA "+name+".synchronous=FULL")
            db.execute("BEGIN IMMEDIATE")
            try:
                for name in ("main","floor"):
                    db.execute("PRAGMA "+name+".application_id="+str(dual._APP))
                    db.execute("CREATE TABLE "+name+".state(one INTEGER PRIMARY KEY CHECK(one=1),doc TEXT NOT NULL)")
                    db.execute("INSERT INTO "+name+".state VALUES(1,?)",(a._json(d),))
                _need(fence_check() is None,"enrolled_dual_fence_required");db.execute("COMMIT")
            except BaseException:db.execute("ROLLBACK");raise
        return cls.open(path,floor,profile=profile,node=node)
    @classmethod
    def open(cls,path,floor,*,profile,node):
        return cls(path,floor,profile=profile,node=node)
    def __init__(self,path,floor,*,profile,node):
        _need(type(profile) is FormalDualProfile and node in dual.NODES,"enrolled_dual_boot_binding")
        self.path,self.floor=self._paths(path,floor,True);self.e,_,self.binding=profile.validate()
        self.node=node;self.peer="pc" if node=="cloud" else "cloud";self.lock=RLock()
        self.files=tuple((p.stat().st_dev,p.stat().st_ino) for p in (self.path,self.floor));self.report()
    @classmethod
    def initialize_fixture(cls,*args,**kwargs):
        raise ValueError("enrolled_dual_explicit_provision_required")

class FormalDualGate(dual.DualSession):
    """Inner boot gate; existing ordinary app authentication remains mandatory.

    Use admitted() around short protected read/write/commit actions; never
    hold it across model generation or network IO. Re-check before delivery.
    """
    def __init__(self,store,witness,ledger,profile,*,node_config_sha256,prepared_evidence_sha256,signer,fence_check):
        _need(type(profile) is FormalDualProfile and type(ledger) is FormalPeerLedger
              and type(store) is WitnessBoundStore and type(witness) is ComponentExternalWitness
              and store.external_witness is witness and callable(signer) and callable(fence_check),"enrolled_dual_trusted_host_required")
        self.e,self._grant,self.binding=profile.validate()
        self.store=store;self.witness=witness;self.ledger=ledger;self.crypto=profile.crypto
        self.node=store.node;self.peer=ledger.peer
        _need((ledger.node,ledger.binding,store.pair,witness.pair)==(self.node,self.binding,self.e["pair"],self.e["pair"]) and
              self._grant["config_sha256"][self.node]==a._hex(node_config_sha256) and
              self._grant["evidence_sha256"][self.node]==a._hex(prepared_evidence_sha256),"enrolled_dual_boot_binding")
        places=[p.parent for p in (store.path,store.floor,witness.path,ledger.path,ledger.floor)]
        _separate(*places)
        for p in places:_no_inspection(p)
        self.signer=signer;self._fence=fence_check;self.clock=_now;self.lock=RLock()
        self.challenges=OrderedDict();self.running=False;self._closed=False;self._recovery=None
        dual._later(self.e["initial"][self.node],self.local())
    def _guard(self):
        _need(not self._closed,"enrolled_dual_closed")
        try:
            _window(self._grant,self.clock())
            _need(self._fence() is None,"enrolled_dual_fence_required")
        except BaseException:
            self.running=False;self._recovery=None;raise
    def local(self):
        self._guard()
        return dual.native_snapshot(self.store,self.witness,self.e["epoch"])
    def _sign(self,kind,body,request):
        p={"format":FORMAT,"purpose":PURPOSE,"profile":self.binding,"pair":self.store.pair,"epoch":self.e["epoch"],
           "node":self.node,"kind":kind,"at_ms":self.clock(),"request":request,"body":body}
        raw=message(kind,p);sig=self.signer(raw);self.crypto.verify(self.e["roles"][self.node]["key"],raw,sig)
        return {"payload":p,"signature":sig}
    def _check(self,env,kind):
        p=a._obj(a._envelope(env),("format","purpose","profile","pair","epoch","node","kind","at_ms","request","body"))
        a._uuid(p["request"]);now=self.clock()
        _need((p["format"],p["purpose"],p["profile"],p["pair"],p["epoch"],p["node"],p["kind"])==
              (FORMAT,PURPOSE,self.binding,self.store.pair,self.e["epoch"],self.peer,kind) and
              -PEER_FUTURE_SKEW_MS<=now-a._n(p["at_ms"])<=dual.TTL_MS,"enrolled_dual_peer_binding")
        self._guard();self.crypto.verify(self.e["roles"][self.peer]["key"],message(kind,p),env["signature"]);return p
    def _lane(self,config,*,server):
        self._guard();a._obj(config,("ca","cert","key","peer_sha256"));lane=self.e["lanes"][self.node if server else self.peer]
        paths=tuple(_path(Path(config[k])) if k=="key" else Path(config[k]) for k in ("ca","cert","key"))
        for p in paths: _need(p.is_absolute() and p.resolve()==p,"enrolled_dual_lane_path")
        _need(certificate_id(paths[0])==lane["ca_pin"] and certificate_id(paths[1])==lane["server_pin" if server else "client_pin"]
              and config["peer_sha256"]==lane["client_pin" if server else "server_pin"],"enrolled_dual_tls_pin_binding")
        return dict(config)
    def _compare(self,own,peer,known):
        try:super()._compare(own,peer,known)
        except (ValueError,OSError,sqlite3.Error):self.running=False;self._recovery=None;raise
    def _preconfirm(self,own,peer):
        # A cold divergent pair may finish metadata challenge, not open data.
        pass
    def _completed(self,own,peer):
        # Only after the final local nonce+peer signature+ledger verification.
        self._recovery=(monotonic()+dual.TTL_MS/1000,_copies(own),_copies(peer))
        self.running=self.running or dual._settled(own,peer)
    def reconcile(self,port,config):
        out=super().reconcile(port,config)
        if not out["peer_mutually_verified"]:raise ValueError("dual_recovery_sync_required")
        return out
    def require_recovery_lane(self):
        with self.lock,self.store._lock:
            self._guard()
            r=self._recovery
            _need(r is not None,"enrolled_dual_fresh_maintenance_required")
            if monotonic()>=r[0]:
                self._recovery=None;raise ValueError("enrolled_dual_fresh_maintenance_required")
            try:
                current=self.local();known=self.ledger.report()["retained"]
                dual._later(r[1],current);dual._later(r[2],known);dual._cross(current,known)
            except BaseException:
                self._recovery=None;self.running=False;raise
    @contextmanager
    def recovery_admitted(self):
        with self.lock,self.store._lock:
            self.require_recovery_lane();yield;self.require_recovery_lane()
    def status(self):
        return {"node":self.node,"peer_mutually_verified":self.running and not self._closed,
                "requires_fresh_peer":not self.running or self._closed,"external_channels_authorized":False}
    def require_ready(self):
        with self.lock,self.store._lock:
            self._guard();_need(self.running,"enrolled_dual_cold_peer_required")
            try:
                current=self.local();known=self.ledger.report()["retained"]
            except BaseException:self.running=False;self._recovery=None;raise
            if not (set(known["dead"])<=set(current["dead"]) and set(known["denied"])<=set(current["denied"])):
                # Invalidate ordinary reads; fresh authorized maintenance is necessary to receive this withdrawal.
                self.running=False;raise ValueError("enrolled_dual_peer_withdrawal_pending")
    @contextmanager
    def admitted(self):
        with self.lock,self.store._lock:
            self.require_ready();yield;self.require_ready()
    def source_gate(self):
        self.require_ready()
        return {"peer_mutually_verified":True,"external_channels_authorized":False}
    def append_turn(self,*args,**kwargs):raise ValueError("use_guarded_native_store")
    append_agenda=withdraw=append_turn
    def close(self):
        with self.lock:
            self.running=False;self._closed=True;self._recovery=None;self.challenges.clear()
