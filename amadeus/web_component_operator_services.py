"""Internal AMF2 event transport and noninteractive node credentials for #282.
No external-channel authorization is inferred from the native peer connection.
"""
from contextlib import ExitStack, contextmanager
from getpass import getpass
from hashlib import sha256
import json,os,ssl,sys
from pathlib import Path
from threading import Event,Thread
from . import web_private_tls as tls
from .p9_pilot import certificate_id
from .web_component_operator_binding import need,canonical,_read
from .web_component_synced_host import _GuardedLink
from .web_component_transport import PeerReceipt
from .web_component_persistent_host import _directory,_regular,_separate,_no_inspection

def _valid_secrets(v):
    need(type(v) is list and len(v)==2 and all(type(i) is str and 16<=len(i)<=128 and i.isprintable() for i in v),"operator_credential_unavailable")
    return tuple(v)

def credentials(scope,*,device_identity=None,expected_public_key=None,crypto=None,provision=False):
    """Node signer + private browser login ONLY, never the root or owner signing key."""
    if os.name=="nt":
        from .web_pc_bridge import _dpapi_protect,_dpapi_unprotect
        need(scope["node"]=="pc","operator_windows_pc_required")
        home=Path.home().resolve()/"AppData"/"Local";_directory(home)
        folder=home/"Amadeus-Control282";p=folder/("credentials-"+scope["epoch"]+".dpapi")
        managed_marker=(device_identity is not None and os.path.lexists(Path(device_identity)/"managed-node.dpapi"))
        if provision:
            need(not managed_marker,"managed_pc_use_managed_bind")
            need(sys.stdin.isatty(),"operator_interactive_credentials_required")
            if not folder.exists():folder.mkdir(mode=0o700)
            _directory(folder,protected=True)
            vals=list(_valid_secrets([getpass("Node signing-key passphrase: "),getpass("Loopback browser password: ")]))
            enc=_dpapi_protect(canonical({"scope":scope,"secrets":vals}))
            with os.fdopen(os.open(p,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600),"wb") as f:
                f.write(enc);f.flush();os.fsync(f.fileno())
            return
        _directory(folder,protected=True);raw=_read(p,32768)[0]
        def strict_pairs(rows):
            result={}
            for k,value in rows:
                need(k not in result,"operator_credential_binding");result[k]=value
            return result
        v=json.loads(_dpapi_unprotect(raw),object_pairs_hook=strict_pairs)
        need(type(v) is dict and v.get("scope")==scope,"operator_credential_binding")
        if set(v)=={"scope","secrets","managed"}:
            from tools.component_pc_managed316 import validate_managed_runtime
            need(device_identity is not None and expected_public_key is not None and crypto is not None,
                 "managed_pc_runtime_signed_identity_required")
            from tools.component_identity_workflow295 import protect
            protect(folder,p)
            return validate_managed_runtime(scope,device_identity,expected_public_key,crypto,v)
        need(set(v)=={"scope","secrets"} and not managed_marker,"operator_credential_binding")
        return _valid_secrets(v["secrets"])
    need(not provision and sys.platform.startswith("linux") and scope["node"]=="cloud","operator_loadcredential_required")
    # An explicit managed cloud identity marker is authoritative; never
    # silently downgrade to separate old plaintext-at-runtime credentials.
    from . import web_component_systemd_credential317 as m
    binding=m.marker(Path(device_identity),expected_public_key) if device_identity is not None else None
    if binding is not None:return m.load(scope,binding)
    need(not os.path.lexists(m.BASE/m.NAME),"managed_cloud_marker_required")
    # Legacy uses the SAME service mount permission checks as managed:
    # real systemd ACLs are 0550/0440 with only a named service user,
    # not ordinary owner-only 0700/0600 files.
    return m.legacy_load(scope)

class _FormalLink(_GuardedLink):
    # Never let the older fixture attest() become authority. Gate lock always
    # precedes store lock; no key operation or network call holds either lock.
    def __init__(self,gate,store,receipt,lease,alive):
        super().__init__(store,receipt,lease,alive);self.gate=gate
    def attest(self):
        with self.gate.lock:
            self.gate.require_recovery_lane()
            return super().attest()
    def _offer(self,after):
        with self.gate.recovery_admitted():return super()._offer(after)
    def _accept(self,obj):
        with self.gate.recovery_admitted():return super()._accept(obj)

class _FormalPeerServer(tls._PeerServer):
    allow_reuse_address=os.name=="posix"

def _peer_listener(handler,port,lane):
    # Same pinned mTLS setup, bounded clients and hostname as make_server();
    # only POSIX restart-time socket choice changes. No parallel live binding.
    tls._endpoint("127.0.0.1",port,ephemeral=True)
    ctx,pin=tls._credentials(lane["ca"],lane["cert"],lane["key"],lane["peer_sha256"],server=True)
    return _FormalPeerServer(port,handler,ctx,pin)

def signed_listener(gate,config,port):
    from . import web_component_dual_witness as signed
    return _peer_listener(signed._handler(gate),port,gate._lane(config,server=True))

class Maintenance:
    def __init__(self,link,spec,mtls):self.link,self.spec,self.mtls=link,spec,mtls
    def exchange(self):
        # PC initiates, both roles send/ingest from receive watermarks;
        # a stable second exchange lets the server see the final acknowledgement.
        if self.spec.node!="pc":return
        stable=None
        for _ in range(8):
            r=self.link.sync_once(port=self.spec.port,config=self.mtls)
            vector=tuple(r[k] for k in ("head","received","peer_head","peer_ack"))
            if r["settled"] and vector==stable:return
            stable=vector if r["settled"] else None

@contextmanager
def maintenance(spec,cfg,gate,lease):
    need(spec.node==cfg.node==gate.node and spec.pair==cfg.pair==gate.store.pair,"operator_peer_binding")
    _regular(spec.receipt,protected=True);_directory(spec.receipt.parent,protected=True);_no_inspection(spec.receipt.parent)
    _separate(cfg.state,cfg.floor.parent,cfg.witness.parent,spec.receipt.parent,gate.ledger.path.parent,gate.ledger.floor.parent)
    ca,cert,key=(_regular(getattr(spec,k),protected=(k=="key")) for k in ("ca","cert","key"))
    need(certificate_id(cert)==spec.local_sha256 and len({certificate_id(ca),certificate_id(cert),certificate_id(cfg.cert),spec.peer_sha256})==4,"operator_native_tls_identity")
    tls._credentials(ca,cert,key,spec.peer_sha256,server=spec.node=="cloud")
    lane={"ca":ca,"cert":cert,"key":key,"peer_sha256":spec.peer_sha256}
    receipt=PeerReceipt(spec.receipt,gate.store)
    with ExitStack() as st:
        alive=Event();alive.set()
        link=_FormalLink(gate,gate.store,receipt,lease,alive)
        if spec.node=="cloud":
            from . import web_component_transport as native
            srv=_peer_listener(native._handler(link),spec.port,native._admit_tls(lane));st.callback(srv.server_close)
            th=Thread(target=srv.serve_forever,kwargs={"poll_interval":.1},daemon=True);th.start()
            st.callback(lambda:(srv.shutdown(),th.join(5)))
        try:yield Maintenance(link,spec,lane)
        finally:
            alive.clear()
            with link._single:pass

_TRANSIENT={"dual_local_changed","dual_challenge_replay_or_changed","dual_recovery_sync_required"}
def advance(gate,port,lane,native):
    """Exchange signed current metadata first. Never send native bodies solely on a remembered handshake."""
    try:gate.reconcile(port,lane)
    except ValueError as e:
        if str(e) not in _TRANSIENT:raise
        if str(e)!="dual_recovery_sync_required":return False
    native.exchange()
    # The first handshake while divergent authorizes ONLY the recovery lane.
    # If it did not confirm yet, take a fresh handshake on next iteration.
    try:gate.require_ready()
    except ValueError as e:
        if str(e) in ("enrolled_dual_cold_peer_required","enrolled_dual_peer_withdrawal_pending"):return False
        raise
    return True


def await_fresh_peer(gate,port,lane,native,stop):
    """Wait for complete signed admission; no browser or channel before readiness."""
    while not stop.is_set():
        with tls.cold_peer_connect_wait():
            try:
                if advance(gate,port,lane,native):return not stop.is_set()
            except tls.ColdPeerUnavailable:
                # No authenticated transport yet. Retry the complete exchange
                # with fresh signed admission on the next tick, not an old nonce.
                pass
        if stop.wait(1):return False
    return False

