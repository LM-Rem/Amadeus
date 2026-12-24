"""Operator control plane for an existing s5 daily/peer candidate.

Formal configurations are metadata-only plans; formal-start unconditionally
refuses BEFORE reading credentials or any configured state. Actual dual
witness/cold-backup/owner activation and old writer fences are not claimed.
Synthetic fixtures must be inside a dedicated temporary root and use separate
legacy freeze evidence, existing stores, one old/new OS lease and fresh mTLS
confirmation before browser access. No real network, account, provider or SSH.
"""
from argparse import ArgumentParser
from contextlib import contextmanager, ExitStack
from dataclasses import dataclass
from hashlib import sha256
import json
import os
from pathlib import Path, PureWindowsPath, PurePosixPath
import re
import ssl
import sys
from tempfile import gettempdir
from threading import Event, RLock, Thread
from uuid import UUID

from . import web_lan, web_private_tls as tls
from .web_component_daily import Server, Handler
from .web_component_external_witness import ComponentExternalWitness
from .web_component_persistent_host import (NodeSpec, WitnessBoundStore, _ServiceLease, _regular,
    _directory, _separate, _no_inspection, _guard_handler)
from .web_component_synced_host import (SyncSpec, SyncController, _GuardedLink, _SyncedDaily, prepare_fixture)
from .web_component_transport import PeerReceipt, HOST
from .web_memory_component_index import ComponentMemoryIndex

FORMAT="amadeus-s5-operator-launch-v1"
ROOT_MARKER="AMADEUS_OPERATOR_FIXTURE_ONLY.json"
LEGACY_MARKER="OLD_WRITERS_FENCED_277.json"
QQ_FIELDS=("inbox","dialogue","proactive","daily_cloud")
HEX=re.compile(r"[0-9a-f]{64}\Z")
MODEL=re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:/-]{0,127}\Z")
MAX_CONFIG=16384
MAX_FIXTURE_ARTIFACT=64*1024*1024

def _need(ok,code):
    if not ok:raise ValueError(code)

def _shape(obj,keys):
    _need(type(obj) is dict and set(obj)==set(keys),"operator_config_shape")
    return obj

def _unique(pairs):
    result=dict(pairs)
    _need(len(result)==len(pairs),"operator_config_duplicate")
    return result

def _json(obj):
    return json.dumps(obj,ensure_ascii=True,sort_keys=True,separators=(",",":"),allow_nan=False).encode("ascii")

def _digest(obj):return sha256(_json(obj)).hexdigest()

def _uuid(x):
    try:
        if type(x) is str and str(UUID(x))==x:return x
    except ValueError:pass
    raise ValueError("operator_config_identity")

def _hex(x):
    _need(type(x) is str and HEX.fullmatch(x),"operator_config_digest")
    return x

def _path_text(x,platform):
    # Pure lexical inspection: formal plans may describe Linux paths on Windows.
    _need(type(x) is str and 0<len(x)<=512 and x.isprintable() and not any(c in x for c in ('"','\n','\r','\x00')),
          "operator_config_path")
    p=(PureWindowsPath if platform=="windows" else PurePosixPath)(x)
    _need(p.is_absolute() and ".." not in p.parts and str(p)==x,"operator_config_path")
    return x

def _route(c,node,fixture,platform):
    _shape(c,("llm","speech","asr","vision","avatar","memory"))
    llm=_shape(c["llm"],("kind","model"))
    speech=_shape(c["speech"],("kind","voice"))
    asr=_shape(c["asr"],("kind","model"))
    vision=_shape(c["vision"],("kind",))
    avatar=_shape(c["avatar"],("kind","path","sha256"))
    mem=_shape(c["memory"],("planner","summary","semantic","token_meter"))
    _need(all(type(v) is bool for v in mem.values()),"operator_route_shape")
    if fixture:
        _need(llm=={"kind":"fixture","model":None}
              and speech=={"kind":"disabled","voice":None}
              and asr=={"kind":"disabled","model":None}
              and vision=={"kind":"disabled"}
              and avatar=={"kind":"disabled","path":None,"sha256":None}
              and not any(mem.values()),"operator_fixture_real_backend_denied")
        return
    # Names map to existing trusted adapters, never provider URLs/API keys.
    role="pc-local" if node=="pc" else "pc-bridge"
    _need(llm["kind"] in ("disabled",role) and
          (llm["model"] is None if llm["kind"]=="disabled" else type(llm["model"]) is str and MODEL.fullmatch(llm["model"]) and "://" not in llm["model"] and ".." not in llm["model"]),
          "operator_model_route")
    voices=("F1","F2","F3","F4","F5","kurisu","amadeus","phone","pilot")
    _need(speech["kind"] in ("disabled",role+"-voice") and
          (speech["voice"] is None if speech["kind"]=="disabled" else speech["voice"] in (("F1",) if node=="pc" else voices)),
          "operator_speech_route")
    _need(asr["kind"] in ("disabled",role+"-sensevoice") and
          asr["model"]==(None if asr["kind"]=="disabled" else "sensevoice-int8"),
          "operator_asr_route")
    # Current verified vision only directly bound to a local resident model.
    _need(vision["kind"]=="disabled" or node=="pc" and llm["kind"]=="pc-local" and vision["kind"]=="pc-local-vision",
          "operator_vision_route")
    _need(avatar["kind"] in ("disabled","local-pinned"),
          "operator_avatar_route")
    if avatar["kind"]=="disabled":
        _need(avatar["path"] is None and avatar["sha256"] is None,"operator_avatar_route")
    else:
        _path_text(avatar["path"],platform);_hex(avatar["sha256"])
    # Model-assisted memory and tokenization only via a locally verified model.
    _need(llm["kind"]!="disabled" or not any(mem.values()),"operator_memory_route")


@dataclass(frozen=True,repr=False)
class OperatorConfig:
    canonical:bytes
    @property
    def obj(self):return json.loads(self.canonical)
    @property
    def digest(self):return sha256(self.canonical).hexdigest()


def parse_config(obj):
    _shape(obj,("format","purpose","pair","epoch","node","platform","fixture_root","witness_mode",
                "target","sync","legacy","qq","release","capabilities","selection","activation"))
    _need(obj["format"]==FORMAT and obj["purpose"] in ("synthetic-fixture","formal-plan")
          and obj["node"] in ("pc","cloud") and obj["witness_mode"]=="dual-node-mutual",
          "operator_config_identity")
    _uuid(obj["pair"]);_uuid(obj["epoch"]);_need(obj["pair"]!=obj["epoch"],"operator_config_identity")
    fixture=obj["purpose"]=="synthetic-fixture"
    platform=obj["platform"]
    _need(platform in ("windows","linux") and (fixture or platform==("windows" if obj["node"]=="pc" else "linux")),
          "operator_config_platform")
    if fixture:
        _need(platform==("windows" if os.name=="nt" else "linux"),"operator_fixture_platform")
        _path_text(obj["fixture_root"],platform)
        _need(obj["activation"] is None,"operator_fixture_no_formal_token")
    else:
        _need(obj["fixture_root"] is None,"operator_formal_fixture_forbidden")
        for x in _shape(obj["activation"],("record","cold_backup_manifest","peer_readiness","old_writer_proof")).values():
            _path_text(x,platform)
    selection=_shape(obj["selection"],("policy","classification_sha256","selection_sha256","manifest"))
    _need(selection["policy"]=="all_eligible","operator_selection_policy")
    declared=(selection["classification_sha256"],selection["selection_sha256"],selection["manifest"])
    if not all(x is None for x in declared):
        _hex(declared[0]);_hex(declared[1]);_path_text(declared[2],platform)
    else:_need(not fixture,"operator_fixture_selection_required")
    target=_shape(obj["target"],("state","floor","witness","browser_cert","browser_key","browser_port"))
    sync=_shape(obj["sync"],("receipt","ca","cert","key","local_pin","peer_pin","port","poll_seconds"))
    for x in ("state","floor","witness","browser_cert","browser_key"):_path_text(target[x],platform)
    for x in ("receipt","ca","cert","key"):_path_text(sync[x],platform)
    _hex(sync["local_pin"]);_hex(sync["peer_pin"]);_need(sync["local_pin"]!=sync["peer_pin"],"operator_peer_pin")
    _need(type(target["browser_port"]) is int and (0 if fixture else 1024)<=target["browser_port"]<=65535
          and type(sync["port"]) is int and (0 if fixture and obj["node"]=="cloud" else 1024)<=sync["port"]<=65535
          and (sync["port"]==0 or sync["port"]!=target["browser_port"]),"operator_config_port")
    poll=sync["poll_seconds"]
    _need(poll is None or obj["node"]=="pc" and type(poll) in (float,int) and .5<=poll<=60,
          "operator_poll")
    legacy=_shape(obj["legacy"],("directory","business","sync","cold_business","cold_sync","freeze"))
    for x in legacy.values():_path_text(x,platform)
    if obj["node"]=="cloud":
        qq=_shape(obj["qq"],("policy","files","cold"))
        _need(qq["policy"]=="preserve-held-no-send","operator_qq_resume_forbidden")
        for group in ("files","cold"):
            for p in _shape(qq[group],QQ_FIELDS).values():_path_text(p,platform)
    else:_need(obj["qq"] is None,"operator_qq_cloud_only")
    release=_shape(obj["release"],("artifact","sha256"));_path_text(release["artifact"],platform);_hex(release["sha256"])
    pure=PureWindowsPath if platform=="windows" else PurePosixPath
    dirs=[pure(legacy["directory"]),pure(target["state"]),pure(target["floor"]).parent,
          pure(target["witness"]).parent,pure(sync["receipt"]).parent]
    _need(all(a!=b and a not in b.parents and b not in a.parents for i,a in enumerate(dirs) for b in dirs[i+1:]),
          "operator_config_location_overlap")
    files=[target[k] for k in ("floor","witness","browser_cert","browser_key")]
    files += [sync[k] for k in ("receipt","ca","cert","key")]
    files += [legacy[k] for k in ("business","sync","cold_business","cold_sync","freeze")]+[release["artifact"]]
    if obj["qq"]:
        files += list(obj["qq"]["files"].values())+list(obj["qq"]["cold"].values())
    if selection["manifest"] is not None:files.append(selection["manifest"])
    _need(len(set(map(pure,files)))==len(files),"operator_config_file_overlap")
    _route(obj["capabilities"],obj["node"],fixture,platform)
    clean=_json(obj);_need(len(clean)<=MAX_CONFIG,"operator_config_limit")
    return OperatorConfig(clean)


def load_config(path):
    p=_regular(Path(path).absolute(),protected=True)
    _need(0<p.stat().st_size<=MAX_CONFIG,"operator_config_limit")
    try:return parse_config(json.loads(p.read_bytes(),object_pairs_hook=_unique,parse_constant=lambda x:(_ for _ in ()).throw(ValueError())))
    except (UnicodeError,ValueError,TypeError,RecursionError):
        raise ValueError("operator_config_invalid") from None


def _verified_config(c):
    _need(type(c) is OperatorConfig,"operator_config_required")
    other=parse_config(c.obj)
    _need(other.canonical==c.canonical,"operator_config_invalid")
    return c.obj


def formal_plan(config):
    """Config only. Explicitly do NOT resolve/read any named business/secret path."""
    c=_verified_config(config)
    _need(c["purpose"]=="formal-plan","operator_formal_plan_only")
    caps=c["capabilities"]
    return {"purpose":"formal-plan","node":c["node"],"pair":c["pair"],"epoch":c["epoch"],"config_sha256":config.digest,
        "release_sha256_declared":c["release"]["sha256"],"release_actual_verified":False,
        "witness_policy":"dual-node-mutual","simultaneous_rollback_not_protected":True,
        "cold_boot_fresh_peer_required":True,"actual_dual_witness_verified":False,
        "old_writers_stopped_verified":False,"cold_backup_verified":False,"actual_activation_verified":False,
        "selection_policy":c["selection"]["policy"],"selection_manifest_declared":c["selection"]["manifest"] is not None,
        "selection_actual_verified":False,
        "production_allowed":False,"startup_token":None,"any_configured_files_opened":False,
        "browser_loopback":True,"peer_loopback":True,"public_edge_requires_separate_approval":True,
        "models_activated":False,"cloud_current_api_allowed":False,"qq_active":False,
        "llm_kind":caps["llm"]["kind"],"speech_kind":caps["speech"]["kind"],"asr_kind":caps["asr"]["kind"],
        "vision_kind":caps["vision"]["kind"],"avatar_kind":caps["avatar"]["kind"],"memory":caps["memory"],
        "qq":None if c["qq"] is None else {"policy":"preserve-held-no-send","current_ledger_bytes_verified":False},
        "required":["actual_owner_freeze_and_cold_backup","both_old_writer_fences_and_uncertain_effects_classified",
                    "signed_source_selection_and_conversion","same_release_and_actual_config_attestations",
                    "fresh_dual_peer_reconciliation_and_monotone_activation","explicit_new_writer_activation",
                    "separate_approval_for_public_edge_QQ_or_paid_service"]}


def require_formal_start(config):
    # Even a correctly shaped config, a signed historical record or a fixture
    # plan cannot meet actual operator/witness authorization by itself.
    _verified_config(config)
    raise ValueError("operator_actual_activation_not_authorized")


def _root(config):
    c=_verified_config(config)
    _need(c["purpose"]=="synthetic-fixture","operator_fixture_only")
    root=_directory(Path(c["fixture_root"]),protected=True)
    _need(root.parent==Path(gettempdir()).resolve() and root.name.startswith("amadeus-277-"),
          "operator_fixture_root_required")
    mark=_regular(root/ROOT_MARKER,protected=True)
    _need(mark.stat().st_size<=1024 and json.loads(mark.read_bytes())==
          {"format":FORMAT,"pair":c["pair"],"epoch":c["epoch"],"purpose":"synthetic-only"},
          "operator_fixture_root_required")
    _no_inspection(root)
    def confined(s):
        p=Path(s)
        _need(p.is_absolute() and p.resolve()==p and root in p.parents,"operator_fixture_path_escape")
        return p
    groups=(c["target"],c["sync"],c["legacy"],c["release"])
    keys=(("state","floor","witness","browser_cert","browser_key"),("receipt","ca","cert","key"),
          tuple(c["legacy"]),("artifact",))
    for g,ks in zip(groups,keys):
        for k in ks:confined(g[k])
    if c["qq"]:
        for group in ("files","cold"):
            for p in c["qq"][group].values():confined(p)
    confined(c["selection"]["manifest"])
    legacy=Path(c["legacy"]["directory"])
    target=Path(c["target"]["state"])
    old_paths=[Path(c["legacy"][k]) for k in ("business","sync")]
    cold_paths=[Path(c["legacy"][k]) for k in ("cold_business","cold_sync")]
    if c["qq"]:
        old_paths.extend(Path(x) for x in c["qq"]["files"].values())
        cold_paths.extend(Path(x) for x in c["qq"]["cold"].values())
    _need(all(legacy in x.parents for x in old_paths)
          and all(legacy not in x.parents and target not in x.parents for x in cold_paths),
          "operator_cold_location_required")
    _need(Path(c["legacy"]["freeze"])==legacy/LEGACY_MARKER,"operator_legacy_fence_path")
    _separate(legacy,Path(c["target"]["state"]),Path(c["target"]["floor"]).parent,
              Path(c["target"]["witness"]).parent,Path(c["sync"]["receipt"]).parent)
    return root,c


def _hash_file(path):
    p=_regular(Path(path),protected=True)
    st=p.stat()
    _need(0<st.st_size<=MAX_FIXTURE_ARTIFACT,"operator_fixture_artifact_limit")
    with p.open("rb") as f:
        h=sha256()
        for chunk in iter(lambda:f.read(1024*1024),b""):h.update(chunk)
    after=p.stat()
    _need((st.st_dev,st.st_ino,st.st_size,st.st_mtime_ns)==
          (after.st_dev,after.st_ino,after.st_size,after.st_mtime_ns),"operator_fixture_file_changed")
    return h.hexdigest(),(st.st_dev,st.st_ino)


def _cold_snapshot(c):
    groups=[("old_business",c["legacy"]["business"],c["legacy"]["cold_business"]),
            ("old_sync",c["legacy"]["sync"],c["legacy"]["cold_sync"])]
    if c["qq"]:
        groups += [(k,c["qq"]["files"][k],c["qq"]["cold"][k]) for k in QQ_FIELDS]
    values={};seen=set()
    for name,p,q in groups:
        _need(Path(p)!=Path(q),"operator_cold_not_independent")
        before,pi=_hash_file(p);backup,qi=_hash_file(q)
        _need(pi!=qi and pi not in seen and qi not in seen and before==backup,"operator_cold_snapshot_mismatch")
        seen.update((pi,qi));values[name]={"source":before,"cold":backup,"source_identity":list(pi),"cold_identity":list(qi)}
    return values


def _spec(c):
    t,s=c["target"],c["sync"]
    node=NodeSpec(Path(t["state"]),Path(t["floor"]),Path(t["witness"]),Path(t["browser_cert"]),
                  Path(t["browser_key"]),c["pair"],c["node"],t["browser_port"])
    sync=SyncSpec(c["pair"],c["node"],"pc" if c["node"]=="cloud" else "cloud",Path(s["receipt"]),
                  Path(s["ca"]),Path(s["cert"]),Path(s["key"]),s["local_pin"],s["peer_pin"],s["port"],
                  poll_seconds=s["poll_seconds"])
    return node,sync


def _freeze_body(c,snap):
    return {"format":FORMAT,"purpose":"synthetic-only","node":c["node"],"pair":c["pair"],"epoch":c["epoch"],
            "legacy_directory":c["legacy"]["directory"],"snapshots":snap,"old_writers_fenced":True,
            "qq_policy":"preserve-held-no-send" if c["qq"] else None}


@contextmanager
def legacy_fixture_writer(config):
    """The rehearsal's cooperating old writer; not the real AMF1 process lock."""
    _,c=_root(config)
    path=Path(c["legacy"]["freeze"])
    _need(not os.path.lexists(path),"operator_legacy_fenced")
    with _ServiceLease(_directory(Path(c["legacy"]["directory"]),protected=True)) as lease:
        _need(not os.path.lexists(path),"operator_legacy_fenced")
        yield lease


def freeze_fixture(config,*,explicit=False):
    """Only existing synthetic sources and matching cold copies; never stop real processes."""
    _need(explicit is True,"operator_fixture_freeze_review_required")
    _,c=_root(config)
    path=Path(c["legacy"]["freeze"])
    with legacy_fixture_writer(config):
        snap=_cold_snapshot(c)
        raw=_json(_freeze_body(c,snap))
        fd=os.open(path,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600)
        with os.fdopen(fd,"wb") as f:
            f.write(raw);f.flush();os.fsync(f.fileno())
    return {"frozen":True,"fixture_only":True,"production_allowed":False,"snapshot_count":len(snap)}


def _check_freeze(c):
    p=_regular(Path(c["legacy"]["freeze"]),protected=True)
    _need(p.stat().st_size<=MAX_CONFIG,"operator_legacy_fence_shape")
    snap=_cold_snapshot(c)
    _need(p.read_bytes()==_json(_freeze_body(c,snap)),"operator_legacy_fence_or_cold_changed")
    return _digest(_freeze_body(c,snap))


@dataclass(frozen=True)
class OperatorPlan:
    digest:str
    config_sha256:str
    fixture_sync:object
    frozen_snapshot_sha256:str
    release_sha256:str
    qq_kept:bool
    def report(self):
        return {"purpose":"synthetic-only","digest":self.digest,"config_sha256":self.config_sha256,
                "sync":self.fixture_sync.report(),"frozen_snapshot_sha256":self.frozen_snapshot_sha256,
                "release_sha256":self.release_sha256,"artifact_bytes_verified":True,
                "running_code_identity_verified":False,"qq_held_unchanged":self.qq_kept,
                "cold_boot_fresh_pair_required":True,"actual_dual_witness_verified":False,
                "witness_fixture_same_host":True,"actual_authorization_verified":False,"production_allowed":False}


def prepare_operator(config):
    _,c=_root(config)
    fence=_check_freeze(c)
    selection=c["selection"]
    mf=_regular(Path(selection["manifest"]),protected=True)
    _need(mf.stat().st_size<=2048 and json.loads(mf.read_bytes())==
          {"purpose":"synthetic-only","policy":"all_eligible","classification_sha256":selection["classification_sha256"],
           "selection_sha256":selection["selection_sha256"]},"operator_fixture_selection_mismatch")
    release,_=_hash_file(c["release"]["artifact"])
    _need(release==c["release"]["sha256"],"operator_release_changed")
    node,spec=_spec(c)
    plan=prepare_fixture(node,spec,synthetic_fixture=True)
    digest=_digest({"config":config.digest,"fence":fence,"release":release,"sync":plan.digest})
    return OperatorPlan(digest,config.digest,plan,fence,release,c["qq"] is not None)


class _OperatorLink(_GuardedLink):
    """Extra fixture legacy proof and two successive equal inbound vectors."""
    def __init__(self,store,receipt,lease,alive,legacy_lease,verify):
        super().__init__(store,receipt,lease,alive)
        self.legacy_lease,self.verify=legacy_lease,verify
        self._vectors=RLock();self._last=None;self.fresh=Event()
    def attest(self):
        self.legacy_lease.check();self.verify()
        return super().attest()
    def exchange(self,obj):
        out=super().exchange(obj)
        m=self.attest();remote,ack=self.receipt.get()
        vector=(m["head"],m["received"],remote,ack)
        with self._vectors:
            equal=vector[0]==vector[3] and vector[1]==vector[2]
            if equal and vector==self._last:self.fresh.set()
            self._last=vector if equal else None
        return out


@dataclass(frozen=True)
class FixtureLaunchApproval:
    digest:str
    decision:str="start-synthetic-only"


@contextmanager
def operator_fixture_host(config,password,*,plan,approval):
    """Start candidate browser+peer in one actual process; browser waits fresh pair proof.

    The proof is fixture repeated mTLS counters plus existing same-host witness,
    NOT the real #273 independent two-device cryptographic boot admission.
    """
    _,c=_root(config)
    _need(type(plan) is OperatorPlan and type(approval) is FixtureLaunchApproval
          and approval==FixtureLaunchApproval(plan.digest) and type(password) is str and 16<=len(password)<=128,
          "operator_fixture_start_approval_required")
    _need(prepare_operator(config)==plan,"operator_plan_stale")
    node,spec=_spec(c)
    with ExitStack() as stack:
        legacy=stack.enter_context(_ServiceLease(Path(c["legacy"]["directory"])))
        lease=stack.enter_context(_ServiceLease(node.state))
        _need(prepare_operator(config)==plan,"operator_plan_stale")
        tls._credentials(spec.ca,spec.cert,spec.key,spec.peer_sha256,server=node.node=="cloud")
        witness=ComponentExternalWitness(node.witness,node.pair)
        store=WitnessBoundStore(node.state/"native.db",node.floor,pair=node.pair,node=node.node,witness=witness)
        stack.callback(store.close)
        idx=ComponentMemoryIndex(node.state/"search.db",store);stack.callback(idx.close)
        receipt=PeerReceipt(spec.receipt,store)
        alive=Event();alive.set()
        def verify():
            _need(_check_freeze(c)==plan.frozen_snapshot_sha256,"operator_legacy_fence_or_cold_changed")
        link=_OperatorLink(store,receipt,lease,alive,legacy,verify)
        link.attest()
        peer=None
        mtls={"ca":spec.ca,"cert":spec.cert,"key":spec.key,"peer_sha256":spec.peer_sha256}
        if node.node=="cloud":
            peer=link.listener(port=spec.port,config=mtls);stack.callback(peer.server_close)
        controller=SyncController(link,spec,peer.server_port if peer else spec.port)
        browser_ready=Event()
        def ready():
            link.attest()
            if not browser_ready.is_set():
                if (link.fresh.is_set() if node.node=="cloud" else controller.status()["settled"]):
                    browser_ready.set()
            return browser_ready.is_set()
        class OperatorDaily(_SyncedDaily):
            def check(self):
                _need(ready(),"operator_fresh_peer_required")
                super().check()
        class BootHandler(Handler):
            def _admit(self):
                try:ok=ready()
                except (ValueError,OSError):ok=False
                if ok:return True
                # The withheld browser body is never read or executed. No
                # credential or ordinary data appears in the fail-closed reply.
                raw=b'{"error":"operator_fresh_peer_or_fence_required"}'
                self.close_connection=True;self.send_response(503)
                self.send_header("Content-Type","application/json");self.send_header("Cache-Control","no-store")
                self.send_header("Content-Length",str(len(raw)));self.send_header("Connection","close")
                self.end_headers()
                if self.command!="HEAD":self.wfile.write(raw)
                return False
            def do_GET(self):
                if self._admit():return super().do_GET()
            def do_POST(self):
                if self._admit():return super().do_POST()
            def do_HEAD(self):
                if self._admit():self.send_error(405)
        context=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.minimum_version=ssl.TLSVersion.TLSv1_2
        context.load_cert_chain(node.cert,node.key,password=web_lan._reject_encrypted_key)
        server=Server(node.port,password.encode("utf8"),address=HOST,tls=context);stack.callback(server.server_close)
        server.RequestHandlerClass=BootHandler;server.daily=OperatorDaily(link,idx);server.node=store.node
        server.daily.bind_witness(witness);_guard_handler(server,lease)
        # Validate all resources and old/new leases before either endpoint binds serve loops.
        link.attest()
        daily_worker=Thread(target=server.serve_forever,kwargs={"poll_interval":.02},daemon=True)
        peer_worker=None
        try:
            if peer is not None:
                peer_worker=Thread(target=peer.serve_forever,kwargs={"poll_interval":.02},daemon=True);peer_worker.start()
            daily_worker.start();controller.start()
            yield server,controller,ready
        finally:
            controller._stop.set();alive.clear()
            if peer_worker is not None:
                peer.shutdown();peer_worker.join(5)
            controller.stop()
            with server.gate:server.daily.clear()
            if daily_worker.is_alive():server.shutdown();daily_worker.join(5)
            # Old writer fence is permanent across failed/stopped new slot.
            # A separate reviewed recovery plan, not this command, can retire it.


def _code(exc):
    s=str(exc)
    return s if re.fullmatch(r"[a-z0-9_]{1,90}",s) else "operator_refused"


def main(argv=None):
    p=ArgumentParser(description=__doc__)
    sub=p.add_subparsers(dest="action",required=True)
    for cmd in ("plan","freeze-fixture","serve-fixture","formal-start"):
        q=sub.add_parser(cmd);q.add_argument("--config",required=True)
        if cmd=="freeze-fixture":q.add_argument("--confirm-fixture",action="store_true",required=True)
        if cmd=="serve-fixture":q.add_argument("--plan-digest",required=True)
    a=p.parse_args(argv)
    try:
        config=load_config(a.config)
        if a.action=="formal-start":require_formal_start(config)
        if a.action=="plan":
            report=prepare_operator(config).report() if config.obj["purpose"]=="synthetic-fixture" else formal_plan(config)
            print(json.dumps(report),flush=True);return 0
        if a.action=="freeze-fixture":
            print(json.dumps(freeze_fixture(config,explicit=a.confirm_fixture)),flush=True);return 0
        # The actual password is not accepted in CLI arguments. A formally
        # shaped or altered fixture config refuses before asking for it.
        plan=prepare_operator(config)
        _need(plan.digest==a.plan_digest,"operator_plan_stale")
        password=sys.stdin.readline().rstrip("\r\n")
        with operator_fixture_host(config,password,plan=plan,approval=FixtureLaunchApproval(a.plan_digest)) as (s,controller,ready):
            print(json.dumps({"ready":True,"fixture_only":True,"pid":os.getpid(),"origin":s.origin,
                    "syncPort":controller.port,"browserOpen":ready(),"production_allowed":False}),flush=True)
            for line in sys.stdin:
                cmd=line.strip()
                if cmd=="STOP":return 0
                try:
                    if cmd=="SYNC":status=controller.catch_up()
                    elif cmd=="STATUS":status=controller.status()
                    else:raise ValueError("operator_unknown_fixture_command")
                    print(json.dumps({"ok":True,"status":status,"browserOpen":ready()}),flush=True)
                except Exception as exc:print(json.dumps({"ok":False,"code":_code(exc)}),flush=True)
            return 0
    except Exception as exc:
        print(json.dumps({"ready":False,"code":_code(exc),"production_allowed":False}),flush=True)
        return 1


if __name__=="__main__":raise SystemExit(main())
