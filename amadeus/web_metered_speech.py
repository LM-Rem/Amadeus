"""Explicit Beijing daily speech with an advisory plan and the SAME response's final usage.

No auto-enrollment, extra billing HTTP request, permanent media, or receipt-body serialization.
"""
import io
import json
from threading import Lock

from . import web_soft_budget as soft
from .web_current_speech import DAILY_AUTHORITY, TTS_PATH, _DailySpeech
from .web_dashscope_tts import DashScopeTTSBackend

SOFT_MODE="beijing-soft"
SEGMENT_CONSENT="send-this-japanese-segment-once-to-beijing-maia-soft-bill-may-exceed-v1"


def _reject():
    raise ValueError("unconfirmed_provider_usage")


def _unique(items):
    out=dict(items)
    if len(items)!=len(out): _reject()
    return out


def _usage_obj(raw,*,final,limit):
    if type(raw) is not dict or set(raw)-{"characters","input_tokens","output_tokens"}: _reject()
    if any(type(raw[k]) is not int or raw[k]!=0 for k in ("input_tokens","output_tokens") if k in raw): _reject()
    if "characters" not in raw:
        if final: _reject()
        return 0
    n=raw["characters"]
    if type(n) is not int or not (int(final)<=n<=limit): _reject()
    return n


def final_usage(raw,limit):
    """Second, bounded pass over an already authenticated HTTP body; no result without a terminal receipt.

    The adapter separately requires valid uncompressed HTTP framing, bounded PCM and exactly one
    complete semantic stop. An intermediate count can never stand in for the stop's count.
    """
    if type(raw) is not bytes or not 0<len(raw)<=1536*1024 or type(limit) is not int or not 1<=limit<=240:
        _reject()
    body=io.BytesIO(raw.removeprefix(b"\xef\xbb\xbf").replace(b"\r\n",b"\n").replace(b"\r",b"\n"))
    lines=[]; terminal=None; interim=set(); events=0
    def dispatch():
        nonlocal terminal,events
        if not lines:return
        if terminal is not None or events>=1024:_reject()
        events+=1
        try:
            record=json.loads(b"\n".join(lines),object_pairs_hook=_unique)
        except (ValueError,RecursionError):_reject()
        if type(record) is not dict:_reject()
        out=record.get("output")
        stop=type(out) is dict and out.get("finish_reason")=="stop"
        usage=record.get("usage")
        if stop:
            n=_usage_obj(usage,final=True,limit=limit)
            if interim-{n}:_reject()  # contradictory positive counts are not a reliable terminal receipt
            terminal={"characters":n}
        elif usage is not None:
            n=_usage_obj(usage,final=False,limit=limit)
            if n:interim.add(n)
    for i,line in enumerate(body):
        if i>=8192:_reject()
        line=line.removesuffix(b"\n")
        if not line:dispatch();lines.clear();continue
        tag,_,value=line.partition(b":")
        if tag==b"data":lines.append(value.removeprefix(b" "))
    if lines:dispatch()
    if terminal is None:_reject()
    return terminal


class _Receipt:
    def __init__(self,ledger,ticket,limit):
        self.ledger,self.ticket,self.limit=ledger,ticket,limit
        self.lock,self.closed=Lock(),False

    def read_usage(self,raw):
        return final_usage(raw,self.limit)

    def settle(self,usage):
        with self.lock:
            if self.closed:_reject()
            self.ledger.settle(self.ticket,usage)
            self.closed=True

    def fail(self):
        # Worker cleanup and caller timeout/cancel can race; never let the latter settle again.
        with self.lock:
            if not self.closed:
                self.ledger.fail(self.ticket)
                self.closed=True


class _MeteredSpeech(DashScopeTTSBackend):
    def __init__(self,*,workspace,api_key,soft_ledger,yuan,enabled,consent,preflight):
        if (enabled is not True or consent!=soft.CONSENT or type(soft_ledger) is not soft.SoftBudget
                or not callable(preflight) or type(workspace) is not str or len(workspace)>63
                or not DAILY_AUTHORITY.fullmatch(workspace)):raise ValueError("soft_speech_policy_required")
        self._origin="https://"+workspace+".cn-beijing.maas.aliyuncs.com"
        soft_ledger.check_policy(yuan=yuan,origin=self._origin)
        self.ledger,self.yuan,self.preflight=soft_ledger,yuan,preflight
        super().__init__(workspace=workspace,model="qwen3-tts-flash",voice="Maia",api_key=api_key,
                         enabled=True,max_requests=soft.plan(yuan)["ttsDay"],timeout=16.)

    def estimate(self,ja):
        body=_DailySpeech._approved_bytes(ja)
        kind,units,_,nano=soft._shape(self._origin+TTS_PATH,body)
        if kind!="tts":raise ValueError("soft_voice_unpriced")
        return nano

    def _admit_payload(self,host,port,path,payload,ja):
        if ("https://"+host!=self._origin or port!=443 or path!=TTS_PATH or
                payload!=_DailySpeech._approved_bytes(ja) or self.preflight() is not True):
            raise ValueError("soft_speech_policy_required")
        target=self._origin+path
        ticket=self.ledger.admit(target,payload)  # durable before DNS/TLS
        return _Receipt(self.ledger,ticket,2*len(ja))


def build_metered_speech(*,workspace,api_key,soft_ledger,yuan,consent,preflight,enabled=False):
    """Explicit operator-only profile. No env reads or network probe; no fallback to a raw backend."""
    return _MeteredSpeech(workspace=workspace,api_key=api_key,soft_ledger=soft_ledger,yuan=yuan,
                          consent=consent,preflight=preflight,enabled=enabled)
