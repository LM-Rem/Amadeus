"""Metadata-only coordinated synthetic s5 activation fence.

The trusted stopped-source verifier and two authenticated node probes are
external inputs. It does not discover, start, convert, copy or promote a real
service. Inspection-only remains inspection-only even after synthetic commit.
"""
from contextlib import contextmanager,closing
from dataclasses import dataclass,asdict
from hashlib import sha256
import hmac,json,os,re,sqlite3,stat,time
from pathlib import Path
from uuid import UUID,uuid4

from .web_memory_component_store import ComponentStore,_wire
from .web_component_external_witness import ComponentExternalWitness

_APP=0x41434F35
_NODES=("cloud","pc")
_STEPS=("F0","F1","F2","F3_CHECK")
_HEX=re.compile(r"[0-9a-f]{64}\Z")
def _err(k):raise ValueError(k)
def _json(o):return json.dumps(o,ensure_ascii=True,sort_keys=True,separators=(",",":"),allow_nan=False)
def _hash(o):return sha256(_json(o).encode("ascii")).hexdigest()
def _hex(x):
    if type(x) is not str or not _HEX.fullmatch(x):_err("invalid_cutover_digest")
    return x
def _uuid(x):
    try:
        if type(x) is str and str(UUID(x))==x:return x
    except ValueError:pass
    _err("invalid_cutover_identity")
def _n(x):
    if type(x) is not int or x<0:_err("invalid_cutover_counter")
    return x
def _file(p,*,exists=True):
    p=Path(p).absolute()
    if p.resolve()!=p or p.exists()!=exists or not p.parent.is_dir():_err("invalid_cutover_path")
    if exists:
        st=p.lstat()
        if not stat.S_ISREG(st.st_mode) or st.st_nlink!=1 or os.name=="posix" and st.st_mode&0o077:_err("invalid_cutover_path")
    return p

@dataclass(frozen=True)
class CutoverSpec:
    pair:str
    epoch:str
    approval:str
    lineage:str
    selected_digest:str
    selected_count:int
    purpose:str="synthetic-only"
    def __post_init__(self):
        for x in (self.pair,self.epoch,self.approval):_uuid(x)
        if len({self.pair,self.epoch,self.approval})!=3 or self.purpose!="synthetic-only":_err("synthetic_cutover_only")
        _hex(self.lineage);_hex(self.selected_digest);_n(self.selected_count)
        if self.selected_count>2048:_err("cutover_rehearsal_capacity")

def selected_digest(ops):
    if type(ops) not in (tuple,list) or len(set(ops))!=len(ops) or len(ops)>2048:_err("invalid_cutover_selection")
    return _hash(sorted(_uuid(x) for x in ops))

def target_observation(store,*,conversion=True):
    """Exact component metadata and integrity. Bodies are verified locally,
    not returned; only synthetic rehearsal hosts call this candidate.
    """
    if not isinstance(store,ComponentStore):_err("component_store_required")
    with store._tx() as (db,m):
        h=sha256()
        count=0;vectors={n:0 for n in _NODES}
        for row in db.execute("SELECT node,seq,wire,body FROM events ORDER BY node,seq"):
            node,seq,wire,body=row
            parsed=_wire({**json.loads(wire),"body":body},store.pair,node)
            if seq!=vectors[node]+1 or parsed["seq"]!=seq:_err("cutover_target_sequence")
            vectors[node]=seq;count+=1
            h.update(_json([wire,body is not None]).encode("ascii"))
        if count!=m["events"] or vectors[store.node]!=m["head"] or vectors[store.peer]!=m["received"]:
            _err("cutover_target_watermark")
        users=[];assistants=0;other=0
        for row in db.execute("SELECT c.kind,c.op,r.state FROM components c JOIN refs r ON r.key=c.key"):
            kind,op,state=row
            if kind=="user":
                if conversion and state!="eligible":_err("cutover_unknown_user")
                users.append(op)
            elif kind=="assistant":assistants+=1
            elif kind!="agenda":other+=1
        if conversion and (assistants or other):_err("cutover_legacy_assistant_import")
        return {"pair":store.pair,"node":store.node,"head":m["head"],"received":m["received"],
                "revision":m["revision"],"stamp":m["stamp"],"events":count,"refs":m["refs"],"edges":m["edges"],
                "manifest":h.hexdigest(),"user_count":len(users),"user_digest":selected_digest(users) if len(users)<=2048 else _hash(sorted(users)),
                "assistant_count":assistants,"other_count":other}

def sign_probe(spec,role,step,*,old,target,qq,key,challenge=None):
    if type(spec) is not CutoverSpec or role not in _NODES or step not in _STEPS or type(key) is not bytes or len(key)!=32:_err("invalid_cutover_probe")
    if step=="F3_CHECK":_uuid(challenge)
    elif challenge is not None:_err("invalid_cutover_probe")
    obj={"spec":asdict(spec),"role":role,"step":step,"old":old,"target":target,"qq":qq,"challenge":challenge}
    return {"payload":obj,"mac":hmac.new(key,_json(obj).encode("ascii"),"sha256").hexdigest()}

def _old(o,role,spec):
    if (type(o) is not dict or set(o)!={"role","lineage","fingerprint","frozen","head","received","confirmed","events","metadata_ok"}
        or o["role"]!=role or o["lineage"]!=spec.lineage or o["frozen"] is not True or o["metadata_ok"] is not True):
        _err("cutover_old_not_frozen")
    _hex(o["fingerprint"])
    for k in ("head","received","confirmed","events"):_n(o[k])
    if o["head"]!=o["confirmed"] or o["events"]!=o["head"]+o["received"]:_err("cutover_old_unsettled")
    if o["events"]>2048:_err("cutover_rehearsal_capacity")

def _qq(q,role):
    if role=="pc":
        if q is not None:_err("cutover_qq_wrong_role")
        return
    if (type(q) is not dict or set(q)!={"fingerprint","day","cap","used","attempted","inbox","receipt","outbox"}
        or q["cap"]!=16 or type(q["cap"]) is not int or type(q["day"]) is not str or not re.fullmatch(r"\d{4}-\d{2}-\d{2}",q["day"])):
        _err("cutover_qq_budget_unproven")
    _hex(q["fingerprint"]);_n(q["used"]);_n(q["attempted"])
    if q["used"]>16 or q["attempted"]>16:_err("cutover_qq_budget_unproven")
    for k in ("inbox","receipt","outbox"):
        if type(q[k]) is not dict or any(type(n) is not str or type(v) is not int or v<0 for n,v in q[k].items()):_err("cutover_qq_metadata")

def _target(t,role,spec):
    keys={"pair","node","head","received","revision","stamp","events","refs","edges","manifest","user_count","user_digest","assistant_count","other_count"}
    if type(t) is not dict or set(t)!=keys or t["pair"]!=spec.pair or t["node"]!=role:_err("cutover_target_identity")
    for k in ("head","received","revision","events","refs","edges","user_count","assistant_count","other_count"):_n(t[k])
    _hex(t["stamp"]);_hex(t["manifest"]);_hex(t["user_digest"])
    if (t["events"]!=t["head"]+t["received"] or t["assistant_count"] or t["other_count"]
        or t["user_count"]!=spec.selected_count or t["user_digest"]!=spec.selected_digest):_err("cutover_target_provenance")

class CutoverCoordinator:
    @classmethod
    def initialize(cls,path,floor,spec,*,keys,clock=time.time):
        if type(spec) is not CutoverSpec:_err("synthetic_cutover_only")
        path,floor=_file(path,exists=False),_file(floor,exists=False)
        if path.parent==floor.parent or path.parent in floor.parent.parents or floor.parent in path.parent.parents:_err("cutover_independent_floor_required")
        fingerprints=cls._keys(keys)
        doc={"spec":asdict(spec),"keys":fingerprints,"revision":0,"phase":"F0","records":{},
             "started":{},"blocked":False,"committed":False,"abort_reason":None,"challenge":None,"challenge_deadline":0}
        for p in (path,floor):
            fd=os.open(p,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600);os.close(fd)
        with closing(sqlite3.connect(path)) as db,db:
            db.execute("ATTACH DATABASE ? AS witness",(str(floor),))
            for name in ("main","witness"):
                db.execute("PRAGMA "+name+".application_id="+str(_APP))
                db.execute("CREATE TABLE "+name+".state(one INTEGER PRIMARY KEY CHECK(one=1),doc TEXT NOT NULL)")
                db.execute("INSERT INTO "+name+".state VALUES(1,?)",(_json(doc),))
        return cls(path,floor,keys=keys,clock=clock)
    @staticmethod
    def _keys(keys):
        if type(keys) is not dict or set(keys)!=set(_NODES) or any(type(v) is not bytes or len(v)!=32 for v in keys.values()) or keys["cloud"]==keys["pc"]:_err("cutover_independent_node_keys_required")
        return {r:sha256(v).hexdigest() for r,v in keys.items()}
    def __init__(self,path,floor,*,keys,clock=time.time):
        self.path=_file(path);self.floor=_file(floor)
        if self.path.parent==self.floor.parent or self.path.parent in self.floor.parent.parents or self.floor.parent in self.path.parent.parents:_err("cutover_independent_floor_required")
        self.keys=dict(keys);self.fingerprints=self._keys(self.keys);self.clock=clock
        with self._tx() as (_,d):self.spec=CutoverSpec(**d["spec"])
    @contextmanager
    def _tx(self,write=False):
        _file(self.path);_file(self.floor)
        with closing(sqlite3.connect(self.path.as_uri()+"?mode=rw",uri=True,isolation_level=None,timeout=5)) as db:
            db.execute("ATTACH DATABASE ? AS witness",(self.floor.as_uri()+"?mode=rw",))
            for name in ("main","witness"):
                if db.execute("PRAGMA "+name+".application_id").fetchone()[0]!=_APP or db.execute("PRAGMA "+name+".journal_mode").fetchone()[0]!="delete":_err("cutover_invalid_store")
                db.execute("PRAGMA "+name+".synchronous=FULL")
            db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            try:
                a=db.execute("SELECT doc FROM main.state WHERE one=1").fetchone()
                b=db.execute("SELECT doc FROM witness.state WHERE one=1").fetchone()
                if a is None or a!=b:_err("cutover_witness_mismatch")
                d=json.loads(a[0]);CutoverSpec(**d["spec"])
                if d["keys"]!=self.fingerprints:_err("cutover_wrong_node_keys")
                yield db,d
                db.execute("COMMIT")
            except BaseException:db.execute("ROLLBACK");raise
    def _save(self,db,d):
        d["revision"]+=1
        for name in ("main","witness"):db.execute("UPDATE "+name+".state SET doc=? WHERE one=1",(_json(d),))
    def _verify(self,proof):
        if type(proof) is not dict or set(proof)!={"payload","mac"}:_err("invalid_cutover_probe")
        p=proof["payload"]
        if type(p) is not dict or set(p)!={"spec","role","step","old","target","qq","challenge"} or p["spec"]!=asdict(self.spec) or p["role"] not in _NODES or p["step"] not in _STEPS:_err("invalid_cutover_probe")
        sig=hmac.new(self.keys[p["role"]],_json(p).encode("ascii"),"sha256").hexdigest()
        if not hmac.compare_digest(sig,_hex(proof["mac"])):_err("cutover_bad_attestation")
        return p
    def _stop(self,db,d,reason):
        d["blocked"]=True;d["abort_reason"]=reason
        if not d["committed"]:d["phase"]="ABORT"
        self._save(db,d)
    def observe(self,proof):
        p=self._verify(proof);role,step=p["role"],p["step"];error=None
        with self._tx(True) as (db,d):
            if d["blocked"]:_err("cutover_blocked")
            key=step+":"+role
            previous=d["records"].get(key)
            if previous==p:return self._public(d)
            if previous is not None:
                self._stop(db,d,"conflicting_attestation");error="cutover_conflicting_attestation"
            elif step=="F3_CHECK":
                if d["phase"]!="F2" or d["challenge"] is None or p["challenge"]!=d["challenge"]:_err("cutover_wrong_challenge")
                if self.clock()>=d["challenge_deadline"]:_err("cutover_challenge_expired")
                # The two post-ready probes must be fresh and still exactly F0/F1.
                try:
                    _old(p["old"],role,self.spec);_qq(p["qq"],role)
                    old=d["records"]["F0:"+role]
                    if p["old"]!=old["old"] or p["qq"]!=old["qq"]:_err("cutover_frozen_state_changed")
                    _target(p["target"],role,self.spec)
                    if p["target"]!=d["records"]["F2:"+role]["target"]:_err("cutover_target_changed")
                    d["records"][key]=p;self._save(db,d)
                except ValueError as exc:self._stop(db,d,str(exc));error=str(exc)
            elif d["phase"]!=step:_err("cutover_wrong_phase")
            else:
                try:
                    if p["challenge"] is not None:_err("cutover_wrong_challenge")
                    _old(p["old"],role,self.spec);_qq(p["qq"],role)
                    if step=="F0":
                        if p["target"] is not None:_err("cutover_unexpected_target")
                    else:
                        f0=d["records"]["F0:"+role]
                        if p["old"]!=f0["old"] or p["qq"]!=f0["qq"]:_err("cutover_frozen_state_changed")
                        _target(p["target"],role,self.spec)
                        if step=="F2" and p["target"]!=d["records"]["F1:"+role]["target"]:_err("cutover_target_changed")
                    d["records"][key]=p
                    if all(step+":"+n in d["records"] for n in _NODES):
                        left,right=(d["records"][step+":"+n] for n in _NODES)
                        field="old" if step=="F0" else "target";a,b=left[field],right[field]
                        if a["head"]!=b["received"] or a["received"]!=b["head"] or a["events"]!=b["events"]:_err("cutover_cross_watermark")
                        if step!="F0" and a["manifest"]!=b["manifest"]:_err("cutover_cross_manifest")
                        d["phase"]={"F0":"F1","F1":"F2","F2":"F2"}[step]
                    self._save(db,d)
                except ValueError as exc:
                    self._stop(db,d,str(exc));error=str(exc)
            result=self._public(d)
        if error:_err(error)
        return result
    def _public(self,d):
        return {"synthetic_only":True,"production_cutover_allowed":False,"phase":d["phase"],
                "revision":d["revision"],"blocked":d["blocked"],"committed":d["committed"],
                "ready_nodes":tuple(n for n in _NODES if "F2:"+n in d["records"]),
                "commit_confirmed_nodes":tuple(n for n in _NODES if "F3_CHECK:"+n in d["records"]),
                "activated_nodes":tuple(n for n in _NODES if n in d["started"]),
                "old_start_allowed":False,"qq_resume_allowed":False}
    def status(self):
        with self._tx() as (_,d):return self._public(d)
    def abort(self,*,approval,reason="operator_abort"):
        if approval!=self.spec.approval or reason not in ("operator_abort","node_failed","unknown_external_effect"):_err("cutover_approval_required")
        with self._tx(True) as (db,d):
            if not d["blocked"]:self._stop(db,d,reason)
            return self._public(d)
    def _token(self,role,d):
        p={"spec":asdict(self.spec),"role":role,"prepared":_hash(d["records"]["F2:"+role]),"phase":"F3"}
        return {"payload":p,"mac":hmac.new(self.keys[role],_json(p).encode("ascii"),"sha256").hexdigest()}
    def prepare_commit(self,*,approval):
        if approval!=self.spec.approval:_err("cutover_approval_required")
        with self._tx(True) as (db,d):
            if d["blocked"] or d["committed"] or d["phase"]!="F2" or not all("F2:"+r in d["records"] for r in _NODES):_err("cutover_not_ready")
            if d["challenge"] is None or self.clock()>=d["challenge_deadline"]:
                d["challenge"]=str(uuid4());d["challenge_deadline"]=int(self.clock())+90
                for role in _NODES:d["records"].pop("F3_CHECK:"+role,None)
                self._save(db,d)
            return d["challenge"]
    def commit(self,*,approval):
        if approval!=self.spec.approval:_err("cutover_approval_required")
        with self._tx(True) as (db,d):
            if d["blocked"] or d["phase"] not in ("F2","F3") or not all("F3_CHECK:"+r in d["records"] for r in _NODES):_err("cutover_not_ready")
            if not d["committed"]:
                if self.clock()>=d["challenge_deadline"]:_err("cutover_challenge_expired")
                d["committed"]=True;d["phase"]="F3";self._save(db,d)
            # Token becomes available only after context manager commits both
            # coordinator floor and authority transaction.
            return {r:self._token(r,d) for r in _NODES}
    def admit_new(self,store,witness,role,token):
        """Synthetic new-slot admission. A future real host still needs its own
        explicit authorization, inspection-marker policy and independently bound
        external witness. Never use this API to start an old or production slot.
        """
        if (not isinstance(store,ComponentStore) or not isinstance(witness,ComponentExternalWitness) or role not in _NODES or store.node!=role or store.pair!=self.spec.pair):_err("cutover_target_identity")
        error=None
        with store._lock,self._tx(True) as (db,d):
            if d["blocked"] or not d["committed"] or token!=self._token(role,d):_err("cutover_activation_required")
            try:
                base=d["started"].get(role)
                actual=target_observation(store,conversion=base is None)
                if base is None:
                    if actual!=d["records"]["F2:"+role]["target"]:_err("cutover_unapproved_write_before_activation")
                else:
                    if any(actual[k]<base[k] for k in ("head","received","revision")):_err("cutover_new_rollback")
                    if (actual["head"],actual["received"])==(base["head"],base["received"]) and actual["manifest"]!=base["manifest"]:_err("cutover_new_content_changed")
                witness.assess(store,advance=True)
                if base!=actual:d["started"][role]=actual;self._save(db,d)
            except Exception:
                self._stop(db,d,"new_slot_unproven");error="cutover_forward_repair_required"
            result=self._public(d)
        if error:_err(error)
        return result
