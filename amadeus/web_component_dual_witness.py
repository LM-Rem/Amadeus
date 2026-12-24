"""Two-domain mutual witness fixture, separate from the third-domain profile.

A cold/recovered node must complete a fresh authenticated mutual challenge.
An already-running admitted fixture can continue local ordinary writes offline
under its own independent witness. This cannot detect a simultaneous rollback
or a whole-host rollback of offline writes the other host never witnessed.
No real startup permission, production enrolment or remote deployment.
"""
from contextlib import contextmanager,closing
from dataclasses import dataclass
from pathlib import Path
from threading import RLock
from collections import OrderedDict
from uuid import uuid4
from http.server import BaseHTTPRequestHandler
import os,sqlite3,time

from . import web_component_formal_activation as a,web_private_tls as tls,web_transport as wire
from .web_private_pair import _body
from .web_component_online_witness import _root,_path
from .web_component_external_witness import ComponentExternalWitness
from .web_memory_component_store import ComponentStore,MAX_EVENTS
from .p9_pilot import certificate_id

FORMAT="amadeus-s5-dual-domain-witness-fixture-v1"
ROUTE="/_private/s5/dual-witness/v1"
RISK_STATEMENT="双端互证，接受同时回退限制。两端整体同时回退无法保证；单端整机回退且对端从未见证的离线新写也无法保证；冷启动或恢复无法复核对端时保持封闭；已运行的正常断网可在本机独立见证下继续普通写入。不新增第三设备或付费。"
NODES=a.NODES
HOST="127.0.0.1"
_APP=0x41573235
MAX_PROOFS=4096
TTL_MS=30000
def need(ok,code):
    if not ok:raise ValueError(code)
def msg(kind,p):
    need(kind in ("enrollment","risk","hello","hello-reply","confirm","confirmed"),"dual_domain")
    return b"Amadeus/s5/dual-domain/v1\0synthetic-only\0"+kind.encode("ascii")+b"\0"+a._json(p).encode("ascii")
def seal(signer,crypto,key,kind,p):
    raw=msg(kind,p);sig=signer(raw);crypto.verify(key,raw,sig)
    return {"payload":p,"signature":sig}
def _state(s):
    a._obj(s,("head","received","revision","stamp","dead","denied"))
    for k in ("head","received"):a._n(s[k],MAX_EVENTS)
    a._n(s["revision"]);a._hex(s["stamp"])
    need(s["head"]+s["received"]<=MAX_EVENTS,"dual_watermark")
    for k in ("dead","denied"):
        d=s[k];need(type(d) is list and len(d)<=MAX_PROOFS and d==sorted(set(d)),"dual_proof_capacity")
        for h in d:a._hex(h)
    return s
def _later(old,new):
    _state(old);_state(new)
    need(all(new[k]>=old[k] for k in ("head","received","revision")) and (new["revision"]>old["revision"] or a._same(new,old)) and
         set(old["dead"])<=set(new["dead"]) and set(old["denied"])<=set(new["denied"]),"dual_peer_rollback")
def _cross(own,peer):
    need(own["received"]<=peer["head"] and peer["received"]<=own["head"],"dual_cross_watermark")
def _settled(own,peer):
    return own["received"]==peer["head"] and peer["received"]==own["head"] and own["dead"]==peer["dead"] and own["denied"]==peer["denied"]
def _digest_set(pair,epoch,kind,rows):
    return sorted(a.digest({"pair":pair,"epoch":epoch,"kind":kind,"opaque":list(x)}) for x in rows)
@dataclass(frozen=True,repr=False)
class DualProfile:
    anchor:a.TrustAnchor
    enrollment:dict
    risk:dict
    crypto:a.OpenSSLVerifier
    now_ms:int
    def validate(self):
        need(type(self.anchor) is a.TrustAnchor and self.anchor.purpose=="synthetic-only" and type(self.crypto) is a.OpenSSLVerifier,"dual_synthetic_only")
        e=a._obj(a._envelope(self.enrollment),("format","purpose","root","pair","epoch","roles","lanes","initial","from_ms","until_ms"))
        need(e["format"]==FORMAT and e["purpose"]=="synthetic-only" and e["root"]==self.anchor.authority and
             a._n(e["from_ms"])<=self.now_ms<=a._n(e["until_ms"]),"dual_enrollment")
        need(a._uuid(e["pair"])!=a._uuid(e["epoch"]),"dual_pair_epoch")
        roles=a._obj(e["roles"],("owner","pc","cloud"));ids={self.anchor.authority};keys={self.anchor.pinned_sha256}
        for v in roles.values():
            a._obj(v,("authority","domain","key"));need(a._uuid(v["authority"]) not in ids and a._pin(v["key"]) not in keys,"dual_distinct_roles")
            ids.add(v["authority"]);keys.add(a._pin(v["key"]));a._uuid(v["domain"])
        need(roles["pc"]["domain"]!=roles["cloud"]["domain"],"dual_two_domains_required")
        lanes=a._obj(e["lanes"],NODES);pins=set()
        for x in lanes.values():
            a._obj(x,("server_pin","client_pin","ca_pin"))
            for pin in x.values():need(a._hex(pin) not in pins,"dual_fixed_tls_identities");pins.add(pin)
        ini=a._obj(e["initial"],NODES)
        for x in ini.values():_state(x)
        need(ini["cloud"]["head"]==ini["pc"]["received"] and ini["pc"]["head"]==ini["cloud"]["received"]
             and ini["pc"]["dead"]==ini["cloud"]["dead"] and ini["pc"]["denied"]==ini["cloud"]["denied"],"dual_initial_unsettled")
        self.crypto.verify(self.anchor.public_key,msg("enrollment",e),self.enrollment["signature"])
        r=a._obj(a._envelope(self.risk),("format","purpose","enrollment","pair","epoch","approval","scope","risk_text","production_permission","no_new_cost"))
        need(r["format"]==FORMAT and r["purpose"]=="synthetic-only" and r["enrollment"]==a.digest(self.enrollment) and r["pair"]==e["pair"] and
             r["epoch"]==e["epoch"] and r["scope"]=="dual-domain-profile-only" and r["risk_text"]==RISK_STATEMENT and
             r["production_permission"] is False and r["no_new_cost"] is True,"dual_owner_risk_not_exact")
        a._uuid(r["approval"])
        self.crypto.verify(roles["owner"]["key"],msg("risk",r),self.risk["signature"])
        return e,a.digest({"enrollment":self.enrollment,"risk":self.risk})

def native_snapshot(store,witness,epoch):
    need(isinstance(store,ComponentStore) and type(witness) is ComponentExternalWitness and witness.pair==store.pair,"dual_local_witness_required")
    with store._lock,witness._lock:
        need(not os.path.lexists(witness.path.with_name(witness.path.name+"."+store.node+".ingress-pending")),"dual_local_ingress_pending")
        witness.assess(store)
        with store._tx() as (db,m):
            dead={tuple(x) for x in db.execute("SELECT kind,op FROM dead")}
            denied={x[0]:x[1] for x in db.execute("SELECT key,state FROM refs WHERE state IN ('retired','invalid')")}
            # Key presence is monotone across retired->invalid; exact state transition is
            # checked by ComponentExternalWitness itself, no raw keys leave this node.
            s={k:m[k] for k in ("head","received","revision","stamp")}
            s.update(dead=_digest_set(store.pair,epoch,"dead",dead),
                     denied=_digest_set(store.pair,epoch,"denied",[(k,) for k in denied]))
        with closing(witness._connect(False)) as db:
            need(not db.execute("SELECT 1 FROM intent WHERE node=?",(store.node,)).fetchone(),"dual_local_withdrawal_pending")
            actual=db.execute("SELECT head,received,revision,stamp FROM state WHERE node=? AND pair=?",(store.node,store.pair)).fetchone()
            need(actual==tuple(s[k] for k in ("head","received","revision","stamp")) and
                {tuple(x) for x in db.execute("SELECT kind,op FROM dead WHERE node=?",(store.node,))}==dead and
                dict(db.execute("SELECT source,state FROM denied WHERE node=?",(store.node,)))==denied,"dual_local_exact_witness_required")
        return _state(s)

class DualLedger:
    @classmethod
    def initialize_fixture(cls,path,floor,*,profile,node,synthetic_root):
        root=_root(synthetic_root,(path,floor));path=_path(path,False);floor=_path(floor,False);e,b=profile.validate()
        need(node in NODES and path.parent!=floor.parent and path.parent not in floor.parent.parents and floor.parent not in path.parent.parents,"dual_independent_floor")
        other="pc" if node=="cloud" else "cloud"
        d={"binding":b,"pair":e["pair"],"epoch":e["epoch"],"node":node,"peer":other,"sequence":0,"retained":e["initial"][other]}
        for p in (path,floor):
            fd=os.open(p,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600);os.close(fd)
        with closing(sqlite3.connect(path)) as db,db:
            db.execute("ATTACH DATABASE ? AS floor",(str(floor),))
            for name in ("main","floor"):
                db.execute("PRAGMA "+name+".application_id="+str(_APP))
                db.execute("CREATE TABLE "+name+".state(one INTEGER PRIMARY KEY CHECK(one=1),doc TEXT NOT NULL)")
                db.execute("INSERT INTO "+name+".state VALUES(1,?)",(a._json(d),))
        return cls(path,floor,profile=profile,node=node,synthetic_root=root)
    def __init__(self,path,floor,*,profile,node,synthetic_root):
        self.root=_root(synthetic_root,(path,floor));self.path=_path(path);self.floor=_path(floor);self.e,self.binding=profile.validate()
        need(node in NODES and self.path.parent!=self.floor.parent and self.path.parent not in self.floor.parent.parents and self.floor.parent not in self.path.parent.parents,"dual_independent_floor")
        self.node=node;self.peer="pc" if node=="cloud" else "cloud";self.lock=RLock()
        self.files=tuple((p.stat().st_dev,p.stat().st_ino) for p in (self.path,self.floor))
        self.report()
    @contextmanager
    def _tx(self):
        with self.lock:
            need(tuple((_path(p).stat().st_dev,p.stat().st_ino) for p in (self.path,self.floor))==self.files,"dual_peer_floor_replaced")
            with closing(sqlite3.connect(self.path.as_uri()+"?mode=rw",uri=True,isolation_level=None,timeout=5)) as db:
                db.execute("ATTACH DATABASE ? AS floor",(self.floor.as_uri()+"?mode=rw",))
                for name in ("main","floor"):
                    need(db.execute("PRAGMA "+name+".application_id").fetchone()[0]==_APP and db.execute("PRAGMA "+name+".journal_mode").fetchone()[0]=="delete","dual_peer_floor_schema")
                    db.execute("PRAGMA "+name+".synchronous=FULL")
                db.execute("BEGIN IMMEDIATE")
                try:
                    x=db.execute("SELECT doc FROM main.state WHERE one=1").fetchone();y=db.execute("SELECT doc FROM floor.state WHERE one=1").fetchone()
                    need(x is not None and x==y,"dual_peer_floor_mismatch");d=wire._loads(x[0].encode("utf8"))
                    need((d["binding"],d["pair"],d["epoch"],d["node"],d["peer"])==(self.binding,self.e["pair"],self.e["epoch"],self.node,self.peer),"dual_peer_floor_binding")
                    _state(d["retained"]);_later(self.e["initial"][self.peer],d["retained"])
                    yield db,d;db.execute("COMMIT")
                except BaseException:db.execute("ROLLBACK");raise
    def report(self):
        with self._tx() as (_,d):return d
    def remember(self,state):
        with self._tx() as (db,d):
            old=d["retained"];_later(old,state)
            if not a._same(old,state):
                d["retained"]=state;d["sequence"]+=1
                for name in ("main","floor"):db.execute("UPDATE "+name+".state SET doc=? WHERE one=1",(a._json(d),))
            return old

class DualSession:
    def __init__(self,store,witness,ledger,profile,*,signer,synthetic_root,clock=None):
        need(isinstance(store,ComponentStore) and type(witness) is ComponentExternalWitness and type(ledger) is DualLedger and callable(signer),"dual_host_required")
        self.root=_root(synthetic_root,(store.path,store.floor,witness.path,ledger.path,ledger.floor));self.e,self.binding=profile.validate()
        need(store.node==ledger.node and store.pair==self.e["pair"]==witness.pair and ledger.binding==self.binding,"dual_host_binding")
        places=(store.path.parent,store.floor.parent,witness.path.parent,ledger.path.parent,ledger.floor.parent)
        need(all(x!=y and x not in y.parents and y not in x.parents for i,x in enumerate(places) for y in places[i+1:]),"dual_independent_local_witness_path")
        self.store=store;self.witness=witness;self.ledger=ledger;self.profile=profile;self.node=store.node;self.peer=ledger.peer
        self.signer=signer;self.crypto=profile.crypto;self.clock=clock or (lambda:int(time.time()*1000));self.lock=RLock();self.challenges=OrderedDict();self.running=False
        _later(self.e["initial"][self.node],self.local())
    def local(self):
        return native_snapshot(self.store,self.witness,self.e["epoch"])
    def status(self):
        return {"node":self.node,"pair":self.store.pair,"epoch":self.e["epoch"],"running_fixture":self.running,
                "cold_boot_fresh_peer_required":not self.running,"physical_third_domain":False,"production_allowed":False,"startup_token":None}
    def _payload(self,kind,body,request):
        return {"format":FORMAT,"purpose":"synthetic-only","profile":self.binding,"pair":self.store.pair,"epoch":self.e["epoch"],
            "node":self.node,"kind":kind,"at_ms":self.clock(),"request":request,"body":body}
    def _sign(self,kind,body,request):
        p=self._payload(kind,body,request);return seal(self.signer,self.crypto,self.e["roles"][self.node]["key"],kind,p)
    def _check(self,env,kind):
        p=a._obj(a._envelope(env),("format","purpose","profile","pair","epoch","node","kind","at_ms","request","body"));a._uuid(p["request"])
        now=a._n(self.clock())
        need((p["format"],p["purpose"],p["profile"],p["pair"],p["epoch"],p["node"],p["kind"])==
          (FORMAT,"synthetic-only",self.binding,self.store.pair,self.e["epoch"],self.peer,kind) and
          self.e["from_ms"]<=now<=self.e["until_ms"] and 0<=now-a._n(p["at_ms"])<=TTL_MS,"dual_fresh_peer_binding")
        self.crypto.verify(self.e["roles"][self.peer]["key"],msg(kind,p),env["signature"])
        return p
    def _compare(self,own,peer,known):
        _later(self.ledger.report()["retained"],peer);_later(known,own);_cross(own,peer)
    def _preconfirm(self,own,peer):
        if not self.running:need(_settled(own,peer),"dual_recovery_sync_required")
    def _completed(self,own,peer):
        self.running=True
    def respond(self,env):
        with self.lock,self.store._lock:
            kind=a._envelope(env).get("kind");need(kind in ("hello","confirm"),"dual_protocol")
            p=self._check(env,kind);now=self.clock()
            for n,x in list(self.challenges.items()):
                if now>x["expires"]:self.challenges.pop(n,None)
            own=self.local()
            if kind=="hello":
                b=a._obj(p["body"],("state","known_peer"));peer=_state(b["state"]);known=_state(b["known_peer"])
                self._compare(own,peer,known);old=self.ledger.remember(peer)
                nonce=str(uuid4());resp=self._sign("hello-reply",{"nonce":nonce,"hello_sha":a.digest(env),"state":own,"remembered_sender":old},p["request"])
                while len(self.challenges)>=64:self.challenges.popitem(last=False)
                self.challenges[nonce]={"hello_sha":a.digest(env),"response_sha":a.digest(resp),"peer":peer,"own":own,"expires":now+TTL_MS,"request":p["request"]}
                return resp
            b=a._obj(p["body"],("nonce","hello_sha","response_sha","state"));nonce=a._uuid(b["nonce"]);ch=self.challenges.pop(nonce,None)
            need(ch is not None and ch["expires"]>=now and p["request"]==ch["request"] and b["hello_sha"]==ch["hello_sha"] and
                 b["response_sha"]==ch["response_sha"] and a._same(b["state"],ch["peer"]) and a._same(own,ch["own"]),"dual_challenge_replay_or_changed")
            self._compare(own,ch["peer"],self.e["initial"][self.node]);self.ledger.remember(ch["peer"])
            self._preconfirm(own,ch["peer"])
            resp=self._sign("confirmed",{"confirm_sha":a.digest(env),"nonce":nonce,"state":own,"production_allowed":False},p["request"])
            self._completed(own,ch["peer"]);return resp
    def _lane(self,config,*,server):
        a._obj(config,("ca","cert","key","peer_sha256"));_root(self.root,(config["ca"],config["cert"],config["key"]))
        lane=self.e["lanes"][self.node if server else self.peer]
        need(certificate_id(config["ca"])==lane["ca_pin"] and certificate_id(config["cert"])==lane["server_pin" if server else "client_pin"] and
             config["peer_sha256"]==lane["client_pin" if server else "server_pin"],"dual_tls_pin_binding")
        return dict(config)
    def listener(self,config,*,port=0):
        return tls.make_server(_handler(self),host=HOST,port=port,**self._lane(config,server=True))
    def _call(self,env,port,cfg):
        lane=self._lane(cfg,server=False);raw=wire.dumps(env);need(len(raw)<=wire.WIRE_LIMIT,"dual_packet_cap")
        with tls.connect(host=HOST,port=port,timeout=4,**lane) as conn:
            conn.request("POST",ROUTE,body=raw,headers={"Content-Type":"application/json","Connection":"close"})
            with conn.getresponse() as r:
                b=_body(r.headers,r)
                if r.status!=200:raise ValueError(b.get("error","dual_peer_denied"))
        return b
    def reconcile(self,port,config):
        # No local store/authorization lock over network. Recheck exact local
        # state at each boundary. New session starts closed; established session
        # is NOT revoked just because network IO temporarily fails.
        with self.lock,self.store._lock:
            own=self.local();known=self.ledger.report()["retained"];request=str(uuid4())
            hello=self._sign("hello",{"state":own,"known_peer":known},request)
        response=self._call(hello,port,config);p=self._check(response,"hello-reply")
        b=a._obj(p["body"],("nonce","hello_sha","state","remembered_sender"));nonce=a._uuid(b["nonce"])
        need(p["request"]==request and b["hello_sha"]==a.digest(hello),"dual_hello_binding")
        peer=_state(b["state"]);remembered=_state(b["remembered_sender"])
        with self.lock,self.store._lock:
            need(a._same(self.local(),own),"dual_local_changed")
            self._compare(own,peer,remembered);self.ledger.remember(peer)
            self._preconfirm(own,peer)
            confirmation=self._sign("confirm",{"nonce":nonce,"hello_sha":a.digest(hello),"response_sha":a.digest(response),"state":own},request)
        final=self._call(confirmation,port,config);q=self._check(final,"confirmed")
        f=a._obj(q["body"],("confirm_sha","nonce","state","production_allowed"))
        need(q["request"]==request and f["nonce"]==nonce and f["confirm_sha"]==a.digest(confirmation) and
             a._same(f["state"],peer) and f["production_allowed"] is False,"dual_confirm_binding")
        with self.lock,self.store._lock:
            need(a._same(self.local(),own),"dual_local_changed")
            self._compare(own,peer,remembered);self.ledger.remember(peer);self._completed(own,peer)
            return self.status()
    def source_gate(self):
        with self.lock,self.store._lock:
            need(self.running,"dual_cold_boot_recovery_gate")
            current=self.local();known=self.ledger.report()["retained"]
            need(set(known["dead"])<=set(current["dead"]) and set(known["denied"])<=set(current["denied"]),"dual_known_peer_withdrawal_pending")
            return {"fixture_source_allowed":True,"production_allowed":False}
    def _write(self,method,*args,protective=False,**kw):
        with self.lock,self.store._lock:
            need(self.running,"dual_cold_boot_recovery_gate");self.local()
            if not protective:self.source_gate()
            try:
                out=method(*args,**kw);self.witness.assess(self.store,advance=True);self.local();return out
            except BaseException:
                self.running=False;raise
    def append_turn(self,*args,**kw):return self._write(self.store.append_turn,*args,**kw)
    def append_agenda(self,*args,**kw):return self._write(self.store.append_agenda,*args,**kw)
    def withdraw(self,event,kind,operation):
        return self._write(self.witness.withdraw,self.store,event,kind,operation,protective=True)

def _handler(session):
    class Handler(BaseHTTPRequestHandler):
        server_version="AmadeusDualWitnessFixture";sys_version=""
        def log_message(self,*args):pass
        def _reply(self,status,o):
            raw=wire.dumps(o);self.close_connection=True
            if len(raw)>wire.WIRE_LIMIT:status,raw=409,wire.dumps({"error":"dual_packet_cap"})
            self.send_response(status);self.send_header("Content-Type","application/json");self.send_header("Content-Length",str(len(raw)))
            self.send_header("Cache-Control","no-store");self.send_header("Connection","close");self.end_headers()
            if self.command!="HEAD":self.wfile.write(raw)
        def do_GET(self):return self._reply(404,{"error":"dual_route"})
        do_HEAD=do_PUT=do_DELETE=do_PATCH=do_OPTIONS=do_GET
        def do_POST(self):
            if self.path!=ROUTE:return self._reply(404,{"error":"dual_route"})
            if self.headers.get_all("Host",[])!=[f"{HOST}:{self.server.server_port}"] or any(self.headers.get_all(h) for h in
                ("Authorization","Cookie","Origin","Referer","Sec-Fetch-Site","Sec-Fetch-Mode","X-CSRF-Token","Forwarded","X-Forwarded-For","X-Forwarded-Host","X-Forwarded-Proto")):
                return self._reply(403,{"error":"dual_peer_denied"})
            try:o=session.respond(_body(self.headers,self.rfile))
            except (ValueError,TypeError,sqlite3.Error,OSError,KeyError,RecursionError) as e:
                c=str(e);return self._reply(409,{"error":c if c.isascii() and c.replace("_","").isalnum() and len(c)<=80 else "dual_denied"})
            return self._reply(200,o)
    return Handler
def require_real_dual_startup(*args,**kwargs):raise ValueError("dual_real_owner_and_startup_authorization_unavailable")
