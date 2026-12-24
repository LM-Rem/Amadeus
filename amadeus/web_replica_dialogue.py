"""Explicit local-only Ollama dialogue for the independent PC AMF1 replica."""
from dataclasses import dataclass, field
import json
from threading import Event, Lock, Thread
import time

from . import web, web_compute, web_live_context as context, web_voice
from .web_store import _text, _uuid
from .web_memory_window import CONTEXT_LIMIT


class LocalDialogueBackend(web_compute.OllamaComputeBackend):
    """Use the existing resident+installed local filter and cancellable, fixed-loopback HTTP."""
    def history_window_ticket(self, model):
        from .web_memory_window import local_weight_identity
        if model not in self.allowed:return None
        try:
            return local_weight_identity(model,self._call("/api/tags",None),self._call("/api/ps",None),
                    self._call("/api/show",{"model":model,"verbose":False}),require_resident=True)
        except (ValueError,OSError):
            return None

    def reply(self, model, ctx, prompt, cancel, *, history_ticket=None):
        if cancel.is_set():
            raise ValueError("cancelled")
        if getattr(ctx,"history_token_mode","legacy")!="legacy" and history_ticket is None:
            raise ValueError("model_offline")
        if ((history_ticket is not None and self.history_window_ticket(model)!=history_ticket)
                or history_ticket is None and model not in self.models()):
            raise ValueError("model_offline")
        doc = self._call("/api/chat", {
            "model": model, "stream": False, "think": False, "format": "json",
            "messages": [{"role": "system", "content": ctx.system_prompt}, *ctx.history_messages,
                         {"role": "user", "content": prompt}],
            "options": {"num_predict":320,**({"num_ctx":CONTEXT_LIMIT} if history_ticket else {})},
        }, cancel=cancel)
        msg = doc.get("message")
        if (cancel.is_set() or doc.get("done") is not True or doc.get("model") != model
                or type(msg) is not dict or msg.get("role") != "assistant" or msg.get("tool_calls")):
            raise ValueError("generation_failed")
        from .web_daily_live import _extract_bilingual_fields, _normalize_bilingual
        from .web_live_providers import _strip_json_fences
        content = msg.get("content")
        if type(content) is not str or len(content) > 12000:
            raise ValueError("generation_failed")
        pair = json.loads(_strip_json_fences(content))
        ja, zh, face, motion = _extract_bilingual_fields(pair, include_motion=True)
        answer = _normalize_bilingual(ja, zh)
        web_voice.prepare(answer)
        return answer, context.parse_face(face), context.parse_motion(motion)


@dataclass(repr=False)
class Turn:
    op: str
    model: str
    mode: str
    status: str = "running"
    code: str = ""
    answer: str = ""             # private only; ordinary content always comes from AMF1
    cancel: Event = field(default_factory=Event)
    face: str = "neutral"
    motion: str = "none"
    next_part: int = 0
    selected_voice: str = ""
    speech_off: bool = False


@dataclass(repr=False)
class Room:
    mode: str = "ordinary"
    active: Turn | None = None
    history: list = field(default_factory=list)
    seen: set = field(default_factory=set)
    touched: float = field(default_factory=time.monotonic)


class PCDialogue:
    """All room mutations/commits use the browser gate; never hold it for model I/O."""
    def __init__(self, server, allowed):
        self.server = server
        self.backend = LocalDialogueBackend(allowed)
        self.rooms = {}
        self.context_hook = None  # optional per-server admin profile, never enabled by a normal PC launch
        self.slot = Lock()
        self.speech_slot = Lock()

    def _clear(self, owner):
        room = self.rooms.pop(owner, None)
        if room is not None:
            if room.active is not None:
                room.active.cancel.set()
            room.history.clear()
            room.seen.clear()

    def sweep(self, owners):
        now = time.monotonic()
        for owner, room in list(self.rooms.items()):
            if owner not in owners:
                self._clear(owner)
            elif room.mode == "private" and now - room.touched >= 180 and (room.history or room.active):
                self._clear(owner)
                self.rooms[owner] = Room(mode="private")  # never silently switch to ordinary

    def mode(self, owner):
        room = self.rooms.get(owner)
        return room.mode if room else "ordinary"

    def _parts(self, owner, turn):
        if turn.mode == "private":
            return web_voice.prepare(turn.answer)
        # Only the still-current stored ordinary answer, rechecked against its actual input
        # references in one rollback-checked snapshot. No old/source-withdrawn cached audio.
        def reader(db, meta):
            row=next(iter(context._chat_rows(db,1)),None)
            if (row is None or row["node"]!="pc" or row["op_id"]!=turn.op
                    or context._live_turn(db,row,{}) is None):
                return None
            return json.loads(row["body"])["answer"]
        answer=context._verify_and_read(self.server.replica,reader)
        if answer is None:
            turn.cancel.set();turn.speech_off=True
            raise web._Problem(409,"turn_source_changed")
        return web_voice.prepare(answer)

    def reserve_speech(self,owner,data):
        if set(data)!={"op_id","mode","index","voice"}: raise ValueError("invalid_payload")
        op=_uuid(data["op_id"],"invalid_op_id")
        room=self.rooms.get(owner)
        if room is None or room.mode!=data["mode"] or room.active is None or room.active.op!=op:
            raise web._Problem(404,"turn_not_current")
        t=room.active;index=data["index"];voice=data["voice"]
        if type(voice) is not str or voice not in self.server.tts_voices: raise ValueError("invalid_voice")
        if (t.status!="done" or t.speech_off or t.cancel.is_set() or
                t.selected_voice and t.selected_voice!=voice):
            raise web._Problem(409,"speech_not_current")
        parts=self._parts(owner,t)
        if type(index) is not int or not 0<=index<len(parts) or index!=t.next_part:
            raise web._Problem(409,"segment_out_of_order")
        if not self.speech_slot.acquire(False):
            raise web._Problem(409,"local_voice_busy")  # not consumed in this case
        t.selected_voice=voice;t.next_part+=1
        return t,index,voice,parts[index].ja

    def finish_speech(self,owner,ticket):
        t,index,voice,ja=ticket
        room=self.rooms.get(owner)
        if (room is None or room.active is not t or room.mode!=t.mode or t.speech_off
                or t.cancel.is_set() or t.status!="done" or t.selected_voice!=voice):
            raise web._Problem(409,"speech_not_current")
        parts=self._parts(owner,t)
        if not 0<=index<len(parts) or parts[index].ja!=ja:
            t.speech_off=True;raise web._Problem(409,"turn_source_changed")

    def command(self, owner, action, data):
        room = self.rooms.setdefault(owner, Room())
        if action == "mode":
            if set(data) != {"mode"} or data["mode"] not in ("ordinary","private"):
                raise ValueError("invalid_mode")
            self._clear(owner)
            self.rooms[owner] = Room(mode=data["mode"])
            return {"mode":data["mode"]}
        if action == "clear":
            if data != {}:
                raise ValueError("invalid_payload")
            self._clear(owner)
            self.rooms[owner] = Room(mode=room.mode)
            return {"cleared":True,"mode":room.mode}
        op = _uuid(data.get("op_id"),"invalid_op_id")
        mode = data.get("mode")
        if mode != room.mode:
            raise web._Problem(409,"mode_changed")
        if action in ("show","stop"):
            if set(data) != {"op_id","mode"}:
                raise ValueError("invalid_payload")
            turn = room.active
            if turn is None or turn.op != op:
                if action == "stop":
                    # A very fast Esc can precede the HTTP start request. Stop must win.
                    if len(room.seen) >= 256:
                        room.seen.clear()
                    room.seen.add(op)
                    return {"status":"cancelled","mode":mode}
                raise web._Problem(404,"turn_not_current")
            if action == "stop":
                turn.cancel.set();turn.speech_off=True
                if turn.status == "running": turn.status = "cancelled"
                return {"status":turn.status,"mode":room.mode,"voice_stopped":True}
            presentation={}
            if turn.status=="done":
                parts=self._parts(owner,turn)
                presentation={"parts":[{"ja":p.ja,"zh":p.zh} for p in parts],"face":turn.face,
                              "motion":turn.motion,"voice_stopped":turn.speech_off or turn.cancel.is_set()}
            return {"status":turn.status,"mode":room.mode, **presentation, **({"error":turn.code} if turn.code else {}),
                    **({"answer":turn.answer} if mode == "private" and turn.status == "done" else {})}
        if action != "start" or set(data) != {"op_id","mode","model","text"}:
            raise ValueError("invalid_payload")
        model, prompt = data["model"], _text(data["text"],2000,"text", multiline=True)
        if type(model) is not str or model not in self.backend.allowed:
            raise ValueError("invalid_model")
        pair = self.server.replica
        if mode == "ordinary":
            with pair.lock:
                pair._vector()
                saved = pair.store.compute_committed(op,pair.store.compute_key(model,prompt))
            if saved:
                return {"status":"done","mode":mode}
        if op in room.seen or room.active is not None and room.active.op == op:
            raise web._Problem(409,"previous_turn")
        if not self.slot.acquire(False):
            raise web._Problem(409,"local_model_busy")
        turn = Turn(op,model,mode)
        if room.active:
            room.active.cancel.set()
        room.active = turn
        if len(room.seen) >= 256:
            room.seen.clear()
        room.seen.add(op)
        room.touched = time.monotonic()
        history = tuple(room.history)
        hook = self.context_hook  # bind access policy and persona snapshot to this specific turn
        def work():
            try:
                from .web_memory_window import local_scope
                probe=getattr(self.backend,"history_window_ticket",None)
                ticket=probe(model) if mode=="ordinary" and callable(probe) else None
                with local_scope(model if ticket else "",backend=self.backend) as scope:
                    if hook is not None:
                        ctx = hook.for_dialogue_turn(mode,history,prompt)
                    else:
                        ctx = (context.build_private_context(history,prompt) if mode == "private"
                               else context.build_live_context(pair,prompt))
                    ctx = context.fit_local_history(ctx,prompt,scope)
                answer, face, motion = self.backend.reply(model,ctx,prompt,turn.cancel,
                                        **({"history_ticket":ticket} if ticket else {}))
                with self.server.gate:
                    self.server.prune(time.monotonic())
                    if turn.cancel.is_set() or self.rooms.get(owner) is not room or room.active is not turn:
                        return
                    if self.context_hook is not hook or (hook is not None and not hook.is_current(ctx.persona_revision)):
                        raise ValueError("stale_persona")
                    if mode == "ordinary":
                        pair.state("_computed_chat_with_sources", (model,{"op_id":op,"text":prompt},
                                                                  answer,ctx.input_versions))
                    else:
                        room.history.append((prompt,answer))
                        del room.history[:-4]
                        turn.answer = answer
                    room.touched = time.monotonic()
                    turn.face=context.parse_face(face);turn.motion=context.parse_motion(motion)
                    turn.status = "done"
            except Exception as exc:
                with self.server.gate:
                    turn.status = "cancelled" if turn.cancel.is_set() else "failed"
                    turn.code = next((k for k in ("model_offline","stale_input_sources","stale_persona","memory_input_over_budget")
                                      if exc.args == (k,)), "local_generation_failed")
            finally:
                self.slot.release()
        try:
            Thread(target=work,name="amadeus-pc-local-turn",daemon=True).start()
        except BaseException:
            self.slot.release()
            room.active = None
            raise
        return {"status":"running","mode":mode}

