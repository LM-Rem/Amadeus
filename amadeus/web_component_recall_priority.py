"""Bounded source-backed concrete recall evidence ranking and admission.

No new inference or similarity threshold. A lexical term match and semantic
similarity are candidate selection signals, never factual truth. Actual source
and role must be recovered again at the exact ordinary store revision.
"""
from dataclasses import dataclass
from datetime import datetime,timedelta,timezone
from zoneinfo import ZoneInfo,ZoneInfoNotFoundError
import json
import math
import unicodedata

from .web_memory_agent import _permit
from .web_memory_component_store import ComponentStore,Ref
from .web_memory_semantic import HybridRecall,SemanticCandidate
from .web_memory_source_graph import MAX_DIRECT
from .web_memory_window import TokenBudget
from .web_component_recall_strategy import RAW_ROLES,ASSISTANT_ROLES

MAX_EVIDENCE_TOKENS=700
MAX_PRIMARY=2
MODE="normal"
SEMANTIC_GUARD=("语义候选只表示相关度，非已确认事实。核对原话主体、时间、否定和对象；"
                "证据不足就坦白。候选受预算限制，未列全不代表不存在。")
AMBIGUOUS_GUARD="多个语义候选可能很接近；比较原话，不得凭排序断定。"
RAW_GUARD="回忆须依据所列原话；候选可能未列全，缺少可靠依据就坦白。"


@dataclass(frozen=True,repr=False)
class RankedSource:
    ref:Ref
    lexical_rank:int|None
    semantic_rank:int|None
    literal:bool
    semantic_only:bool


@dataclass(frozen=True,repr=False)
class PriorityAdmission:
    revision:int
    baseline:str
    system:str
    rows:tuple   # (ephemeral exact object, actual refs, existing runtime group kind)
    refs:tuple[Ref,...]
    memory_limit:int
    cost:int
    blocked:bool
    candidate_count:int


def _norm(t):return unicodedata.normalize("NFKC",t).casefold()


def _validate(store,roles,revision,allowed,queries):
    if (not isinstance(store,ComponentStore) or type(revision) is not int or roles not in (RAW_ROLES,ASSISTANT_ROLES) or
            type(queries) not in (tuple,list) or len(queries)>2 or
            any(type(q) is not str or not 2<=len(q)<=64 for q in queries)):
        raise ValueError("invalid_recall_priority")
    _permit(allowed,False)
    if store.stats(mode=MODE)["revision"]!=revision:raise ValueError("stale_recall_priority")


def rank_hybrid(store,hit,*,queries,roles,allowed):
    """Reorder only the trusted overlay-selected bounded refs.

    Preserve exact lexical anchors and give the strongest semantic candidate an
    early place. If there is no full literal anchor, start with semantic rank
    one before weak ngram hits. If candidates are close, try the next semantic
    contender early. Scores/ordering never change authorization, role or truth.
    """
    if (type(hit) is not HybridRecall or type(hit.refs) is not tuple or len(hit.refs)>5 or
            len(set(hit.refs))!=len(hit.refs) or type(hit.lexical_refs) is not tuple or
            len(hit.lexical_refs)>5 or len(set(hit.lexical_refs))!=len(hit.lexical_refs) or
            type(hit.semantic_candidates) is not tuple or len(hit.semantic_candidates)>5 or
            type(hit.semantic_only) is not tuple or set(hit.semantic_only)!=(set(hit.refs)-set(hit.lexical_refs))):
        raise ValueError("invalid_hybrid_priority")
    if any(type(c) is not SemanticCandidate or type(c.ref) is not Ref or type(c.similarity) not in (float,int)
           or not math.isfinite(c.similarity) or not -1.00001<=c.similarity<=1.00001 for c in hit.semantic_candidates):
        raise ValueError("invalid_hybrid_priority")
    if len({c.ref for c in hit.semantic_candidates})!=len(hit.semantic_candidates):
        raise ValueError("invalid_hybrid_priority")
    with store._lock:
        _validate(store,roles,hit.revision,allowed,queries)
        lex={r:i for i,r in enumerate(hit.lexical_refs,1)}
        sem={c.ref:i for i,c in enumerate(sorted(hit.semantic_candidates,
                    key=lambda c:(c.similarity,c.ref.key),reverse=True),1)}
        rows={}
        for r in hit.refs:
            if type(r) is not Ref or r.kind not in roles or r not in lex and r not in sem:
                raise ValueError("invalid_recall_priority_ref")
            comp=store.describe(r,mode=MODE)
            literal=any(_norm(q) in _norm(comp.text) for q in queries)
            rows[r]=RankedSource(r,lex.get(r),sem.get(r),literal,r in hit.semantic_only)
        exact=sorted((v for v in rows.values() if v.literal and v.lexical_rank is not None),
                     key=lambda v:(v.lexical_rank,v.semantic_rank or 99,v.ref.key))
        best_sem=sorted((v for v in rows.values() if v.semantic_rank is not None),key=lambda v:v.semantic_rank)
        best_lex=sorted((v for v in rows.values() if v.lexical_rank is not None),key=lambda v:v.lexical_rank)
        result=[]
        def take(v):
            if v is not None and v not in result:result.append(v)
        if exact:take(exact[0])
        if best_sem:take(best_sem[0])
        # Compare at least one close alternative if it exists, before weaker
        # lexical ngrams consume the only source slot. No invented similarity.
        if hit.fallback=="candidate_ambiguous" or not exact:
            take(next((v for v in best_sem if v not in result),None))
        if best_lex:take(best_lex[0])
        for r in hit.refs:take(rows[r])
        _validate(store,roles,hit.revision,allowed,queries)
        return tuple(result)


def rank_lexical(store,refs,*,queries,roles,revision,allowed):
    if type(refs) not in (list,tuple) or len(refs)>5 or len(set(refs))!=len(refs):
        raise ValueError("invalid_recall_priority")
    with store._lock:
        _validate(store,roles,revision,allowed,queries)
        out=[]
        for i,r in enumerate(refs,1):
            if type(r) is not Ref or r.kind not in roles:raise ValueError("invalid_recall_priority_ref")
            comp=store.describe(r,mode=MODE)
            out.append(RankedSource(r,i,None,any(_norm(q) in _norm(comp.text) for q in queries),False))
        _validate(store,roles,revision,allowed,queries)
        # Preserve explicitly selected ref order when there is no textual
        # query. For lexical search alone, full literal anchors outrank merely
        # overlapping terms, with original rank as the tie-breaker.
        return tuple(sorted(out,key=lambda x:(not x.literal,x.lexical_rank))) if queries else tuple(out)


def _recorded(component):
    instant=datetime(1970,1,1,tzinfo=timezone.utc)+timedelta(milliseconds=component.recorded_ms)
    try:zone=ZoneInfo("Asia/Shanghai");label="Asia/Shanghai"
    except ZoneInfoNotFoundError:
        if instant.year>=1992:zone=timezone(timedelta(hours=8));label="UTC+08:00"
        else:zone=timezone.utc;label="UTC"
    try:when=instant.astimezone(zone).date().isoformat()
    except (OverflowError,ValueError):when=instant.date().isoformat();label="UTC"
    return {"记录日期（非事件发生日期）":when,"记录时区":label,"来源节点":component.ref.origin}


def evidence_row(store,r):
    """Compact known row envelope without changing original source text."""
    if type(r) is not RankedSource:raise ValueError("invalid_recall_priority_ref")
    comp=store.describe(r.ref,mode=MODE)
    return {"kind":"语义候选（需核对）" if r.semantic_only else "检索到的原文",
            "role":r.ref.kind,"quote":comp.text,**_recorded(comp)},(r.ref,),(
            "semantic_candidate" if r.semantic_only else "raw")


def guarded_baseline(base,*,semantic,ambiguous):
    if type(base) is not str or type(semantic) is not bool or type(ambiguous) is not bool:
        raise ValueError("invalid_recall_priority_guard")
    return base+"\n"+(SEMANTIC_GUARD if semantic else RAW_GUARD)+(
        "\n"+AMBIGUOUS_GUARD if semantic and ambiguous else "")


def recall_memory_limit(available,*,concrete):
    """Policy allocation only; never a new context limit or tokenizer ratio."""
    if type(available) is not int or type(concrete) is not bool:raise ValueError("invalid_recall_priority_budget")
    return min(MAX_EVIDENCE_TOKENS,max(0,available-1 if concrete else available//2))


def pack_primary(store,ranked,*,budget,baseline,prompt,revision,roles,allowed,
                 semantic,ambiguous,transform=None):
    """Reserve up to two highest-priority complete raw rows before optional memory.

    The whole mandatory system/user input + actual transport hint is counted.
    Stop on the first primary that cannot fit rather than substituting a shorter
    weak neighbor. The retained guard explicitly admits absent/truncated
    candidates are not exhaustive or confirmed. No original is clipped.
    """
    if (not isinstance(budget,TokenBudget) or type(ranked) is not tuple or len(ranked)>5 or
            any(type(r) is not RankedSource for r in ranked) or len({r.ref for r in ranked})!=len(ranked) or
            type(prompt) is not str or transform is not None and not callable(transform)
            or type(semantic) is not bool or type(ambiguous) is not bool
            or any(r.semantic_only for r in ranked) and not semantic):
        raise ValueError("invalid_recall_priority_budget")
    with store._lock:
        _validate(store,roles,revision,allowed,())
        if any(r.ref.kind not in roles for r in ranked):raise ValueError("invalid_recall_priority_ref")
        base=guarded_baseline(baseline,semantic=semantic,ambiguous=ambiguous)
        def left(text):
            exact=text if transform is None else transform(text)
            return budget.remaining(({"role":"system","content":exact},{"role":"user","content":prompt}))
        space=left(base)
        if not space:raise ValueError("local_context_budget")
        limit=recall_memory_limit(space,concrete=True)
        fixed=base;rows=[];refs=[];blocked=False
        for r in ranked[:MAX_PRIMARY]:
            item,deps,kind=evidence_row(store,r)
            next_system=fixed+"\n"+json.dumps(item,ensure_ascii=False,separators=(",",":"))
            cost=left(base)-left(next_system)
            if len(refs)+len(deps)>=MAX_DIRECT or cost>limit or not left(next_system):
                blocked=True;break
            fixed=next_system;rows.append((item,deps,kind));refs.extend(deps)
        if not left(fixed):raise ValueError("local_context_budget")
        _validate(store,roles,revision,allowed,())
        return PriorityAdmission(revision,base,fixed,tuple(rows),tuple(refs),limit,left(base)-left(fixed),
                                 blocked,len(ranked))
