"""Same-generation s5 QQ media decision, source-bound and default absent.

Only a trusted QQ host can instantiate this per-turn scope. No independent model
decision, cloud path, image/file/recipient hints, tool or durable cognition.
"""
from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256
import json

from . import qq_intent,web_voice,web_live_context as live
from .qq_media import StickerCatalog
from .web_amf2_runtime import LoopbackModel
from .web_component_bridge_model import ComponentBridgeModel
from .web_memory_component_store import ComponentStore,Ref
from .web_memory_window import CONTEXT_LIMIT
from .web_store import _uuid

NONE={"voice":False,"sticker_id":None}


def _hash(x):return sha256(x).hexdigest()


def _parse(text):
    from .web_live_providers import _strip_json_fences
    from .web_memory_plan import strict_json
    if type(text) is not str or not 0<len(text)<=12000:raise ValueError("qq_media_generation_failed")
    try:return strict_json(_strip_json_fences(text))
    except (ValueError,TypeError,RecursionError):raise ValueError("qq_media_generation_failed") from None


def _reply(obj,options):
    from .web_daily_live import _extract_bilingual_fields,_normalize_bilingual
    ja,zh,face,motion=_extract_bilingual_fields(obj,include_motion=True)
    answer=_normalize_bilingual(ja,zh);web_voice.prepare(answer)
    # Optional media hint only from the same top-level bilingual JSON. A
    # wrapped/legacy response still has its text, never a guessed action.
    qq=obj.get("qq") if type(obj) is dict and {"ja","zh"}<=obj.keys() else None
    return answer,live.parse_face(face),live.parse_motion(motion),qq_intent.parse_action(qq,options)


def _sticker_fingerprints(catalog):
    out={}
    if catalog is not None:
        for sid in catalog.ids:
            try:out[sid]=_hash(catalog.get(sid).data)
            except ValueError:continue
    return out


def _messages(ctx,prompt,options):
    msgs=[{"role":"system","content":ctx.system_prompt},*map(dict,ctx.history_messages),{"role":"user","content":prompt}]
    qq_intent.extend_prompt(msgs,options)
    return msgs


@dataclass(frozen=True,repr=False)
class QQMediaReceipt:
    """No media content copied. Only the actual selected, committed source and
    owner-scoped options can authorize a later upload/send after revalidation."""
    source:Ref
    text_digest:str
    voice:bool
    sticker_id:str|None
    sticker_digest:str|None
    scope:object

    def permits(self,kind,*,runtime,catalog=None):
        if type(self.scope) is not QQMediaTurn:return False
        return self.scope.permits(self,kind,runtime=runtime,catalog=catalog)


class QQMediaTurn:
    """Single trusted QQ generation. Object identity is an ephemeral ticket;
    no serialized caller/model flags are permission. Callback allowed() is the
    same stable owner/route/media grant gate used by send.
    """
    def __init__(self,*,operation,runtime,allowed,allow_voice=False,catalog=None,fixture_reply=None):
        from .web_component_evidence_reply import ComponentEvidenceReply
        if (not isinstance(runtime,ComponentEvidenceReply) or type(allow_voice) is not bool or not callable(allowed)
                or catalog is not None and type(catalog) is not StickerCatalog):
            raise ValueError("trusted_qq_media_required")
        self.operation=_uuid(operation,"invalid_op_id")
        self.runtime=runtime;self.store=runtime.store;self.backend=runtime.backend
        self.allowed=allowed;self.catalog=catalog
        self.stickers=_sticker_fingerprints(catalog)
        self.options=qq_intent.normalize_options({"allow_voice":allow_voice,"sticker_ids":list(self.stickers)})
        if self.options is None:raise ValueError("invalid_qq_media_options")
        if fixture_reply is not None:
            from .web_component_daily import Fixture
            if type(self.backend) is not Fixture or not callable(fixture_reply):
                raise ValueError("synthetic_qq_model_only")
        elif not isinstance(self.backend,LoopbackModel):
            raise ValueError("local_qq_media_model_required")
        self.fixture_reply=fixture_reply
        self._sent=False;self._result=None;self._receipt=None;self._persona=None;self._persona_rev=None;self._weights=None

    def valid_for(self,runtime,op,channel):
        return (runtime is self.runtime and runtime.backend is self.backend and runtime.store is self.store
                and op==self.operation and channel=="qq" and not self._sent and self._receipt is None)

    def budget_system(self,system):
        msgs=[{"role":"system","content":system}]
        qq_intent.extend_prompt(msgs,self.options)
        return msgs[0]["content"]

    def _permission(self):
        try:return self.allowed() is True
        except Exception:return False

    def _weights_current(self,weights):
        try:
            if self.fixture_reply is not None:return weights is None and self.backend.ready() is True
            return weights is not None and self.backend.weights()==weights
        except Exception:return False

    def generate(self,ctx,prompt,cancel,weights,*,persona_provider,persona_revision):
        if self._sent:raise ValueError("qq_media_already_generated")
        self._sent=True
        # If the media scope was revoked before dispatch, don't serialize old
        # directory options. Caller refuses rather than runs a second model.
        if cancel.is_set() or not self._permission() or not self._weights_current(weights):
            raise ValueError("qq_media_permission_changed")
        self._persona,self._persona_rev,self._weights=persona_provider,persona_revision,weights
        b=self.backend
        if self.fixture_reply is not None:
            # The explicitly synthetic model returns one combined JSON, not a
            # second callback asking how to render an already finished answer.
            obj=_parse(self.fixture_reply(_messages(ctx,prompt,self.options),cancel))
            answer,face,motion,action=_reply(obj,self.options)
        elif isinstance(b,ComponentBridgeModel):
            # Existing PC worker appends exactly the same hint from qq_options;
            # server budget accounted for it, but never doubles it on the wire.
            messages=[{"role":"system","content":ctx.system_prompt},*ctx.history_messages,{"role":"user","content":prompt}]
            result=b._hub.run_llm_local_history(b.model,messages,cancel,qq_options=self.options,history_ticket=weights)
            answer,face,motion,action=result
            web_voice.prepare(answer)
            action=qq_intent.parse_action(action,self.options)
        else:
            # Exact verified resident local HTTP once, with the combined
            # bilingual/face/motion/QQ JSON. No call to any cloud or planner.
            doc=b._backend._call("/api/chat",{"model":b.model,"stream":False,"think":False,"format":"json",
                   "messages":_messages(ctx,prompt,self.options),"options":{"num_predict":320,"num_ctx":CONTEXT_LIMIT}},cancel=cancel)
            msg=doc.get("message")
            if (cancel.is_set() or doc.get("done") is not True or doc.get("model")!=b.model or
                    type(msg) is not dict or msg.get("role")!="assistant" or msg.get("tool_calls")):
                raise ValueError("qq_media_generation_failed")
            answer,face,motion,action=_reply(_parse(msg.get("content")),self.options)
        if cancel.is_set() or not self._weights_current(weights):
            raise ValueError("qq_media_model_changed")
        # If media permission changes during valid ordinary text inference,
        # return the text only. Never trigger another call for a media decision.
        if not self._permission():action=NONE.copy()
        # Optional presentation mailbox uses its own explicit host op binding.
        pose=getattr(b,"presentation",None)
        if pose is not None:pose.record(answer,face,motion)
        self._result=(_hash(answer.encode("utf8")),action)
        return answer

    def _persona_current(self,runtime):
        p=self._persona
        try:return runtime.persona_provider is p and (p is None or p.is_current(self._persona_rev))
        except Exception:return False

    def committed(self,runtime,ref):
        """After actual native commit only. Denied/failed media never rewrites
        the ordinary answer or makes a previously committed text 'retryable'."""
        if (runtime is not self.runtime or self._receipt is not None or not self._sent or self._result is None or
                type(ref) is not Ref or ref.kind!="assistant" or ref.operation!=self.operation or
                not self._permission() or not self._persona_current(runtime) or
                not self._weights_current(self._weights)):
            return None
        proof,action=self._result
        self._result=None
        actual=self.store.describe(ref,mode="normal")
        if proof!=_hash(actual.text.encode("utf8")):return None
        sid=action["sticker_id"]
        sticker=self.stickers.get(sid)
        if sid is not None and not sticker:sid=None
        self._receipt=QQMediaReceipt(ref,proof,action["voice"] is True,sid,sticker,self)
        return self._receipt

    def permits(self,receipt,kind,*,runtime,catalog=None):
        # The caller also checks freshness, owner route and source immediately
        # before synthesis, upload, and message send. This method checks the
        # exact durable answer, role version, model weight and sticker bytes.
        if (receipt is not self._receipt or runtime is not self.runtime or runtime.backend is not self.backend or
                not self._permission() or not self._persona_current(runtime) or not self._weights_current(self._weights)):
            return False
        try:
            actual=self.store.describe(receipt.source,mode="normal")
            if _hash(actual.text.encode("utf8"))!=receipt.text_digest:return False
            if kind=="voice":return receipt.voice is True and self.options["allow_voice"] is True
            if kind=="sticker":
                return (receipt.sticker_id is not None and catalog is self.catalog and
                        _hash(catalog.get(receipt.sticker_id).data)==receipt.sticker_digest)
        except (ValueError,AttributeError,OSError):return False
        return False

