"""Per-request NEW local text route window; no network, model calls, or memory I/O."""
from contextlib import contextmanager
from contextvars import ContextVar
from functools import lru_cache
import json
import os
from pathlib import Path
import re
import stat

MAX_TURNS = 32  # safety ceiling, not a target or a guaranteed dialogue depth
CONTEXT_LIMIT = 4096
OUTPUT_RESERVE = 384  # actual ordinary Ollama reply requests num_predict=320
_SCOPE = ContextVar("amadeus_local_memory_window", default=None)
_KANA = re.compile(r"[ぁ-ゖァ-ヺ]")
_MODEL = re.compile(r"[a-z0-9][a-z0-9_.:-]{0,127}\Z", re.I | re.ASCII)


def local_weight_identity(model, tags, resident, info, *, require_resident=False):
    """Pure identity check over *fresh* loopback metadata; no file/model load and no inference."""
    if (not isinstance(model, str) or not _MODEL.fullmatch(model) or "cloud" in model.lower()
            or "embed" in model.lower() or any(type(d) is not dict for d in (tags, resident, info))):
        return None
    def local(row):
        return type(row) is dict and not any(row.get(k) for k in ("remote_model","remote_host","remote"))
    if not local(info) or not isinstance(info.get("capabilities"), list) or "completion" not in info["capabilities"]:
        return None
    metadata=info.get("model_info")
    if type(metadata) is not dict or not isinstance(metadata.get("general.architecture"),str) or not metadata["general.architecture"]:
        return None
    rows, loaded=tags.get("models"), resident.get("models")
    if type(rows) is not list or type(loaded) is not list:
        return None
    tag=[r for r in rows if type(r) is dict and r.get("name")==model]
    active=[r for r in loaded if type(r) is dict and r.get("name")==model]
    if len(tag)!=1 or not local(tag[0]) or len(active)>1 or (require_resident and not active):
        return None
    t=tag[0]; digest=t.get("digest")
    if (not isinstance(digest,str) or not re.fullmatch("[0-9a-f]{64}",digest)
            or type(t.get("details")) is not dict or t["details"].get("format")!="gguf"
            or type(t.get("size")) is not int or t["size"]<=1024*1024
            or any(not local(r) or r.get("digest")!=digest for r in active)):
        return None
    return digest


@lru_cache(maxsize=2)
def _load_json_tokenizer(path, size, mtime):
    from tokenizers import Tokenizer  # optional; local file only, never from_pretrained
    tok = Tokenizer.from_file(path)
    if tok.truncation or tok.padding:
        # Counts must reflect complete, unpadded content.
        tok.no_truncation()
        tok.no_padding()
    return lambda text: len(tok.encode(text,add_special_tokens=False).ids)


def local_counter(model, backend=None):
    """Trust only a native counter explicitly bound to this model or a declared local JSON file."""
    native = getattr(backend,"memory_token_counter",None) if backend is not None else None
    if callable(native):
        try:
            count = native(model)
            if callable(count):return count
        except Exception:
            pass
    if not model or os.environ.get("AMADEUS_MEMORY_TOKENIZER_MODEL") != model:
        return None
    try:
        path=Path(os.environ.get("AMADEUS_MEMORY_TOKENIZER_JSON",""))
        # Reject UNC, device paths and shared mounts masquerading as relative paths.
        if (not path.is_absolute() or str(path).startswith(("//", "\\")) or path.name != "tokenizer.json"
                or ".." in path.parts or path.resolve(strict=True)!=path):return None
        st=path.lstat()
        if not stat.S_ISREG(st.st_mode) or not 0<st.st_size<=64*1024*1024:return None
        return _load_json_tokenizer(str(path),st.st_size,st.st_mtime_ns)
    except Exception:
        return None


class TokenBudget:
    """Exact local text token counts if bound; chat template cost is always a conservative estimate."""
    def __init__(self, model="", *, count_tokens=None, context_limit=CONTEXT_LIMIT, output_reserve=OUTPUT_RESERVE):
        if (type(context_limit) is not int or not 64<=context_limit<=131072 or type(output_reserve) is not int
                or not 0<=output_reserve<context_limit or count_tokens is not None and not callable(count_tokens)):
            raise ValueError("invalid_memory_token_budget")
        self.model, self.context_limit, self.output_reserve = model,context_limit,output_reserve
        self._counter, self._fallback = count_tokens, False

    @property
    def mode(self):
        return "conservative_estimate" if self._counter is None or self._fallback else "model_content_estimated_framing"

    def count(self, text):
        if type(text) is not str:raise ValueError("invalid_memory_text")
        if not text:return 0
        if self._counter is not None:
            try:
                amount=self._counter(text)
                if type(amount) is int and amount>0:return amount
            except Exception:
                pass
            self._fallback=True
        # Dense Chinese/Japanese often consumes fewer than its three UTF-8 bytes in a
        # multilingual tokenizer. Budget two tokens per common Han/kana, one per ASCII
        # byte (including punctuation), full byte cost for other Unicode. This is an
        # estimate, never an exact cap across arbitrary unknown vocabularies.
        return sum(2 if ("\u3400"<=c<="\u9fff" or "\u3040"<=c<="\u30ff")
                   else len(c.encode("utf8",errors="replace")) for c in text)

    def message_cost(self, role, content):
        return 12 + self.count(role) + self.count(content)

    def headroom(self, messages):
        """Signed spare input tokens after mandatory content, framing and the reserved reply."""
        return self.context_limit-self.output_reserve-24-sum(
            self.message_cost(m["role"],m["content"]) for m in messages)

    def remaining(self, messages):
        return max(0,self.headroom(messages))


def current():
    return _SCOPE.get()


@contextmanager
def local_scope(model, *, backend=None, count_tokens=None, context_limit=CONTEXT_LIMIT, extra_system=""):
    safe=(type(model) is str and _MODEL.fullmatch(model) and "cloud" not in model.lower()
          and "embed" not in model.lower())
    token=_SCOPE.set((TokenBudget(model,count_tokens=count_tokens or local_counter(model,backend),
                                  context_limit=context_limit),extra_system) if safe else None)
    try:yield current()
    finally:_SCOPE.reset(token)


def messages(user, ja, zh, *, latest, prompt):
    # Keep most recent full bilingual response for voice/style; older responses carry one faithful
    # side, not a paraphrase or a clipped prefix. The current output contract always remains bilingual.
    body=({"ja":ja,"zh":zh} if latest and ja and ja!=zh
          else {"ja":ja} if ja and _KANA.search(prompt) else {"zh":zh})
    return ({"role":"user","content":user},{"role":"assistant","content":
            json.dumps(body,ensure_ascii=False,separators=(",",":"))})


def select(turns, *, system, prompt, budget, extra_system=""):
    # Newest first. Stop at the first whole exchange that does not fit; no older unrelated fillers.
    remaining=budget.remaining(({"role":"system","content":system+extra_system},{"role":"user","content":prompt}))
    pairs=[];cost=0
    for user,ja,zh in turns:
        pair=messages(user,ja,zh,latest=not pairs,prompt=prompt)
        spent=sum(budget.message_cost(m["role"],m["content"]) for m in pair)
        if spent>remaining-cost:break
        pairs.append(pair);cost+=spent
        if len(pairs)==MAX_TURNS:break
    return tuple(m for pair in reversed(pairs) for m in pair),cost
