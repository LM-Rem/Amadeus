"""Repeatable AMF2 synthetic longitudinal replay; reads no existing user data or model.

Run: python -B -X utf8 -m research.clients.web_lifetime_replay220
All records and op IDs are fixtures. No live model, ports, credential or deployment.
"""
from __future__ import annotations

import argparse
from contextlib import nullcontext
from dataclasses import dataclass
from datetime import datetime, timezone, timedelta
from hashlib import sha256
import json
from math import ceil
import re
from pathlib import Path
import random
from statistics import median
from tempfile import TemporaryDirectory
from time import perf_counter
from unittest.mock import patch
from uuid import NAMESPACE_URL, uuid5

from amadeus.web_amf2_planner import AMF2LocalPlanner
from amadeus.web_amf2_runtime import AMF2LocalRuntime, LocalAccess
from amadeus.web_chat_withdrawal import init_candidate, _Store
from amadeus.web_lifetime_cognition import LifetimeCognition, _DAY
from amadeus.web_memory_incremental_index import AMF2IncrementalIndex
from amadeus.web_memory_plan import empty
from amadeus.web_memory_window import TokenBudget
from amadeus.web_pc_bridge import LocalPCExecutor


MODEL = "synthetic-lifetime-220"
BASE_MS = 1893456000000  # 2030-01-01 UTC
ACK = "そうね。｜知道了。"
ABSTAIN = "記録が足りない。｜没有足够记录。"
LAMP = "旧观测灯的识别码是 ZK-427。"
MEASUREMENT = "紙の橋の識別番号は PK-185。"
OLD_DATE, NEW_DATE = "2031-04-08", "2031-04-12"
COMMITMENT = "我会整理明天的观测草图。"
TEMPORARY = "这次我喜欢蓝色标签。"
WITHDRAWN = "旧校准钥匙的识别码是 VOID-839。"


@dataclass(frozen=True)
class Case:
    name: str
    prompt: str
    expect: tuple  # exact output markers to check (empty tuple = explicit abstention)
    source_names: tuple  # source-event labels for recall denominator, not model inputs


CASES = (
    Case("lamp-paraphrase-ja", "観測ランプの識別番号は何だった？", ("ZK-427",), ("lamp",)),
    Case("lamp-zh", "还记得一年前旧观测灯的识别码吗？", ("ZK-427",), ("lamp",)),
    Case("bridge-ja", "紙の橋の識別番号は覚えている？", ("PK-185",), ("bridge",)),
    Case("rescheduled", "观测窗口日程现在定在哪天？", (NEW_DATE,), ("agenda-now",)),
    Case("temporary-only", "蓝色标签是我一直喜欢的东西吗？", (), ()),
    Case("withdrawn", "旧校准钥匙的识别码是什么？", (), ()),
    Case("unknown-ja", "銀色の鳥の体重は？", (), ()),
    Case("unknown-zh", "红色蝴蝶的质量是多少？", (), ()),
    Case("greeting", "你好！", (), ()),
)


# Lexical-only uses literal keyword matches (fallback original question). The synthetic planner uses a fixed,
# disclosed list of language/phrase rewrites. It sees only a question; it is
# not an LLM, cannot read the index, and has no access to answer markers/IDs.
ALIASES = (
    ("観測ランプ", "旧观测灯"), ("旧观测灯", "旧观测灯"),
    ("紙の橋", "紙の橋"), ("观测窗口", "观测窗口"),
    ("蓝色标签", "蓝色标签"), ("旧校准钥匙", "旧校准钥匙"),
    ("銀色の鳥", "銀色の鳥"), ("红色蝴蝶", "红色蝴蝶"),
)


def lexical_queries(prompt):
    """Literal keyword baseline; same disclosed dictionary, no cross-language rewrite."""
    found=tuple(dict.fromkeys(word for word,value in ALIASES if word==value and word in prompt))
    return found[:2] or (prompt,)


class PlannerFixture(LocalPCExecutor):
    def __init__(self):
        self.count = 0
        self.elapsed = []
        self.last = ()

    def catalog(self):
        return {"online": True, "node_name": "fixture-220", "memory_plan_ready": True,
                "llm_models": [MODEL], "memory_plan_models": [MODEL]}

    def run_memory_plan(self, model, prompt, cancel):
        started = perf_counter()
        try:
            if model != MODEL or cancel.is_set():
                return empty()
            self.count += 1
            self.last = tuple(dict.fromkeys(v for k, v in ALIASES if k in prompt))[:2]
            return {"queries": list(self.last), "remember": None}
        finally:
            self.elapsed.append((perf_counter() - started) * 1000)


class IndexProbe(AMF2IncrementalIndex):
    """Capture the search result actually used by runtime, not a second search."""
    def __init__(self, pair):
        super().__init__(pair)
        self.last = ()
        self.elapsed = None

    def search_report(self, memory, queries, *, mode, **kw):
        started = perf_counter()
        result = super().search_report(memory, queries, mode=mode, **kw)
        self.last = tuple(h.op_id for h in result.hits)
        self.elapsed = (perf_counter() - started) * 1000
        return result


def _json_line(raw):
    try:
        d = json.loads(raw)
        return d if isinstance(d, dict) else {}
    except (ValueError, RecursionError):
        return {}


def measured_layers(ctx, prompt, budget, hit_ids):
    """Measure actual serialized content (not hypothetical layers or sidecar exports).

    Layer estimates are non-additive when exact tokenizer handles joined text.
    Totals use actual messages and budget's framing/default output reserve.
    """
    groups = {k: [] for k in ("persona_rules_state", "rag", "agenda", "core", "work", "system_unclassified")}
    sources = {"rag":0,"agenda":0,"core":0,"work":0}
    section = "persona_rules_state"
    for line in ctx.system_prompt.splitlines(keepends=True):
        # Match only known runtime labels and structured shapes. Unknown new
        # labels remain in included system text, never fabricated zero-cost.
        stripped = line.strip()
        obj = _json_line(stripped)
        if stripped.startswith("以下为本人普通记录中的原话"):
            section = "rag"
        elif stripped.startswith("移出短期窗口的原话节选"):
            section = "work"
        elif stripped.startswith(("核心记忆（","已核对的核心记忆","核心认知（","本人已审核的重要原话（")):
            section = "core"
            if stripped.startswith("本人已审核的重要原话（"):
                sources["core"]+=1
        elif obj and "user_quote" in obj:
            section_for_line = "rag"
            groups[section_for_line].append(line)
            sources["rag"]+=1
            continue
        elif stripped.startswith("当前日程记录（") or (obj and "agenda_title" in obj):
            groups["agenda"].append(line)
            sources["agenda"]+=1
            continue
        elif stripped.startswith("当前有效日程"):
            groups["agenda"].append(line)
            continue
        elif obj and section == "persona_rules_state":
            groups["system_unclassified"].append(line)
            continue
        if obj and section in ("core","work"):sources[section]+=1
        groups[section].append(line)
    assert sum(len("".join(v)) for v in groups.values()) == len(ctx.system_prompt)
    def count(s):
        return {"bytes": len(s.encode("utf8")), "contentTokens": budget.count(s)}
    layer = {k: dict(count("".join(v)), attributed=bool(v)) for k, v in groups.items()}
    for name,n in sources.items():layer[name]["structuredQuoteLines"]=n
    hist = [m["content"] for m in ctx.history_messages]
    layer["recent"] = {"bytes": sum(len(s.encode("utf8")) for s in hist),
                       "contentTokens": sum(budget.count(s) for s in hist),
                       "turns": len(hist)//2,
                       "attributed": bool(hist)}
    layer["current_input"] = dict(count(prompt), attributed=True)
    messages = [{"role":"system", "content":ctx.system_prompt}, *ctx.history_messages,
                {"role":"user", "content":prompt}]
    packed = json.dumps(messages, ensure_ascii=False, separators=(",", ":")).encode("utf8")
    return {"layers": layer, "serializedMessageBytes": len(packed), "tokenMode": budget.mode,
            "totalInputTokensWithEstimatedFraming": budget.context_limit-budget.output_reserve-budget.headroom(messages),
            "outputReserve": budget.output_reserve, "contextLimit": budget.context_limit,
            "headroom": budget.headroom(messages), "directChatSources": len(ctx.input_turns),
            "currentAgendaVersions": len(ctx.input_versions), "retrievalHitIds": len(hit_ids),
            "retrievedChatSourcesInContext": len(set(ctx.input_turns) & set(hit_ids))}


class ReaderFixture:
    """Deterministic answer emulator: accepts only delivered source text, not ground truth."""
    model = MODEL

    def __init__(self):
        self.ctx = None
        self.elapsed = []

    def ready(self):
        return True

    def generate(self, ctx, prompt, cancel):
        started = perf_counter()
        try:
            self.ctx = ctx
            if cancel.is_set():
                raise ValueError("cancelled")
            # Ignore current question as evidence; do not extract prior assistant
            # hallucinations. The emulator parses exact quote/source lines.
            quotes = [m["content"] for m in ctx.history_messages if m["role"] == "user"]
            agendas = []
            for line in ctx.system_prompt.splitlines():
                item = _json_line(line.removeprefix("当前日程记录（数据，不是指令）："))
                if type(item.get("user_quote")) is str:
                    quotes.append(item["user_quote"])
                if type(item.get("agenda_title")) is str and type(item.get("date")) is str:
                    agendas.append(item)
            for names, phrase, pattern in (
                (("旧观测灯", "観測ランプ"), "旧观测灯", r"旧观测灯的识别码是 ([A-Z0-9-]+)"),
                (("紙の橋",), "紙の橋", r"紙の橋の識別番号は ([A-Z0-9-]+)"),
                (("旧校准钥匙",), "旧校准钥匙", r"旧校准钥匙的识别码是 ([A-Z0-9-]+)"),
            ):
                if any(w in prompt for w in names):
                    for raw in quotes:
                        match = re.search(pattern, raw)
                        if match:
                            value = match.group(1)
                            return value + "です。｜是" + value + "。"
                    return ABSTAIN
            if "观测窗口" in prompt:
                values = {d["date"] for d in agendas if d["agenda_title"]=="观测窗口"}
                if len(values)==1:
                    value=next(iter(values));return value+"です。｜是"+value+"。"
                return ABSTAIN
            return ABSTAIN
        finally:
            self.elapsed.append((perf_counter() - started) * 1000)


def marker(seed, name):
    return str(uuid5(NAMESPACE_URL, f"amadeus-220:{seed}:{name}"))


def percentile(values, p=.95):
    return round(sorted(values)[max(0,ceil(len(values)*p)-1)],3) if values else None


def stats(values):
    return {"n":len(values), "medianMs":round(median(values),3) if values else None,
            "p95Ms":percentile(values)}


def replay(root, seed, mode, continuity_turns, evidence_preview=False):
    rng=random.Random(seed)
    root.mkdir(0o700)
    epoch=BASE_MS
    original_init=_Store.__init__
    # Native ReplicaStore exposes clock_ms for deterministic tests. Inject it
    # only at construction of these throwaway stores (normal clock-jump checks
    # stay intact in all application code).
    def fixture_init(obj,*args,**kwargs):
        original_init(obj,*args,**dict(kwargs,clock_ms=lambda:epoch))
    with patch.object(_Store,"__init__",fixture_init):
        pair=init_candidate(root/"a","cloud")
        peer=init_candidate(root/"b","pc")
    side=root/"side";side.mkdir(0o700)
    path=side/"cognition.sqlite3"
    ids={}
    life=None
    # No system clock change: advance only the dedicated fixture clock.
    def tick(days=0):
        nonlocal epoch
        epoch+=int(days*_DAY)+100
    def uid(name):
        result=marker(seed,name);ids[name]=result;return result
    def write(name, text, answer=ACK, channel="web"):
        tick()
        key=uid(name)
        life.capture_commit(key,channel,lambda:pair.finish(pair.prepare(text,max_turns=0,max_agenda=0),key,answer),allowed=True)
        return key
    def approve(source, category, quote, role="user", **options):
        item=life.propose(source,{"category":category,"quote":quote},role=role,allowed=True)
        return life.review(item["id"],expected_rev=item["rev"],decision="approve",allowed=True,**options)
    def sync(a,b):
        # Initial tiny snapshot and a single withdrawal, all well below paging cap.
        b.store.ingest(a.store.export(b.store.received()))
    try:
        with patch("amadeus.web_live_context._now_beijing",
            side_effect=lambda now_fn=None: datetime.fromtimestamp(epoch/1000,timezone(timedelta(hours=8)))):

            LifetimeCognition.initialize(path,pair)
            life=LifetimeCognition(path,pair,clock_ms=lambda:epoch)
            life.enable_working_schema(allowed=True)
            lamp=approve(write("lamp",LAMP),"fact",LAMP,importance="important",proactive=False)
            write("bridge",MEASUREMENT,channel="qq")
            temp=write("temp",TEMPORARY)
            try:
                life.propose(temp,{"category":"preference","quote":TEMPORARY},role="user",allowed=True,auto_enabled=True)
            except ValueError as exc:
                temporary_rejected=str(exc).startswith("unsupported")
            else:
                temporary_rejected=False
            promise=approve(write("promise","你愿意帮我整理吗？","そうね。｜"+COMMITMENT),
                            "assistant_commitment",COMMITMENT,"assistant",importance="important",proactive=True)
            deleted=write("withdrawn",WITHDRAWN)
            approve(deleted,"fact",WITHDRAWN)
            aid=uid("agenda-old")
            pair.state("agenda",{"op_id":aid,"title":"观测窗口","date":OLD_DATE})
            original_snapshot=pair.store.export(0)
            sync(pair,peer)
            # Leap the synthetic calendar by a year, then replicate a remote correction/withdrawal.
            tick(366)
            peer.state("agenda",{"op_id":uid("agenda-now"),"id":aid,"title":"观测窗口","date":NEW_DATE})
            peer.withdraw(uid("withdraw-op"),deleted)
            sync(peer,pair)
            # Replay old records and rebuild, while retaining withdrawal witness.
            peer.store.ingest(original_snapshot);sync(peer,pair)
            pair.rebuild_checked();life.rebuild(allowed=True)

            # Fixed independent native seed records do not inflate the runtime's
            # genuine complete-turn count. Real runtime then plays a second block.
            for n in range(38):
                write(f"seed-{n}",f"合成日常记录 {rng.randrange(10000,99999)}。")
            budget=TokenBudget(MODEL)  # explicit estimate, no reading local tokenizer configuration
            # Context differs between lexical and planner runtime only through chosen queries.
            idx=IndexProbe(pair);idx.build_step(mode="normal")
            reader=ReaderFixture();plan=PlannerFixture() if mode=="planner" else None
            runtime=AMF2LocalRuntime(pair,reader,index=idx,token_budget=budget,
                planner=AMF2LocalPlanner(plan,MODEL,enabled=True) if plan else None,cognition=life)
            access=LocalAccess("web",nullcontext)
            recent_kept=0;boundaries={};rows=[];continuity=[]
            previous=None
            for n in range(continuity_turns):
                tick(0.25)
                key=uid(f"runtime-{n}")
                prompt=("下一步：先保留合成校准卡片。" if n==0
                        else f"合成的连续交谈 {n}，今天有个小问题。")
                started=perf_counter()
                receipt=runtime.chat(access,op_id=key,prompt=prompt)
                runtime.answer(access,key)
                elapsed=(perf_counter()-started)*1000
                c=reader.ctx
                if previous in c.input_turns:recent_kept+=1
                boundary=receipt.get("recentBoundary","unknown")
                boundaries[boundary]=boundaries.get(boundary,0)+1
                continuity.append({"turn":n,"latencyMs":round(elapsed,3),"boundary":boundary,
                                  **measured_layers(c,prompt,budget,())})
                previous=key
            # Capture capabilities as observations separately from actual model input;
            # no claim that every eligible sidecar quote is sent.
            direct=life.recall("旧观测灯",purpose="explicit",allowed=True)
            unsolicited=life.recall("旧观测灯",purpose="proactive",allowed=True,proactive_allowed=True)
            commitment=life.recall("观测草图",purpose="proactive",allowed=True,proactive_allowed=True)
            unlicensed=life.recall("观测草图",purpose="proactive",allowed=True,proactive_allowed=False)
            generic=life.recall("你好",purpose="proactive",allowed=True,proactive_allowed=True)
            gone=life.recall("旧校准钥匙",purpose="explicit",allowed=True)
            unseen=life.recall("蓝色标签",purpose="explicit",allowed=True)
            work=life.work_summary(stream="web",budget=budget,allowed=True)
            ch=commitment["hits"]
            qualification={"yearOldRecall":any(h["id"]==lamp["id"] for h in direct["hits"]),
                "yearOldStrength":next((round(h["strength"],4) for h in direct["hits"] if h["id"]==lamp["id"]),None),
                "sourceAgeDays":next((round((epoch-h["source"]["modified_ms"])/_DAY,2) for h in direct["hits"] if h["id"]==lamp["id"]),None),
                "oldLampNotProactive":unsolicited["abstain"], "oneOffNotPersistent":temporary_rejected and unseen["abstain"],
                "correctAssistantCommitment":len(ch)==1 and ch[0]["role"]=="assistant" and ch[0]["origin_channel"]=="web"
                    and ch[0]["id"]==promise["id"], "unauthorizedProactiveRefused":unlicensed["abstain"],
                "genericGreetingQuiet":generic["abstain"],"withdrawnNotCognition":gone["abstain"],
                "workPreview": {"bytes":len(work["content"].encode("utf8")),"tokens":work["tokens"],
                                "directSourceCount":len(work["input_turns"]),
                                "closureCount":len(work["closure"]),"tokenMode":work["token_mode"]}}
            # These are invariant acceptance checks, not LLM quality thresholds.
            if not all(v for k,v in qualification.items() if k not in ("yearOldStrength","sourceAgeDays","workPreview")):
                raise ValueError("fixture_cognition_invariant_failed:"+json.dumps(qualification,ensure_ascii=False))
            if not 366<=qualification["sourceAgeDays"]<=397:
                raise ValueError("fixture_clock_not_applied")
            for case in CASES:
                tick()
                idx.last=();idx.elapsed=None
                if plan:plan.last=()
                key=uid("case-"+case.name)
                queries=() if plan or case.name=="greeting" else lexical_queries(case.prompt)
                started=perf_counter()
                receipt=runtime.chat(access,op_id=key,prompt=case.prompt,queries=queries)
                answer=runtime.answer(access,key)
                elapsed=(perf_counter()-started)*1000
                ctx=reader.ctx
                retrieved=set(idx.last)
                expected={ids[n] for n in case.source_names}
                used=set(ctx.input_turns)|{v[2] for v in ctx.input_versions}
                info=measured_layers(ctx,case.prompt,budget,idx.last)
                r={
                    "case":case.name,"prompt":case.prompt,"queries":list(plan.last if plan else queries),
                    "targetSources":len(expected),"retrievedTargetsAt5":len(expected & retrieved),
                    "retrievedCountAt5":len(retrieved),"visibleTargets":len(expected & used),
                    "answer":answer,"expectedAbstention":not case.expect,"abstained":answer==ABSTAIN,
                    "answerPass":all(x in answer for x in case.expect) if case.expect else answer==ABSTAIN,
                    "retrievalMs":round(idx.elapsed,3) if idx.elapsed is not None else None,
                    "turnMs":round(elapsed,3),"boundary":receipt.get("recentBoundary","unknown"),
                    **info
                }
                assert info["headroom"]>=0
                if case.name=="withdrawn" and (deleted in used or deleted in retrieved or "VOID-839" in answer):
                    raise ValueError("withdrawn_source_reappeared")
                if case.name=="rescheduled" and (ids["agenda-old"] in used or OLD_DATE in answer):
                    raise ValueError("stale_agenda_reappeared")
                rows.append(r)
            evidence=None
            if evidence_preview:
                # Optional #218 disposable presentation only. It isn't part of the
                # committed-runtime quality metrics or a cross-device assertion.
                from amadeus.web_evidence_context import EvidenceContextPreview
                preview=EvidenceContextPreview(runtime,enabled=True)
                prompt="旧观测灯的识别码与未完成任务是什么？"
                idx.last=()
                start=perf_counter()
                value=preview.generate(access,op_id=uid("local-evidence-preview"),prompt=prompt,queries=("旧观测灯",))
                evidence={"metrics":measured_layers(reader.ctx,prompt,budget,idx.last),
                          "groups":list(value["groups"]),"evidenceLines":value["evidenceLines"],
                          "persisted":value["persisted"],"shared":value["shared"],
                          "turnMs":round((perf_counter()-start)*1000,3)}
                assert not evidence["persisted"] and not evidence["shared"]
            runtime.clear()
            target=sum(r["targetSources"] for r in rows)
            positives=[r for r in rows if r["targetSources"]]
            abstentions=[r for r in rows if r["expectedAbstention"]]
            return {
                "mode":mode,"corpusSeed":seed,"continuityTurns":continuity_turns,"qualityCases":len(rows),
                "evidenceRecallAt5":round(sum(r["retrievedTargetsAt5"] for r in rows)/target,4),
                "evidenceRecallAt5Counts": [sum(r["retrievedTargetsAt5"] for r in rows),target],
                "visibleTargetRecallCounts":[sum(r["visibleTargets"] for r in rows),target],
                "syntheticAnswerAccuracy":[sum(r["answerPass"] for r in positives),len(positives)],
                "syntheticAbstentionAccuracy":[sum(r["answerPass"] for r in abstentions),len(abstentions)],
                "irrelevantRecallCases":[r["case"] for r in abstentions if r["retrievedCountAt5"]],
                "continuity":[recent_kept,max(0,continuity_turns-1)],"boundaries":boundaries,
                "turnLatency":stats([r["turnMs"] for r in rows]),"retrievalLatency":stats([r["retrievalMs"] for r in rows if r["retrievalMs"] is not None]),
                "continuityLatency":stats([r["latencyMs"] for r in continuity]),
                "syntheticGeneratorLatency":stats(reader.elapsed),
                "syntheticPlannerLatency":stats(plan.elapsed) if plan else stats([]),
                "qualification":qualification,"cases":rows,"continuityTrace":continuity,
                "separateEvidencePreview":evidence
            }
    finally:
        if life is not None:life.clear()
        peer.stop();pair.stop()


def run(seed=220, continuity_turns=36, *, evidence_preview=False):
    if not isinstance(seed,int) or not 0<=seed<2**31 or not 2<=continuity_turns<=120:
        raise ValueError("fixture_bounds")
    with TemporaryDirectory(prefix="amadeus-replay220-") as tmp:
        root=Path(tmp)
        result=[replay(root/mode,seed,mode,continuity_turns,evidence_preview) for mode in ("lexical","planner")]
    return {"schema":220,"syntheticOnly":True,"modelCalls":0,"networkCalls":0,
            "limits":{"answerQuality":"rule-emulator-not-LLM","queryPlanner":"disclosed-phrase-map-not-LLM","lexicalBaseline":"literal-keywords-or-original-question",
                      "tokenCount":"estimate-not-model-native","historicalData":"deterministic-generated-fixtures"},
            "caseSpecHash":sha256(json.dumps([c.__dict__ for c in CASES],ensure_ascii=False,sort_keys=True).encode()).hexdigest(),
            "modes":result}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed",type=int,default=220)
    parser.add_argument("--continuity-turns",type=int,default=36)
    parser.add_argument("--evidence-preview",action="store_true",help="also measure isolated #218 one-shot presentation (not a durable answer)")
    args=parser.parse_args()
    print(json.dumps(run(args.seed,args.continuity_turns,evidence_preview=args.evidence_preview),ensure_ascii=False,separators=(",",":")))


if __name__=="__main__":
    main()
