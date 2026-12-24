"""Dedicated QQ checkpoint receipts over #280 pinned mTLS + encrypted device signer.

No data/QQ network, no native schema change, no startup permission minted.
The caller must host this privately on each selected machine, with the same
installed dual profile and separate signed QQ grant. PC writes only the latest
cloud opaque commitment to its separate store/floor; cloud has no trusted
remote proof until a fresh challenge/confirmation finishes.
"""
from collections import OrderedDict
from contextlib import closing,contextmanager
from copy import deepcopy
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from threading import RLock
from uuid import uuid4
import json
import os
import sqlite3
import ssl

from . import web_component_formal_qq as q
from . import web_component_formal_dual as f
from . import web_component_formal_activation as a
from . import web_component_offline_migration as old
from . import web_component_cold_capture as cold
from . import web_private_tls as tls,web_transport as wire
from .web_private_pair import _body
from .web_component_persistent_host import _ServiceLease,_no_inspection,_fsync_dir

HOST="127.0.0.1"
ROUTE="/_private/amf2/qq-checkpoint-v1"
DOMAIN="amadeus-formal-qq-peer-checkpoint-v1"
APP=0x41515135
TTL=30000
need=q.need


def _initial(p,binding):
    return {"format":q.FORMAT,"pair":p["pair"],"epoch":p["epoch"],"approval":p["approval"],
            "sequence":0,"digest":a.digest({"sequence":0,"files":p["files_sha256"],"grant":binding})}


def _profile(gate,profile,grant,node):
    p,b=q.validated(profile,grant)
    need(type(gate) is f.FormalDualGate and gate.node==node and gate.binding==p["profile"],"qq_peer_formal_gate_binding")
    gate.require_ready();return p,b


def _locations(p,path,floor):
    if "live_config_sha256" in p:
        need(p["pc_retention_sha256"]==a.digest({"path":str(path),"floor":str(floor)}),"qq_peer_signed_retention_paths")


class PCRetention:
    """Explicit one-time provision of the signed initial QQ commitment.
    Open never creates state. Both PC-local copies must match exactly.
    """
    @classmethod
    def provision(cls,path,floor,*,gate,profile,grant):
        p,b=_profile(gate,profile,grant,"pc")
        path,floor=map(Path,(path,floor));_locations(p,path,floor)
        for x in (path,floor):
            old._path(x,exists=False);cold._dir(x.parent);_no_inspection(x.parent)
        cold._separate(path.parent,floor.parent,*[x.parent for x in
                      (gate.store.path,gate.store.floor,gate.witness.path,gate.ledger.path,gate.ledger.floor)])
        for x in (path,floor):os.close(os.open(x,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600))
        with closing(sqlite3.connect(path.as_uri()+"?mode=rw",uri=True,isolation_level=None)) as db:
            db.execute("ATTACH DATABASE ? AS floor",(floor.as_uri()+"?mode=rw",))
            for n in ("main","floor"):db.execute("PRAGMA "+n+".synchronous=FULL")
            db.execute("BEGIN IMMEDIATE")
            for n in ("main","floor"):
                db.execute("PRAGMA "+n+".application_id="+str(APP))
                db.execute("CREATE TABLE "+n+".retained(k INTEGER PRIMARY KEY CHECK(k=1),grant_digest TEXT NOT NULL,doc TEXT NOT NULL)")
                db.execute("INSERT INTO "+n+".retained VALUES(1,?,?)",(b,a._json(_initial(p,b))))
            db.execute("COMMIT")
        for x in (path,floor):_fsync_dir(x.parent)

    def __init__(self,path,floor,*,gate,profile,grant):
        self.p,self.binding=_profile(gate,profile,grant,"pc");self.path=Path(path);self.floor=Path(floor);_locations(self.p,self.path,self.floor)
        for p in (self.path,self.floor):old._path(p);cold._dir(p.parent)
        cold._separate(self.path.parent,self.floor.parent,*[x.parent for x in
                      (gate.store.path,gate.store.floor,gate.witness.path,gate.ledger.path,gate.ledger.floor)])
        self.files=tuple(old._signature(x)[:2] for x in (self.path,self.floor))
        self.gate=gate;self.profile=profile;self.grant=deepcopy(grant);self.lease=_ServiceLease(self.path.parent);self.lock=RLock()
    def __enter__(self):
        self.lease.__enter__()
        try:self.report();return self
        except BaseException:self.lease.__exit__(None,None,None);raise
    def __exit__(self,*_):self.lease.__exit__(None,None,None)

    @contextmanager
    def _tx(self):
        with self.gate.admitted(),self.lock:
            self.lease.check();_profile(self.gate,self.profile,self.grant,"pc")
            need(tuple(old._signature(x)[:2] for x in (self.path,self.floor))==self.files,"qq_peer_file_replaced")
            for x in (self.path,self.floor):old._no_journal(x)
            with closing(sqlite3.connect(self.path.as_uri()+"?mode=rw",uri=True,isolation_level=None,timeout=3)) as db:
                db.execute("ATTACH DATABASE ? AS floor",(self.floor.as_uri()+"?mode=rw",))
                for n in ("main","floor"):
                    need(db.execute("PRAGMA "+n+".application_id").fetchone()==(APP,) and
                         db.execute("PRAGMA "+n+".journal_mode").fetchone()==("delete",),"qq_peer_schema")
                    db.execute("PRAGMA "+n+".synchronous=FULL")
                db.execute("BEGIN IMMEDIATE")
                try:yield db;db.execute("COMMIT")
                except BaseException:db.execute("ROLLBACK");raise
    def _read(self,db):
        rows=[db.execute("SELECT grant_digest,doc FROM "+n+".retained WHERE k=1").fetchall() for n in ("main","floor")]
        need(rows[0]==rows[1] and len(rows[0])==1 and rows[0][0][0]==self.binding,"qq_pc_floor_mismatch")
        x=json.loads(rows[0][0][1]);q.checkpoint_later(_initial(self.p,self.binding),x);return x
    def report(self):
        with self._tx() as db:return self._read(db)
    def remember(self,obs):
        with self._tx() as db:
            previous=self._read(db);q.checkpoint_later(previous,obs)
            for n in ("main","floor"):
                db.execute("UPDATE "+n+".retained SET doc=? WHERE k=1",(a._json(obs),))
            return deepcopy(obs)


def _body_shape(body,keys,binding):
    a._obj(body,("domain","grant",*keys))
    need(body["domain"]==DOMAIN and body["grant"]==binding,"qq_peer_scope")
    return body


class PCWitness:
    """PC is not a QQ transport. It replies only to an authenticated enrolled
    cloud, and records highest sequence before signing acknowledgment."""
    def __init__(self,gate,retained):
        need(type(retained) is PCRetention and retained.gate is gate,"qq_peer_pc_retention_required")
        self.gate,self.retained=gate,retained;self.binding=retained.binding;self.lock=RLock();self.challenges=OrderedDict()
    def _body(self,**kw):return dict(domain=DOMAIN,grant=self.binding,**kw)
    def respond(self,env):
        with self.gate.admitted(),self.lock:
            k=a._envelope(env).get("kind");need(k in ("hello","confirm"),"qq_peer_kind")
            p=self.gate._check(env,k);now=self.gate.clock()
            for nonce,x in list(self.challenges.items()):
                if x["expires"]<now:self.challenges.pop(nonce,None)
            if k=="hello":
                b=_body_shape(p["body"],("observation",),self.binding);obs=b["observation"]
                saved=self.retained.remember(obs)
                nonce=str(uuid4());r=self.gate._sign("hello-reply",self._body(nonce=nonce,hello_sha=a.digest(env),retained=saved),p["request"])
                while len(self.challenges)>=32:self.challenges.popitem(last=False)
                self.challenges[nonce]={"request":p["request"],"hello":a.digest(env),"reply":a.digest(r),"obs":deepcopy(obs),"expires":now+TTL}
                return r
            b=_body_shape(p["body"],("nonce","hello_sha","reply_sha","observation"),self.binding)
            c=self.challenges.pop(a._uuid(b["nonce"]),None)
            need(c is not None and c["expires"]>=now and c["request"]==p["request"] and
                 c["hello"]==b["hello_sha"] and c["reply"]==b["reply_sha"] and c["obs"]==b["observation"],
                 "qq_peer_replay_or_changed")
            saved=self.retained.remember(b["observation"])
            return self.gate._sign("confirmed",self._body(nonce=b["nonce"],confirm_sha=a.digest(env),retained=saved),p["request"])
    def listener(self,config,*,port=0):
        return tls.make_server(_handler(self),host=HOST,port=port,**self.gate._lane(config,server=True))


def _handler(service):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*_):pass
        def reply(self,status,obj):
            data=wire.dumps(obj);self.send_response(status);self.send_header("Content-Type","application/json")
            self.send_header("Content-Length",str(len(data)));self.end_headers();self.wfile.write(data)
        def do_POST(self):
            if self.path!=ROUTE or self.headers.get_all("Host",[])!=[f"{HOST}:{self.server.server_port}"] or any(self.headers.get_all(h) for h in
             ("Authorization","Cookie","Origin","Referer","Forwarded","X-Forwarded-For","X-Forwarded-Host","X-Forwarded-Proto")):
                return self.reply(403,{"error":"qq_peer_denied"})
            try:out=service.respond(_body(self.headers,self.rfile))
            except Exception:return self.reply(409,{"error":"qq_peer_denied"})
            self.reply(200,out)
    return Handler


class CloudCheckpoint:
    """A fresh challenge at every cold boot. Already running operation may
    continue while PC unreachable under the user's two-domain risk acceptance.
    Explicit PC rejection or local regression always closes the lane.
    """
    def __init__(self,gate,profile,grant,observation):
        self.p,self.binding=_profile(gate,profile,grant,"cloud")
        need(callable(observation),"qq_checkpoint_observer_required")
        self.gate=gate;self.profile=profile;self.grant=deepcopy(grant);self.observation=observation
        self.retained=None;self.running=False;self.lock=RLock();self.exchange=RLock()
    def local(self):
        _profile(self.gate,self.profile,self.grant,"cloud")
        x=self.observation();q.checkpoint_later(_initial(self.p,self.binding),x)
        with self.lock:
            if self.retained is not None:q.checkpoint_later(self.retained,x)
        return x
    def require_continuing(self):
        # During a locally dirty authorized operation the exact commitment is
        # not yet available. The held lane is not new cold-boot permission.
        _profile(self.gate,self.profile,self.grant,"cloud")
        with self.lock:need(self.running,"qq_checkpoint_cold_peer_required")
    def require_ready(self):
        self.require_continuing()
        try:self.local()
        except BaseException:
            with self.lock:self.running=False
            raise
        with self.lock:need(self.running,"qq_checkpoint_cold_peer_required")
    def _body(self,**kw):return dict(domain=DOMAIN,grant=self.binding,**kw)
    def _call(self,env,port,cfg):
        lane=self.gate._lane(cfg,server=False)
        with tls.connect(host=HOST,port=port,timeout=4,**lane) as conn:
            conn.request("POST",ROUTE,body=wire.dumps(env),headers={"Content-Type":"application/json","Connection":"close"})
            with conn.getresponse() as r:
                body=_body(r.headers,r)
                need(r.status==200,"qq_peer_refused");return body
    def reconcile(self,port,config):
        # No native/store or host locks across external socket waits. One
        # challenge at a time; local changes cause refusal, not stale approval.
        with self.exchange:
            try:
                own=self.local();request=str(uuid4())
                hello=self.gate._sign("hello",self._body(observation=own),request)
                response=self._call(hello,port,config);p=self.gate._check(response,"hello-reply")
                b=_body_shape(p["body"],("nonce","hello_sha","retained"),self.binding)
                nonce=a._uuid(b["nonce"])
                need(p["request"]==request and b["hello_sha"]==a.digest(hello) and b["retained"]==own,"qq_peer_hello_binding")
                need(self.local()==own,"qq_checkpoint_changed")
                confirm=self.gate._sign("confirm",self._body(nonce=nonce,hello_sha=a.digest(hello),reply_sha=a.digest(response),observation=own),request)
                final=self._call(confirm,port,config);p=self.gate._check(final,"confirmed")
                b=_body_shape(p["body"],("nonce","confirm_sha","retained"),self.binding)
                need(p["request"]==request and b["nonce"]==nonce and b["confirm_sha"]==a.digest(confirm) and
                     b["retained"]==own and self.local()==own,"qq_peer_final_binding")
                with self.lock:self.retained=deepcopy(own);self.running=True
                return deepcopy(own)
            except ssl.SSLError:
                with self.lock:self.running=False
                raise
            except OSError:
                # Network absence is NOT a valid cold-boot proof, and not
                # revocation of an already running, continuously checked lane.
                raise
            except BaseException:
                with self.lock:self.running=False
                raise
