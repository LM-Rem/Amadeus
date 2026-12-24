"""Candidate-only postcommit extraction and source-bound approval projection.

Trusted host calls these APIs; never expose review/receipt or source refs as model tools.
Local rules run without model calls. Optional attached JSON is NOT an authorization.
No new raw-text archive: all claim components contain exact source pointers only.
"""
from dataclasses import dataclass
from hashlib import sha256
import json
import re
from uuid import UUID, uuid4, uuid5

from .web_lifetime_cognition import LifetimeCognition, _AUTO, _SINGLE, _valid, _body, _version
from .web_memory_agent import _permit
from .web_memory_component_store import ComponentStore, Ref
from .web_store import _uuid

_ROLES={"fact":"user","preference":"user","interest":"user","experience":"user",
        "assistant_view":"assistant","assistant_commitment":"assistant"}
_PRIVATE=re.compile(r"密码|口令|密钥|私钥|令牌|身份证|银行卡|信用卡|家庭住址|家庭地址|手机号|病历|诊断|医疗|银行卡|password|secret|api.?key|token|身份证号",re.I)
_QUOTED=re.compile(r"引用|例子|举例|假设|虚构|模拟|角色扮演|有人说|你说|他说|她说|转述|复述|据说|听说|不确定|猜测|可能|或许|如果|例如|[“”「」『』`\"]")
_TEMP=re.compile(r"这次|这回|今天|暂时|临时|明天|当前任务|仅此|现在帮我|先帮我|请帮我|这条")
_FACT=re.compile(r"(?:我叫(?P<name>[\w·-]{1,20})|我的(?P<label>[^，。；！？:：]{1,20})(?:是|叫)(?P<value>[^，。；！？]{1,60}))")
_LIKES=re.compile(r"我(?:一直|平时|长期|一向|通常|向来)(?:都)?(?:喜欢|爱好|偏爱)(?P<topic>[^，。；！？]{1,40})")
_EXPERIENCE=re.compile(r"(?:我们|咱们)(?:曾经|已经|之前)?(?:一起)?(?:完成了|度过了|参观了|经历了|看完了|制作了|去过)[^，。；！？]{2,80}")
_CORRECTION=re.compile(r"(?:我不再(?:喜欢|爱好|偏爱)|我现在不(?:喜欢|爱好|偏爱))(?P<topic>[^，。；！？]{1,40})")
_NEGATE=re.compile(r"不是|并非|没说|不代表|不一定|别以为|没有|我不|不再")
_MAX_CLAIMS=2048
_CATEGORIES=set(_ROLES)|{"correction"}

def _err(code):raise ValueError(code)

def _hash(s):return sha256(s.encode("utf8")).hexdigest()

def _json(x):return json.dumps(x,ensure_ascii=True,sort_keys=True,separators=(",",":"))

def _plain(q):return q.strip().rstrip("。！!").strip()

def _semantic(category,q):
    q=_plain(q)
    match=_LIKES.fullmatch(q)
    if category in ("interest","preference") and match:return "like:"+match["topic"],"yes"
    match=_CORRECTION.fullmatch(q)
    if category=="correction" and match:return "like:"+match["topic"],"no"
    match=_FACT.fullmatch(q)
    if category=="fact" and match:
        if match["name"]:return "fact:name",match["name"]
        return "fact:"+match["label"],match["value"]
    return category+":"+q,q

def _unique_pairs(pairs):
    result={}
    for k,v in pairs:
        if k in result:_err("duplicate_cognition_json_field")
        result[k]=v
    return result

def _model_doc(raw):
    if raw is None:return {}
    if type(raw) is not str or len(raw)>1500:_err("invalid_cognition_extract_json")
    try:obj=json.loads(raw,object_pairs_hook=_unique_pairs,parse_constant=lambda x:_err("invalid_cognition_extract_json"))
    except (ValueError,TypeError,RecursionError) as exc:raise ValueError("invalid_cognition_extract_json") from exc
    if type(obj) is not dict or not set(obj)<=set(("user","assistant")):_err("invalid_cognition_extract_fields")
    for role,p in obj.items():
        if (type(p) is not dict or set(p)!={"category","quote"} or type(p["category"]) is not str
                or _ROLES.get(p["category"])!=role or type(p["quote"]) is not str
                or not 0<len(p["quote"])<=160 or not p["quote"].isprintable()):_err("invalid_cognition_extract_proposal")
    return obj

def _utterance(text,role):
    # Use the actual submitted original line, not a fresh generated paraphrase.
    # Bilingual answers can have repeated lines: don't guess which translation.
    if role=="assistant":
        if text.count("｜")!=1 or "\n" in text:return None
        text=text.split("｜",1)[1]
    text=text.strip()
    return text if 2<=len(text)<=160 and text.isprintable() else None

@dataclass(frozen=True,repr=False)
class Candidate:
    category:str
    quote:str
    start:int
    count:int
    fingerprint:str

def _candidate(category,text,role,chosen=None):
    q=_utterance(text,role)
    if q is None or _PRIVATE.search(text) or _QUOTED.search(text) or "？" in q or "?" in q:return None
    if chosen is not None and q!=chosen:return None
    p=_plain(q)
    if category=="correction":
        if role!="user" or not _CORRECTION.fullmatch(p):return None
    elif _ROLES.get(category)!=role:return None
    elif category in ("preference","interest"):
        if _SINGLE.search(q) or _NEGATE.search(q) or not _LIKES.fullmatch(p):return None
    elif category=="fact":
        if _TEMP.search(q) or _NEGATE.search(q) or not _FACT.fullmatch(p):return None
    elif category=="experience":
        if _NEGATE.search(q) or not _EXPERIENCE.fullmatch(p):return None
    else:
        if not _valid(category,q,q):return None
        if category=="assistant_commitment" and re.search(r"我会不会|我会考虑|我会想想|我会试试|我会努力|我会尽量|希望|不保证",q):return None
    # Actual occurrence must be unique within original source (including both languages).
    if text.count(q)!=1:return None
    return Candidate(category,q,text.index(q),len(q),_hash(q))

def extract_candidates(user,assistant,model_proposals=None):
    """One candidate per actual speaker. Unsupported model hypotheses are dropped.
    Conservative rules deliberately accept fewer forms than a recall search.
    """
    plan=_model_doc(model_proposals)
    out={}
    for role,text in (("user",user),("assistant",assistant)):
        if type(text) is not str:_err("invalid_cognition_utterance")
        if role in plan:
            p=plan[role];cand=_candidate(p["category"],text,role,p["quote"])
            if cand:out[role]=cand
            continue
        categories=("correction","preference","fact","experience") if role=="user" else ("assistant_commitment","assistant_view")
        for category in categories:
            cand=_candidate(category,text,role)
            if cand:out[role]=cand;break
    return out

def _auto(cand,enabled):
    return (enabled is True and cand.category in ("preference","interest")
            and bool(_AUTO.fullmatch(cand.quote)))

class CognitionProjection:
    """Old #214 companion, ordinary postcommit only. No schema change.
    Recognized correction returned as a review hint (never upgrades into a fact).
    """
    def __init__(self,life):
        if not isinstance(life,LifetimeCognition):_err("lifetime_cognition_required")
        self.life=life

    def after_commit(self,op,*,stream,allowed,private=False,model_proposals=None,auto_enabled=False):
        _permit(allowed,private)
        op=_uuid(op,"invalid_cognition_op")
        if stream not in ("web","pc","qq") or type(auto_enabled) is not bool:_err("invalid_cognition_extract_scope")
        with self.life.pair.lock:
            def read(d,m,s,mem,now):
                u=_body(d,op,"user",mem);a=_body(d,op,"assistant",mem)
                if not u or not a or not s.execute(
                    "SELECT 1 FROM channel WHERE op=? AND node=? AND modified=? AND counter=? AND channel=?",
                    (op,*_version(u[1]),stream)).fetchone():_err("cognition_channel_not_proven")
                # #214 projection is normalized bilingual zh. Recover raw answer for exact offset selection.
                raw=json.loads(u[1]["body"])["answer"]
                known=[]
                for row in s.execute("SELECT * FROM item WHERE state IN ('pending','approved','rejected','superseded')"):
                    v=self.life._live(d,s,row,mem)
                    if v:known.append(v)
                return extract_candidates(u[0],raw,model_proposals),known
            found,known=self.life._run(read,allowed,private)
            results=[]
            for role,cand in found.items():
                key,value=_semantic(cand.category,cand.quote)
                matches=[v for v in known if v["role"]==role and _semantic(v["category"],v["quote"])[0]==key]
                if cand.category=="correction":
                    results.append({"role":role,"state":"correction_requires_owner","source":op,
                                    "targets":[v["id"] for v in matches if v["state"]=="approved"]})
                elif any(_semantic(v["category"],v["quote"])[1]==value for v in matches):
                    results.append({"role":role,"state":"duplicate"})
                else:
                    try:
                        res=self.life.propose(op,{"category":cand.category,"quote":cand.quote},
                                  role=role,allowed=allowed,private=private,require_channel=stream,
                                  auto_enabled=_auto(cand,auto_enabled) and not matches)
                    except ValueError as exc:
                        if str(exc)!="cognition_source_already_curated":raise
                        res={"state":"duplicate"}
                    results.append({"role":role,**res})
            return tuple(results)


class ComponentCognition:
    """#217 durable source, proposal and review are exact components.
    Pending claims, receipts and correction suggestions never serve as generation grants.
    Native withdrawal invalidates every dependent source (including future sync).
    """
    def __init__(self,store):
        if not isinstance(store,ComponentStore):_err("component_store_required")
        self.store=store
    def _id(self,*parts):
        return str(uuid5(UUID(self.store.pair),_json(parts)))
    def _refs(self):
        # Bounded catalog. A truncated catalog must not silently auto-approve duplicates.
        rev=None;after="";out=[]
        while True:
            rev,page,nxt=self.store.references("claim",mode="normal",after=after,limit=64,revision=rev)
            out.extend(page)
            if len(out)>_MAX_CLAIMS:_err("cognition_catalog_capacity")
            if not nxt:return tuple(out)
            after=nxt
    def _get(self,ref):
        if type(ref) is not Ref or ref.kind!="claim":_err("review_claim_required")
        c=self.store.describe(ref,mode="normal")
        try:
            obj=json.loads(c.text,object_pairs_hook=_unique_pairs)
        except (TypeError,ValueError,RecursionError):_err("not_cognition_component")
        if type(obj) is not dict or obj.get("schema")!="amadeus-cognition1":_err("not_cognition_component")
        return obj,c.parents
    def _proposal(self,ref):
        obj,parents=self._get(ref)
        if (set(obj)!={"schema","stage","source","category","channel","offset","length","quote_hash"}
                or obj["stage"]!="proposal" or type(obj["category"]) is not str
                or obj["category"] not in _CATEGORIES or obj["channel"] not in ("web","pc","qq","unknown")
                or type(obj["offset"]) is not int or type(obj["length"]) is not int):_err("invalid_cognition_component")
        src=Ref.from_wire(obj["source"])
        if parents!=(src,) or ref.origin!=src.origin or src.kind not in ("user","assistant"):_err("invalid_cognition_source")
        text=self.store.read(src,mode="normal")
        cand=_candidate(obj["category"],text,src.kind)
        if (cand is None or (cand.start,cand.count,cand.fingerprint)!=(obj["offset"],obj["length"],obj["quote_hash"])
            or ref.operation!=self._id("proposal",src.wire(),cand.category,cand.fingerprint)):_err("invalid_cognition_source")
        return cand,src,obj["channel"]
    def _grant(self,ref):
        obj,parents=self._get(ref)
        if (set(obj)!={"schema","stage","proposal","method"} or obj["stage"]!="grant"
                or obj["method"] not in ("owner","narrow_rule")):_err("approval_grant_required")
        prop=Ref.from_wire(obj["proposal"])
        cand,src,ch=self._proposal(prop)
        if (set(parents)!={prop,src} or prop==src or cand.category=="correction"
                or ref.operation!=self._id("grant",prop.wire())
                or obj["method"]=="narrow_rule" and (not _auto(cand,True) or ref.origin!=src.origin)):
            _err("invalid_cognition_grant")
        return cand,src,ch,prop
    def _catalog(self):
        for r in self._refs():
            try:
                body,_=self._get(r)
                if body.get("stage")=="proposal":
                    cand,src,ch=self._proposal(r)
                    yield "proposal",r,cand,src
                elif body.get("stage")=="grant":
                    cand,src,ch,prop=self._grant(r)
                    yield "grant",r,cand,src
            except ValueError as exc:
                # Other claim types are not this protocol, and malformed protocol
                # claims can never become evidence through this view.
                if str(exc) not in ("not_cognition_component","invalid_cognition_component","invalid_cognition_source",
                                     "approval_grant_required","invalid_cognition_grant","review_claim_required",
                                     "invalid_component_ref","invalid_component_kind","invalid_component_uuid",
                                     "invalid_component_digest","invalid_component_node"):raise

    def approved_refs(self,*,allowed,private=False):
        """Canonical eligible grants. Equivalent assertions never multiply context.
        Known conflicting values are all withheld until the owner resolves them.
        """
        _permit(allowed,private)
        with self.store._lock:
            grouped={}
            for stage,r,c,src in self._catalog():
                if stage!="grant":continue
                key,value=_semantic(c.category,c.quote)
                grouped.setdefault((src.kind,key),{}).setdefault(value,[]).append(r)
            _permit(allowed,private)
            return tuple(sorted(min(next(iter(values.values()))) for values in grouped.values() if len(values)==1))

    def inspect_proposal(self,prop,*,allowed,private=False):
        """Owner inspection only; this is not a generation grant."""
        _permit(allowed,private)
        with self.store._lock:
            c,src,ch=self._proposal(prop)
            key,value=_semantic(c.category,c.quote)
            conflicts=[]
            for stage,r,other,other_src in self._catalog():
                if stage!="grant" or src.kind!=other_src.kind:continue
                k,v=_semantic(other.category,other.quote)
                if k==key and v!=value:conflicts.append(r)
            _permit(allowed,private)
            return {"proposal":prop,"source":src,"role":src.kind,"quote":c.quote,"category":c.category,
                    "origin_channel":ch,"conflicts":tuple(sorted(conflicts))}

    def _append(self,op,obj,parents,allowed,private):
        body={"schema":"amadeus-cognition1",**obj}
        ctx=self.store.freeze(tuple(sorted(parents)),mode="normal")
        _permit(allowed,private)
        return self.store.append_derived("claim",op,_json(body),context=ctx,mode="normal")

    def after_commit(self,user_ref,assistant_ref,*,stream,allowed,private=False,model_proposals=None,auto_enabled=False):
        """Called only AFTER a genuine committed local turn. Channel is supplied by the
        authenticated host, not the model; old turns cannot be used to backfill it.
        Auxiliary exceptions after native commit do NOT justify generating again.
        """
        _permit(allowed,private)
        if (type(user_ref) is not Ref or type(assistant_ref) is not Ref or user_ref.kind!="user"
                or assistant_ref.kind!="assistant" or user_ref.operation!=assistant_ref.operation
                or user_ref.origin!=self.store.node or assistant_ref.origin!=self.store.node
                or stream not in ("web","pc","qq") or type(auto_enabled) is not bool):_err("invalid_cognition_commit")
        with self.store._lock:
            # A trusted caller's claim of a fresh channel is accepted only for last
            # actual native two-component turn, or exact idempotent re-read below.
            u=self.store.describe(user_ref,mode="normal");a=self.store.describe(assistant_ref,mode="normal")
            if user_ref not in a.parents or u.parents:_err("invalid_cognition_commit")
            found=extract_candidates(u.text,a.text,model_proposals)
            if not found:return ()
            items=list(self._catalog())
            with self.store._tx() as (db,meta):
                native=db.execute("SELECT wire FROM events WHERE node=? AND seq IN (?,?) ORDER BY seq",
                                  (self.store.node,meta["head"]-1,meta["head"])).fetchall()
                latest=[json.loads(x[0]).get("component") for x in native]==[user_ref.wire(),assistant_ref.wire()]
            if not latest:
                # Idempotent body-free summary; never grant additional extraction from older turn.
                replay=[r for stage,r,c,s in items if stage=="proposal" and s in (user_ref,assistant_ref)]
                if replay:return tuple({"state":"duplicate","proposal":r} for r in replay)
                _err("cognition_postcommit_not_current")
            results=[]
            for role,cand in found.items():
                src=user_ref if role=="user" else assistant_ref
                key,value=_semantic(cand.category,cand.quote)
                related=[(stage,r,c,s) for stage,r,c,s in items if s.kind==role and _semantic(c.category,c.quote)[0]==key]
                if any(_semantic(c.category,c.quote)[1]==value for _,r,c,s in related):
                    results.append({"state":"duplicate","role":role});continue
                if cand.category=="correction" and not any(stage=="grant" for stage,r,c,s in related):
                    results.append({"state":"unsupported_correction","role":role});continue
                prop=self._append(self._id("proposal",src.wire(),cand.category,cand.fingerprint),
                    {"stage":"proposal","source":src.wire(),"category":cand.category,"offset":cand.start,
                     "length":cand.count,"quote_hash":cand.fingerprint,"channel":stream},
                    (src,),allowed,private)
                record={"state":"pending","role":role,"proposal":prop}
                items.append(("proposal",prop,cand,src))
                if _auto(cand,auto_enabled) and not related:
                    grant=self._approve(prop,"narrow_rule",allowed,private)
                    record.update(state="approved",grant=grant)
                    items.append(("grant",grant,cand,src))
                elif cand.category=="correction" or related:
                    record["state"]="review_conflict"
                results.append(record)
            return tuple(results)
    def _approve(self,prop,method,allowed,private):
        cand,src,_=self._proposal(prop)
        if cand.category=="correction":_err("correction_requires_owner_withdrawal")
        key,value=_semantic(cand.category,cand.quote)
        for stage,r,c,s in self._catalog():
            if stage!="grant" or s.kind!=src.kind:continue
            if _semantic(c.category,c.quote)[0]!=key:continue
            if _semantic(c.category,c.quote)[1]!=value:_err("cognition_conflicting_grant")
            _err("cognition_duplicate_grant")
        return self._append(self._id("grant",prop.wire()),{"stage":"grant","proposal":prop.wire(),"method":method},
                            (prop,src),allowed,private)
    def review(self,prop,*,decision,allowed,private=False):
        """Explicit authenticated owner operation; separate from model proposals."""
        _permit(allowed,private)
        with self.store._lock:
            self._proposal(prop)
            if decision=="approve":return self._approve(prop,"owner",allowed,private)
            if decision!="reject":_err("invalid_cognition_review")
            _permit(allowed,private)
            # Reject proposal invalidates all grants derived from it.
            self.store.withdraw(str(uuid4()),"claim",prop.operation,mode="normal")
            return None
    def revoke_grant(self,grant,*,allowed,private=False):
        _permit(allowed,private)
        with self.store._lock:
            self._grant(grant)
            _permit(allowed,private)
            self.store.withdraw(str(uuid4()),"claim",grant.operation,mode="normal")
    def apply_correction(self,correction,grant,*,allowed,private=False):
        """Owner has reviewed the exact negative correction and explicitly chosen
        an old grant to retire. No fabricated positive replacement or auto correction.
        """
        _permit(allowed,private)
        with self.store._lock:
            c,cs,_=self._proposal(correction);old,os,_,_=self._grant(grant)
            if (c.category!="correction" or cs.kind!="user" or os.kind!="user"
                    or _semantic(c.category,c.quote)==_semantic(old.category,old.quote)
                    or _semantic(c.category,c.quote)[0]!=_semantic(old.category,old.quote)[0]):
                _err("invalid_cognition_correction")
            self.revoke_grant(grant,allowed=allowed,private=private)
            self.review(correction,decision="reject",allowed=allowed,private=private)
    def project_approved(self,grant,*,allowed,private=False):
        _permit(allowed,private)
        with self.store._lock:
            cand,src,channel,prop=self._grant(grant)
            # Concurrent contradictory grants do not gain certainty by sync order.
            key,value=_semantic(cand.category,cand.quote)
            for stage,r,c,s in self._catalog():
                if stage=="grant" and r!=grant and s.kind==src.kind:
                    k,v=_semantic(c.category,c.quote)
                    if k==key and v!=value:_err("cognition_conflicting_grant")
            delivery,dref=self._delivery(src) if src.kind=="assistant" else ("not_applicable",None)
            execution,eref=self._execution(grant,cand) if cand.category=="assistant_commitment" else ("not_applicable",None)
            _permit(allowed,private)
            return {"quote":cand.quote,"role":src.kind,"category":cand.category,"origin_channel":channel,
                    "source":src,"grant":grant,"status":"approved","expression":"user_assertion" if src.kind=="user" else "assistant_generated",
                    "delivery":delivery,"execution":execution,
                    "dependencies":(src,grant),"status_dependencies":tuple(x for x in (dref,eref) if x is not None)}
    def record_delivery(self,assistant,*,receipt,allowed,private=False):
        """Explicit transport/player acknowledgement from trusted host. Sent != human heard."""
        _permit(allowed,private)
        if type(assistant) is not Ref or assistant.kind!="assistant" or assistant.origin!=self.store.node or receipt not in ("delivered","playback_completed"):_err("invalid_cognition_delivery")
        with self.store._lock:
            self.store.read(assistant,mode="normal")
            op=self._id("delivery",assistant.wire(),receipt)
            for r in self._refs():
                if r.operation==op:return r
            return self._append(op,{"stage":"delivery","source":assistant.wire(),"receipt":receipt},(assistant,),allowed,private)
    def _delivery(self,assistant):
        result=("unproven",None)
        for r in self._refs():
            try:
                o,p=self._get(r);status=o.get("receipt")
                if (o.get("stage")=="delivery" and set(o)=={"schema","stage","source","receipt"}
                        and o["source"]==assistant.wire() and p==(assistant,) and r.origin==assistant.origin
                        and status in ("delivered","playback_completed")
                        and r.operation==self._id("delivery",assistant.wire(),status)):
                    if status=="playback_completed":return status,r
                    result=status,r
            except ValueError as exc:
                if str(exc)!="not_cognition_component":raise
        return result
    def confirm_completed(self,grant,proof,*,allowed,private=False):
        """Owner verifies completion against new real user-authored text. This is
        evidence of user-confirmed completion, not a tool execution receipt."""
        _permit(allowed,private)
        with self.store._lock:
            c,src,_,_=self._grant(grant)
            if c.category!="assistant_commitment" or type(proof) is not Ref or proof.kind!="user" or proof.operation==src.operation:
                _err("invalid_cognition_completion")
            text=self.store.read(proof,mode="normal")
            if text!="我确认已完成："+c.quote:_err("invalid_cognition_completion")
            op=self._id("completion",grant.wire(),proof.wire())
            for r in self._refs():
                if r.operation==op:return r
            return self._append(op,{"stage":"completion","grant":grant.wire(),"proof":proof.wire()},
                                (grant,proof),allowed,private)
    def _execution(self,grant,cand):
        for r in self._refs():
            try:
                o,p=self._get(r)
                if (set(o)!={"schema","stage","grant","proof"} or o["stage"]!="completion"
                        or o["grant"]!=grant.wire()):continue
                proof=Ref.from_wire(o["proof"])
                if (proof.kind=="user" and set(p)=={proof,grant}
                        and self.store.read(proof,mode="normal")=="我确认已完成："+cand.quote
                        and r.operation==self._id("completion",grant.wire(),proof.wire())):return "owner_confirmed_completed",r
            except ValueError as exc:
                if str(exc) not in ("not_cognition_component","invalid_component_ref","invalid_component_uuid","invalid_component_kind","invalid_component_node","invalid_component_digest"):raise
        return "unproven",None
