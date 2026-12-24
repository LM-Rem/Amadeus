"""Synthetic-only independent witness protocol candidate: fixed two mTLS lanes.

A trusted third fault domain, owner enrollment and real host collectors are
still absent. All replies explicitly deny production activation. The ledger
never stores private keys, event bodies, contact identifiers, or prompts.
"""
from contextlib import closing,contextmanager
from dataclasses import dataclass
from hashlib import sha256
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from tempfile import gettempdir
from threading import RLock
from uuid import uuid4
import json,os,sqlite3,stat,time

from . import web_component_formal_activation as a
from . import web_private_tls as tls,web_transport as wire
from .web_private_pair import _body
from .p9_pilot import certificate_id
from .web_memory_component_store import MAX_EVENTS

FORMAT="amadeus-s5-online-witness-fixture-v1"
HOST="127.0.0.1"
ROUTE="/_private/s5/witness/v1"
MARKER="SYNTHETIC_WITNESS273"
_APP=0x41573335
MAX_TARGETS=2*MAX_EVENTS
NODES=a.NODES
ACTIONS={"status","observe","attest","withdraw_reserve","withdraw_complete","revocations","f3_reserve","f3_commit","f3_latest","f3_consume"}

def need(ok,code):
    if not ok:raise ValueError(code)
def _message(kind,payload):
    need(kind in ("bootstrap","request","response"),"witness_domain")
    return b"Amadeus/s5/online-witness/v1\0synthetic-only\0"+kind.encode("ascii")+b"\0"+a._json(payload).encode("ascii")
def target_digest(pair,epoch,kind,operation):
    a._uuid(pair);a._uuid(epoch);a._uuid(operation)
    need(kind in ("user","assistant","agenda","agenda_subject","claim","summary"),"witness_target_kind")
    return a.digest({"purpose":"withdrawal-target-v1","pair":pair,"epoch":epoch,"kind":kind,"operation":operation})
def event_digest(pair,epoch,event):
    for x in (pair,epoch,event):a._uuid(x)
    return a.digest({"purpose":"withdrawal-event-v1","pair":pair,"epoch":epoch,"event":event})
def _step(chain,index,target):
    return a.digest({"previous":chain,"index":index,"target":target})
def _root(root,paths=()):
    p=Path(root);need(p.is_absolute() and p.resolve()==p and Path(gettempdir()).resolve() in p.parents,"synthetic_witness_only")
    marker=p/MARKER
    need(marker.is_file() and not marker.is_symlink() and marker.read_bytes()==b"isolated synthetic witness only\n","synthetic_witness_only")
    for x in paths:
        x=Path(x);need(x.is_absolute() and x.resolve()==x and p in x.parents,"synthetic_witness_only")
    return p
def _path(p,exists=True):
    p=Path(p)
    need(p.is_absolute() and p.resolve()==p and p.exists()==exists and p.parent.is_dir(),"witness_path")
    if exists:
        st=p.lstat();need(stat.S_ISREG(st.st_mode) and st.st_nlink==1 and not getattr(st,"st_file_attributes",0)&getattr(stat,"FILE_ATTRIBUTE_REPARSE_POINT",0x400)
            and (os.name!="posix" or not st.st_mode&0o077),"witness_path")
    return p
def _mark(m):
    a._obj(m,("head","received","revision","stamp"))
    for k in ("head","received"):a._n(m[k],MAX_EVENTS)
    a._n(m["revision"]);a._hex(m["stamp"]);need(m["head"]+m["received"]<=MAX_EVENTS,"witness_watermark")
    return m
def _monotone(old,new):
    _mark(new)
    need(all(new[k]>=old[k] for k in ("head","received","revision")) and
         (new["revision"]>old["revision"] or a._same(new,old)),"witness_node_rollback")
def _targets(x,limit=2):
    need(type(x) is list and 1<=len(x)<=limit and x==sorted(set(x)),"witness_target_set")
    for v in x:a._hex(v)
def _envelope_sign(signer,crypto,key,kind,payload,*,formal=False):
    raw=a.message("proof","synthetic-only",payload) if formal else _message(kind,payload)
    sig=signer(raw)
    crypto.verify(key,raw,sig)
    return {"payload":payload,"signature":sig}
@dataclass(frozen=True,repr=False)
class Bootstrap:
    anchor:a.TrustAnchor
    enrollment:dict
    envelope:dict
    crypto:a.OpenSSLVerifier
    now_ms:int
    def validate(self):
        need(type(self.anchor) is a.TrustAnchor and self.anchor.purpose=="synthetic-only","synthetic_witness_only")
        e,eh=a.verify_enrollment(self.anchor,self.enrollment,self.crypto,now_ms=self.now_ms)
        p=a._obj(a._envelope(self.envelope),("format","purpose","enrollment","pair","epoch","approval","marks","initial_targets","lanes","owner_explicit"))
        need(p["format"]==FORMAT and p["purpose"]=="synthetic-only" and p["enrollment"]==eh and p["owner_explicit"] is True,"witness_bootstrap_authority")
        pair,epoch,approval=(a._uuid(p[k]) for k in ("pair","epoch","approval"));need(len({pair,epoch,approval})==3,"witness_identity")
        m=a._obj(p["marks"],NODES)
        for v in m.values():_mark(v)
        need(m["cloud"]["head"]==m["pc"]["received"] and m["pc"]["head"]==m["cloud"]["received"],"witness_bootstrap_unsettled")
        init=p["initial_targets"];need(type(init) is list and len(init)<=4096 and init==sorted(set(init)),"witness_bootstrap_targets")
        for h in init:a._hex(h)
        lanes=a._obj(p["lanes"],NODES);pins=set(e["roles"][n]["cert_pin"] for n in NODES)
        for v in lanes.values():
            a._obj(v,("ca_pin","client_pin","server_pin"))
            for pin in v.values():need(a._hex(pin) not in pins,"witness_tls_identity_reuse");pins.add(pin)
        self.crypto.verify(e["roles"]["owner"]["key"],_message("bootstrap",p),self.envelope["signature"])
        return e,eh,p

class WitnessLedger:
    @classmethod
    def initialize_fixture(cls,path,floor,*,bootstrap,signer,synthetic_root,clock=None):
        root=_root(synthetic_root,(path,floor));path=_path(path,False);floor=_path(floor,False)
        need(path.parent!=floor.parent and path.parent not in floor.parent.parents and floor.parent not in path.parent.parents,"witness_independent_floor_path")
        e,eh,b=bootstrap.validate();need(callable(signer),"witness_signer_required")
        for p in (path,floor):
            fd=os.open(p,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600);os.close(fd)
        genesis=a.digest({"pair":b["pair"],"epoch":b["epoch"],"genesis":True});chain=genesis;rows=[]
        for i,t in enumerate(b["initial_targets"],1):
            chain=_step(chain,i,t);rows.append((i,t,chain))
        ack={"index":len(rows),"chain":chain}
        doc={"format":FORMAT,"binding":a.digest(bootstrap.envelope),"pair":b["pair"],"epoch":b["epoch"],"enrollment":eh,
             "sequence":0,"marks":b["marks"],"genesis":genesis,"rev_count":len(rows),"rev_chain":chain,
             "acks":{n:ack for n in NODES},"pending":None,"phase":"prepared","reservation":None,"commit":None,"consumed":{}}
        with closing(sqlite3.connect(path)) as db,db:
            db.execute("ATTACH DATABASE ? AS floor",(str(floor),))
            for name in ("main","floor"):
                db.execute("PRAGMA "+name+".application_id="+str(_APP))
                db.execute("CREATE TABLE "+name+".state(one INTEGER PRIMARY KEY CHECK(one=1),doc TEXT NOT NULL)")
                db.execute("CREATE TABLE "+name+".withdrawals(seq INTEGER PRIMARY KEY,target TEXT UNIQUE,chain TEXT NOT NULL)")
                db.execute("CREATE TABLE "+name+".completed(event TEXT PRIMARY KEY,node TEXT NOT NULL,targets TEXT NOT NULL,mark TEXT NOT NULL)")
                db.execute("INSERT INTO "+name+".state VALUES(1,?)",(a._json(doc),))
                db.executemany("INSERT INTO "+name+".withdrawals VALUES(?,?,?)",rows)
        return cls(path,floor,bootstrap=bootstrap,signer=signer,synthetic_root=root,clock=clock)

    def __init__(self,path,floor,*,bootstrap,signer,synthetic_root,clock=None):
        self.root=_root(synthetic_root,(path,floor));self.path=_path(path);self.floor=_path(floor)
        need(self.path.parent!=self.floor.parent and self.path.parent not in self.floor.parent.parents and self.floor.parent not in self.path.parent.parents,"witness_independent_floor_path")
        self.bootstrap=bootstrap;self.e,self.eh,self.b=bootstrap.validate();self.signer=signer;need(callable(signer),"witness_signer_required")
        self.crypto=bootstrap.crypto;self.clock=clock or (lambda:int(time.time()*1000));self.lock=RLock()
        self._files=tuple((p.stat().st_dev,p.stat().st_ino) for p in (self.path,self.floor))
        with self._tx() as (db,d):
            for table in ("withdrawals","completed"):
                for x,y in (("main","floor"),("floor","main")):
                    need(not db.execute("SELECT * FROM "+x+"."+table+" EXCEPT SELECT * FROM "+y+"."+table+" LIMIT 1").fetchone(),"witness_floor_mismatch")
            need(db.execute("SELECT count(*) FROM main.withdrawals").fetchone()[0]==d["rev_count"],"witness_floor_mismatch")

    @contextmanager
    def _tx(self):
        need(tuple((_path(p).stat().st_dev,p.stat().st_ino) for p in (self.path,self.floor))==self._files,"witness_file_replaced")
        with closing(sqlite3.connect(self.path.as_uri()+"?mode=rw",uri=True,isolation_level=None,timeout=5)) as db:
            db.execute("ATTACH DATABASE ? AS floor",(self.floor.as_uri()+"?mode=rw",))
            for name in ("main","floor"):
                need(db.execute("PRAGMA "+name+".application_id").fetchone()[0]==_APP and db.execute("PRAGMA "+name+".journal_mode").fetchone()[0]=="delete","witness_schema")
                db.execute("PRAGMA "+name+".synchronous=FULL")
            db.execute("BEGIN IMMEDIATE")
            try:
                x=db.execute("SELECT doc FROM main.state WHERE one=1").fetchone();y=db.execute("SELECT doc FROM floor.state WHERE one=1").fetchone()
                need(x is not None and x==y,"witness_floor_mismatch");d=wire._loads(x[0].encode("utf8"))
                need(d["format"]==FORMAT and d["binding"]==a.digest(self.bootstrap.envelope) and d["pair"]==self.b["pair"] and d["epoch"]==self.b["epoch"] and d["enrollment"]==self.eh,"witness_binding")
                for name in ("main","floor"):
                    row=db.execute("SELECT seq,chain FROM "+name+".withdrawals ORDER BY seq DESC LIMIT 1").fetchone()
                    need((row==(d["rev_count"],d["rev_chain"])) if d["rev_count"] else row is None and d["rev_chain"]==d["genesis"],"witness_floor_mismatch")
                yield db,d
                db.execute("COMMIT")
            except BaseException:
                db.execute("ROLLBACK");raise
    def _save(self,db,d):
        d["sequence"]+=1
        for name in ("main","floor"):db.execute("UPDATE "+name+".state SET doc=? WHERE one=1",(a._json(d),))
    def _ack(self,db,d,node,ack):
        a._obj(ack,("index","chain"));i=a._n(ack["index"],d["rev_count"]);a._hex(ack["chain"])
        need(i>=d["acks"][node]["index"],"witness_ack_rollback")
        if i:
            x=db.execute("SELECT chain FROM main.withdrawals WHERE seq=?",(i,)).fetchone()
            y=db.execute("SELECT chain FROM floor.withdrawals WHERE seq=?",(i,)).fetchone()
            need(x==y==(ack["chain"],),"witness_ack_chain")
        else:need(ack["chain"]==d["genesis"],"witness_ack_chain")
    def _view(self,d,node):
        return {"phase":d["phase"],"sequence":d["sequence"],"marks":d["marks"],"ack":d["acks"][node],
                "rev_count":d["rev_count"],"rev_chain":d["rev_chain"],"pending":d["pending"] is not None,
                "record_sha":d["commit"]["record_sha"] if d["commit"] else None,"consumed_nodes":sorted(d["consumed"]),
                "read_ok":d["phase"]=="active" and d["pending"] is None and d["acks"][node]["index"]==d["rev_count"],
                "production_allowed":False,"startup_token":None}
    def _formal(self,d,phase,previous,body):
        payload={"format":a.FORMAT,"purpose":"synthetic-only","enrollment":self.eh,"epoch":d["epoch"],
                 "phase":phase,"signer":"witness","previous":previous,"body":body}
        return _envelope_sign(self.signer,self.crypto,self.e["roles"]["witness"]["key"],"response",payload,formal=True)
    def _prep(self,d,prep,now):
        a._obj(prep,("format","purpose","enrollment","spec","approvals","nodes"))
        need(prep["format"]==a.FORMAT and prep["purpose"]=="synthetic-only" and prep["enrollment"]==self.eh,"witness_f3_domain")
        s=a._spec(prep["spec"],self.e);need(s["pair"]==d["pair"] and s["epoch"]==d["epoch"],"witness_f3_binding")
        A=a._obj(prep["approvals"],a.APPROVALS);N=a._obj(prep["nodes"],a.PHASES[:-1])
        for field in ("ready","cold"):a._obj(N[field],NODES)
        rb={};cb={};prior=None
        for n in NODES:
            env=N["ready"][n];p=a._obj(a._envelope(env),("format","purpose","enrollment","epoch","phase","signer","previous","body"))
            need((p["format"],p["purpose"],p["enrollment"],p["epoch"],p["phase"],p["signer"])==(a.FORMAT,"synthetic-only",self.eh,d["epoch"],"ready",n)
                 and (prior is None or p["previous"]==prior),"witness_f3_ready")
            self.crypto.verify(self.e["roles"][n]["key"],a.message("proof","synthetic-only",p),env["signature"]);prior=a.digest(env)
            b=p["body"];a._target(b["target"],s,n)
            marks={k:b["target"][k] for k in ("head","received","revision","stamp")}
            need(a._same(marks,d["marks"][n]),"witness_f3_target_changed")
            a._flags(b["flags"],{"old_fence_held","new_writers_closed","new_public_closed","new_qq_closed","new_provider_closed","no_external_effects","inspection_only"})
            rb[n]=b;cb[n]=a._envelope(N["cold"][n])["body"]
        p=a._obj(a._envelope(A["activate"]),("format","purpose","enrollment","epoch","phase","signer","previous","body"))
        need((p["format"],p["purpose"],p["enrollment"],p["epoch"],p["phase"],p["signer"],p["previous"])==
             (a.FORMAT,"synthetic-only",self.eh,d["epoch"],"approve:activate","owner",prior),"witness_f3_owner_approval")
        b=a._obj(p["body"],("at_ms","expires_ms","decision","scope","detail"));a._uuid(b["decision"])
        need(b["scope"]=="activate" and a._n(b["at_ms"])<=now<=a._n(b["expires_ms"]) and b["expires_ms"]<=b["at_ms"]+a.MAX_AGE
           and b["detail"]==a.digest({"spec":a.digest(s),"ready":a.digest(rb),"cold":a.digest(cb),"internal_only":True,"external_channels":[],"new_spending":False,"reuse_qq_quotas":True}),"witness_f3_owner_approval")
        self.crypto.verify(self.e["roles"]["owner"]["key"],a.message("proof","synthetic-only",p),A["activate"]["signature"])
        return A,rb
    def _f3_reserve(self,db,d,payload,now):
        a._obj(payload,("preparation",));prep=payload["preparation"];A,_=self._prep(d,prep,now);sha=a.digest(prep)
        if d["phase"]=="reserved":
            r=d["reservation"];need(r["prep_sha"]==sha and now<=r["expires"],"witness_f3_reservation_conflict")
            return {"challenge":r["proof"],"idempotent":True}
        need(d["phase"]=="prepared" and d["pending"] is None and all(d["acks"][n]["index"]==d["rev_count"] for n in NODES),"witness_f3_not_prepared")
        prev=d["sequence"];seq=prev+1;expires=min([now+a.CHALLENGE_LIFE]+[a._n(a._envelope(x)["body"]["expires_ms"]) for x in A.values()]);need(now<expires,"witness_f3_expired")
        nonce=str(uuid4());proof=self._formal(d,"challenge",a.digest(A["activate"]),{"at_ms":now,"expires_ms":expires,
           "nonce":nonce,"sequence":seq,"pair":d["pair"],"domain":self.e["roles"]["witness"]["domain"],"target_marks":d["marks"],"pending":False,"old_fences_confirmed":True})
        d["reservation"]={"prep_sha":sha,"prior":prev,"sequence":seq,"nonce":nonce,"expires":expires,"proof":proof};d["phase"]="reserved";self._save(db,d)
        return {"challenge":proof,"idempotent":False}
    def _latest(self,d,record_sha,nonce,now,commit):
        a._uuid(nonce);need(nonce!=commit["payload"]["body"]["nonce"],"witness_verifier_nonce")
        return self._formal(d,"latest",a.digest(commit),{"at_ms":now,"record_sha":record_sha,"nonce":nonce,
            "sequence":commit["payload"]["body"]["sequence"],"pair":d["pair"],"domain":self.e["roles"]["witness"]["domain"],
            "committed":True,"blocked":False,"pending":False})
    def _f3_commit(self,db,d,payload,now):
        a._obj(payload,("preparation","final","verifier_nonce"));need(d["phase"]=="reserved","witness_f3_already_or_not_reserved")
        r=d["reservation"];prep=payload["preparation"]
        need(a.digest(prep)==r["prep_sha"] and now<=r["expires"] and d["sequence"]==r["sequence"] and d["pending"] is None,"witness_f3_final_state_changed")
        final=a._obj(payload["final"],NODES);bodies={n:a._envelope(final[n])["body"] for n in NODES}
        commit=self._formal(d,"commit",a.digest(final["pc"]),{"at_ms":now,"nonce":r["nonce"],"sequence":r["sequence"]+1,
            "pair":d["pair"],"domain":self.e["roles"]["witness"]["domain"],"final_digest":a.digest(bodies),
            "target_marks":d["marks"],"pending":False,"committed":True})
        record={**prep,"nodes":{**prep["nodes"],"final":final},"challenge":r["proof"],"commit":commit};sha=a.digest(record)
        latest=self._latest(d,sha,payload["verifier_nonce"],now,commit)
        verdict=a.verify_record(self.bootstrap.anchor,self.bootstrap.enrollment,record,self.crypto,latest_proof=latest,
                    verifier_nonce=payload["verifier_nonce"],prior_witness_sequence=r["prior"],now_ms=now)
        need(verdict["cryptographic_chain_verified"] is True and verdict["purpose"]=="synthetic-only" and verdict["production_activation_allowed"] is False,"witness_f3_record_denied")
        # Store only minimal receipt and proof, not the owner/QQ/file/body
        # evidence packet. Commit and response become visible only after txn.
        d["commit"]={"record_sha":sha,"sequence":r["sequence"]+1,"marks":d["marks"],"proof":commit,"expires":r["expires"]}
        d["reservation"]=None;d["phase"]="committed";self._save(db,d)
        return {"record_sha":sha,"commit":commit,"latest":latest}
    def _f3_consume(self,db,d,node,payload,request,now):
        a._obj(payload,("record_sha","commit_sequence","mark"));need(d["phase"] in ("committed","active") and d["commit"] is not None,"witness_f3_not_committed")
        c=d["commit"];need(now<=c["expires"],"witness_f3_expired");need(payload["record_sha"]==c["record_sha"] and a._n(payload["commit_sequence"])==c["sequence"],"witness_f3_commit_binding")
        need(node not in d["consumed"],"witness_f3_already_consumed")
        need(d["pending"] is None and a._same(payload["mark"],c["marks"][node]) and a._same(d["marks"],c["marks"]),"witness_f3_consumption_changed")
        d["consumed"][node]=request
        if len(d["consumed"])==2:d["phase"]="active"
        self._save(db,d)
        return {"fixture_admission_consumed":True,"both_consumed":len(d["consumed"])==2,"production_allowed":False,"startup_token":None}
    def _existing_event(self,db,event):
        x=db.execute("SELECT node,targets,mark FROM main.completed WHERE event=?",(event,)).fetchone()
        y=db.execute("SELECT node,targets,mark FROM floor.completed WHERE event=?",(event,)).fetchone()
        need(x==y,"witness_floor_mismatch");return x
    def _reserve_withdraw(self,db,d,node,p,request):
        a._obj(p,("event","targets","mark","ack"));event=a._hex(p["event"]);_targets(p["targets"])
        need(d["phase"]=="active","witness_not_active");a._obj(p["ack"],("index","chain"))
        need(a._same(p["mark"],d["marks"][node]) and a._same(p["ack"],d["acks"][node]) and p["ack"]["index"]==d["rev_count"],"witness_withdraw_base")
        target_sha=a.digest(p["targets"]);done=self._existing_event(db,event)
        if done:
            need(done[0]==node and done[1]==target_sha,"witness_withdraw_event_conflict")
            return {"already_completed":True}
        wanted={"node":node,"event":event,"targets":p["targets"],"base":p["mark"],"ack":p["ack"],"request":request}
        if d["pending"] is not None:
            need(a._same(d["pending"],wanted),"witness_withdraw_pending");return {"intent_reserved":True,"idempotent":True}
        need(d["rev_count"]+len(p["targets"])<=MAX_TARGETS,"witness_revocation_capacity")
        d["pending"]=wanted;self._save(db,d);return {"intent_reserved":True,"idempotent":False}
    def _complete_withdraw(self,db,d,node,p):
        a._obj(p,("event","targets","mark"));event=a._hex(p["event"]);_targets(p["targets"]);_mark(p["mark"])
        need(d["phase"]=="active","witness_not_active");target_sha=a.digest(p["targets"]);md=a.digest(p["mark"])
        old=self._existing_event(db,event)
        if old:
            need(old==(node,target_sha,md),"witness_withdraw_event_conflict");return {"already_completed":True}
        pending=d["pending"]
        need(pending is not None and (pending["node"],pending["event"],pending["targets"])==(node,event,p["targets"]),"witness_exact_pending_required")
        _monotone(pending["base"],p["mark"])
        need(p["mark"]["head"]==pending["base"]["head"]+1 and p["mark"]["received"]==pending["base"]["received"] and
             p["mark"]["revision"]>pending["base"]["revision"],"witness_withdraw_commit_mark")
        for target in p["targets"]:
            x=db.execute("SELECT seq FROM main.withdrawals WHERE target=?",(target,)).fetchone()
            y=db.execute("SELECT seq FROM floor.withdrawals WHERE target=?",(target,)).fetchone();need(x==y,"witness_floor_mismatch")
            if x is None:
                i=d["rev_count"]+1;need(i<=MAX_TARGETS,"witness_revocation_capacity")
                chain=_step(d["rev_chain"],i,target)
                for name in ("main","floor"):db.execute("INSERT INTO "+name+".withdrawals VALUES(?,?,?)",(i,target,chain))
                d["rev_count"]=i;d["rev_chain"]=chain
        for name in ("main","floor"):db.execute("INSERT INTO "+name+".completed VALUES(?,?,?,?)",(event,node,target_sha,md))
        d["marks"][node]=p["mark"];d["acks"][node]={"index":d["rev_count"],"chain":d["rev_chain"]}
        d["pending"]=None;self._save(db,d);return {"withdrawal_completed":True}
    def _run(self,db,d,node,action,p,request,now):
        if action=="status":a._obj(p,());return {}
        if action=="revocations":
            a._obj(p,("after","limit"));after=a._n(p["after"],d["rev_count"]);limit=a._n(p["limit"],64);need(limit>=1,"witness_page")
            x=db.execute("SELECT seq,target,chain FROM main.withdrawals WHERE seq>? ORDER BY seq LIMIT ?",(after,limit)).fetchall()
            y=db.execute("SELECT seq,target,chain FROM floor.withdrawals WHERE seq>? ORDER BY seq LIMIT ?",(after,limit)).fetchall()
            need(x==y,"witness_floor_mismatch");return {"revocations":[list(v) for v in x]}
        if action=="observe":
            a._obj(p,("mark","ack"));_monotone(d["marks"][node],p["mark"]);self._ack(db,d,node,p["ack"])
            peer="pc" if node=="cloud" else "cloud"
            need(p["mark"]["received"]<=d["marks"][peer]["head"] and d["pending"] is None,"witness_peer_or_pending")
            changed=not a._same(d["marks"][node],p["mark"]) or not a._same(d["acks"][node],p["ack"])
            if changed:
                if d["phase"]!="active":d["phase"]="blocked"
                d["marks"][node]=p["mark"];d["acks"][node]=p["ack"];self._save(db,d)
            return {"observed":True}
        if action=="attest":
            a._obj(p,("mark","ack"));need(a._same(d["marks"][node],p["mark"]) and a._same(d["acks"][node],p["ack"]) and self._view(d,node)["read_ok"],"witness_read_unproven")
            return {"fixture_read_attested":True}
        if action=="f3_reserve":return self._f3_reserve(db,d,p,now)
        if action=="f3_commit":return self._f3_commit(db,d,p,now)
        if action=="f3_consume":return self._f3_consume(db,d,node,p,request,now)
        if action=="f3_latest":
            a._obj(p,("record_sha","verifier_nonce"));c=d["commit"]
            need(d["phase"]=="committed" and not d["consumed"] and c is not None and p["record_sha"]==c["record_sha"] and d["sequence"]==c["sequence"] and now<=c["expires"],"witness_f3_latest_superseded")
            # A #270 documentary verifier also enforces original challenge/owner expiry.
            return {"latest":self._latest(d,c["record_sha"],p["verifier_nonce"],now,c["proof"])}
        if action=="withdraw_reserve":return self._reserve_withdraw(db,d,node,p,request)
        if action=="withdraw_complete":return self._complete_withdraw(db,d,node,p)
        raise ValueError("witness_action")
    def dispatch(self,envelope,*,lane):
        need(lane in NODES,"witness_lane")
        with self.lock:
            p=a._obj(a._envelope(envelope),("format","purpose","enrollment","pair","epoch","node","action","request","at_ms","body"))
            need((p["format"],p["purpose"],p["enrollment"],p["pair"],p["epoch"],p["node"])==
                 (FORMAT,"synthetic-only",self.eh,self.b["pair"],self.b["epoch"],lane) and p["action"] in ACTIONS,"witness_command_binding")
            req=a._uuid(p["request"]);now=a._n(self.clock());need(0<=now-a._n(p["at_ms"])<=30000 and self.e["from_ms"]<=now<=self.e["until_ms"],"witness_command_stale")
            self.crypto.verify(self.e["roles"][lane]["key"],_message("request",p),envelope["signature"])
            with self._tx() as (db,d):
                extra=self._run(db,d,lane,p["action"],p["body"],req,now);view=self._view(d,lane)
            reply={"format":FORMAT,"purpose":"synthetic-only","enrollment":self.eh,"pair":self.b["pair"],"epoch":self.b["epoch"],
                   "node":lane,"action":p["action"],"request":req,"request_sha":a.digest(envelope),"at_ms":now,
                   "state":view,"result":extra,"production_allowed":False}
            return _envelope_sign(self.signer,self.crypto,self.e["roles"]["witness"]["key"],"response",reply)

def _lane(bootstrap,root,node,config,*,server):
    _,_,b=bootstrap.validate();need(node in NODES,"witness_lane")
    a._obj(config,("ca","cert","key","peer_sha256"));_root(root,(config["ca"],config["cert"],config["key"]))
    p=b["lanes"][node]
    need(certificate_id(config["ca"])==p["ca_pin"] and certificate_id(config["cert"])==p["server_pin" if server else "client_pin"] and
         config["peer_sha256"]==p["client_pin" if server else "server_pin"],"witness_tls_pin_binding")
    return dict(config)
def _handler(ledger,node):
    class Handler(BaseHTTPRequestHandler):
        server_version="AmadeusWitnessFixture";sys_version=""
        def log_message(self,*args):pass
        def _reply(self,status,obj):
            raw=wire.dumps(obj);self.close_connection=True
            if len(raw)>wire.WIRE_LIMIT:status,raw=409,wire.dumps({"error":"witness_response_cap"})
            self.send_response(status);self.send_header("Content-Type","application/json");self.send_header("Content-Length",str(len(raw)))
            self.send_header("Cache-Control","no-store");self.send_header("Connection","close");self.end_headers()
            if self.command!="HEAD":self.wfile.write(raw)
        def _reject(self,status,code):
            sizes=self.headers.get_all("Content-Length",[])
            if len(sizes)==1 and sizes[0].isdigit() and len(sizes[0])<=4 and int(sizes[0])<=4096 and not self.headers.get_all("Transfer-Encoding") and not self.headers.get_all("Expect"):
                self.rfile.read(int(sizes[0]))
            return self._reply(status,{"error":code})
        def do_GET(self):return self._reject(404,"witness_route")
        do_HEAD=do_PUT=do_DELETE=do_PATCH=do_OPTIONS=do_GET
        def do_POST(self):
            if self.path!=ROUTE:return self._reject(404,"witness_route")
            if self.headers.get_all("Host",[])!=[f"{HOST}:{self.server.server_port}"] or any(self.headers.get_all(h) for h in
                ("Authorization","Cookie","Origin","Referer","Sec-Fetch-Site","Sec-Fetch-Mode","X-CSRF-Token","Forwarded","X-Forwarded-For","X-Forwarded-Host","X-Forwarded-Proto")):
                return self._reject(403,"witness_peer_denied")
            try:result=ledger.dispatch(_body(self.headers,self.rfile),lane=node)
            except (ValueError,TypeError,sqlite3.Error,OSError,KeyError,RecursionError) as exc:
                code=str(exc);code=code if code.isascii() and code.replace("_","").isalnum() and len(code)<=80 else "witness_denied"
                return self._reply(409,{"error":code})
            return self._reply(200,result)
    return Handler
def fixture_listener(ledger,*,node,config,port=0):
    need(type(ledger) is WitnessLedger,"synthetic_witness_only")
    return tls.make_server(_handler(ledger,node),host=HOST,port=port,**_lane(ledger.bootstrap,ledger.root,node,config,server=True))

class WitnessClient:
    def __init__(self,bootstrap,*,node,config,port,signer,synthetic_root,clock=None):
        self.root=_root(synthetic_root);self.bootstrap=bootstrap;self.e,self.eh,self.b=bootstrap.validate();self.crypto=bootstrap.crypto
        need(node in NODES and callable(signer) and type(port) is int and 1024<=port<=65535,"witness_client")
        self.node=node;self.config=_lane(bootstrap,self.root,node,config,server=False);self.port=port;self.signer=signer
        self.clock=clock or (lambda:int(time.time()*1000))
    def request(self,action,body,*,request_id=None):
        need(action in ACTIONS,"witness_action");req=a._uuid(request_id or str(uuid4()))
        payload={"format":FORMAT,"purpose":"synthetic-only","enrollment":self.eh,"pair":self.b["pair"],"epoch":self.b["epoch"],
                   "node":self.node,"action":action,"request":req,"at_ms":self.clock(),"body":body}
        return _envelope_sign(self.signer,self.crypto,self.e["roles"][self.node]["key"],"request",payload)
    def call(self,envelope,*,minimum_sequence):
        floor=a._n(minimum_sequence);p=a._envelope(envelope)
        need(p["node"]==self.node,"witness_client_lane")
        raw=wire.dumps(envelope);need(len(raw)<=wire.WIRE_LIMIT,"witness_request_cap")
        with tls.connect(host=HOST,port=self.port,timeout=5,**self.config) as conn:
            conn.request("POST",ROUTE,body=raw,headers={"Content-Type":"application/json","Connection":"close"})
            with conn.getresponse() as r:
                if r.status!=200:
                    try:b=_body(r.headers,r);code=b.get("error","witness_denied")
                    except Exception:code="witness_denied"
                    raise ValueError(code if type(code) is str and code.isascii() and code.replace("_","").isalnum() and len(code)<=80 else "witness_denied")
                reply=_body(r.headers,r)
        b=a._obj(a._envelope(reply),("format","purpose","enrollment","pair","epoch","node","action","request","request_sha","at_ms","state","result","production_allowed"))
        need((b["format"],b["purpose"],b["enrollment"],b["pair"],b["epoch"],b["node"],b["action"],b["request"],b["request_sha"])==
             (FORMAT,"synthetic-only",self.eh,self.b["pair"],self.b["epoch"],self.node,p["action"],p["request"],a.digest(envelope)) and
             b["production_allowed"] is False and 0<=self.clock()-a._n(b["at_ms"])<=30000,"witness_reply_binding")
        self.crypto.verify(self.e["roles"]["witness"]["key"],_message("response",b),reply["signature"])
        need(a._n(b["state"]["sequence"])>=floor and b["state"]["production_allowed"] is False and b["state"]["startup_token"] is None,"witness_reply_rollback")
        return b

def require_real_third_domain(*args,**kwargs):
    """No real external trust/transport/liveness or actual host gate here."""
    raise ValueError("witness_real_third_domain_unavailable")
