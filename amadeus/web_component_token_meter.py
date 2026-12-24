"""Explicit same-GGUF/native-template prompt token metering, never sample scaling.

No default file opens, downloads, inference, or model loading. A reviewed
contract is supplied by a trusted local operator, not the HTTP user or LLM.
The exact layer and serving version must match, or use the old conservative
budget. Only the two literal templates below are supported, not arbitrary Go
templates; a known model name is insufficient. GGUF vocabulary-only loading
is an explicit separate operation, no GPU layers or generation context.
"""
from contextlib import contextmanager
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from threading import RLock
import json
import re
import stat

from .web_memory_window import TokenBudget,CONTEXT_LIMIT,OUTPUT_RESERVE,local_weight_identity
from .web_memory_plan import local_model,strict_json

_MARGIN=24
_MAX_TEXT_BYTES=256*1024
_MAX_MANIFEST=256*1024
_MAX_WEIGHT=128*1024**3
_HEX=re.compile(r"[0-9a-f]{64}")
_VERSION=re.compile(r"[0-9A-Za-z][0-9A-Za-z.+_-]{0,63}")
_PROTOCOL="amadeus-ollama-chat-json-no-tools-think-false-4096-v1"
# These exact literals are audited for the constrained wire shape. They are
# NOT claimed to be the user's actual installed Gemma/Qwen template.
CHATML_TEMPLATE='{{range .Messages}}<|im_start|>{{.Role}}\n{{.Content}}<|im_end|>\n{{end}}<|im_start|>assistant\n'
GEMMA_MERGED_TEMPLATE=('{{range $i, $m := .Messages}}{{if eq $m.Role "system"}}<start_of_turn>user\n'
    '{{$m.Content}}\n\n{{else if eq $m.Role "user"}}{{if ne $i 1}}<start_of_turn>user\n{{end}}'
    '{{$m.Content}}<end_of_turn>\n{{else if eq $m.Role "assistant"}}<start_of_turn>model\n'
    '{{$m.Content}}<end_of_turn>\n{{end}}{{end}}<start_of_turn>model\n')
TEMPLATES={"chatml-literal-v1":CHATML_TEMPLATE,"gemma-merged-first-system-v1":GEMMA_MERGED_TEMPLATE}


def digest(value):
    if type(value) is not bytes:raise ValueError("token_meter_bytes_required")
    return sha256(value).hexdigest()


def _hex(x):return type(x) is str and _HEX.fullmatch(x) is not None


@dataclass(frozen=True)
class MeterReview:
    """Explicit reviewed serving-engine/tokenizer equivalence for one manifest.

    review_id is an external operator review receipt, NOT a signature or proof
    inferred from actual prompt_eval_count observations. An operator must
    verify native tokenizer behavior and template/server version beforehand.
    No automatic contract exists for any current production model.
    """
    model:str
    manifest_sha:str
    gguf_sha:str
    template_sha:str
    serializer:str
    ollama_version:str
    native_version:str
    review_id:str
    protocol:str=_PROTOCOL

    def __post_init__(self):
        if (not local_model(self.model) or not all(_hex(v) for v in
                (self.manifest_sha,self.gguf_sha,self.template_sha,self.review_id)) or
                self.serializer not in TEMPLATES or
                self.template_sha!=digest(TEMPLATES[self.serializer].encode("utf8")) or
                type(self.ollama_version) is not str or not _VERSION.fullmatch(self.ollama_version) or
                type(self.native_version) is not str or not _VERSION.fullmatch(self.native_version) or
                self.protocol!=_PROTOCOL):
            raise ValueError("invalid_meter_review")


def wire_messages(system,history,prompt):
    """Same text-only request serializer used by LocalDialogueBackend."""
    return ({"role":"system","content":system},*tuple(dict(m) for m in history),{"role":"user","content":prompt})


def render_chat(serializer,messages):
    """Exact full prompt text for a known literal template and normal chat lane."""
    if serializer not in TEMPLATES or type(messages) not in (list,tuple) or not 2<=len(messages)<=66 or len(messages)%2:
        raise ValueError("unverified_chat_shape")
    total=0;rows=[]
    for i,m in enumerate(messages):
        expected="system" if i==0 else "user" if i%2 else "assistant"
        if (type(m) is not dict or set(m)!={"role","content"} or m["role"]!=expected or type(m["content"]) is not str):
            raise ValueError("unverified_chat_shape")
        total+=len(m["content"].encode("utf8"))
        if total>_MAX_TEXT_BYTES:raise ValueError("meter_input_bound")
        rows.append((expected,m["content"]))
    if serializer=="chatml-literal-v1":
        result="".join("<|im_start|>"+r+"\n"+t+"<|im_end|>\n" for r,t in rows)+"<|im_start|>assistant\n"
    else:
        result="<start_of_turn>user\n"+rows[0][1]+"\n\n"+rows[1][1]+"<end_of_turn>\n"
        result+="".join("<start_of_turn>"+("model" if r=="assistant" else "user")+"\n"+t+"<end_of_turn>\n" for r,t in rows[2:])
        result+="<start_of_turn>model\n"
    if len(result.encode("utf8"))>_MAX_TEXT_BYTES:raise ValueError("meter_input_bound")
    return result


def live_matches(review,expected_weights,metadata):
    """Fresh same-resident manifest, exact template bytes, version and no hidden messages."""
    try:
        if type(review) is not MeterReview or expected_weights!=review.manifest_sha or type(metadata) is not dict:
            return False
        show=metadata["show"];version=metadata["version"]
        return (local_weight_identity(review.model,metadata["tags"],metadata["resident"],show,require_resident=True)==expected_weights
                and type(version) is dict and version.get("version")==review.ollama_version
                and type(show.get("template")) is str and show["template"]==TEMPLATES[review.serializer]
                and digest(show["template"].encode("utf8"))==review.template_sha
                and not show.get("system") and not show.get("messages") and not show.get("tools"))
    except (KeyError,TypeError,ValueError,UnicodeError):return False


def _regular(value,max_size):
    p=Path(value)
    if (not p.is_absolute() or str(p).startswith(("//","\\"))
            or ".." in p.parts or p.resolve(strict=True)!=p):
        raise ValueError("meter_local_regular_required")
    st=p.lstat()
    if not stat.S_ISREG(st.st_mode) or not 0<st.st_size<=max_size:
        raise ValueError("meter_local_regular_required")
    return p,st


def _signature(st):
    return (st.st_dev,st.st_ino,st.st_size,st.st_mtime_ns,st.st_ctime_ns)


def _sha_file(p,st):
    h=sha256()
    with p.open("rb") as f:
        import os
        fd_before=os.fstat(f.fileno())
        # Windows path stat vs open-handle stat can report different ctime
        # fields for the same file. Compare stable identity/size/mtime across
        # APIs, and the FULL same-API signature again after hashing.
        if _signature(fd_before)[:4]!=_signature(st)[:4]:raise ValueError("meter_asset_changed")
        if f.read(4)!=b"GGUF":raise ValueError("meter_gguf_required")
        h.update(b"GGUF")
        while chunk:=f.read(1024*1024):h.update(chunk)
        if _signature(os.fstat(f.fileno()))!=_signature(fd_before):raise ValueError("meter_asset_changed")
    if _signature(p.lstat())!=_signature(st):raise ValueError("meter_asset_changed")
    return h.hexdigest()


@dataclass(frozen=True,repr=False)
class _AssetProof:
    manifest:Path
    manifest_signature:tuple
    gguf:Path
    gguf_signature:tuple
    review:MeterReview
    def current(self):
        try:
            return (_signature(self.manifest.lstat())==self.manifest_signature
                    and _signature(self.gguf.lstat())==self.gguf_signature
                    and self.manifest.resolve(strict=True)==self.manifest
                    and self.gguf.resolve(strict=True)==self.gguf)
        except OSError:return False


def verify_assets(review,manifest_path,gguf_path,*,allow_weight_read=False):
    """Explicit expensive local blob hashing only; NEVER a default path."""
    if type(review) is not MeterReview or allow_weight_read is not True:
        raise ValueError("explicit_meter_asset_read_required")
    mp,ms=_regular(manifest_path,_MAX_MANIFEST);gp,gs=_regular(gguf_path,_MAX_WEIGHT)
    raw=mp.read_bytes()
    if _signature(mp.lstat())!=_signature(ms) or digest(raw)!=review.manifest_sha:
        raise ValueError("meter_manifest_mismatch")
    obj=strict_json(raw.decode("utf8"))
    if type(obj) is not dict or obj.get("schemaVersion")!=2 or type(obj.get("layers")) is not list:
        raise ValueError("meter_manifest_shape")
    layers=obj["layers"];model=[];template=[]
    if len(layers)>16:raise ValueError("meter_manifest_shape")
    harmless={"application/vnd.ollama.image.params","application/vnd.ollama.image.license"}
    for layer in layers:
        if (type(layer) is not dict or type(layer.get("digest")) is not str or not layer["digest"].startswith("sha256:")
                or not _hex(layer["digest"][7:]) or type(layer.get("size")) is not int or layer["size"]<=0):
            raise ValueError("meter_manifest_shape")
        kind=layer.get("mediaType")
        if kind=="application/vnd.ollama.image.model":model.append(layer)
        elif kind=="application/vnd.ollama.image.template":template.append(layer)
        elif kind not in harmless:raise ValueError("meter_unreviewed_layer")
    # No hidden system/message/projector/adapter layer can change the contract.
    if (len(model)!=1 or len(template)!=1 or model[0]["digest"]!="sha256:"+review.gguf_sha
            or model[0]["size"]!=gs.st_size or template[0]["digest"]!="sha256:"+review.template_sha
            or template[0]["size"]!=len(TEMPLATES[review.serializer].encode("utf8"))):
        raise ValueError("meter_layer_mismatch")
    if _sha_file(gp,gs)!=review.gguf_sha:raise ValueError("meter_gguf_digest_mismatch")
    return _AssetProof(mp,_signature(ms),gp,_signature(gs),review)


class _NativeGGUF:
    """Optional modern llama_cpp vocabulary-only tokenizer; no llama context/GPU.

    Unknown library/API/version fails closed. The reviewed serving-engine
    compatibility is an explicit operator prerequisite, not guessed from the
    library version alone.
    """
    def __init__(self,proof):
        if type(proof) is not _AssetProof or not proof.current():raise ValueError("meter_asset_changed")
        self._gate=RLock();self._model=None;self._vocab=None
        try:
            import llama_cpp as native
            version=getattr(native,"__version__",None)
            if version!=proof.review.native_version:raise ValueError("meter_native_version_mismatch")
            # No llama context creation; only the exact GGUF model vocabulary.
            required=("llama_model_default_params","llama_model_load_from_file","llama_model_get_vocab",
                      "llama_tokenize","llama_model_free","llama_token")
            if any(not hasattr(native,n) for n in required):raise ValueError("meter_native_api_unavailable")
            params=native.llama_model_default_params();params.vocab_only=True;params.n_gpu_layers=0
            if not params.vocab_only or params.n_gpu_layers!=0:raise ValueError("meter_vocab_only_required")
            self._native=native;self._model=native.llama_model_load_from_file(str(proof.gguf).encode("utf8"),params)
            if not self._model:raise ValueError("meter_native_load_failed")
            self._vocab=native.llama_model_get_vocab(self._model)
            if not self._vocab or not proof.current():
                self.close();raise ValueError("meter_native_load_failed")
        except ImportError:raise ValueError("meter_native_unavailable") from None
        except BaseException:
            self.close();raise

    def count(self,text,add_special):
        with self._gate:
            if not self._model or not self._vocab:raise ValueError("meter_native_closed")
            data=text.encode("utf8")
            if len(data)>_MAX_TEXT_BYTES:raise ValueError("meter_input_bound")
            n=max(16,len(data)+8)
            for _ in range(2):
                if n>_MAX_TEXT_BYTES+256:raise ValueError("meter_token_bound")
                out=(self._native.llama_token*n)()
                size=self._native.llama_tokenize(self._vocab,data,len(data),out,n,add_special,True)
                if type(size) is not int:raise ValueError("meter_count_invalid")
                if size>=0:
                    if size>n or any(out[i]<0 for i in range(size)):raise ValueError("meter_count_invalid")
                    return size
                n=-size
            raise ValueError("meter_count_invalid")

    def close(self):
        with self._gate:
            if self._model:
                self._native.llama_model_free(self._model);self._model=None;self._vocab=None


class VerifiedTokenBudget(TokenBudget):
    """One turn lease, with sticky conservative fallback and final full-message gate.

    The whole rendered input is measured (including all role/turn markers and
    generation prefix), both native special modes; fixed structural ceiling
    margin applies only to the reviewed wire/serving contract. It is not learned
    from a real sample. No changes to context limit or output reservation.
    """
    def __init__(self,review,count,probe,expected_weights,*,_fixture=False):
        if type(review) is not MeterReview or not callable(count) or not callable(probe):
            raise ValueError("invalid_meter_lease")
        super().__init__(review.model,context_limit=CONTEXT_LIMIT,output_reserve=OUTPUT_RESERVE)
        self.review=review;self._count_native=count;self._probe=probe;self._expected=expected_weights
        self.fixture=_fixture;self._reason=None;self.last_input=None
        self._old=TokenBudget(review.model)
        if not self._current():self.disable("identity_or_template_unverified")

    def _current(self):
        try:return live_matches(self.review,self._expected,self._probe())
        except Exception:return False
    def disable(self,reason):
        if self._reason is None:self._reason=reason
    @property
    def mode(self):
        return "verified_template_native" if self._reason is None else "conservative_estimate"
    def _n(self,text,special):
        value=self._count_native(text,special)
        if type(value) is not int or not 0<=value<=_MAX_TEXT_BYTES+256 or text and value==0:
            raise ValueError("meter_count_invalid")
        return value
    def count(self,text):
        if type(text) is not str:raise ValueError("invalid_memory_text")
        if not text:return 0
        if self._reason is None:
            try:return self._n(text,False)
            except Exception:self.disable("counter_failed")
        return self._old.count(text)
    def _prompt_tokens(self,messages):
        rendered=render_chat(self.review.serializer,messages)
        # Explicitly count the complete literal sequence, not message_cost
        # sums; BPE/SentencePiece merges across boundaries are real.
        return max(self._n(rendered,False),self._n(rendered,True))+_MARGIN
    def headroom(self,messages):
        # Lifetime selection uses remaining(()) as a capacity-only ceiling.
        # It is not a serialized chat and must neither claim exact structure
        # nor retire the verified lease. Actual dispatch never accepts it.
        if type(messages) in (list,tuple) and not messages:return self._old.headroom(messages)
        if self._reason is None:
            try:
                self.last_input=self._prompt_tokens(messages)
                return self.context_limit-self.output_reserve-self.last_input
            except Exception:self.disable("counter_or_wire_unverified")
        room=self._old.headroom(messages)
        self.last_input=self.context_limit-self.output_reserve-room
        return room
    def recheck(self,messages):
        """Immediately before dispatch. If identity changes, re-count entire
        already-built context conservatively; never send the excess."""
        if type(messages) not in (list,tuple) or not messages:return False
        if self._reason is None and not self._current():self.disable("identity_or_template_changed")
        return self.headroom(messages)>0
    def diagnostic(self,messages,*,actual_prompt_eval_count=None):
        if actual_prompt_eval_count is not None and (type(actual_prompt_eval_count) is not int or actual_prompt_eval_count<0):
            raise ValueError("invalid_actual_token_count")
        old=self.context_limit-self.output_reserve-self._old.headroom(messages)
        estimated=self.context_limit-self.output_reserve-self.headroom(messages)
        # Observations are never used as a ratio, threshold or next-turn count.
        return {"mode":self.mode,"estimated_input":estimated,"conservative_input":old,
                "actual_prompt_eval_count":actual_prompt_eval_count,"fallback_reason":self._reason,
                "observation_exceeds_estimate":actual_prompt_eval_count is not None and actual_prompt_eval_count>estimated,
                "context_limit":self.context_limit,"output_reserve":self.output_reserve}


class ResidentTokenMeter:
    """Trusted exact backend + explicitly opened same-blob native vocabulary."""
    def __init__(self,backend,review,proof,native):
        from .web_amf2_runtime import LoopbackModel
        from .web_component_speech import ComponentPresentedLoopbackModel
        from .web_replica_dialogue import LocalDialogueBackend
        if (type(backend) not in (LoopbackModel,ComponentPresentedLoopbackModel) or
                type(backend._backend) is not LocalDialogueBackend or type(review) is not MeterReview or
                type(proof) is not _AssetProof or proof.review!=review or type(native) is not _NativeGGUF or
                backend.model!=review.model):raise ValueError("direct_reviewed_meter_required")
        self.backend,self.review,self.proof,self.native=backend,review,proof,native
    @classmethod
    @contextmanager
    def open(cls,backend,review,manifest_path,gguf_path,*,allow_weight_read=False):
        # Check type before any file read. This operation is never implicit.
        from .web_amf2_runtime import LoopbackModel
        from .web_component_speech import ComponentPresentedLoopbackModel
        from .web_replica_dialogue import LocalDialogueBackend
        if (allow_weight_read is not True or type(review) is not MeterReview or
                type(backend) not in (LoopbackModel,ComponentPresentedLoopbackModel) or
                type(backend._backend) is not LocalDialogueBackend or backend.model!=review.model):
            raise ValueError("explicit_reviewed_meter_required")
        import importlib.util
        if importlib.util.find_spec("llama_cpp") is None:raise ValueError("meter_native_unavailable")
        if not live_matches(review,review.manifest_sha,cls._metadata(backend,review)):
            raise ValueError("meter_live_review_mismatch")
        proof=verify_assets(review,manifest_path,gguf_path,allow_weight_read=True)
        native=_NativeGGUF(proof)
        try:yield cls(backend,review,proof,native)
        finally:native.close()
    @staticmethod
    def _metadata(backend,review):
        b=backend._backend
        return {"tags":b._call("/api/tags",None),"resident":b._call("/api/ps",None),
                "show":b._call("/api/show",{"model":review.model,"verbose":False}),
                "version":b._call("/api/version",None)}
    def _probe(self):
        if not self.proof.current() or not self.native._model:return {}
        return self._metadata(self.backend,self.review)
    def budget(self,weights):
        return VerifiedTokenBudget(self.review,self.native.count,self._probe,weights)


def fixture_budget(review,count,probe,weights):
    """Explicit non-product deterministic fixture. Never a ResidentTokenMeter."""
    return VerifiedTokenBudget(review,count,probe,weights,_fixture=True)


def resident_token_meters(backends,meters=()):
    """Exact already-opened per-model meter mapping; host does not own file IO."""
    if (type(backends) not in (tuple,list) or type(meters) not in (tuple,list) or len(meters)>4
            or any(type(m) is not ResidentTokenMeter for m in meters)):
        raise ValueError("invalid_resident_token_meters")
    found={}
    for m in meters:
        if m.review.model in found or not any(b is m.backend for b in backends):
            raise ValueError("invalid_resident_token_meters")
        found[m.review.model]=m
    return found
