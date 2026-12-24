"""Stage an approved transition then serve a restricted owner-only loopback UI.
Trusted OS-installed entry: tools/component_control_boot282.py (-I -S -B).
Never promotes an inspection directory, starts a service manager, contacts QQ,
starts a model, invokes cloud providers or automatically runs a backup/migration.
"""
import argparse
from contextlib import ExitStack,contextmanager
from getpass import getpass
from hashlib import sha256
import io,json,os,signal,sqlite3,ssl,sys
from pathlib import Path
from threading import Event,Thread,RLock

from . import web,web_lan,web_private_tls as tls
from . import web_component_operator_host as op
from . import web_component_offline_migration as old
from . import web_component_migration_runbook as book
from . import web_component_cold_capture as cold
from . import web_component_formal_dual as dual
from . import web_component_formal_activation as auth
from .web_component_legacy_fence283 import LegacyPathFence
from .web_component_operator_binding import need,canonical,digest,HEX,HeldLegacy,_read,running_origins
from .web_component_operator_services import advance,await_fresh_peer,maintenance,credentials,signed_listener
from .web_component_persistent_host import _regular,_directory,_ServiceLease,validate_existing,WitnessBoundStore
from .web_component_external_witness import ComponentExternalWitness
from .web_memory_component_index import ComponentMemoryIndex
from .web_component_daily import Daily,Server,Handler,STATIC,_MediaPolicy
from .web_amf2_runtime import LocalAccess,LoopbackModel
from tools.component_owner_identity280 import installed_anchor,EncryptedIdentitySigner

REVIEW="amadeus-operator-cold-review-282-v1"
INSTALL="amadeus-operator-local-install-282-v1"

def obj(p,cap=256*1024):
    raw,_=_read(Path(p),cap);return json.loads(raw,object_pairs_hook=op._unique)
def file_sha(p,cap=256*1024):return sha256(_read(Path(p),cap)[0]).hexdigest()

def review_cold(cloud,pc,approval,selection_file,conversion_file):
    """Explicitly authorized inspection of detached shadows only. Output contains no original text or event IDs."""
    from .web_component_candidate_provision import verify_replay_manifest
    replay=verify_replay_manifest(cloud,pc,selection_file,conversion_file)
    pair=cold.verify_pair(cloud,pc,expected_approval=approval)
    sel=old.Selection.read(selection_file)
    need(sel.approval==approval,"operator_cold_selection_decision")
    c=book.classification(cloud,pc,approval)
    with old._verified(cloud,pc,sel) as (_sh,_ev,_dd,_live,eligible,_report):
        need(sorted(sel.readmitted_user_ops)==sorted(eligible),"operator_not_all_eligible")
    m=obj(conversion_file); selected=old._hash(sorted(sel.readmitted_user_ops))
    need(m.get("format")=="amadeus-s5-offline-inspection-v1" and m["approval"]==approval
         and m["source_lineage"]==c["source_lineage"] and m["selected_digest"]==selected
         and m["inspection_only"] is True and m["production_cutover_allowed"] is False,"operator_conversion_mismatch")
    op._uuid(m["pair"]);op._hex(m["target_manifest"])
    return {"format":REVIEW,"replay_projection":replay["replay_projection"],"capture":pair["pair_capture_sha256"],"file_hashes":pair["files_sha256"],
        "approval":approval,"classification_sha256":c["proof_digest"],"selection_sha256":selected,
        "selection_file_sha256":file_sha(selection_file),"selected_count":len(sel.readmitted_user_ops),
        "conversion_file_sha256":file_sha(conversion_file),"pair":m["pair"],"target_manifest":m["target_manifest"],
        "inspection_only":True,"startup_allowed":False}

def install_shape(setup):
    keys=("format","node","root_public","enrollment","openssl","openssl_sha256","device_identity",
          "ledger","ledger_floor","retirement_sha256","server_lane","client_lane","listen_port","peer_port")
    op._shape(setup,keys);need(setup["format"]==INSTALL and setup["node"] in ("pc","cloud"),"operator_setup_shape")
    for k in ("root_public","enrollment","openssl","device_identity","ledger","ledger_floor"):
        p=Path(setup[k]);need(p.is_absolute() and p.resolve()==p,"operator_setup_path")
    for k in ("openssl_sha256","retirement_sha256"):op._hex(setup[k])
    for lane in ("server_lane","client_lane"):
        l=op._shape(setup[lane],("ca","cert","key","peer_sha256"));op._hex(l["peer_sha256"])
        for k in ("ca","cert","key"):
            p=Path(l[k]);need(p.is_absolute() and p.resolve()==p,"operator_setup_path")
    for k in ("listen_port","peer_port"):need(type(setup[k]) is int and 1024<=setup[k]<=65535,"operator_peer_port")
    need(setup["listen_port"]!=setup["peer_port"],"operator_peer_port")
    return setup

def evidence(config,setup,spec,att,review):
    c=config.obj;ac=c["activation"]
    need(c["purpose"]=="formal-plan" and c["node"]==setup["node"] and c["platform"]==("windows" if os.name=="nt" else "linux")
         and c["selection"]["manifest"] is not None,"operator_installed_config_required")
    need(Path(c["release"]["artifact"])==Path(spec["archive"]) and c["release"]["sha256"]==att["release_sha256"]==spec["release_sha256"]
         and c["target"]["browser_port"] not in (setup["listen_port"],setup["peer_port"]),"operator_release_binding")
    need(review["format"]==REVIEW and review["inspection_only"] is True and review["startup_allowed"] is False
         and review["pair"]==c["pair"] and review["classification_sha256"]==c["selection"]["classification_sha256"]
         and review["selection_sha256"]==c["selection"]["selection_sha256"]
         and review["selection_file_sha256"]==file_sha(c["selection"]["manifest"])
         and review["conversion_file_sha256"]==file_sha(ac["peer_readiness"]),"operator_prepared_review_binding")
    # All exact paths/credential selectors and signed setup choices travel in
    # these digests, not in chat logs. The report's own 'allowed' flag is NEVER a grant.
    return digest({"format":"amadeus-operator-evidence-282-v1","node":c["node"],"pair":c["pair"],"epoch":c["epoch"],
        "config":config.digest,"installation":spec["installation_sha256"],"root_pin":spec["root_pin"],
        "release":att,"cold_review":digest(review),"retirement_sha256":setup["retirement_sha256"],
        "scope":"internal-only","old_qq":"held","new_external_channels":[]})

def check_initial(store,review):
    # First provisioning only: subsequent ordinary writes are allowed. On
    # restart the protected peer ledger + witness check the continuing lineage.
    with store._tx() as (db,m):
        rows=[tuple(r) for r in db.execute("SELECT node,seq,wire,body FROM events ORDER BY node,seq")]
        need(old._hash(rows)==review["target_manifest"] and not db.execute("SELECT 1 FROM components WHERE kind NOT IN ('user','agenda') LIMIT 1").fetchone(),
             "operator_initial_conversion_mismatch")

class Unavailable(LoopbackModel):
    def __init__(self):self.model="local-disabled"
    def ready(self):return False
    def weights(self):return None
    def generate(self,*a,**kw):raise ValueError("local_model_not_enabled")

class AuthorizedDaily(Daily):
    def __init__(self,gate,store,index,models,*,formal_memory=None):
        self.admission=gate;self.web_access_check=None;self.formal_memory=formal_memory;super().__init__(store,index,models=models,**(formal_memory.options() if formal_memory else {}))
    def check(self):self.admission.require_ready();super().check()
    def edit(self,d):
        with self.admission.admitted():return super().edit(d)
    def withdraw(self,*args,**kw):
        with self.admission.admitted():return super().withdraw(*args,**kw)
    def state(self,private=False):
        with self.admission.admitted():return super().state(private)
    def memory(self,q):
        with self.admission.admitted():return super().memory(q)
    def access(self,host,token,lane,*,private=False):
        parent=super().access(host,token,lane,private=private)
        @contextmanager
        def guard():
            # Order everywhere: browser host lock -> admission gate -> native
            # store. Neither network I/O nor expensive model generation lives
            # inside the short session/prompt/commit guard.
            with host.gate,self.admission.admitted(),parent.guard():
                if self.web_access_check is not None:self.web_access_check()
                if self.formal_memory is not None and not private:self.formal_memory.check()
                yield
                if self.formal_memory is not None and not private:self.formal_memory.check()
                if self.web_access_check is not None:self.web_access_check()
        return LocalAccess(parent.channel,guard,mode=parent.mode,route=parent.route)

def _caps(c):
    from .web_component_formal_memory307 import validate_flags
    caps=c["capabilities"];validate_flags(c)
    from .web_component_formal_media309 import validate_caps
    validate_caps(c)
    k=caps["llm"]["kind"]
    need(k=="disabled" or c["node"]=="pc" and k=="pc-local","operator_local_text_only")
    return k=="pc-local"

class _InternalServer(Server):
    # POSIX CLOSE/TIME_WAIT must not prevent an authenticated cold restart.
    # No SO_REUSEPORT; a concurrent listener still fails. Windows keeps exclusive binds.
    allow_reuse_address=os.name=="posix"

@contextmanager
def internal_browser(cfg,password,store,index,witness,gate,model,*,allow_text,optional_web_routes=None,optional_qq=None,optional_memory=None,optional_semantic_peer=None,optional_media_config=None):
    need(type(gate) is dual.FormalDualGate and gate.store is store and gate.witness is witness
         and isinstance(model,LoopbackModel) and type(password) is str and 16<=len(password)<=128,"operator_authorized_browser_required")
    context=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER);context.minimum_version=ssl.TLSVersion.TLSv1_2
    context.load_cert_chain(cfg.cert,cfg.key,password=web_lan._reject_encrypted_key)
    with ExitStack() as stack:
        s=_InternalServer(cfg.port,password.encode("utf8"),address="127.0.0.1",tls=context);stack.callback(s.server_close)
        # Reuse the same RLock as the peer admission gate. Existing request handlers
        # lock host then native store; no store->other gate inversions.
        s.gate=gate.lock
        day=s.daily=AuthorizedDaily(gate,store,index,(model,),formal_memory=optional_memory);stack.callback(day.close_idle)
        day.bind_witness(witness);s.node=store.node
        if optional_memory is not None:
            stack.callback(optional_memory.close);optional_memory.bind(day)
        if optional_semantic_peer is not None:
            from .web_component_peer_semantic308 import InstalledSemanticPeer
            need(type(optional_semantic_peer) is InstalledSemanticPeer,"operator_semantic_peer_install_required")
            stack.enter_context(optional_semantic_peer.mount(day))
        # Do not install optional media providers.
        # Only the explicitly listed owner/session and local UI routes exist.
        # Never activate QQ, bridge, admin, cloud, media, polling or a private fallback.
        web_routes={"/api/current76/new","/api/current76/show","/api/current76/stop","/api/current76/speak","/api/live/settings"}
        class Guard(Handler):
            def _guard(self):gate.require_ready()
            def _reply(self,*a,**kw):
                try:
                    self._guard()
                    if self.command=="POST" and self.path in web_routes and s.daily.web_access_check is not None:s.daily.web_access_check()
                    if self.command=="POST" and self.path in ("/api/current76/new","/api/current76/show") and s.daily.formal_memory is not None:s.daily.formal_memory.check()
                except (ValueError,OSError,sqlite3.Error):
                    return super()._reply(503,b'{"error":"operator_unavailable"}',"application/json")
                return super()._reply(*a,**kw)
            def _get(self):
                self._guard()
                need(self.path in STATIC or self.path in ("/api/session","/api/state","/api/live/settings","/api/live/status","/api/devices"),"operator_route_closed")
                return super()._get()
            def _post(self):
                self._guard()
                paths={"/api/login","/api/logout","/api/agenda","/api/delete","/api/history","/api/live/memory/query"}
                if allow_text:paths.update(("/api/current76/new","/api/current76/show","/api/current76/stop"))
                if allow_text and s.daily.web_access_check is not None:
                    paths.update(("/api/current76/speak","/api/live/settings"))
                    if self.path in web_routes:s.daily.web_access_check()
                need(self.path in paths,"operator_route_closed")
                return super()._post()
            def _dispatch(self,action):
                def safe():
                    try:action()
                    except (ValueError,OSError,sqlite3.Error):raise web._Problem(503,"operator_unavailable") from None
                return super()._dispatch(safe)
            def do_HEAD(self):self.send_error(405)
        need(optional_web_routes is None or optional_qq is None,"operator_one_optional_mount")
        if optional_qq is not None:
            from .web_component_operator_qq290 import QQCloudMount
            if type(optional_qq) is not QQCloudMount:
                from .web_component_shared_pc293 import SharedQQWebMount
                need(type(optional_qq) is SharedQQWebMount,"operator_reviewed_qq_mount_required")
            s.RequestHandlerClass=optional_qq.attach(s,Guard)
        elif optional_web_routes is None:s.RequestHandlerClass=Guard
        else:
            from .web_component_formal_web_routes import FormalRouteMount
            need(type(optional_web_routes) is FormalRouteMount,"operator_reviewed_web_routes_required")
            s.RequestHandlerClass=optional_web_routes.attach(s,Guard)
        if optional_media_config is not None:
            from .web_component_formal_media309 import install as install_media
            s.RequestHandlerClass=install_media(s,s.RequestHandlerClass,gate,optional_media_config,shared=optional_qq)
        worker=Thread(target=s.serve_forever,kwargs={"poll_interval":.1},daemon=True);worker.start()
        try:
            if optional_qq is not None:optional_qq.start()
            yield s
        finally:
            try:
                if optional_qq is not None:optional_qq.close()
                if optional_web_routes is not None:optional_web_routes.close()
            finally:gate.close();s.shutdown();worker.join(5)
            with s.gate:day.clear()

def poll_admitted_peer(gate,port,lane,native):
    """Keep existing admission on temporary, unauthenticated transport absence only."""
    # Same narrow transport marker used by cold startup. A remote SSH listener
    # can survive its forwarded target, producing EOF/reset before a handshake.
    # Do NOT swallow generic SSL errors, signed denials or post-handshake I/O.
    with tls.cold_peer_connect_wait():
        try:advance(gate,port,lane,native)
        except tls.ColdPeerUnavailable:pass
    try:gate.require_ready()
    except ValueError as e:
        # A known peer withdrawal still in transit remains a fixed 503.
        # Native recovery continues only under fresh signed maintenance scope.
        if str(e) not in ("enrolled_dual_peer_withdrawal_pending","enrolled_dual_cold_peer_required"):raise


def _release_activation_context(action,pins,release_activation):
    """New fixed launcher always supplies complete forward proof, never a flag."""
    launcher=Path(r"C:\Program Files\Amadeus-Release333\component_release_boot333.py"
                  if os.name=="nt" else "/etc/amadeus-release333/component_release_boot333.py")
    main=getattr(sys.modules.get("__main__"),"__file__",None)
    selected=type(main) is str and Path(main)==launcher
    # This NEW #333 source slot is not runnable by the legacy #282 bootstrap.
    # Frozen old sources/launcher stay untouched; the new release must never
    # take a legacy path that omits signed bilateral applied receipts.
    need(selected and release_activation is not None,"operator_release_activation_required")
    fields={"old","request","receipts","approval","reviewed_evidence","reviewed_evidence_sha256",
            "selector_approval","applied_receipts","actual_old_pin_sha256","actual_new_pin_sha256"}
    need(action=="run-internal" and type(release_activation) is dict and set(release_activation)==fields,
         "operator_release_activation_required")
    from . import web_component_release_host333 as host
    host._trusted_origin(pins)
    return host


def installed_run(action,pins,config_obj,setup_obj,attested,*,new_metadata=None,release_activation=None):
    """Only called from the isolated OS-pinned bootstrap. Even a self-chosen
    installation file cannot grant signed enrollment, persistent old fences, or cold peer admission.
    """
    from .web_component_dual_witness import native_snapshot
    release_host=_release_activation_context(action,pins,release_activation)
    running_origins(pins["slot"]);cfg=op.parse_config(config_obj);c=cfg.obj;s=install_shape(setup_obj)
    semantic_peer=action.endswith("-semantic")
    if semantic_peer:
        action=action.removesuffix("-semantic")
        need(action in ("run-internal","run-internal-qq","run-internal-web-qq","run-internal-qq-features","run-internal-web-qq-features")
             and (c["node"]=="pc" or action!="run-internal"),"operator_semantic_peer_mode")
    need(action in ("prepare-evidence","provision-peer-ledger","bind-pc-credentials","bind-pc-managed-credentials","run-internal","run-internal-web-routes","provision-qq","run-internal-qq","run-internal-web-qq","run-internal-qq-features","run-internal-web-qq-features"),"operator_action")
    if (action.startswith("run-internal") or action=="provision-qq") and os.name=="posix":
        need(os.geteuid()!=0,"operator_nonroot_daily_service_required")
    local_text=_caps(c)
    # An empty/missing owner installation does not probe any old real state.
    anchor=installed_anchor(Path(s["root_public"]),pins["root_pin"])
    crypto=auth.OpenSSLVerifier(s["openssl"],s["openssl_sha256"])
    ac=c["activation"];review=obj(ac["cold_backup_manifest"]);sha=evidence(cfg,s,pins,attested,review)
    if action!="prepare-evidence":
        profile=dual.FormalDualProfile(anchor,obj(s["enrollment"]),obj(ac["record"]),crypto);en,grant,_=profile.validate()
        need(grant["config_sha256"][c["node"]]==cfg.digest and grant["evidence_sha256"][c["node"]]==sha
             and en["epoch"]==c["epoch"] and en["pair"]==c["pair"],"operator_signed_install_mismatch")
    scope={"node":c["node"],"pair":c["pair"],"epoch":c["epoch"],"root_pin":pins["root_pin"]}
    if action in ("bind-pc-credentials","bind-pc-managed-credentials"):
        identity_path=Path(s["device_identity"]);key=en["roles"][c["node"]]["key"]
        need(c["node"]=="pc" and os.name=="nt","operator_windows_pc_required")
        if action=="bind-pc-managed-credentials":
            from tools.component_pc_managed316 import bind_managed_runtime
            need(sys.stdin.isatty(),"operator_interactive_credentials_required")
            def login_once():
                first=getpass("Daily browser login password: ")
                second=getpass("Repeat daily browser login password: ")
                need(first==second,"operator_browser_password_confirmation")
                return first
            bind_managed_runtime(scope,identity_path,key,crypto,login_once)
        else:credentials(scope,device_identity=identity_path,expected_public_key=key,crypto=crypto,provision=True)
        print('{"node_credentials_saved":true,"started":false}');return 0
    # Certificate hashes+identity must come from a trusted real layout, not a
    # marker self-declared in browser JSON. Old fleet restart remains disabled.
    retired=LegacyPathFence.from_manifest(Path(ac["old_writer_proof"]),expected_sha256=s["retirement_sha256"],node=c["node"],pair=c["pair"],epoch=c["epoch"])
    if (action.startswith("run-internal") or action=="provision-qq") and c["node"]=="cloud":retired.require_service_identity()
    retired.check_cold();paths=retired.retired_files()
    node,sync=op._spec(c);spec=validate_existing(node,synthetic_fixture=False)
    need(sync.node=="cloud" or sync.poll_seconds is not None,"operator_continuous_sync_required")
    need(sync.port not in (s["listen_port"],s["peer_port"]),"operator_separate_sync_lane")
    with ExitStack() as st:
        held=st.enter_context(HeldLegacy(c,review["file_hashes"],paths))
        lease=st.enter_context(_ServiceLease(spec.state))
        def fence():retired.check();held.check();lease.check()
        witness=ComponentExternalWitness(spec.witness,spec.pair)
        store=WitnessBoundStore(spec.data,spec.floor,pair=spec.pair,node=spec.node,witness=witness);st.callback(store.close)
        from .web_component_candidate_provision import verify_prepared
        if action in ("prepare-evidence","provision-peer-ledger"):
            verify_prepared(spec.state,review,cfg.digest,s["retirement_sha256"])
        if action=="prepare-evidence":
            check_initial(store,review);snap=native_snapshot(store,witness,c["epoch"])
            from .p9_pilot import certificate_id
            output=Path(new_metadata)
            need(output.is_absolute() and output.resolve()==output and not os.path.lexists(output),"operator_new_metadata_required")
            _directory(output.parent,protected=True)
            lane=s["server_lane"]
            metadata={"node":spec.node,"pair":spec.pair,"epoch":c["epoch"],"initial":snap,
                      "server_lane":{"ca_pin":certificate_id(lane["ca"]),"server_pin":certificate_id(lane["cert"]),
                                     "client_pin":lane["peer_sha256"]},"config_sha256":cfg.digest,"evidence_sha256":sha}
            with os.fdopen(os.open(output,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600),"wb") as f:
                f.write(canonical(metadata));f.flush();os.fsync(f.fileno())
            print(json.dumps({"prepared":True,"node":spec.node,"config_sha256":cfg.digest,"evidence_sha256":sha,
                              "initial_state_sha256":dual.a.digest(snap),"startup_allowed":False}));return 0
        kw=dict(profile=profile,node=spec.node)
        if action=="provision-peer-ledger":
            check_initial(store,review)
            dual.FormalPeerLedger.provision(Path(s["ledger"]),Path(s["ledger_floor"]),**kw,store=store,witness=witness,
                                            config_sha256=cfg.digest,evidence_sha256=sha,fence_check=fence)
            print('{"provisioned":true,"started":false}');return 0
        ledger=dual.FormalPeerLedger.open(Path(s["ledger"]),Path(s["ledger_floor"]),**kw)
        if release_host is not None:
            args=dict(release_activation);old=args.pop("old")
            fence()
            completed=release_host.verify_runtime_local(old,profile,node=spec.node,store=store,
                        witness=witness,ledger=ledger,lease=lease,**args)
            need(type(completed) is dict and completed.get("activation_ready") is True
                 and completed.get("node")==spec.node and completed.get("binding")==ledger.binding
                 and completed.get("startup_allowed") is False and completed.get("external_channels_authorized") is False,
                 "operator_release_activation_required")
            fence()
        secret,password=credentials(scope,device_identity=Path(s["device_identity"]),
                                    expected_public_key=en["roles"][spec.node]["key"],crypto=crypto)
        signer=EncryptedIdentitySigner(Path(s["device_identity"]),spec.node,en["roles"][spec.node]["key"],crypto,lambda:secret)
        gate=dual.FormalDualGate(store,witness,ledger,profile,node_config_sha256=cfg.digest,prepared_evidence_sha256=sha,signer=signer,fence_check=fence)
        st.callback(gate.close)
        native=st.enter_context(maintenance(sync,spec,gate,lease))
        server=signed_listener(gate,s["server_lane"],s["listen_port"]);st.callback(server.server_close)
        th=Thread(target=server.serve_forever,kwargs={"poll_interval":.1},daemon=True);th.start()
        st.callback(lambda srv=server,t=th:(srv.shutdown(),t.join(5)))
        print('{"state":"awaiting_fresh_peer","browser_open":false}',flush=True)
        stop=Event()
        def alert(*_):stop.set()
        for sig in (signal.SIGINT,signal.SIGTERM):
            prev=signal.signal(sig,alert);st.callback(signal.signal,sig,prev)
        if not await_fresh_peer(gate,s["peer_port"],s["client_lane"],native,stop):return 0
        index=ComponentMemoryIndex(spec.index,store);st.callback(index.close)
        from .web_component_formal_media309 import presented,ComponentPresentedLoopbackModel
        model_type=ComponentPresentedLoopbackModel if presented(c) else LoopbackModel
        model=model_type(c["capabilities"]["llm"]["model"]) if local_text else Unavailable()
        qq_optional=None;channel=None
        if action in ("provision-qq","run-internal-qq","run-internal-web-qq","run-internal-qq-features","run-internal-web-qq-features"):
            from .web_component_operator_qq290 import InstalledQQ,QQCloudMount
            channel=InstalledQQ(gate,profile,other_ports=(spec.port,sync.port,s["listen_port"],s["peer_port"]))
            if action=="provision-qq":
                channel.provision(review);print('{"qq_prepared":true,"production_channel_started":false}');return 0
            if spec.node=="pc":
                st.enter_context(channel.pc_listener())
            else:
                if action in ("run-internal-web-qq","run-internal-web-qq-features"):
                    from .web_component_shared_pc293 import SharedQQWebMount
                    qq_optional=SharedQQWebMount(channel,review,media_config=cfg);local_text=True
                else:qq_optional=QQCloudMount(channel,review)
                if action.endswith("-features"):qq_optional.prepare_features()
                model=qq_optional.model
        optional=None
        if action=="run-internal-web-routes":
            from .web_component_formal_web_routes import installed_mount
            optional=installed_mount(gate);st.callback(optional.close)
        from .web_component_formal_memory307 import installed as install_memory
        memory=install_memory(gate,profile,cfg,model)
        if memory is not None:st.callback(memory.close)
        peer_semantic=None
        if semantic_peer:
            from .web_component_peer_semantic308 import InstalledSemanticPeer
            reserved=[spec.port,sync.port,s["listen_port"],s["peer_port"]]
            if channel is not None:
                reserved.append(channel.live["peer_port"] if spec.node=="cloud" else channel.retention["port"])
            peer_semantic=InstalledSemanticPeer(gate,other_ports=reserved)
        with internal_browser(spec,password,store,index,witness,gate,model,allow_text=local_text,optional_web_routes=optional,optional_qq=qq_optional,optional_memory=memory,optional_semantic_peer=peer_semantic,optional_media_config=cfg) as server:
            print(json.dumps({"state":"internal_ready","origin":server.origin,"ordinary_local_text":local_text,
                              "optional_web_routes":optional is not None,"qq_selected":qq_optional is not None,
                              "qq_delivery_confirmed":False}),flush=True)
            while not stop.wait(sync.poll_seconds or 5):
                poll_admitted_peer(gate,s["peer_port"],s["client_lane"],native)
    return 0

def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("--cloud-cold",required=True);p.add_argument("--pc-cold",required=True)
    p.add_argument("--cold-approval",required=True);p.add_argument("--selection-file",required=True);p.add_argument("--conversion-manifest",required=True)
    p.add_argument("--new-private-report",required=True);p.add_argument("--confirm-approved-detached-review",action="store_true",required=True)
    a=p.parse_args(argv)
    try:
        dst=Path(a.new_private_report)
        need(dst.is_absolute() and dst.resolve()==dst and not os.path.lexists(dst),"operator_new_private_report")
        _directory(dst.parent,protected=True)
        for folder in (a.cloud_cold,a.pc_cold,Path(a.conversion_manifest).parent):
            need(Path(folder)!=dst.parent and Path(folder) not in dst.parents,"operator_report_outside_source")
        r=review_cold(a.cloud_cold,a.pc_cold,a.cold_approval,a.selection_file,a.conversion_manifest)
        with os.fdopen(os.open(dst,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600),"wb") as f:
            f.write(canonical(r));f.flush();os.fsync(f.fileno())
        print(json.dumps({"stored":True,"inspection_only":True,"selected_count":r["selected_count"],"startup_allowed":False}))
        return 0
    except (ValueError,OSError,KeyError,TypeError) as e:
        v=str(e);print(json.dumps({"stored":False,"code":v if op.HEX.fullmatch(v) else "operator_review_refused"}));return 1
if __name__=="__main__":raise SystemExit(main())

