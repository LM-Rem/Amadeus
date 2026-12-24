"""Optional ordinary semantic recall on the exactly enrolled PC.

A private cloud->PC lane uses pinned mTLS and the existing node signers;
only bounded current-query fields cross it. Sign their digest, not the words
(the existing signer uses temporary files). No history text, vector, prompt,
paid route, session token, or provider credential crosses. Native authority
and normal evidence budgeting remain on the requesting cloud.
"""
from collections import OrderedDict
from contextlib import contextmanager,nullcontext
from copy import deepcopy
from dataclasses import dataclass
from hashlib import sha256
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from threading import Event,Lock,RLock,Thread
from time import monotonic
from uuid import uuid4
import math,sqlite3,ssl
from http.client import HTTPException

from . import web_component_formal_activation as a,web_component_formal_dual as formal
from . import web_private_tls as tls,web_transport as wire
from .web_private_pair import _body
from .web_component_multilingual_semantic import PersistentSemanticMemory,SemanticConfig,RECIPE
from .web_memory_semantic import HybridRecall,SemanticCandidate
from .web_memory_component_index import ComponentMemoryIndex,Recall
from .web_memory_component_store import Ref
from .web_component_recall_strategy import RAW_ROLES,ASSISTANT_ROLES
from .web_amf2_runtime import LocalAccess
from .web_store import _text
from .web_memory_plan import parse_plan

FMT="amadeus-enrolled-pc-semantic-308-v1"
SCOPE="ordinary-current-recall-on-enrolled-pc"
DOMAIN="amadeus-s5-peer-semantic-308-v1"
ROUTE="/_private/amf2/semantic-recall-308"
HOST="127.0.0.1"
INSTALL="amadeus-operator-semantic-peer-308-v1"
MAX_WIRE=32768
TTL=20_000
STATES=("remote_peer_offline","remote_peer_refused","remote_peer_unsynced",
        "remote_peer_unauthorized","remote_peer_unavailable","remote_peer_busy",
        "remote_peer_stale","remote_peer_unindexed","remote_peer_query_limit",
        "candidate_ambiguous","candidate")
def need(ok,code):
    if not ok:raise ValueError(code)
def raw(p):return b"Amadeus/enrolled-semantic-recall/308\0"+a._json(p).encode("ascii")
def fingerprint(cfg):
    need(type(cfg) is SemanticConfig and cfg.enabled and cfg.cpu,"peer_semantic_pc_cpu_required")
    return {"model":cfg.model,"digest":cfg.digest.removeprefix("sha256:"),"dimension":cfg.dimension,
            "recipe":RECIPE+"-cpu1024","roles":list(cfg.roles),"max_vectors":cfg.max_vectors,
            "min_similarity":cfg.min_similarity,"min_margin":cfg.min_margin}
def _shape(p):
    a._obj(p,("format","scope","boot_binding","pair","epoch","owner","approval","from_ms","until_ms","channels","port","embedding"))
    need(p["format"]==FMT and p["scope"]==SCOPE,"peer_semantic_scope")
    a._hex(p["boot_binding"])
    for k in ("pair","epoch","owner","approval"):a._uuid(p[k])
    need(a._n(p["from_ms"])<a._n(p["until_ms"]) and type(p["port"]) is int and 1024<=p["port"]<=65535,"peer_semantic_window_port")
    c=p["channels"];need(type(c) is list and c in (["qq"],["web"],["qq","web"]),"peer_semantic_channels")
    e=a._obj(p["embedding"],("model","digest","dimension","recipe","roles","max_vectors","min_similarity","min_margin"))
    need(type(e["roles"]) is list,"peer_semantic_roles")
    cfg=SemanticConfig(e["model"],a._hex(e["digest"]),e["dimension"],enabled=True,cpu=True,roles=tuple(e["roles"]),
                       max_vectors=e["max_vectors"],min_similarity=e["min_similarity"],min_margin=e["min_margin"])
    need(fingerprint(cfg)==e,"peer_semantic_embedding_binding")
    return p

def reviewed(profile,p):
    need(type(profile) is formal.FormalDualProfile,"peer_semantic_formal_profile")
    e,g,b=profile.validate();_shape(p)
    need((p["boot_binding"],p["pair"],p["epoch"],p["owner"])==
         (b,e["pair"],e["epoch"],e["roles"]["owner"]["authority"]) and p["approval"]!=g["approval"] and
         g["from_ms"]<=p["from_ms"]<p["until_ms"]<=g["until_ms"],"peer_semantic_grant_binding")
    formal._window(p,formal._now());return e

def sign_enrolled_owner(profile,payload,folder,secret,*,confirmed_digest):
    """Offline independent owner approval, not startup or activation."""
    from tools import component_owner_identity280 as ids
    from tempfile import TemporaryDirectory
    p=deepcopy(payload);e=reviewed(profile,p)
    need(confirmed_digest==a.digest(p) and callable(secret),"peer_semantic_confirmation_required")
    folder=Path(folder);identity=ids.identity(folder/"public.json","owner");r=e["roles"]["owner"]
    need((identity["public_key"],identity["authority"],identity["domain"])==(r["key"],r["authority"],r["domain"]),"peer_semantic_owner")
    key=ids._regular(folder/"private.pk8",protected=True)
    need(key.stat().st_size<=8192 and key.read_bytes().startswith(b"-----BEGIN "+b"ENCRYPTED PRIVATE KEY-----"),"peer_semantic_encrypted_key_required")
    with TemporaryDirectory(prefix="amadeus-peer-semantic-sign-") as d:
        root=Path(d);m=root/"approval";m.write_bytes(raw(p))
        sig=ids._run(profile.crypto,("pkeyutl","-sign","-inkey",key,"-passin","stdin","-rawin","-in",m),folder=root,secret=secret()).hex()
    profile.crypto.verify(r["key"],raw(p),sig)
    return {"payload":p,"signature":sig}

def verify(gate,env):
    need(type(gate) is formal.FormalDualGate,"peer_semantic_formal_gate")
    p=_shape(deepcopy(a._envelope(env)));g=gate._grant
    need((p["boot_binding"],p["pair"],p["epoch"],p["owner"])==
         (gate.binding,gate.store.pair,gate.e["epoch"],gate.e["roles"]["owner"]["authority"]) and p["approval"]!=g["approval"] and
         g["from_ms"]<=p["from_ms"]<p["until_ms"]<=g["until_ms"],"peer_semantic_grant_binding")
    formal._window(p,gate.clock());gate.crypto.verify(gate.e["roles"]["owner"]["key"],raw(p),env["signature"]);return p

class Permission:
    """Trusted installation owns the fixed file check, expiry and role scope."""
    def __init__(self,gate,env,still_granted):
        need(callable(still_granted),"peer_semantic_grant_checker")
        self.gate=gate;self.envelope=deepcopy(env);self.p=verify(gate,self.envelope)
        self.binding=a.digest(self.envelope);self.still_granted=still_granted
    def check(self,channel=None):
        formal._window(self.p,self.gate.clock())
        need(self.still_granted() is True and (channel is None or channel in self.p["channels"]),"remote_peer_unauthorized")
    def body(self,**fields):return {"domain":DOMAIN,"grant":self.binding,**fields}
    def unpack(self,body,keys):
        a._obj(body,("domain","grant",*keys))
        need(body["domain"]==DOMAIN and body["grant"]==self.binding,"peer_semantic_message_scope");return body

def _state(gate):
    # Keep own exact revision/stamp in the local ticket; only exchange compact
    # settled-pair watermark and opaque withdrawal-set digests.
    s=gate.local()
    return (s["revision"],s["stamp"],{"head":s["head"],"received":s["received"],
                                      "dead":a.digest(s["dead"]),"denied":a.digest(s["denied"])})
def _sync_shape(s):
    a._obj(s,("head","received","dead","denied"))
    a._n(s["head"]);a._n(s["received"]);a._hex(s["dead"]);a._hex(s["denied"]);return s
def _settled(own,peer):
    return own["head"]==peer["received"] and own["received"]==peer["head"] and own["dead"]==peer["dead"] and own["denied"]==peer["denied"]
def _query(channel,prompt,queries,roles,limit):
    need(channel in ("web","qq") and type(prompt) is str and _text(prompt,2000,"text",multiline=True)==prompt and
         len(prompt.encode("utf8"))<=6000 and type(queries) in (tuple,list) and len(queries)<=2 and
         all(type(q) is str and 2<=len(q)<=64 for q in queries) and
         parse_plan({"queries":list(queries),"remember":None},"检索")["queries"]==list(queries)
         and tuple(roles) in (RAW_ROLES,ASSISTANT_ROLES) and type(limit) is int and 1<=limit<=5,"remote_peer_query_limit")
    return {"channel":channel,"prompt":prompt,"queries":list(queries),"roles":list(roles),"limit":limit}
def _decoded(body):
    a._obj(body,("channel","prompt","queries","roles","limit"))
    need(type(body["roles"]) is list and type(body["queries"]) is list,"peer_semantic_query_shape")
    return _query(body["channel"],body["prompt"],body["queries"],body["roles"],body["limit"])
def _status(where):
    return where if where in STATES else "remote_peer_refused"

class PCSemanticService:
    """Reuse the *actual PC Daily projection*, never another index or model.
    Preempt bounded idle work via the existing foreground lane. Neither the
    signed peer admission lock nor a network socket is held by the caller
    across local embedding. PC projection itself serializes its native read.
    """
    def __init__(self,permission,semantic,*,memory_check,foreground):
        need(type(permission) is Permission and permission.gate.node=="pc" and
             type(semantic) is PersistentSemanticMemory and semantic.store is permission.gate.store and
             fingerprint(semantic.config)==permission.p["embedding"] and callable(memory_check) and callable(foreground),
             "peer_semantic_pc_projection")
        self.perm=permission;self.gate=permission.gate;self.semantic=semantic
        self.memory_check=memory_check;self.foreground=foreground;self.lock=RLock();self.slot=Lock()
        self.pending=OrderedDict();self.closed=Event();self.active=None
    def _check(self,channel=None):
        need(not self.closed.is_set(),"remote_peer_unavailable")
        self.perm.check(channel);self.memory_check()
        need(self.semantic.enabled,"remote_peer_unavailable")
    def _state(self,channel=None):
        with self.gate.admitted():
            self._check(channel);return _state(self.gate)
    def _result(self,request,confirm,*,state,result=(),partial=True):
        return self.gate._sign("confirmed",self.perm.body(confirm_sha=a.digest(confirm),
            state=state,candidates=list(result),partial=partial),request)
    def respond(self,packet):
        a._obj(packet,("signed","query"));env=packet["signed"];kind=a._envelope(env).get("kind")
        need(kind in ("hello","confirm"),"peer_semantic_stage")
        with self.gate.admitted(),self.lock:
            self._check();p=self.gate._check(env,kind);now=self.gate.clock()
            for n,x in list(self.pending.items()):
                if x["expires"]<now:self.pending.pop(n,None)
            if kind=="hello":
                need(packet["query"] is None,"peer_semantic_no_query_before_challenge")
                h=self.perm.unpack(p["body"],("sync","query_sha","channel"));_sync_shape(h["sync"]);a._hex(h["query_sha"])
                self._check(h["channel"]);own=_state(self.gate)
                synced=_settled(own[2],h["sync"])
                if not synced or self.slot.locked() or len(self.pending)>=32:
                    state="remote_peer_unsynced" if not synced else "remote_peer_busy"
                    return self.gate._sign("hello-reply",self.perm.body(hello_sha=a.digest(env),state=state,nonce=None),p["request"])
                # The query hash binds the next exact packet; challenge is
                # random and RAM only. Duplicate hello is refused while live.
                need(not any(x["request"]==p["request"] for x in self.pending.values()),"peer_semantic_challenge_replayed")
                nonce=str(uuid4());reply=self.gate._sign("hello-reply",self.perm.body(hello_sha=a.digest(env),state="candidate",nonce=nonce),p["request"])
                self.pending[nonce]={"request":p["request"],"reply":a.digest(reply),"hello":a.digest(env),
                    "expires":now+TTL,"local":own,"query_sha":h["query_sha"],"channel":h["channel"]}
                return reply
            h=self.perm.unpack(p["body"],("nonce","hello_sha","reply_sha","query_sha"))
            ch=self.pending.pop(a._uuid(h["nonce"]),None)
            need(ch is not None and ch["expires"]>=now and (ch["request"],ch["hello"],ch["reply"],ch["query_sha"])==
                 (p["request"],h["hello_sha"],h["reply_sha"],h["query_sha"]),"peer_semantic_challenge_replayed")
            query=_decoded(packet["query"])
            need(query["channel"]==ch["channel"] and a.digest(query)==ch["query_sha"],"peer_semantic_query_binding")
            self._check(query["channel"])
            if _state(self.gate)!=ch["local"]:return self._result(p["request"],env,state="remote_peer_unsynced")
            if not set(query["roles"])&set(self.semantic.indexed_roles):return self._result(p["request"],env,state="remote_peer_unindexed")
            if not self.slot.acquire(False):return self._result(p["request"],env,state="remote_peer_busy")
            cancel=Event();self.active=cancel
        try:
            # Check before/after native read; access.guard only holds short
            # admissions, never holds the admission gate across Ollama.
            @contextmanager
            def guard():
                need(self._state(query["channel"])==ch["local"],"remote_peer_unsynced")
                yield
                need(self._state(query["channel"])==ch["local"],"remote_peer_unsynced")
            with self.foreground(cancel):
                access=LocalAccess(query["channel"],guard)
                hit=self.semantic.retrieve(query["queries"],access,roles=tuple(query["roles"]),limit=query["limit"],
                     include_semantic_only=True,cancel=cancel,semantic_query=query["prompt"])
                if hit.revision!=ch["local"][0]:raise ValueError("remote_peer_unsynced")
            with self.gate.admitted(),self.lock:
                self._check(query["channel"])
                need(not cancel.is_set() and _state(self.gate)==ch["local"],"remote_peer_unsynced")
                # PC returns only semantic candidates, not PC lexical ranking.
                # Native Ref is opaque id/version; its digest guards exact source.
                rows=[]
                for c in hit.semantic_candidates:
                    need(type(c) is SemanticCandidate and type(c.ref) is Ref and c.ref.kind in query["roles"] and
                         type(c.similarity) in (int,float) and math.isfinite(c.similarity) and -1.00001<=c.similarity<=1.00001,
                         "peer_semantic_candidate")
                    self.gate.store.describe(c.ref,mode="normal")
                    rows.append({"ref":c.ref.wire(),"score":c.similarity})
                state={"candidate_ambiguous":"candidate_ambiguous","unindexed_or_generic":"remote_peer_unindexed",
                       "semantic_query_too_long":"remote_peer_query_limit","disabled":"remote_peer_unauthorized"}.get(hit.fallback,
                       "remote_peer_unavailable" if hit.fallback else "candidate")
                if state not in ("candidate","candidate_ambiguous"):rows=[]
                return self._result(p["request"],env,state=state,result=rows,partial=bool(hit.partial or not rows))
        except (ValueError,OSError,sqlite3.Error):
            # No original text, logs, exception details, or stale candidates.
            with self.gate.admitted():
                self._check()
                state="remote_peer_unsynced" if _state(self.gate)!=ch["local"] else "remote_peer_unavailable"
                return self._result(p["request"],env,state=state)
        finally:
            with self.lock:self.active=None;self.slot.release()
    def close(self):
        with self.lock:
            self.closed.set();self.pending.clear()
            if self.active is not None:self.active.set()

def _http_body(headers,stream):
    lengths=headers.get_all("Content-Length",[])
    need(len(lengths)==1 and lengths[0].isascii() and lengths[0].isdigit() and 1<=int(lengths[0])<=MAX_WIRE,"peer_semantic_body_limit")
    return _body(headers,stream)

def handler(service):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*_):pass
        def reply(self,status,obj):
            data=wire.dumps(obj);self.send_response(status);self.send_header("Content-Type","application/json")
            self.send_header("Content-Length",str(len(data)));self.end_headers();self.wfile.write(data)
        def do_POST(self):
            if self.path!=ROUTE or self.headers.get_all("Host",[])!=[f"{HOST}:{self.server.server_port}"] or any(self.headers.get_all(h) for h in
                ("Authorization","Cookie","Origin","Referer","Forwarded","X-Forwarded-For","X-Forwarded-Host","X-Forwarded-Proto","Sec-Fetch-Site")):
                return self.reply(403,{"error":"peer_semantic_denied"})
            try:out=service.respond(_http_body(self.headers,self.rfile))
            except Exception:return self.reply(409,{"error":"peer_semantic_denied"})
            self.reply(200,out)
    return Handler

@dataclass(repr=False)
class _Prepared:
    adapter:object
    generation:int
    query_sha:str
    stamp:object
    state:str
    candidates:tuple=()
    partial:bool=True
    consumed:bool=False

class RemoteSemanticMemory:
    """Cloud overlay: prepare() does all socket I/O OUTSIDE native locks.
    consume() is local-only, one-shot; revalidate grant, native revision,
    role and Ref and compute local lexical ranking again. No remote text.
    """
    def __init__(self,permission,index,lane):
        gate=permission.gate
        need(type(permission) is Permission and gate.node=="cloud" and isinstance(index,ComponentMemoryIndex) and index.store is gate.store,
             "peer_semantic_cloud_index")
        self.perm=permission;self.gate=gate;self.store=gate.store;self.lexical=index
        self.lane=gate._lane(lane,server=False);self.lock=RLock();self.generation=0;self.closed=False
    def clear(self):
        with self.lock:self.generation+=1
    def close(self):
        with self.lock:self.closed=True;self.generation+=1
    def _access(self,access,cancel):
        need(type(access) is LocalAccess and access.mode=="normal" and access.route=="pc_local" and access.channel in ("web","qq")
             and not cancel.is_set(),"remote_peer_unauthorized")
        self.perm.check(access.channel)
    def _local(self,access,cancel,gen):
        # Access guard held only for short current state checks.
        with access.guard(),self.gate.admitted(),self.lock:
            self._access(access,cancel)
            need(not self.closed and gen==self.generation,"remote_peer_stale")
            return _state(self.gate)
    def _call(self,packet,timeout):
        lane=self.gate._lane(self.lane,server=False)
        with tls.connect(host=HOST,port=self.perm.p["port"],timeout=timeout,**lane) as conn:
            conn.request("POST",ROUTE,body=wire.dumps(packet),headers={"Content-Type":"application/json","Connection":"close"})
            with conn.getresponse() as r:
                out=_http_body(r.headers,r);need(r.status==200,"remote_peer_refused");return out
    def prepare(self,access,*,prompt,queries,roles,limit=5,cancel):
        with self.lock:gen=self.generation
        result=_Prepared(self,gen,"",None,"remote_peer_unavailable")
        try:
            self._access(access,cancel)
            q=_query(access.channel,prompt,queries,roles,limit);result.query_sha=a.digest(q)
            if not set(roles)&set(self.perm.p["embedding"]["roles"]):
                result.state="remote_peer_unindexed";return result
            own=self._local(access,cancel,gen);result.stamp=own
            request=str(uuid4());hello=self.gate._sign("hello",self.perm.body(sync=own[2],query_sha=result.query_sha,channel=access.channel),request)
            response=self._call({"signed":hello,"query":None},3)
            r=self.gate._check(response,"hello-reply");h=self.perm.unpack(r["body"],("hello_sha","state","nonce"))
            need(r["request"]==request and h["hello_sha"]==a.digest(hello),"remote_peer_refused")
            if h["state"]!="candidate":
                need(h["state"] in ("remote_peer_busy","remote_peer_unsynced") and h["nonce"] is None,"remote_peer_refused")
                result.state=h["state"];return result
            nonce=a._uuid(h["nonce"])
            need(self._local(access,cancel,gen)==own,"remote_peer_stale")
            # Only this second authenticated, independently authorized packet
            # contains the bounded current question. No prior context.
            confirm=self.gate._sign("confirm",self.perm.body(nonce=nonce,hello_sha=a.digest(hello),
                    reply_sha=a.digest(response),query_sha=result.query_sha),request)
            r=self.gate._check(self._call({"signed":confirm,"query":q},10),"confirmed")
            h=self.perm.unpack(r["body"],("confirm_sha","state","candidates","partial"))
            need(r["request"]==request and h["confirm_sha"]==a.digest(confirm) and h["state"] in STATES and
                 type(h["partial"]) is bool and type(h["candidates"]) is list and len(h["candidates"])<=limit,"remote_peer_refused")
            need(h["state"] in ("candidate","candidate_ambiguous") or not h["candidates"],"remote_peer_refused")
            candidates=[]
            for row in h["candidates"]:
                a._obj(row,("ref","score"));ref=Ref.from_wire(row["ref"]);score=row["score"]
                need(ref.kind in roles and type(score) in (int,float) and math.isfinite(score) and
                     self.perm.p["embedding"]["min_similarity"]<=score<=1.00001 and ref not in {c.ref for c in candidates},"remote_peer_refused")
                candidates.append(SemanticCandidate(ref,score))
            need(self._local(access,cancel,gen)==own,"remote_peer_stale")
            result.state=h["state"];result.candidates=tuple(candidates);result.partial=h["partial"]
        except (ssl.SSLError,HTTPException):result.state="remote_peer_refused"
        except OSError:result.state="remote_peer_offline"
        except (ValueError,sqlite3.Error,TypeError,KeyError) as e:result.state=_status(str(e))
        if cancel.is_set():result.candidates=();result.state="remote_peer_unauthorized"
        return result
    def consume(self,prepared,queries,access,*,roles,limit,cancel,semantic_query):
        # Called inside EvidenceReply's existing ordinary source lock. Do not
        # network, wait for PC or hold any remote authorization token.
        need(type(prepared) is _Prepared and prepared.adapter is self and not prepared.consumed,"peer_semantic_prefetch_required")
        prepared.consumed=True
        lex=self.lexical.retrieve(queries,mode="normal",roles=roles,limit=limit) if queries else Recall(self.store.stats(mode="normal")["revision"],(),False,0)
        def fallback(state):
            return HybridRecall(lex.revision,lex.refs,lex.refs,(),(),True,lex.scanned,state)
        if prepared.state not in ("candidate","candidate_ambiguous"):return fallback(prepared.state)
        try:
            with self.lock:
                self._access(access,cancel);need(not self.closed and prepared.generation==self.generation,"remote_peer_stale")
                need(a.digest(_query(access.channel,semantic_query,queries,roles,limit))==prepared.query_sha and
                     _state(self.gate)==prepared.stamp and lex.revision==prepared.stamp[0],"remote_peer_stale")
                # Every remote candidate MUST be a valid current local ordinary
                # exact Ref. One invalid receipt discards all semantic boosts.
                for c in prepared.candidates:self.store.describe(c.ref,mode="normal")
                candidates=tuple(sorted(prepared.candidates,key=lambda c:(c.similarity,c.ref),reverse=True))
                scores={r:2/(60+i) for i,r in enumerate(lex.refs,1)}
                for i,c in enumerate(candidates,1):scores[c.ref]=scores.get(c.ref,0)+1/(60+i)
                refs=list(sorted(scores,key=lambda r:(scores[r],r),reverse=True)[:limit])
                novel=[c.ref for c in candidates if c.ref not in lex.refs]
                for r in novel[:min(2,limit)]:
                    if r in refs:continue
                    if len(refs)>=limit:
                        for i in range(len(refs)-1,-1,-1):
                            if refs[i] not in novel:refs.pop(i);break
                        else:break
                    refs.append(r)
                for r in refs:self.store.describe(r,mode="normal")
                self._access(access,cancel)
                need(self.generation==prepared.generation and _state(self.gate)==prepared.stamp,"remote_peer_stale")
                return HybridRecall(lex.revision,tuple(refs),lex.refs,candidates,tuple(r for r in refs if r not in lex.refs),
                    bool(lex.partial or prepared.partial),lex.scanned,prepared.state if prepared.state=="candidate_ambiguous" else None)
        except (ValueError,OSError,sqlite3.Error,TypeError,KeyError,IndexError):return fallback("remote_peer_stale")
class InstalledSemanticPeer:
    """Only explicit bootstrap *-semantic modes read the fixed admin root.
    Both manifests pin the same independent owner grant and exact enrolled
    PC-directed TLS credentials; no config URL or remote embedding provider.
    """
    def __init__(self,gate,*,other_ports):
        from tools import component_control_boot282 as boot
        self.gate=gate;self.root=boot._root();self.files={};self.revoked=False
        self.active=None
        def read(name,pin=None):
            p=boot.strict(self.root/name);boot.admin_owned(p);r=boot.read(p,65536);h=sha256(r).hexdigest()
            need(pin is None or a._hex(pin)==h,"peer_semantic_install_hash")
            self.files[p]=h;return boot.json_bytes(r)
        m=a._obj(read("semantic-peer-308.json"),("format","node","grant_sha256","lane"))
        need(m["format"]==INSTALL and m["node"]==gate.node,"peer_semantic_install_node")
        env=read("semantic-peer-grant-308.json",a._hex(m["grant_sha256"]))
        self.perm=Permission(gate,env,self.granted)
        self.lane=gate._lane(m["lane"],server=gate.node=="pc")
        need(self.perm.p["port"] not in other_ports,"peer_semantic_separate_private_port")
        tls._credentials(self.lane["ca"],self.lane["cert"],self.lane["key"],self.lane["peer_sha256"],server=gate.node=="pc")
        need(self.granted(),"peer_semantic_install_authority")
    def granted(self):
        if self.revoked:return False
        from tools import component_control_boot282 as boot
        try:
            for p,h in self.files.items():
                boot.admin_owned(boot.strict(p))
                need(sha256(boot.read(p,65536)).hexdigest()==h,"peer_semantic_install_drift")
        except Exception:self.revoked=True
        return not self.revoked
    @contextmanager
    def mount(self,day):
        from .web_component_operator_entry import AuthorizedDaily
        from .web_component_bridge_model import ComponentBridgeModel
        from .web_component_operator_services import _peer_listener
        need(self.active is None and type(day) is AuthorizedDaily and day.admission is self.gate and day.store is self.gate.store and
             not day.sessions and self.granted(),"peer_semantic_install_daily")
        if self.gate.node=="cloud":
            # Shared Web/QQ ordinary runtime only, not the separate paid or
            # current-only route, nor arbitrary LoopbackModel/provider.
            need(type(day.run.backend) is ComponentBridgeModel and len(day.runs)==1 and day.semantic_overlay is None,
                 "peer_semantic_shared_bridge_required")
            remote=RemoteSemanticMemory(self.perm,day.index,self.lane);self.active=remote
            day.run.bind_remote_semantic(remote)
            try:yield remote
            finally:remote.close();self.active=None
        else:
            memory=day.formal_memory;overlay=day.semantic_overlay
            need(memory is not None and type(overlay) is PersistentSemanticMemory and day.run.semantic is overlay,
                 "peer_semantic_requires_pc_memory307")
            memory.check()
            service=PCSemanticService(self.perm,overlay,memory_check=memory.check,foreground=day.run.foreground_model)
            srv=_peer_listener(handler(service),self.perm.p["port"],self.lane)
            th=Thread(target=srv.serve_forever,kwargs={"poll_interval":.1},daemon=True);th.start();self.active=service
            try:yield service
            finally:
                service.close();srv.shutdown();th.join(5);srv.server_close()
                # Existing projection/idle host are still alive until this
                # private listener's bounded in-flight embedding has stopped.
                need(service.slot.acquire(timeout=20),"peer_semantic_shutdown_uncertain")
                service.slot.release();self.active=None