"""Beijing Chat Completions wire contract for a FUTURE explicitly selected model.

Pure encode/decode only: no Key, settings discovery, default model substitution, network driver
or authority to spend. Real deployment also needs its own reviewed model-aware persistent
admission/receipts across BOTH text and speech; the qwen-flash ledgers must not be reused as-is.
"""
from dataclasses import dataclass
import json
import re
from .local import decode_pair
from .web_voice import prepare as aligned
from .web_cloud_text import _GUIDE,_PAIR
from .web_dashscope_text import _ROLE

MODEL="qwen3.8-flash"
REGION="cn-beijing"
PATH="/compatible-mode/v1/chat/completions"
PROMPT=_ROLE+_GUIDE+_PAIR
MAX_OUT=128
MAX_REPORTED=MAX_OUT+10  # official API documents up to ten tokens of variance
MAX_INPUT_BYTES=4096
CONSENT="one-current-text-to-beijing-qwen3.8-flash-v1"
_LABEL=re.compile(r"(?:ws|llm)-[a-z0-9]+(?:-[a-z0-9]+)*")


def deny():
    raise ValueError("qwen38_unconfirmed_or_invalid")


def _unique(pairs):
    out=dict(pairs)
    if len(out)!=len(pairs):deny()
    return out


def _parse(raw):
    try:return json.loads(raw,object_pairs_hook=_unique,parse_constant=lambda _:deny())
    except (TypeError,ValueError,UnicodeError,RecursionError):deny()


def _n(v,low,high):
    return type(v) is int and low<=v<=high


@dataclass(frozen=True,repr=False)
class Request:
    host:str
    body:bytes

    @property
    def target(self):return "https://"+self.host+PATH


def prepare(*,workspace,model,region,current_text,consent):
    if (model!=MODEL or region!=REGION or consent!=CONSENT or type(workspace) is not str
          or not 1<=len(workspace)<=63 or not _LABEL.fullmatch(workspace)
          or type(current_text) is not str or not current_text.strip() or len(current_text)>2000
          or not current_text.isprintable() or len((PROMPT+current_text).encode())>MAX_INPUT_BYTES):deny()
    q={"model":MODEL,"stream":False,"enable_thinking":False,"enable_search":False,
       "response_format":{"type":"json_object"},"n":1,"max_completion_tokens":MAX_OUT,
       "messages":[{"role":"system","content":PROMPT},{"role":"user","content":current_text}]}
    body=json.dumps(q,ensure_ascii=False,separators=(",",":"),allow_nan=False).encode()
    return Request(workspace+".cn-beijing.maas.aliyuncs.com",body)


@dataclass(frozen=True,repr=False)
class Final:
    answer:str
    # All counts belong to the same nonstreamed, successfully validated completion. Cached tokens
    # are included in prompt_tokens and MUST NOT be counted twice. Amounts belong to the #94 card.
    prompt_tokens:int
    completion_tokens:int
    cached_tokens:int

    def usage(self):
        return {"prompt_tokens":self.prompt_tokens,"completion_tokens":self.completion_tokens,
                "total_tokens":self.prompt_tokens+self.completion_tokens,
                "prompt_tokens_details":{"cached_tokens":self.cached_tokens},
                "completion_tokens_details":{"reasoning_tokens":0}}


def decode(raw):
    if type(raw) is not bytes or not 0<len(raw)<=65536:deny()
    r=_parse(raw.decode("utf-8","strict"))
    if (type(r) is not dict or r.get("model")!=MODEL or "error" in r
        or r.get("object","chat.completion")!="chat.completion" or
        type(r.get("choices")) is not list or len(r["choices"])!=1):deny()
    choice=r["choices"][0]
    if (type(choice) is not dict or choice.get("finish_reason")!="stop" or
           not _n(choice.get("index",0),0,0)):deny()
    msg=choice.get("message")
    if (type(msg) is not dict or msg.get("role")!="assistant" or type(msg.get("content")) is not str or
         any(msg.get(k) for k in ("audio","images","tool_calls","function_call","refusal","reasoning","reasoning_content"))):deny()
    content=_parse(msg["content"])
    if type(content) is not dict or set(content)!={"ja","zh"}:deny()
    try:
        ans=decode_pair(msg["content"],ordinary_text=True);aligned(ans)
    except (ValueError,RuntimeError,TypeError):deny()
    usage=r.get("usage")
    if type(usage) is not dict or set(usage)-{"prompt_tokens","completion_tokens","total_tokens","prompt_tokens_details","completion_tokens_details"}:deny()
    a,b,total=(usage.get(k) for k in ("prompt_tokens","completion_tokens","total_tokens"))
    if not (_n(a,1,991808) and _n(b,1,MAX_REPORTED) and _n(total,1,1000000) and a+b==total):deny()
    pd=usage.get("prompt_tokens_details",{});cd=usage.get("completion_tokens_details",{})
    if (type(pd) is not dict or set(pd)-{"cached_tokens","audio_tokens","text_tokens"} or not _n(pd.get("audio_tokens",0),0,0)
        or not _n(pd.get("text_tokens",a),0,a) or type(cd) is not dict or set(cd)-{"reasoning_tokens","audio_tokens","text_tokens"}
        or not _n(cd.get("text_tokens",b),0,b)
        or not _n(cd.get("audio_tokens",0),0,0) or not _n(cd.get("reasoning_tokens",0),0,0)):deny()
    hit=pd.get("cached_tokens",0)
    if not _n(hit,0,a):deny()
    return Final(ans,a,b,hit)


@dataclass(frozen=True,repr=False)
class Review:
    answer:str | None
    receipt:object
    hold:bool


def review(raw):
    """Return a valid monetary usage estimate even if the bilingual output is unusable.

    A differently named model, duplicate key or unattested usage must *not* be settled.
    An operator must retain the pending attempt on any exception. Success here still does
    not authorize a new request or constitute a provider invoice.
    """
    from .web_successor_pricing import meter,within_trial_shape
    if type(raw) is not bytes or not 0<len(raw)<=65536:deny()
    r=_parse(raw)
    if type(r) is not dict or r.get("model")!=MODEL or "error" in r:deny()
    receipt=meter(MODEL,r.get("usage"))
    if not within_trial_shape(receipt):return Review(None,receipt,True)
    try:final=decode(raw)
    except (ValueError,UnicodeError):return Review(None,receipt,True)
    return Review(final.answer,receipt,False)


if __name__=="__main__":
    print(json.dumps({"model":MODEL,"region":REGION,"configured":False,"requestsSent":0,
                      "billingCard":"separate-94-required","liveAdmission":False}))
