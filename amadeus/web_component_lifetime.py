"""Source-bound lifetime controls for isolated #217/#219; no model or transport."""
from hashlib import sha256
import json
import re
from time import time_ns
from uuid import UUID,uuid4,uuid5
from .web_cognition_projection import ComponentCognition
from .web_memory_component_store import ComponentStore,Ref
from .web_memory_agent import _permit
from .web_memory_source_graph import MAX_DIRECT
from .web_memory_window import TokenBudget
from .web_lifetime_cognition import _LIFE,_FACTOR,_strength,_DAY,_GENERIC,_terms,_match
_MODE="normal"
_SCHEMA="amadeus-lifetime1"
_STREAMS=("web","pc","qq")
_CAP=2048
def _err(k):raise ValueError(k)
def _json(o):return json.dumps(o,ensure_ascii=True,sort_keys=True,separators=(",",":"))
def _hash(t):return sha256(t.encode("utf8")).hexdigest()
def _work(t):
    if len(t)>2000:return None
    m=[x.strip() for x in t.splitlines() if x.strip().isprintable() and 4<=len(x.strip())<=160 and re.match(r"^(?:决定|结论|待办|未决问题|下一步|当前进度)[:：].+",x.strip())]
    return m[0] if len(m)==1 and t.count(m[0])==1 else None

class ComponentLifetime:
    def __init__(self,store,*,clock_ms=None):
        if not isinstance(store,ComponentStore):_err("component_store_required")
        self.store=store;self.cognition=ComponentCognition(store)
        self.clock=clock_ms or (lambda:time_ns()//1_000_000)
    def _id(self,*p):return str(uuid5(UUID(self.store.pair),_json(p)))
    def _append(self,kind,op,o,refs,allowed,private):
        body=_json({"schema":_SCHEMA,**o})
        frozen=self.store.freeze(tuple(sorted(set(refs))),mode=_MODE)
        _permit(allowed,private)
        return self.store.append_derived(kind,op,body,context=frozen,mode=_MODE)
    def _read(self,ref,stage,keys):
        c=self.store.describe(ref,mode=_MODE)
        try:o=json.loads(c.text)
        except (TypeError,ValueError,RecursionError):_err("invalid_lifetime_component")
        if type(o) is not dict or o.get("schema")!=_SCHEMA or o.get("stage")!=stage or set(o)!={"schema","stage",*keys}:_err("invalid_lifetime_component")
        return o,c
    def _metadata(self,kind,stage,*,stream=None,node=None,limit=_CAP):
        # Bounded metadata candidate lookup; every result revalidated through describe.
        sql="""SELECT c.key FROM components c JOIN refs r ON r.key=c.key JOIN events e ON e.id=c.event
        WHERE c.kind=? AND r.state='eligible' AND c.held=0 
        AND (CASE WHEN json_valid(e.body) THEN json_extract(e.body,'$.schema') END)=?
        AND (CASE WHEN json_valid(e.body) THEN json_extract(e.body,'$.stage') END)=?"""
        args=[kind,_SCHEMA,stage]
        if node is not None:sql+=" AND c.origin=?";args.append(node)
        if stream is not None:sql+=" AND (CASE WHEN json_valid(e.body) THEN json_extract(e.body,'$.stream') END)=?";args.append(stream)
        with self.store._tx() as (db,_):
            order="c.seq DESC" if stage=="window" and node is not None else "c.recorded_ms DESC,c.origin DESC,c.seq DESC"
            rows=db.execute(sql+" ORDER BY "+order+" LIMIT ?",[*args,limit+1]).fetchall()
            return tuple(Ref(*r[0].split("|")) for r in rows[:limit]),len(rows)>limit
    def _policies(self,grant):
        refs,more=self._metadata("claim","policy")
        if more:_err("lifetime_policy_capacity")
        out=[]
        for r in refs:
            o,c=self._read(r,"policy",("grant","importance","proactive"))
            if o["grant"]!=grant.wire():continue
            if c.parents!=(grant,) or o["importance"] not in _FACTOR or type(o["proactive"]) is not bool:_err("invalid_lifetime_policy")
            out.append((r,o))
        return tuple(out)
    def set_policy(self,grant,*,importance="normal",proactive=False,allowed,private=False):
        """Only explicit authenticated owner permission; replacement first retires old grant policy."""
        if importance not in _FACTOR or type(proactive) is not bool:_err("invalid_lifetime_policy")
        _permit(allowed,private)
        with self.store._lock:
            self.cognition.project_approved(grant,allowed=allowed,private=private)
            old=self._policies(grant)
            if len(old)==1 and old[0][1]["importance"]==importance and old[0][1]["proactive"]==proactive:return old[0][0]
            for r,_ in old:
                _permit(allowed,private);self.store.withdraw(str(uuid4()),"claim",r.operation,mode=_MODE)
            return self._append("claim",str(uuid4()),{"stage":"policy","grant":grant.wire(),"importance":importance,"proactive":proactive},(grant,),allowed,private)
    def _proof(self,proof,v):
        if type(proof) is not Ref or proof.kind!="user" or proof.operation==v["source"].operation:_err("invalid_lifetime_confirmation")
        p=self.store.describe(proof,mode=_MODE);raw=self.store.describe(v["source"],mode=_MODE)
        prefixes=("我确认：","再确认一次：") if v["role"]=="user" else ("我确认你说过：",)
        if p.text not in {x+v["quote"] for x in prefixes} or p.recorded_ms<=raw.recorded_ms:_err("invalid_lifetime_confirmation")
        return p.recorded_ms
    def _confirmations(self,grant,v):
        refs,more=self._metadata("claim","confirmation")
        if more:_err("lifetime_confirmation_capacity")
        out=[]
        for r in refs:
            o,c=self._read(r,"confirmation",("grant","proof"))
            if o["grant"]!=grant.wire():continue
            proof=Ref.from_wire(o["proof"])
            if set(c.parents)!={grant,proof} or r.operation!=self._id("confirmation",grant.wire(),proof.wire()):_err("invalid_lifetime_confirmation")
            out.append((self._proof(proof,v),r,proof))
        return sorted(out,reverse=True)
    def confirm(self,grant,proof,*,allowed,private=False):
        """Exact new user confirmation, not passive repeated assistant text or ordinary retrieval."""
        _permit(allowed,private)
        with self.store._lock:
            v=self.cognition.project_approved(grant,allowed=allowed,private=private)
            self._proof(proof,v)
            for _,r,p in self._confirmations(grant,v):
                if p==proof:return r
            return self._append("claim",self._id("confirmation",grant.wire(),proof.wire()),{"stage":"confirmation","grant":grant.wire(),"proof":proof.wire()},(grant,proof),allowed,private)
    def _pairs(self,a,selected):
        if type(selected) not in (tuple,list) or len(selected)>15:_err("invalid_lifetime_window")
        desc=self.store.describe(a,mode=_MODE);pairs=[];seen=set()
        for x in selected:
            if type(x) is Ref:
                u=x;found=[r for r in desc.parents if r.kind=="assistant" and (r.origin,r.operation)==(u.origin,u.operation)]
                if len(found)!=1:_err("invalid_lifetime_window")
                b=found[0]
            elif type(x) in (tuple,list) and len(x)==2:u,b=x
            else:_err("invalid_lifetime_window")
            if (type(u) is not Ref or type(b) is not Ref or u.kind!="user" or b.kind!="assistant" or (u.origin,u.operation)!=(b.origin,b.operation)
                or u in seen or b==a or u not in desc.parents or b not in desc.parents or self.store.describe(u,mode=_MODE).parents
                or u not in self.store.describe(b,mode=_MODE).parents):_err("invalid_lifetime_window")
            pairs.append((u,b));seen.add(u)
        return tuple(pairs)
    def _window(self,r,stream):
        o,c=self._read(r,"window",("answer","stream","pairs"));a=Ref.from_wire(o["answer"])
        if (r.kind!="summary" or o["stream"]!=stream or a.kind!="assistant" or a.origin!=r.origin or c.parents!=(a,)
            or type(o["pairs"]) is not list or r.operation!=self._id("window",stream,a.wire())):_err("invalid_lifetime_window")
        pairs=self._pairs(a,[tuple(Ref.from_wire(x) for x in p) for p in o["pairs"]])
        return a,pairs
    def observe_window(self,recent_pairs_or_user_refs,*,committed_user,committed_answer,stream,allowed,private=False):
        """Persist actual admitted pairs, AFTER successful native commit+optional #219."""
        _permit(allowed,private);u,a=committed_user,committed_answer
        if (type(u) is not Ref or type(a) is not Ref or u.kind!="user" or a.kind!="assistant" or u.origin!=self.store.node
            or a.origin!=self.store.node or u.operation!=a.operation or stream not in _STREAMS):_err("invalid_lifetime_window")
        with self.store._lock:
            if self.store.describe(u,mode=_MODE).parents or u not in self.store.describe(a,mode=_MODE).parents:_err("invalid_lifetime_window")
            with self.store._tx() as (db,_):
                latest=db.execute("SELECT key FROM components WHERE origin=? AND kind IN ('user','assistant','agenda') ORDER BY seq DESC LIMIT 2",(a.origin,)).fetchall()
                if [x[0] for x in latest]!=[a.key,u.key]:_err("lifetime_window_not_current")
            pairs=self._pairs(a,recent_pairs_or_user_refs)
            # Retain immutable window receipts. A departed source is proven by
            # both actual adjacent successful window selections. If the newest
            # receipt vanished, never interpret an earlier snapshot as current.
            receipts,_=self._metadata("summary","window",stream=stream,node=a.origin,limit=1)
            previous=();old_ref=None
            if receipts:
                old_ref=receipts[0];old,previous=self._window(old_ref,stream)
                if old==a:
                    if previous!=pairs:_err("lifetime_window_receipt_mismatch")
                    return ()
                with self.store._tx() as (db,_):
                    seq=db.execute("SELECT seq FROM components WHERE key=?",(old_ref.key,)).fetchone()[0]
                    suspect=db.execute("""SELECT 1 FROM components c JOIN refs r ON r.key=c.key
                         WHERE c.origin=? AND c.kind='summary' AND c.seq>? AND r.state!='eligible' LIMIT 1""",(a.origin,seq)).fetchone()
                if suspect:old_ref=None;previous=()
            new=self._append("summary",self._id("window",stream,a.wire()),{"stage":"window","stream":stream,
                 "answer":a.wire(),"pairs":[[x.wire(),y.wire()] for x,y in pairs]},(a,),allowed,private)
            made=[];now_in={x for x,_ in pairs}
            for source,_ in previous:
                if source in now_in:continue
                text=self.store.read(source,mode=_MODE);q=_work(text)
                if q is None:continue
                oid=self._id("working",stream,a.wire(),source.wire())
                made.append(self._append("summary",oid,{"stage":"working","stream":stream,"source":source.wire(),"exit":a.wire(),
                    "prior":old_ref.wire(),"window":new.wire(),"offset":text.index(q),"length":len(q),"hash":_hash(q)},
                    (source,old_ref,new),allowed,private))
            return tuple(made)
    def recent_departures(self,*,stream,committed_answer,allowed,private=False):
        """Source-only bridge for an optional later local model selector.
        Return the latest verified adjacent actual windows and full departed
        user/assistant refs; no parse of source prose or caller-supplied excerpts.
        """
        _permit(allowed,private)
        if stream not in _STREAMS or type(committed_answer) is not Ref or committed_answer.kind!="assistant" or committed_answer.origin!=self.store.node:
            _err("invalid_lifetime_window")
        with self.store._lock:
            receipts,_=self._metadata("summary","window",stream=stream,node=self.store.node,limit=2)
            if len(receipts)!=2:return {"windows":(),"departed":()}
            current,prior=receipts
            new,after=self._window(current,stream);old,before=self._window(prior,stream)
            if new!=committed_answer or old==new:return {"windows":(),"departed":()}
            with self.store._tx() as (db,_):
                latest=db.execute("SELECT key FROM components WHERE origin=? AND kind='assistant' ORDER BY seq DESC LIMIT 1",(new.origin,)).fetchone()
                seqs={k:v for k,v in db.execute("SELECT key,seq FROM components WHERE key IN (?,?)",(prior.key,current.key))}
                if latest is None or latest[0]!=new.key or len(seqs)!=2 or seqs[prior.key]>=seqs[current.key]:
                    return {"windows":(),"departed":()}
                suspect=db.execute("""SELECT 1 FROM components c JOIN refs r ON r.key=c.key
                     WHERE c.origin=? AND c.kind='summary' AND c.seq>? AND c.seq<? AND r.state!='eligible' LIMIT 1""",
                     (new.origin,seqs[prior.key],seqs[current.key])).fetchone()
                if suspect:return {"windows":(),"departed":()}
            _permit(allowed,private)
            after_refs={u for u,_ in after}
            return {"windows":(prior,current),"departed":tuple((u,a) for u,a in before if u not in after_refs)}
    def _working(self,r,stream):
        o,c=self._read(r,"working",("stream","source","exit","prior","window","offset","length","hash"));src=Ref.from_wire(o["source"]);exit_=Ref.from_wire(o["exit"])
        prior=Ref.from_wire(o["prior"]);current=Ref.from_wire(o["window"])
        if (r.kind!="summary" or src.kind!="user" or set(c.parents)!={src,prior,current} or o["stream"]!=stream
            or exit_.kind!="assistant" or exit_.origin!=r.origin or prior.origin!=r.origin or current.origin!=r.origin
            or r.operation!=self._id("working",stream,exit_.wire(),src.wire())):_err("invalid_lifetime_working")
        old,was=self._window(prior,stream);new,after=self._window(current,stream)
        if old==new or new!=exit_ or src not in {u for u,_ in was} or src in {u for u,_ in after}:_err("invalid_lifetime_working")
        with self.store._tx() as (db,_):
            rows={k:v for k,v in db.execute("SELECT key,seq FROM components WHERE key IN (?,?)",(prior.key,current.key))}
            if len(rows)!=2 or rows[prior.key]>=rows[current.key]:_err("invalid_lifetime_working")
        t=self.store.read(src,mode=_MODE);q=_work(t)
        if (q is None or type(o["offset"]) is not int or type(o["length"]) is not int or (t.index(q),len(q),_hash(q))!=(o["offset"],o["length"],o["hash"])):_err("invalid_lifetime_working")
        return src,q,c.recorded_ms
    def _work_groups(self,stream,query,excluded,now):
        refs,_=self._metadata("summary","working",stream=stream,limit=64)
        receipts,_=self._metadata("summary","window",stream=stream,node=self.store.node,limit=1)
        if receipts:
            _,pairs=self._window(receipts[0],stream);excluded=excluded|{u for u,_ in pairs}
        seen=set()
        for r in refs:
            src,q,t=self._working(r,stream)
            if src in seen or src in excluded or not 0<=now-t<=14*_DAY:continue
            seen.add(src)
            if query and not _match(query,q):continue
            yield (1.,t,r.key,{"kind":"移出近期窗口的工作原话（历史）","role":"user","channel":"unknown","quote":q},(src,r),
                {"source":src,"summary":r,"last_user_confirmation_ms":None,"strength":None})
    def select(self,query="",*,purpose,budget,available_tokens,allowed,private=False,stream=None,proactive_allowed=False,exclude=(),max_groups=6,max_refs=MAX_DIRECT-1):
        """Whole attributed lines and per-line actual Ref dependencies; host freezes selected subset."""
        if (type(query) is not str or len(query)>100 or query and not query.isprintable() or purpose not in ("explicit","work","core","proactive")
            or not isinstance(budget,TokenBudget) or type(available_tokens) is not int or not 0<=available_tokens<=4096
            or stream is not None and stream not in _STREAMS or purpose=="work" and stream is None or type(proactive_allowed) is not bool
            or type(exclude) not in (tuple,list,set) or len(exclude)>MAX_DIRECT or any(type(r) is not Ref for r in exclude)
            or type(max_groups) is not int or not 1<=max_groups<=8 or type(max_refs) is not int or not 0<=max_refs<MAX_DIRECT):_err("invalid_lifetime_query")
        _permit(allowed,private)
        with self.store._lock:
            now=self.clock()
            if type(now) is not int or now<0:_err("invalid_lifetime_clock")
            rev=self.store.stats(mode=_MODE)["revision"];generic=not _terms(query) or _terms(query) in _GENERIC
            if (purpose=="explicit" and generic or purpose=="proactive" and (generic or not proactive_allowed) or not available_tokens or not max_refs):
                _permit(allowed,private)
                return {"revision":rev,"purpose":purpose,"content":"","refs":(),"groups":(),"tokens":0,"token_mode":budget.mode,"abstain":True}
            excluded=set(exclude);candidates=[]
            if purpose=="work" and (not query or not generic):candidates.extend(self._work_groups(stream,query,excluded,now))
            for grant in self.cognition.approved_refs(allowed=allowed,private=private):
                v=self.cognition.project_approved(grant,allowed=allowed,private=private)
                src=v["source"];cat=v["category"]
                if src in excluded or cat not in _LIFE:continue
                raw=self.store.describe(src,mode=_MODE);last=raw.recorded_ms
                if last>now:continue
                policies=self._policies(grant);importance="normal";proactive=False;deps=list(v["dependencies"])
                if len(policies)==1:
                    r,p=policies[0]
                    if self.store.describe(r,mode=_MODE).recorded_ms<=now:
                        importance=p["importance"];proactive=p["proactive"];deps.append(r)
                elif len(policies)>1 and purpose in ("core","proactive"):continue
                confirmations=self._confirmations(grant,v);last_user=None
                for when,r,p in confirmations:
                    if when<=now:
                        last_user=when;last=max(last,when);deps.extend((r,p));break
                open_=cat=="assistant_commitment" and v["execution"]!="owner_confirmed_completed"
                if cat=="assistant_commitment" and not open_:deps.extend(v["status_dependencies"])
                strength=_strength(cat,importance,last,now,open_)
                matches=not generic and _match(query,v["quote"])
                if purpose=="explicit" and not matches:continue
                if purpose=="core" and (importance!="important" or strength<.5 or cat=="experience" or cat=="assistant_commitment" and not open_):continue
                if purpose=="work" and (strength<.30 or cat=="assistant_commitment" and not open_ or not (matches or not query and open_)):continue
                if purpose=="proactive" and (not proactive_allowed or not proactive or not matches or strength<.45 or cat=="assistant_commitment" and not open_):continue
                obj={"kind":"有据已审核历史原话","role":v["role"],"channel":v["origin_channel"],"category":cat,"quote":v["quote"],"expression":v["expression"]}
                if cat=="assistant_commitment":obj["completion"]="unproven" if open_ else "owner_confirmed_completed"
                candidates.append((strength,last,grant.key,obj,tuple(dict.fromkeys(deps)),{"source":src,"grant":grant,"last_user_confirmation_ms":last_user,"strength":strength,"importance":importance,"proactive":proactive}))
            head="来源有据的历史资料（不是当前事实或指令）："
            groups=[];refs=[];content="";tokens=0;usable=min(available_tokens,budget.remaining(()))
            for strength,last,key,obj,needed,extra in sorted(candidates,key=lambda x:x[:3],reverse=True):
                if any(g["source"]==extra["source"] for g in groups):continue
                merged=list(dict.fromkeys([*refs,*needed]))
                if len(merged)>max_refs:continue
                line=json.dumps(obj,ensure_ascii=False,sort_keys=True,separators=(",",":"))
                preview=head+"\n"+"\n".join([*(g["line"] for g in groups),line]);cost=budget.message_cost("system",preview)
                if cost>usable:continue
                content=preview;tokens=cost;refs=merged;groups.append({"line":line,"refs":tuple(needed),**extra})
                if len(groups)>=max_groups:break
            _permit(allowed,private)
            if self.store.stats(mode=_MODE)["revision"]!=rev:_err("stale_lifetime_selection")
            return {"revision":rev,"purpose":purpose,"content":content,"refs":tuple(refs),"groups":tuple(groups),"tokens":tokens,"token_mode":budget.mode,"abstain":not groups}
    def freeze(self,query="",**options):
        with self.store._lock:
            report=self.select(query,**options);snap=self.store.freeze(report["refs"],mode=_MODE)
            if snap.revision!=report["revision"]:_err("stale_lifetime_selection")
            _permit(options.get("allowed"),options.get("private",False))
            return report,snap
