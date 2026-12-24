"""s5 QQ-source candidate and guarded preview/dispatch adapter.

No connection, timer, quota creation, provider, or automatic enable. The host
must supply the already bound outbox and trusted permission/transport callback.
"""
from dataclasses import dataclass
from datetime import date,datetime,timedelta,timezone
from hashlib import sha256
import json
import re
import time
from uuid import UUID,uuid4,uuid5
from .web_memory_component_store import ComponentStore,Ref
from .web_component_capacity_gate import ComponentCapacityGate,ComponentCapacityBlocked,BLOCKED
from .web_memory_source_graph import MAX_DIRECT
from .web_component_lifetime import ComponentLifetime
from .web_memory_window import TokenBudget
from .web_memory_agent import _permit
from .web_lifetime_cognition import _terms,_GENERIC,_match
from .qq_proactive import Candidate,Policy,QQProactiveOutbox
from .qq_proactive_daily import _declaration
from .qq_transport import QQReceipt

_SCHEMA="amadeus-s5-qq-followup1"
_MODE="normal"
_MAX=2048
_TOKEN=re.compile(r"[0-9a-f]{64}\Z")
_DAY=re.compile(r"\d{4}-\d{2}-\d{2}\Z")

def _err(c):raise ValueError(c)
def _json(o):return json.dumps(o,ensure_ascii=True,sort_keys=True,separators=(",",":"))
def _hash(*parts):return sha256(_json(parts).encode("ascii")).hexdigest()
def _safe(q,n=96):
    return type(q) is str and 2<=len(q)<=n and q.strip()==q and q.isprintable() and not any(x in q for x in "@<>[]") and "://" not in q and "www." not in q.lower()
def _date(q):
    if type(q) is not str or not _DAY.fullmatch(q):_err("invalid_followup_date")
    try:return date.fromisoformat(q)
    except ValueError:_err("invalid_followup_date")
def agenda_body(title,due,*,followup):
    """Explicit typed candidate agenda contract. Freeform legacy text is never interpreted."""
    if not _safe(title) or followup not in ("active","paused","closed"):_err("invalid_followup_agenda")
    day=_date(due)
    return _json({"schema":"amadeus-qq-agenda1","title":title,"date":day.isoformat(),"followup":followup})
def _agenda(c):
    try:o=json.loads(c.text)
    except (TypeError,ValueError,RecursionError):return None
    if type(o) is not dict or set(o)!={"schema","title","date","followup"} or o["schema"]!="amadeus-qq-agenda1":return None
    try:
        if agenda_body(o["title"],o["date"],followup=o["followup"])!=c.text:return None
    except ValueError:return None
    return o

@dataclass(frozen=True,repr=False)
class Evidence:
    candidate:Candidate
    refs:tuple[Ref,...]

class ComponentQQSources:
    """Trusted host only, default disabled. One designated QQ-authority writer.
    Remote nodes can preview synced eligible evidence but cannot manufacture a
    new explicit follow-up declaration. No historical raw-message scan/guessing.
    """
    def __init__(self,store,*,clock=time.time,policy=Policy(),enabled=False,memory_enabled=False,
                 allowed=False,private=False,authority_node="cloud",agenda_allowed=None):
        if (not isinstance(store,ComponentStore) or not isinstance(policy,Policy) or type(enabled) is not bool
            or type(memory_enabled) is not bool or authority_node not in ("cloud","pc")
            or agenda_allowed is not None and not callable(agenda_allowed)):_err("invalid_qq_source_scope")
        self.store=store;self.clock=clock;self.policy=policy;self.enabled=enabled;self.memory_enabled=memory_enabled
        self.allowed=allowed;self.private=private;self.authority=authority_node;self.agenda_allowed=agenda_allowed
        self.life=ComponentLifetime(store,clock_ms=lambda:int(self.clock()*1000))
        self.capacity=ComponentCapacityGate(store)
    def _permit(self):
        if not self.enabled:_err("component_qq_disabled")
        _permit(self.allowed,self.private)
    def _now(self):return int(self.clock())
    def _time(self):
        now=self._now();tz=timezone(timedelta(minutes=self.policy.utc_offset_minutes))
        local=datetime.fromtimestamp(now,tz)
        midnight=local.replace(hour=0,minute=0,second=0,microsecond=0)
        return now,tz,local.date(),int((midnight+timedelta(days=1)).timestamp())
    def _id(self,*p):return str(uuid5(UUID(self.store.pair),_json(p)))
    def _refs(self,kind):
        out=[];revision=None;cursor=""
        while True:
            revision,page,nxt=self.store.references(kind,mode=_MODE,after=cursor,limit=128,revision=revision)
            out.extend(page)
            if len(out)>_MAX:_err("component_qq_source_capacity")
            if not nxt:return tuple(out)
            cursor=nxt
    def _claims(self,stage):
        # JSON metadata only; native describe and actual source validation below.
        with self.store._tx() as (db,_):
            rows=db.execute("""SELECT c.key FROM components c JOIN refs r ON r.key=c.key JOIN events e ON e.id=c.event
                  WHERE c.kind='claim' AND r.state='eligible' AND c.held=0 AND
                    (CASE WHEN json_valid(e.body) THEN json_extract(e.body,'$.schema') END)=? AND
                    (CASE WHEN json_valid(e.body) THEN json_extract(e.body,'$.stage') END)=?
                  ORDER BY c.recorded_ms DESC,c.origin DESC,c.seq DESC LIMIT ?""",(_SCHEMA,stage,_MAX+1)).fetchall()
        if len(rows)>_MAX:_err("component_qq_source_capacity")
        return tuple(Ref(*r[0].split("|")) for r in rows)
    def _append(self,op,obj,refs):
        body=_json({"schema":_SCHEMA,**obj})
        self._permit();ctx=self.store.freeze(tuple(sorted(set(refs))),mode=_MODE)
        self._permit()
        return self.store.append_derived("claim",op,body,context=ctx,mode=_MODE)
    def _decl(self,ref):
        c=self.store.describe(ref,mode=_MODE)
        try:o=json.loads(c.text)
        except (ValueError,TypeError):_err("invalid_followup_claim")
        if (type(o) is not dict or set(o)!={"schema","stage","source","label"} or o["schema"]!=_SCHEMA or o["stage"]!="declaration"
            or ref.kind!="claim" or ref.origin!=self.authority):_err("invalid_followup_claim")
        u=Ref.from_wire(o["source"])
        if u.kind!="user" or u.origin!=self.authority or c.parents!=(u,) or ref.operation!=self._id("declaration",u.wire()):_err("invalid_followup_claim")
        source=self.store.describe(u,mode=_MODE);parsed=_declaration(source.text)
        if parsed is None or parsed[1] is None or o["label"]!=_hash(self.store.pair,parsed[0]):_err("invalid_followup_claim")
        return parsed[1],o["label"],u,source.recorded_ms
    def record_followup(self,user,*,committed_answer):
        """Trusted ordinary postcommit owner command, not automatic inference.
        Existing exact-label authorization is revoked before replacement/cancel.
        Only the configured single writer may register commands, not late replay.
        """
        self._permit()
        if not self.memory_enabled or self.store.node!=self.authority:_err("component_qq_followup_disabled")
        if (type(user) is not Ref or type(committed_answer) is not Ref or user.kind!="user" or committed_answer.kind!="assistant"
             or user.origin!=self.authority or committed_answer.origin!=self.authority or user.operation!=committed_answer.operation):_err("invalid_followup_command")
        with self.store._lock:
            c=self.store.describe(user,mode=_MODE);a=self.store.describe(committed_answer,mode=_MODE)
            if c.parents or user not in a.parents:_err("invalid_followup_command")
            parsed=_declaration(c.text)
            if parsed is None:return "not_declaration"
            with self.store._tx() as (db,_):
                rows=db.execute("SELECT key FROM components WHERE origin=? AND kind IN ('user','assistant','agenda') ORDER BY seq DESC LIMIT 2",(self.authority,)).fetchall()
                if [x[0] for x in rows]!=[committed_answer.key,user.key]:_err("stale_followup_command")
            label,details=parsed;key=_hash(self.store.pair,label)
            for old in self._claims("declaration"):
                d,k,u,t=self._decl(old)
                if k!=key:continue
                if u==user:return old
                self._permit();self.store.withdraw(str(uuid4()),"claim",old.operation,mode=_MODE)
            if details is None:return "cancelled"
            kind,due,note=details
            now,tz,_,_=self._time();created=datetime.fromtimestamp(c.recorded_ms/1000,tz).date()
            if not 0<=(due-created).days<=7 or c.recorded_ms>now*1000+999:return "ineligible"
            return self._append(self._id("declaration",user.wire()),{"stage":"declaration","source":user.wire(),"label":key},(user,))
    def _agendas(self,now,today,end):
        for ref in self._refs("agenda"):
            c=self.store.describe(ref,mode=_MODE);o=_agenda(c)
            if o is None or c.agenda is None or o["followup"]!="active" or o["date"]!=today.isoformat():continue
            # Native ledger has a deterministic visible winner. Concurrent same
            # epoch edits remain ambiguous for *proactive* use until owner writes
            # a higher epoch choice. Do not resolve competing dates by UUID sort.
            with self.store._tx() as (db,_):
                n=db.execute("SELECT count(*) FROM components WHERE subject=? AND epoch=?",
                             (c.agenda[0],c.agenda[1])).fetchone()[0]
                if n!=1:continue
            # Optional existing host pause/dismiss/owner admission rules.
            if self.agenda_allowed is not None and self.agenda_allowed(ref) is not True:continue
            key=_hash(self.store.pair,"agenda",c.agenda[0])
            v=Candidate("agenda",key,_hash(ref.wire()),end,"你今天有一项安排：「"+o["title"]+"」。需要我和你一起准备吗？")
            if v.eligible(now):yield Evidence(v,(ref,))
    def _declarations(self,now,today,end):
        if not self.memory_enabled:return
        found={}
        for r in self._claims("declaration"):
            (kind,due,note),label,u,t=self._decl(r)
            found.setdefault(label,[]).append((r,kind,due,note,u,t))
        for label,rows in found.items():
            # A competing explicit grant is ambiguous. No winner by sync order.
            if len(rows)!=1:continue
            r,kind,due,note,u,t=rows[0]
            if due!=today or t>now*1000+999:continue
            v=Candidate(kind,label,_hash(r.wire(),u.wire()),end,"你约好今天跟进这件事："+note)
            if v.eligible(now):yield Evidence(v,(u,r))
    def _commitments(self,now,query):
        if not self.memory_enabled:return
        for grant in self.life.cognition.approved_refs(allowed=self.allowed,private=self.private):
            v=self.life.cognition.project_approved(grant,allowed=self.allowed,private=self.private)
            if v["category"]!="assistant_commitment" or v["execution"]=="owner_confirmed_completed":continue
            # Policy is a separate explicit owner authority. No spontaneous follow-up
            # just because a role produced a promise or the person repeated it.
            p=self.life._policies(grant)
            if len(p)!=1:continue
            policy_ref,policy=p[0]
            if not policy["proactive"] or policy["importance"]!="important":continue
            issued=self.store.describe(policy_ref,mode=_MODE).recorded_ms//1000;end=issued+7*86400
            if now<issued or now>=end:continue
            q=query if query is not None else _terms(v["quote"])[:70]
            result=self.life.select(q,purpose="proactive",budget=TokenBudget(),available_tokens=700,max_groups=8,
                                    allowed=self.allowed,private=self.private,proactive_allowed=True)
            hit=next((g for g in result["groups"] if g.get("grant")==grant),None)
            if hit is None:continue
            if not _safe(v["quote"],160):continue
            # The selection must be rechecked, but a new passive confirmation does
            # not create a second notification version or extend this owner's TTL.
            key=_hash(self.store.pair,"commitment",grant.wire())
            rev=_hash(grant.wire(),v["source"].wire(),policy_ref.wire())
            c=Candidate("commitment",key,rev,end,"之前记录里我说过：「"+v["quote"]+"」还没有完成确认，需要继续跟进吗？")
            if c.eligible(now):yield Evidence(c,hit["refs"])
    def _evidence(self,query=None):
        self._permit()
        if query is not None and (type(query) is not str or len(query)>100 or query and not query.isprintable()):_err("invalid_followup_query")
        if query is not None and (not _terms(query) or _terms(query) in _GENERIC):return ()
        with self.store._lock:
            now,tz,today,end=self._time()
            rows=[*self._agendas(now,today,end),*self._declarations(now,today,end),*self._commitments(now,query)]
            if self._now()!=now:
                # Time can tick to next second/day while scanning; don't mix expiry.
                if self._time()[2]!=today:return ()
            self._permit()
            if query is not None:rows=[x for x in rows if _match(query,x.candidate.text)]
            return tuple(sorted(rows,key=lambda x:(x.candidate.expires_at,x.candidate.kind,x.candidate.source_id)))
    def candidates(self):
        try:return [x.candidate for x in self._evidence()[:24]]
        except ValueError as e:
            if str(e) in ("component_qq_disabled","memory_agent_disabled"):return []
            raise
    def preview(self,query=None):
        """Body-only preview with an exact evidence count; no outbox mutation."""
        try:return tuple({"kind":x.candidate.kind,"text":x.candidate.text,"sources":len(x.refs),"expires":x.candidate.expires_at}
                         for x in self._evidence(query)[:24])
        except ValueError as e:
            if str(e) in ("component_qq_disabled","memory_agent_disabled"):return ()
            raise
    def evidence(self,kind,source_id):
        if type(source_id) is not str or not _TOKEN.fullmatch(source_id):return None
        try:return next((x for x in self._evidence() if (x.candidate.kind,x.candidate.source_id)==(kind,source_id)),None)
        except ValueError as e:
            if str(e) in ("component_qq_disabled","memory_agent_disabled"):return None
            raise
    def resolve(self,kind,source_id):
        e=self.evidence(kind,source_id);return e.candidate if e is not None else None
    def _receipt(self,result):
        return (type(result) is QQReceipt and result.ok is True and result.status=="sent"
                and type(result.message_id) is str and 0<len(result.message_id.strip())<=512 and result.message_id.isprintable())
    def record_accepted_reply(self,assistant,result,*,media="text"):
        """Actual trusted QQ platform acknowledgement, not evidence human saw/heard it."""
        self._permit()
        if media not in ("text","voice","image"):_err("invalid_qq_reply_media")
        if not self._receipt(result) or type(assistant) is not Ref or assistant.kind!="assistant" or assistant.origin!=self.authority or self.store.node!=self.authority:return None
        with self.store._lock:
            self.store.describe(assistant,mode=_MODE)
            op=self._id("accepted_reply",assistant.wire(),media,_hash(result.message_id))
            for r in self._claims("accepted_reply"):
                if r.operation==op:return r
            return self._append(op,{"stage":"accepted_reply","source":assistant.wire(),"media":media,"ack":_hash(result.message_id)},(assistant,))
    def _accepted(self,assistant):
        for r in self._claims("accepted_reply"):
            d=self.store.describe(r,mode=_MODE);o=json.loads(d.text)
            if (set(o)=={"schema","stage","source","ack","media"} and r.origin==self.authority and o["source"]==assistant.wire()
                and d.parents==(assistant,) and type(o["ack"]) is str and _TOKEN.fullmatch(o["ack"])
                and o["media"] in ("text","voice","image")
                and r.operation==self._id("accepted_reply",assistant.wire(),o["media"],o["ack"])):
                yield r,o["media"]
    def _heard_quote(self,assistant,proof,accepted):
        a=self.store.describe(assistant,mode=_MODE);p=self.store.describe(proof,mode=_MODE)
        if (proof.kind!="user" or proof.operation==assistant.operation or p.recorded_ms<=a.recorded_ms
            or p.recorded_ms<=self.store.describe(accepted,mode=_MODE).recorded_ms):return False
        if a.text.count("｜")!=1 or "\n" in a.text:return False
        q=a.text.split("｜",1)[1].strip()
        return bool(2<=len(q)<=160 and p.text=="我确认听到了这段语音："+q)
    def confirm_heard(self,assistant,proof):
        """Trusted owner review with another actual user message confirming a
        known accepted voice. This is owner-reported hearing, not device telemetry.
        """
        self._permit()
        if type(assistant) is not Ref or assistant.kind!="assistant" or type(proof) is not Ref or proof.kind!="user":_err("invalid_qq_hearing_proof")
        with self.store._lock:
            accepted=next((r for r,m in self._accepted(assistant) if m=="voice"),None)
            if accepted is None or not self._heard_quote(assistant,proof,accepted):_err("invalid_qq_hearing_proof")
            op=self._id("heard",assistant.wire(),proof.wire(),accepted.wire())
            for r in self._claims("heard"):
                if r.operation==op:return r
            return self._append(op,{"stage":"heard","source":assistant.wire(),"proof":proof.wire(),"ack":accepted.wire()},(assistant,proof,accepted))
    def reply_status(self,assistant):
        self._permit()
        if type(assistant) is not Ref or assistant.kind!="assistant":_err("invalid_qq_reply_source")
        with self.store._lock:
            self.store.describe(assistant,mode=_MODE)
            accepted=dict(self._accepted(assistant));voice={r for r,m in accepted.items() if m=="voice"}
            chosen=tuple(sorted(accepted))
            heard=None
            for r in self._claims("heard"):
                d=self.store.describe(r,mode=_MODE);o=json.loads(d.text)
                if set(o)!={"schema","stage","source","proof","ack"} or o["source"]!=assistant.wire():continue
                proof=Ref.from_wire(o["proof"]);ack=Ref.from_wire(o["ack"])
                if (ack in voice and set(d.parents)=={assistant,proof,ack}
                    and r.operation==self._id("heard",assistant.wire(),proof.wire(),ack.wire())
                    and self._heard_quote(assistant,proof,ack)):
                    heard=r,proof;break
            self._permit()
            return {"transport":"platform_accepted" if chosen else "unproven",
                    "heard":"owner_reported_heard" if heard else "unproven","execution":"unproven",
                    "media":tuple(sorted(set(accepted.values()))),"refs":(assistant,*chosen,*(heard or ()))}
    def commitment_status(self,grant):
        """Only owner-confirmed completion through the #219 real proof, not actual tool-success inference."""
        self._permit()
        p=self.life.cognition.project_approved(grant,allowed=self.allowed,private=self.private)
        if p["category"]!="assistant_commitment":_err("invalid_qq_commitment_source")
        return {"state":p["execution"],"refs":p["dependencies"]+p["status_dependencies"]}

class ComponentQQDispatch:
    """Reuses the exact existing owner outbox, policy and dedupe. No timer or
    automatic enable. Only the designated host may call with actual transport.
    """
    def __init__(self,sources,outbox):
        if (not isinstance(sources,ComponentQQSources) or not isinstance(outbox,QQProactiveOutbox)
            or outbox.policy!=sources.policy or outbox.clock is not sources.clock or sources.store.node!=sources.authority):
            _err("component_qq_existing_outbox_required")
        self.sources=sources;self.outbox=outbox
    def offer_current(self,owner):
        if owner!=self.outbox.owner_id:_err("not_bound_owner")
        self.sources._permit()
        return tuple(self.outbox.offer(owner,c) for c in self.sources.candidates())
    def dispatch(self,owner,*,permitted,transport,guard,decide=None):
        """Transport is trusted callback(owner,text,intent_id)->QQReceipt.
        guard() is the existing stable owner/channel permission gate (not a model hook).
        The final read+invocation linearizes under guard and native source lock.
        """
        if owner!=self.outbox.owner_id or not all(callable(f) for f in (permitted,transport,guard)):_err("invalid_qq_dispatch")
        current={};s=self.sources
        def base_permission(o):
            try:s._permit();return o==owner and permitted(o) is True
            except ValueError:return False
        def permission(o):
            if not base_permission(o):return False
            try:s.capacity.preflight(allowed=True,events=1,refs=1,edges=MAX_DIRECT)
            except ComponentCapacityBlocked:return False
            return True
        if base_permission(owner):
            try:s.capacity.preflight(allowed=True,events=1,refs=1,edges=MAX_DIRECT)
            except ComponentCapacityBlocked:return BLOCKED
        def resolve(kind,key):
            e=s.evidence(kind,key)
            if e is None:return None
            c=e.candidate
            intent=sha256("\0".join((owner,c.kind,c.source_id,c.revision)).encode("ascii")).hexdigest()
            current[intent]=e
            return c
        def send(o,text,intent):
            with guard():
                # Keep the legacy outbox→source lock ordering. Host guard also
                # serializes its setting/revoke operations through this boundary.
                if not base_permission(o) or not self.outbox.status(owner)["enabled"] or intent not in current:
                    _err("qq_revoked_before_transport")
                with s.store._lock:
                    old=current[intent];fresh=s.evidence(old.candidate.kind,old.candidate.source_id)
                    if fresh is None or fresh!=old or fresh.candidate.text!=text or not fresh.candidate.eligible(s._now()) or not base_permission(o):
                        _err("qq_stale_before_transport")
                    s.capacity.preflight(allowed=True,events=1,refs=1,edges=len(fresh.refs))
                    result=transport(o,text,intent)
                    if not s._receipt(result):_err("qq_receipt_uncertain")
                    # Platform accepted, not 'heard'. Receipt metadata optional;
                    # a post-send write failure must never cause another send.
                    try:
                        s._append(s._id("proactive_ack",intent),{"stage":"proactive_ack","intent":intent,"ack":_hash(result.message_id)},fresh.refs)
                    except Exception:pass
                    return result.message_id
        return self.outbox.dispatch(owner,resolve=resolve,permitted=permission,send=send,decide=decide)
    def attempt_status(self,owner,intent):
        """Body-free native outbox status; acceptance proof is never a listening receipt."""
        if owner!=self.outbox.owner_id or type(intent) is not str or not _TOKEN.fullmatch(intent):_err("invalid_qq_attempt")
        self.sources._permit()
        with self.outbox._tx() as db:
            row=db.execute("SELECT status FROM intents WHERE token=?",(intent,)).fetchone()
            state=row[0] if row else "unknown"
        return {"attempt":state,"transport":"platform_accepted" if state=="sent" else "unproven",
                "heard":"unproven","execution":"unproven"}
