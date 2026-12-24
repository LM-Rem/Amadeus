"""Offline s5 formal activation record verifier; NOT a deployment or start gate.

Real signing identities must be enrolled out-of-band by a trusted owner control
root. The production host must obtain a fresh live independent-witness proof
and consume a monotone fence there; that adapter is not implemented. Therefore
even a valid documentary chain cannot authorize a production service here.
"""
from dataclasses import dataclass
from datetime import date
from pathlib import Path,PurePosixPath
from tempfile import TemporaryDirectory
from hashlib import sha256
from collections import OrderedDict
from uuid import UUID
import base64,json,os,re,stat,subprocess,time

FORMAT="amadeus-s5-formal-activation-record-v1"
ENROLL="amadeus-s5-activation-enrollment-v1"
PURPOSES=("synthetic-only","formal-production")
ROLES=("owner","cloud","pc","witness")
NODES=("cloud","pc")
HEX=re.compile(r"[0-9a-f]{64}\Z")
SIG=re.compile(r"[0-9a-f]{128}\Z")
MAX_AGE=2*60*60*1000
CHALLENGE_LIFE=90000
LATEST_LIFE=15000
LIMIT=2048
DER_PREFIX=bytes.fromhex("302a300506032b6570032100")
STOPPED={"pc":{"pc_replica","pc_bridge","pc_sync","all_old_writers","inflight_classified"},
         "cloud":{"cloud_edge","cloud_daily","cloud_peer","all_qq_writers","all_old_writers","inflight_classified"}}
QQ_FILES={"inbox","dialogue","proactive","daily_cloud"}
QQ_STATES={"inbox":("pending","claimed","done","uncertain","expired","other"),"dialogue":("reserved","held","done","other"),
           "proactive":("queued","approved","evaluating","reserved","sent","uncertain","cancelled","expired","denied","failed","other")}
PHASES=("aligned","stopped","cold","inspected","converted","ready","final")
APPROVALS=("align","freeze","cold_backup","inspect_shadow","select","convert","prepare","activate")

def need(ok,code):
    if not ok:raise ValueError(code)
def _obj(x,keys):
    need(type(x) is dict and set(x)==set(keys),"activation_shape");return x
def _uuid(x):
    try:
        if type(x) is str and str(UUID(x))==x:return x
    except ValueError:pass
    raise ValueError("activation_identity")
def _hex(x):
    need(type(x) is str and HEX.fullmatch(x) is not None,"activation_digest");return x
def _n(x,maximum=2**63-1):
    need(type(x) is int and 0<=x<=maximum,"activation_counter");return x
def _flags(x,keys):
    need(all(v is True for v in _obj(x,keys).values()),"activation_fence_unproven")
def _json(x):return json.dumps(x,ensure_ascii=True,sort_keys=True,separators=(",",":"),allow_nan=False)
def digest(x):return sha256(_json(x).encode("ascii")).hexdigest()
def _same(a,b):return _json(a)==_json(b)
def message(kind,purpose,payload):
    need(kind in ("enrollment","proof") and purpose in PURPOSES,"activation_domain")
    return b"Amadeus/s5/activation/v1\0"+kind.encode("ascii")+b"\0"+purpose.encode("ascii")+b"\0"+_json(payload).encode("ascii")
def _public_key(encoded):
    need(type(encoded) is str and len(encoded)==60,"activation_ed25519_key")
    try:der=base64.b64decode(encoded,validate=True)
    except ValueError:raise ValueError("activation_ed25519_key") from None
    need(len(der)==len(DER_PREFIX)+32 and der.startswith(DER_PREFIX) and base64.b64encode(der).decode("ascii")==encoded,"activation_ed25519_key")
    return der
def _pin(encoded):return sha256(_public_key(encoded)).hexdigest()
def _file_sha(p):
    st=p.lstat();need(stat.S_ISREG(st.st_mode) and p.resolve()==p and 0<st.st_size<=64*1024*1024,"activation_crypto_binary")
    with p.open("rb") as f:
        h=sha256()
        for b in iter(lambda:f.read(1024*1024),b""):h.update(b)
    now=p.lstat();need((st.st_dev,st.st_ino,st.st_size,st.st_mtime_ns)==(now.st_dev,now.st_ino,now.st_size,now.st_mtime_ns),"activation_crypto_binary")
    return h.hexdigest()

class OpenSSLVerifier:
    """Existing explicit pinned OpenSSL executable; public Ed25519 verification
    only, no signing key/config discovery, network, install, or shell.
    """
    def __init__(self,executable,expected_sha):
        p=Path(executable)
        need(p.is_absolute() and p.resolve()==p and _file_sha(p)==_hex(expected_sha),"activation_crypto_binary")
        self.path=p;self.sha=expected_sha
        self._cache=OrderedDict()
    def verify(self,key,data,signature):
        der=_public_key(key);need(type(data) is bytes and 0<len(data)<=1024*1024 and type(signature) is str and SIG.fullmatch(signature) is not None,"activation_signature_shape")
        need(_file_sha(self.path)==self.sha,"activation_crypto_binary")
        cache_key=sha256(der+data+bytes.fromhex(signature)).digest()
        if cache_key in self._cache:return
        env={k:v for k,v in os.environ.items() if k.upper() in ("SYSTEMROOT","WINDIR","COMSPEC","PATH","PATHEXT","TMP","TEMP","TMPDIR")}
        env["PATH"]=str(self.path.parent)+os.pathsep+env.get("PATH","")
        try:
            with TemporaryDirectory(prefix="amadeus-s5-public-proof-") as folder:
                p=Path(folder);(p/"key.der").write_bytes(der);(p/"message").write_bytes(data);(p/"signature").write_bytes(bytes.fromhex(signature))
                r=subprocess.run([str(self.path),"pkeyutl","-verify","-pubin","-keyform","DER","-inkey",str(p/"key.der"),"-rawin","-in",str(p/"message"),"-sigfile",str(p/"signature")],
                    cwd=p,env=env,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=10,
                    creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
                need(r.returncode==0,"activation_bad_signature")
        except (OSError,subprocess.TimeoutExpired):raise ValueError("activation_crypto_unavailable") from None
        while len(self._cache)>=128:self._cache.popitem(last=False)
        self._cache[cache_key]=True

@dataclass(frozen=True,repr=False)
class TrustAnchor:
    """Supplied by a trusted installation, NEVER extracted from an activation
    file, synthetic #247/#260 token, browser request or ordinary app setting.
    A caller-provided key pin alone cannot prove actual enrollment/fault domains.
    This module deliberately issues no real admission even if one is supplied.
    """
    purpose:str
    authority:str
    public_key:str
    pinned_sha256:str
    def __post_init__(self):
        need(self.purpose in PURPOSES and _pin(self.public_key)==_hex(self.pinned_sha256),"activation_root_pin")
        _uuid(self.authority)

def _envelope(envelope):
    _obj(envelope,("payload","signature"));return envelope["payload"]
def verify_enrollment(anchor,envelope,crypto,*,now_ms):
    need(type(anchor) is TrustAnchor and type(crypto) is OpenSSLVerifier,"activation_trusted_root_required")
    p=_obj(_envelope(envelope),("format","purpose","root","enrollment","roles","witness_outside_backup_domains","witness_durable","from_ms","until_ms"))
    need(p["format"]==ENROLL and p["purpose"]==anchor.purpose and p["root"]==anchor.authority and
         p["witness_outside_backup_domains"] is True and p["witness_durable"] is True,"activation_enrollment_or_third_domain")
    _uuid(p["enrollment"])
    need(_n(p["from_ms"])<=_n(now_ms)<=_n(p["until_ms"]) and p["until_ms"]>p["from_ms"],"activation_enrollment_expired")
    roles=_obj(p["roles"],ROLES)
    keys={anchor.pinned_sha256};ids={anchor.authority}
    for r,v in roles.items():
        _obj(v,("authority","domain","key","cert_pin"));_uuid(v["authority"]);_uuid(v["domain"])
        pk=_pin(v["key"]);need(pk not in keys and v["authority"] not in ids,"activation_distinct_authorities")
        keys.add(pk);ids.add(v["authority"])
        if r in NODES:_hex(v["cert_pin"])
        else:need(v["cert_pin"] is None,"activation_enrollment_cert")
    need(len({roles[x]["domain"] for x in ("cloud","pc","witness")})==3 and roles["cloud"]["cert_pin"]!=roles["pc"]["cert_pin"],
         "activation_independent_third_domain_required")
    crypto.verify(anchor.public_key,message("enrollment",anchor.purpose,p),envelope["signature"])
    return p,digest(envelope)

def _spec(s,enrolled):
    _obj(s,("pair","epoch","old_ids","cold_approval","selection_approval","lineage","selected_count","selected_digest","selection_policy_digest","selection_file_sha","inspection_manifest_sha","target_manifest",
            "artifact_sha","files_sha","launch_config","owner_binding","qq_policy","qq_floor","ca_pin"))
    p,e=_uuid(s["pair"]),_uuid(s["epoch"]);old=_obj(s["old_ids"],NODES)
    need(len({p,e,_uuid(s["cold_approval"]),_uuid(s["selection_approval"]),*(_uuid(old[n]) for n in NODES)})==6,"activation_new_pair_epoch_or_approval")
    _n(s["selected_count"],LIMIT)
    for k in ("lineage","selected_digest","selection_policy_digest","selection_file_sha","inspection_manifest_sha","target_manifest","artifact_sha","files_sha","owner_binding","qq_policy","ca_pin"):_hex(s[k])
    for v in _obj(s["launch_config"],NODES).values():_hex(v)
    q=_obj(s["qq_floor"],("day","cloud_used","proactive_attempted","cloud_cap","proactive_cap"))
    _day(q["day"])
    need(type(q["cloud_cap"]) is int and type(q["proactive_cap"]) is int and q["cloud_cap"]==q["proactive_cap"]==16,"activation_qq_floor")
    _n(q["cloud_used"],16);_n(q["proactive_attempted"],16)
    need(s["ca_pin"] not in {enrolled["roles"][n]["cert_pin"] for n in NODES},"activation_new_mtls_identity")
    return s

def _water(w):
    _obj(w,("head","received","confirmed","events","held","unstable"))
    for k,v in w.items():_n(v,LIMIT)
    need(w["head"]==w["confirmed"] and w["events"]==w["head"]+w["received"]<=LIMIT and w["held"]==w["unstable"]==0,"activation_old_watermark")
    return w
def _cross(w):
    a,b=(w[n] for n in NODES)
    need(a["head"]==b["received"] and b["head"]==a["received"] and a["events"]==b["events"],"activation_cross_watermark")
def _copies(x,fields):
    _obj(x,fields)
    for v in x.values():
        _obj(v,("original","copy"));need(_hex(v["original"])==_hex(v["copy"]),"activation_cold_digest_mismatch")
def _day(x):
    try:need(type(x) is str and date.fromisoformat(x).isoformat()==x,"activation_qq_day")
    except ValueError:raise ValueError("activation_qq_day") from None
    return x
def _qq(q,s):
    _obj(q,("files","day","cloud_cap","proactive_cap","cloud_used","proactive_attempted","owner_binding","policy","states"))
    _copies(q["files"],QQ_FILES)
    _day(q["day"])
    floor=s["qq_floor"]
    # A maintenance window crossing UTC+8 midnight must be re-reviewed with
    # a fresh explicit floor; never interpret the day change as budget reset.
    need(q["day"]==floor["day"] and _n(q["cloud_used"],16)>=floor["cloud_used"] and
         _n(q["proactive_attempted"],16)>=floor["proactive_attempted"],"activation_qq_floor_rollback_or_day_change")
    need(type(q["cloud_cap"]) is int and type(q["proactive_cap"]) is int and q["cloud_cap"]==q["proactive_cap"]==16 and
         _n(q["cloud_used"],16)<=16 and _n(q["proactive_attempted"],16)<=16 and q["owner_binding"]==s["owner_binding"] and
         q["policy"]==s["qq_policy"],"activation_qq_authority_or_budget")
    for k,v in _obj(q["states"],QQ_STATES).items():
        for n in _obj(v,QQ_STATES[k]).values():_n(n)
        need(v["other"]==0,"activation_qq_unknown_queue")
    need(not any(q["states"]["inbox"][x] for x in ("pending","claimed","uncertain"))
         and not any(q["states"]["dialogue"][x] for x in ("reserved","held"))
         and not any(q["states"]["proactive"][x] for x in ("queued","approved","evaluating","reserved","uncertain")),"activation_qq_unsettled")
def _target(t,s,node):
    _obj(t,("pair","node","head","received","revision","stamp","events","manifest","user_count","user_digest","legacy_assistant_count","other_count"))
    for k in ("head","received","events"):_n(t[k],LIMIT*3)
    for k in ("revision","user_count","legacy_assistant_count","other_count"):_n(t[k])
    _hex(t["stamp"])
    need(t["pair"]==s["pair"] and t["node"]==node and t["events"]==t["head"]+t["received"] and t["manifest"]==s["target_manifest"]
         and t["user_count"]==s["selected_count"] and t["user_digest"]==s["selected_digest"]
         and t["legacy_assistant_count"]==t["other_count"]==0,"activation_target_or_provenance")
def _files(x,s):
    need(type(x) is dict and 1<=len(x)<=512,"activation_file_manifest")
    for n,h in x.items():
        need(type(n) is str and 0<len(n)<=240 and re.fullmatch(r"[A-Za-z0-9_.\-/]+",n) is not None,"activation_file_manifest")
        pp=PurePosixPath(n);need(not pp.is_absolute() and str(pp)==n and not any(k in ("..",".") for k in pp.parts),"activation_file_manifest")
        _hex(h)
    need(digest(x)==s["files_sha"],"activation_code_manifest_changed")

class _Chain:
    def __init__(self,enrolled,enrollment_hash,crypto,spec,now):
        self.e=enrolled;self.eh=enrollment_hash;self.crypto=crypto;self.s=spec;self.now=now
        self.previous=digest({"enrollment":self.eh,"epoch":spec["epoch"],"old_ids":spec["old_ids"]})
        self.last=max(0,now-MAX_AGE);self.seen=set();self.deadline=now+MAX_AGE
    def proof(self,envelope,phase,role):
        p=_obj(_envelope(envelope),("format","purpose","enrollment","epoch","phase","signer","previous","body"))
        need(p["format"]==FORMAT and p["purpose"]==self.e["purpose"] and p["enrollment"]==self.eh and p["epoch"]==self.s["epoch"]
             and p["phase"]==phase and p["signer"]==role and p["previous"]==self.previous,"activation_chain_or_domain")
        b=p["body"];need(type(b) is dict,"activation_shape")
        at=_n(b.get("at_ms"));need(self.last<=at<=self.now and at<=self.deadline,"activation_proof_time")
        self.crypto.verify(self.e["roles"][role]["key"],message("proof",self.e["purpose"],p),envelope["signature"])
        self.last=at;self.previous=digest(envelope)
        return b
    def approve(self,envelope,scope,detail):
        b=self.proof(envelope,"approve:"+scope,"owner")
        _obj(b,("at_ms","expires_ms","decision","scope","detail"))
        _uuid(b["decision"]);need(b["decision"] not in self.seen and b["scope"]==scope and b["detail"]==digest(detail),"activation_owner_approval_scope")
        self.seen.add(b["decision"])
        exp=_n(b["expires_ms"]);need(b["at_ms"]<exp<=b["at_ms"]+MAX_AGE and self.now<=exp,"activation_owner_approval_expired")
        self.deadline=min(self.deadline,exp)
        return b
    def pair(self,proofs,phase):
        _obj(proofs,NODES);return {n:self.proof(proofs[n],phase,n) for n in NODES}

def verify_record(anchor,enrollment,record,crypto,*,latest_proof,verifier_nonce,prior_witness_sequence,now_ms=None):
    """Cryptographically verify the complete documentary activation chain.

    latest_proof must be a separate fresh witness-signed response to the
    verifier's own nonce, not a claim embedded in the record. The independent
    prior sequence must come from a trusted durable location, not the file.
    No live authoritative third-domain consume service is implemented: even a
    cryptographic success is a candidate verdict only, never a startup token.
    """
    now=_n(int(time.time()*1000) if now_ms is None else now_ms);_uuid(verifier_nonce);prior=_n(prior_witness_sequence)
    e,eh=verify_enrollment(anchor,enrollment,crypto,now_ms=now)
    r=_obj(record,("format","purpose","enrollment","spec","approvals","nodes","challenge","commit"))
    need(r["format"]==FORMAT and r["purpose"]==e["purpose"] and r["enrollment"]==eh,"activation_record_domain")
    s=_spec(r["spec"],e);A=_obj(r["approvals"],APPROVALS);N=_obj(r["nodes"],PHASES);c=_Chain(e,eh,crypto,s,now)
    c.approve(A["align"],"align",{"scope":"existing_pair_sync_only","old_ids":s["old_ids"],"qq_floor":s["qq_floor"]})
    aligned=c.pair(N["aligned"],"aligned")
    for n,b in aligned.items():
        _obj(b,("at_ms","identity","watermark"));need(b["identity"]==s["old_ids"][n],"activation_old_identity");_water(b["watermark"])
    water={n:b["watermark"] for n,b in aligned.items()};_cross(water)
    c.approve(A["freeze"],"freeze",{"aligned":digest(aligned),"scope":"stop_all_old_writers"})
    stopped=c.pair(N["stopped"],"stopped")
    for n,b in stopped.items():
        _obj(b,("at_ms","identity","watermark","stopped"))
        need(b["identity"]==s["old_ids"][n] and _same(b["watermark"],water[n]),"activation_old_changed_after_alignment");_flags(b["stopped"],STOPPED[n])
    approval=c.approve(A["cold_backup"],"cold_backup",{"stopped":digest(stopped),"scope":"private_detached_cold_copy"})
    need(approval["decision"]==s["cold_approval"],"activation_cold_owner_approval_binding")
    cold=c.pair(N["cold"],"cold")
    for n,b in cold.items():
        _obj(b,("at_ms","identity","approval","watermark","files","marker","stopped","qq","private_copy","ancillary_preserved"))
        need(b["identity"]==s["old_ids"][n] and b["approval"]==s["cold_approval"] and _same(b["watermark"],water[n]) and b["private_copy"] is True and b["ancillary_preserved"] is True,"activation_cold_binding")
        _flags(b["stopped"],STOPPED[n]);_copies(b["files"],("business","sync"));_hex(b["marker"])
        if n=="cloud":_qq(b["qq"],s)
        else:need(b["qq"] is None,"activation_qq_wrong_node")
    c.approve(A["inspect_shadow"],"inspect_shadow",{"cold":digest(cold),"scope":"bounded_detached_body_verification"})
    inspected=c.pair(N["inspected"],"inspected")
    for n,b in inspected.items():
        _obj(b,("at_ms","cold_digest","lineage","events","eligible_count","eligible_digest","source_equivalent","legacy_assistant_eligible"))
        need(b["cold_digest"]==digest(cold[n]) and b["lineage"]==s["lineage"] and _n(b["events"],LIMIT)==water[n]["events"]
             and b["source_equivalent"] is True and b["legacy_assistant_eligible"] is False and s["selected_count"]<=_n(b["eligible_count"],LIMIT),"activation_old_full_equivalence")
        _hex(b["eligible_digest"])
    need(inspected["cloud"]["eligible_count"]==inspected["pc"]["eligible_count"] and inspected["cloud"]["eligible_digest"]==inspected["pc"]["eligible_digest"],"activation_selection_source_mismatch")
    approval=c.approve(A["select"],"select",{"inspected":digest(inspected),"selected_count":s["selected_count"],"selected_digest":s["selected_digest"],"policy":s["selection_policy_digest"],"selection_file_sha":s["selection_file_sha"],"legacy_assistant_count":0})
    need(approval["decision"]==s["selection_approval"],"activation_selection_owner_approval_binding")
    c.approve(A["convert"],"convert",{"pair":s["pair"],"lineage":s["lineage"],"cold_approval":s["cold_approval"],"selection_file_sha":s["selection_file_sha"],"selected_digest":s["selected_digest"],"inspection_only":True})
    converted=c.pair(N["converted"],"converted")
    for n,b in converted.items():
        _obj(b,("at_ms","target","inspection_only","cold_approval","selection_file_sha","inspection_manifest_sha"));need(b["inspection_only"] is True and b["cold_approval"]==s["cold_approval"] and b["selection_file_sha"]==s["selection_file_sha"] and b["inspection_manifest_sha"]==s["inspection_manifest_sha"],"activation_new_slot_or_conversion_binding");_target(b["target"],s,n)
    targets={n:b["target"] for n,b in converted.items()};_cross(targets)
    c.approve(A["prepare"],"prepare",{"spec":digest(s),"converted":digest(converted),"scope":"isolated_ready_no_external_effects"})
    ready=c.pair(N["ready"],"ready")
    ready_flags={"old_fence_held","new_writers_closed","new_public_closed","new_qq_closed","new_provider_closed","no_external_effects","inspection_only"}
    for n,b in ready.items():
        _obj(b,("at_ms","target","artifact_sha","files","launch_config","mtls","qq_reused","flags"))
        need(_same(b["target"],targets[n]) and b["artifact_sha"]==s["artifact_sha"] and b["launch_config"]==s["launch_config"][n],"activation_new_slot_changed")
        _files(b["files"],s);_flags(b["flags"],ready_flags)
        peer="pc" if n=="cloud" else "cloud"
        expected={"pair":s["pair"],"node":n,"peer":peer,"ca_pin":s["ca_pin"],"own_pin":e["roles"][n]["cert_pin"],
                  "peer_pin":e["roles"][peer]["cert_pin"],"remote_head":targets[n]["received"],"peer_ack":targets[n]["head"],"two_way_verified":True}
        need(_same(b["mtls"],expected),"activation_mtls_or_receipt_unproven")
        need(_same(b["qq_reused"],cold["cloud"]["qq"] if n=="cloud" else None),"activation_qq_ledger_changed")
    c.approve(A["activate"],"activate",{"spec":digest(s),"ready":digest(ready),"cold":digest(cold),"internal_only":True,
                                      "external_channels":[],"new_spending":False,"reuse_qq_quotas":True})
    ch=c.proof(r["challenge"],"challenge","witness")
    _obj(ch,("at_ms","expires_ms","nonce","sequence","pair","domain","target_marks","pending","old_fences_confirmed"))
    nonce=_uuid(ch["nonce"]);seq=_n(ch["sequence"])
    marks={n:{k:targets[n][k] for k in ("head","received","revision","stamp")} for n in NODES}
    need(seq>prior and ch["pair"]==s["pair"] and ch["domain"]==e["roles"]["witness"]["domain"] and _same(ch["target_marks"],marks) and
         ch["pending"] is False and ch["old_fences_confirmed"] is True and ch["at_ms"]<_n(ch["expires_ms"])<=ch["at_ms"]+CHALLENGE_LIFE and now<=ch["expires_ms"],
         "activation_witness_challenge")
    final=c.pair(N["final"],"final")
    for n,b in final.items():
        _obj(b,("at_ms","nonce","target","ready_digest","cold_digest","stopped_digest","flags"))
        need(b["nonce"]==nonce and _same(b["target"],targets[n]) and b["ready_digest"]==digest(ready[n]) and b["cold_digest"]==digest(cold[n])
             and b["stopped_digest"]==digest(stopped[n]) and b["at_ms"]<=ch["expires_ms"],"activation_final_recheck_changed")
        _flags(b["flags"],ready_flags)
    commit=c.proof(r["commit"],"commit","witness")
    _obj(commit,("at_ms","nonce","sequence","pair","domain","final_digest","target_marks","pending","committed"))
    need(commit["nonce"]==nonce and _n(commit["sequence"])==seq+1 and commit["pair"]==s["pair"] and commit["domain"]==ch["domain"]
         and commit["final_digest"]==digest(final) and _same(commit["target_marks"],marks) and commit["pending"] is False
         and commit["committed"] is True and commit["at_ms"]<=ch["expires_ms"],"activation_witness_commit")
    # Require a current independent witness response to the verifier nonce,
    # not reusing the F3 nonce or trusting an embedded status field.
    need(verifier_nonce!=nonce,"activation_fresh_verifier_nonce")
    latest=c.proof(latest_proof,"latest","witness")
    _obj(latest,("at_ms","record_sha","nonce","sequence","pair","domain","committed","blocked","pending"))
    need(latest["record_sha"]==digest(record) and latest["nonce"]==verifier_nonce and _n(latest["sequence"])==commit["sequence"]
         and latest["pair"]==s["pair"] and latest["domain"]==ch["domain"] and latest["committed"] is True and
         latest["blocked"] is False and latest["pending"] is False and now-latest["at_ms"]<=LATEST_LIFE,"activation_latest_witness_unproven")
    return {"record_sha":digest(record),"purpose":e["purpose"],"pair":s["pair"],"epoch":s["epoch"],"witness_sequence":commit["sequence"],
            "cryptographic_chain_verified":True,"owner_signed_documentary_approvals":len(APPROVALS),
            "external_domain_enrollment_claim_signed":True,"actual_independent_physical_domain_verified":False,
            "independent_live_consumption_available":False,"production_activation_allowed":False,"startup_token":None}

def require_live_production(*args,**kwargs):
    """No production authority transport or atomic remote fence consumption
    exists in this version. Refuse before reading real files or starting.
    Even formal-looking valid documentary proof is not permission to launch.
    """
    raise ValueError("activation_live_production_authority_unavailable")
