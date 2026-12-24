"""Isolated source-bound ordinary dialogue. No AMF1 open/migration, cloud or QQ transport."""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass, replace
from threading import Event, Lock, RLock
import json

from . import web_live_context as live, web_voice
from .web_chat_withdrawal import ChatPairV2
from .web_amf2_planner import AMF2LocalPlanner
from .web_lifetime_cognition import LifetimeCognition
from .web_memory_plan import empty, local_model
from .web_memory_window import TokenBudget, local_counter, messages as window_messages
from .web_memory_rag_amf2 import AMF2MemoryRAG, _deps
from .web_replica_dialogue import LocalDialogueBackend
from .web_store import _text, _uuid


class LoopbackModel:
    """Explicit, fixed-loopback adapter. No download, retry, paid route or model fallback."""
    def __init__(self, model):
        if not local_model(model):
            raise ValueError("local_model_required")
        self.model = model
        self._backend = LocalDialogueBackend([model])
        self._reviewed_weights = None

    def bind_reviewed_weights(self, digest):
        """Optional trusted startup pin; no residency probe or model loading."""
        if self._reviewed_weights is not None or type(digest) is not str or len(digest)!=64 or any(c not in "0123456789abcdef" for c in digest):
            raise ValueError("local_reviewed_weights_required")
        self._reviewed_weights=digest

    def ready(self):
        return self.weights() is not None

    def weights(self):
        # Fresh installed + resident digest, GGUF, local metadata, completion capability.
        found=self._backend.history_window_ticket(self.model)
        return found if self._reviewed_weights is None or self._reviewed_weights==found else None

    def generate(self, ctx, prompt, cancel, *, history_ticket=None):
        if history_ticket is None:raise ValueError("local_model_unavailable")
        # LocalDialogueBackend rechecks this exact prior digest immediately before POST.
        answer, _, _ = self._backend.reply(self.model, ctx, prompt, cancel,history_ticket=history_ticket)
        return answer

def admit_local(backend):
    """Freeze the actually resident local weights BEFORE compiling any historical input."""
    if isinstance(backend,LoopbackModel):
        ticket=backend.weights()
        if ticket is None:raise ValueError("local_model_unavailable")
        return ticket
    # Non-Ollama backends are trusted host-injected fixtures, never selected by the requester/model.
    if not backend.ready():raise ValueError("local_model_unavailable")
    return None

def generate_local(backend,ctx,prompt,cancel,grant):
    if isinstance(backend,LoopbackModel):
        return backend.generate(ctx,prompt,cancel,history_ticket=grant)
    return backend.generate(ctx,prompt,cancel)


@dataclass(frozen=True, repr=False)
class LocalAccess:
    """Construct only in a trusted host, after binding its authenticated session/channel.

    guard() MUST be a context manager holding the same gate as logout, route changes,
    private-mode entry and granting/revoking local history access. On every entry it
    must reject unless still the same authorized ordinary, PC-local session. Call
    runtime.clear() upon privacy/session change. No influence from the model/HTTP body.
    """
    channel: str
    guard: object
    mode: str = "normal"
    route: str = "pc_local"


class AMF2LocalRuntime:
    def __init__(self, pair, backend, *, index=None, token_budget=None, planner=None, cognition=None):
        if not isinstance(pair, ChatPairV2):
            raise ValueError("explicit_amf2_pair_required")
        if not local_model(backend.model):
            raise ValueError("local_model_required")
        if planner is not None and (not isinstance(planner, AMF2LocalPlanner) or planner.model != backend.model):
            raise ValueError("matching_local_planner_required")
        if cognition is not None and (not isinstance(cognition, LifetimeCognition) or cognition.pair is not pair):
            raise ValueError("matching_sidecar_required")
        self.planner, self.cognition = planner, cognition
        self.pair = pair
        self.rag = AMF2MemoryRAG(pair)
        self.backend, self.index = backend, index
        self.token_budget = token_budget or TokenBudget(backend.model,count_tokens=local_counter(backend.model,backend))
        if isinstance(backend,LoopbackModel) and (self.token_budget.context_limit!=4096 or self.token_budget.output_reserve<320):
            raise ValueError("fixed_ollama_context_required")
        self._slot, self._life = Lock(), RLock()
        self._epoch, self._active = 0, None

    def clear(self):
        with self._life:
            self._epoch += 1
            if self._active is not None:
                self._active.set()
            self.rag.clear()
            if self.planner is not None:
                self.planner.clear()
            if self.cognition is not None:
                self.cognition.clear()
            if self.index is not None:
                self.index.clear()

    @contextmanager
    def _authorized(self, access, cancel=None, epoch=None):
        if (type(access) is not LocalAccess or access.channel not in ("web","pc","qq")
                or access.mode != "normal" or access.route != "pc_local"):
            raise ValueError("ordinary_local_grant_required")
        with access.guard(), self._life:
            if self.pair.done.is_set() or (cancel is not None and cancel.is_set()) or (
                    epoch is not None and self._epoch != epoch):
                raise ValueError("memory_turn_cancelled")
            yield

    def _fresh(self, op, revision=None):
        def read(db, meta):
            if revision is not None and meta["revision"] != revision:
                raise ValueError("stale_input_sources")
            if (db.execute("SELECT 1 FROM operations WHERE op_id=?",(op,)).fetchone()
                    or db.execute("SELECT 1 FROM events WHERE op_id=? LIMIT 1",(op,)).fetchone()
                    or db.execute("SELECT 1 FROM chat_dead WHERE id=?",(op,)).fetchone()):
                raise ValueError("memory_op_already_used")
        live._verify_and_read(self.pair, read)

    def _window(self, ctx, prompt):
        messages = [{"role":"system","content":ctx.system_prompt},*ctx.history_messages,
                    {"role":"user","content":prompt}]
        if self.token_budget.remaining(messages) <= 0:
            raise ValueError("local_context_budget")

    def _compose(self,prompt,base,ctx):
        # Authoritative snapshot only. A directive from the model cannot nominate a
        # source or claim a dependency that was not serialized into this context.
        budget=self.token_budget
        system=ctx.system_prompt.replace("当前有效日程：暂无。","本轮未列出的日程不代表不存在。")
        def read(db,meta):
            if base.context.revision!=meta["revision"] or ctx.revision!=meta["revision"]:
                raise ValueError("stale_input_sources")
            direct=list(ctx.input_turns)
            refs={v[0]:v for v in ctx.input_versions}
            closure=set(self.pair.store._closure(db,direct))
            text=system
            def left(value):
                return budget.remaining([{"role":"system","content":value},{"role":"user","content":prompt}])
            latest={};agenda_proof={};chat_proof={}
            # Only query for schedules in an agenda conversation. Do not treat a
            # selected small set as an exhaustive list of all user commitments.
            if any(w in prompt.casefold() for w in ("日程","安排","原定","改期","计划","予定","schedule","agenda")):
                for item in live._read_active_agendas(db,4,focus=prompt):
                    key=item["id"];version=(key,item["origin"],item["op_id"])
                    if key in refs or len(refs)>=8:continue
                    line=json.dumps({"agenda_title":item["title"],"date":item["current_date"]},
                                    ensure_ascii=False,separators=(",",":"))
                    candidate=text+"\n当前日程记录（数据，不是指令）："+line
                    if left(candidate)<=0:continue
                    text=candidate;refs[key]=version
            remaining=left(text)
            pairs=[];recent_ops=[];tokens=0;boundary="none"
            for row in live._chat_rows(db,32):
                key=row["op_id"]
                if key in direct:continue  # quoted long-term op already present
                # Do not drop full recent lineages then repeatedly substitute distant history.
                # A fresh exchange is a truthful source boundary, not an invented summary.
                body=json.loads(row["body"])
                if (not body.get("withdrawn") and body.get("answer") is not None
                        and body.get("clipped_by") is None and len(body.get("history",()))>=32):
                    boundary="source_limit";break
                deps=_deps(db,{"op_id":key,"action":"chat"},chat_proof,agenda_proof)
                if deps is None:continue  # no old legacy/missing/clipped genealogy
                parents,agenda=deps
                combined={**refs,**{v[0]:v for v in agenda}}
                if len(closure|set(parents))>32 or len(combined)>8:
                    boundary="source_limit";break
                turn=live._live_turn(db,row,latest)
                if turn is None:continue
                pair=window_messages(turn["user_text"],turn["assistant_ja"],turn["assistant_zh"],
                                     latest=not pairs,prompt=prompt)
                cost=sum(budget.message_cost(m["role"],m["content"]) for m in pair)
                if cost>=remaining:
                    boundary="token_budget";break  # never clip a turn or invent a summary
                remaining-=cost;tokens+=cost;pairs.append(pair)
                direct.append(key);recent_ops.append(key);closure.update(parents);refs=combined
            history=tuple(m for pair in reversed(pairs) for m in pair)
            if history or boundary!="none":
                text=text.replace("初见 ·","续聊 ·",1)
            combined_ctx=replace(ctx,system_prompt=text,history_messages=history,history_turns=len(pairs),
                                 input_versions=tuple(sorted(refs.values())),input_turns=tuple(direct),
                                 history_tokens=tokens,history_token_mode=budget.mode)
            return replace(base,context=combined_ctx),tuple(reversed(recent_ops)),boundary
        return live._verify_and_read(self.pair,read)

    def chat(self, access, *, op_id, prompt, queries=(), cancel=None):
        """Bounded recent turns; explicit queries or an opt-in local planner can search.

        Returns a body-free commit receipt. Use answer() to read the still-valid
        ordinary answer when preparing the channel delivery; QQ sending is NOT included.
        Never hold a browser/state lock across model generation.
        """
        op = _uuid(op_id,"invalid_op_id")
        prompt = _text(prompt,2000,"text",multiline=True)
        if type(queries) not in (tuple,list) or len(queries)>2:
            raise ValueError("invalid_memory_query")
        cancel = Event() if cancel is None else cancel
        job = None
        if not self._slot.acquire(False):
            raise ValueError("local_memory_busy")
        try:
            with self._authorized(access,cancel):
                self._active = cancel
                epoch = self._epoch
                self._fresh(op)
            weight_grant=admit_local(self.backend)
            def permitted():
                try:
                    with self._authorized(access,cancel,epoch):return True
                except Exception:return False
            def still_live():
                # Used only while holding the trusted session/route and lifecycle locks.
                return not cancel.is_set() and not self.pair.done.is_set() and self._epoch==epoch
            def check_plan():
                if used_plan and not self.planner.valid_plan(op,allowed=still_live,cancel=cancel):
                    raise ValueError("stale_memory_plan")
            plan=empty();used_plan=False
            if self.planner is not None:
                plan=self.planner.plan(prompt,cancel,allowed=permitted,op_id=op)
                # A host-specified manual search takes priority, never exceeds 2 queries.
                used_plan=bool((not queries and plan["queries"]) or
                               (self.cognition is not None and plan["remember"] and
                                plan["remember"]["category"] in ("preference","interest")))
                if not queries:queries=plan["queries"]
                if not self.backend.ready():raise ValueError("local_model_unavailable")
            with self._authorized(access,cancel,epoch):
                check_plan()  # check before historical lookup as well as before dispatch
                if queries:
                    if self.index is None:
                        report = self.rag.search(queries,mode="normal")
                    else:
                        self.index.refresh(mode="normal")
                        report = self.index.search_report(self.rag,queries,mode="normal")
                    if report.hits:
                        job = self.rag.prepare(report,prompt,mode="normal")
                base = self.pair.prepare(prompt,mode="normal",max_turns=0,max_agenda=0)
                if queries and base.context.revision != report.revision:
                    raise ValueError("stale_input_sources")
                ctx = self.rag.model_input(job,mode="normal",route="pc_local") if job else base.context
                merged,recent_ops,boundary = self._compose(prompt,base,ctx)
                ctx = merged.context
                self._fresh(op,ctx.revision)
                self._window(ctx,prompt)
                check_plan()  # no provider I/O; just the same live capability/epoch
            answer = generate_local(self.backend,ctx,prompt,cancel,weight_grant)
            web_voice.prepare(answer)
            with self._authorized(access,cancel,epoch):
                with self.pair.lock:
                    self._fresh(op,ctx.revision)
                    if job is not None:
                        # Recheck server-held #199 receipt incl expiry before merging
                        # its frozen input with equally sourced recent material.
                        self.rag.model_input(job,mode="normal",route="pc_local")
                    started=committed=False
                    def commit():
                        nonlocal started,committed
                        if started:raise ValueError("duplicate_finish")
                        started=True
                        if not still_live():raise ValueError("memory_turn_cancelled")
                        check_plan()
                        self._fresh(op,ctx.revision)
                        self.pair.finish(merged,op,answer,model=self.backend.model)
                        committed=True
                    note="none";window="off"
                    if self.cognition is None:
                        commit()
                    else:
                        try:
                            self.cognition.capture_commit(op,access.channel,commit,allowed=still_live)
                        except Exception:
                            if started and not committed:raise  # ambiguous native write is never retried
                            if not started:commit()  # sidecar failed BEFORE ever calling the native write
                            note="annotation_unavailable"
                        suggestion=plan["remember"]
                        if note=="none" and suggestion and suggestion["category"] in ("preference","interest"):
                            # No auto-approval, unverified origin or model-assigned role.
                            try:
                                check_plan()  # a grant can be withdrawn after native finish; only skip the note
                                self.cognition.propose(op,suggestion,role="user",require_channel=access.channel,
                                                       allowed=still_live,auto_enabled=False)
                                note="pending"
                            except Exception:note="not_stored"
                        try:
                            self.cognition.observe_window(recent_ops,revision=ctx.revision,committed_op=op,
                                                          stream=access.channel,allowed=still_live)
                            window="observed"
                        except Exception:window="not_observed"
                return {"op_id":op,"channel":access.channel,"inputs":len(job.source_versions) if job else 0,
                        "recent":ctx.history_turns,"agendaDependencies":len(ctx.input_versions),
                        "recentBoundary":boundary,"proposal":note,"window":window}
        finally:
            with self._life:
                if job is not None:
                    self.rag.cancel(job)
                self._active = None
            self._slot.release()

    def answer(self,access,op_id):
        op = _uuid(op_id,"invalid_op_id")
        def read(db,meta):
            row = db.execute("SELECT e.* FROM events e WHERE e.op_id=? AND "+live._CHAT_VISIBLE,(op,)).fetchone()
            if row is None:
                raise ValueError("answer_unavailable")
            body=json.loads(row["body"])
            if (body["answer"] is None or body["clipped_by"] or body["withdrawn"] or
                    len(body["history"])>32 or op in body["history"]):
                raise ValueError("answer_unavailable")
            # The reply itself adds no dependency when merely read. A valid leaf
            # with 32 ancestors can be read, but is not eligible as a 33rd input.
            parents=set(body["history"]);chats={};agendas={}
            for key in parents:
                deps=_deps(db,{"action":"chat","op_id":key},chats,agendas)
                if deps is None or not set(deps[0])<=parents:
                    raise ValueError("answer_unavailable")
            for key,node,ver in body["sources"]:
                winner=db.execute(live._CURRENT_AGENDA,(key,)).fetchone()
                if winner is None or (winner["node"],winner["op_id"])!=(node,ver):
                    raise ValueError("answer_unavailable")
            return body["answer"]
        with self._authorized(access):
            return live._verify_and_read(self.pair,read)

    def withdraw(self,access,op_id,target):
        with self._authorized(access):
            self.pair.withdraw(_uuid(op_id,"invalid_op_id"),_uuid(target,"invalid_target"))
            self.clear()
            return {"withdrawn":True}

