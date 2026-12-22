"""Offline codec for Beijing Qwen-Audio-3.1 TTS Flash. No transport, secrets, or live mode.

One bounded Japanese segment in, one verified PCM WAV plus its OWN final cumulative
token receipt out. A future authenticated transport/ledger must be approved separately.
"""
import argparse
import base64
from dataclasses import dataclass, field
import io
import json
import re

from .web_voice import MAX_PART_CHARS, MAX_WAV_SECONDS, _checked_wav, _wav

MODEL = "qwen-audio-3.1-tts-flash"
VOICE = "longanhuan_v3.1"
PATH = "/api/v1/services/audio/tts/SpeechSynthesizer"
RATE = 24000
MAX_PCM = 2 * RATE * MAX_WAV_SECONDS
MAX_BODY = 2 * MAX_PCM + 65536
MAX_EVENTS = 1024
_LABEL = re.compile(r"[a-z0-9](?:[-a-z0-9]{0,61}[a-z0-9])?")
_KANA = re.compile(r"[ぁ-ゖァ-ヺ]")


class ProtocolError(ValueError):
    """Only a fixed category may escape; provider URL, text, audio and IDs never do."""


@dataclass(frozen=True)
class Request:
    host: str = field(repr=False)
    path: str
    headers: tuple
    body: bytes = field(repr=False)


def build_request(workspace, japanese):
    if type(workspace) is not str or not _LABEL.fullmatch(workspace):
        raise ProtocolError("workspace")
    if (type(japanese) is not str or not 1 <= len(japanese) <= MAX_PART_CHARS
            or not japanese.isprintable() or japanese.strip() != japanese
            or "｜" in japanese or not _KANA.search(japanese)):
        raise ProtocolError("segment")
    body = {"model": MODEL, "input": {"text": japanese, "voice": VOICE, "format": "pcm",
            "sample_rate": RATE, "language_hints": ["ja"]}}
    return Request(workspace + ".cn-beijing.maas.aliyuncs.com", PATH,
                   (("Content-Type", "application/json"), ("X-DashScope-SSE", "enable"),
                    ("Accept", "text/event-stream")),
                   json.dumps(body, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))


@dataclass(frozen=True)
class Receipt:
    input_tokens: int
    output_tokens: int

    @property
    def list_price_nano_cny(self):
        # Only the optional price presentation depends on the common #94 tariff.
        # Audio parsing remains independently usable. This is not a settled invoice.
        from .web_successor_pricing import meter
        return meter(MODEL, {"input_tokens": self.input_tokens, "output_tokens": self.output_tokens,
                             "total_tokens": self.input_tokens + self.output_tokens}).gross_nano


@dataclass(frozen=True)
class Result:
    wav: bytes = field(repr=False)
    receipt: Receipt


def _object(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ProtocolError("json")
    return obj


def _bad_constant(_):
    raise ProtocolError("json")


def _events(raw):
    fields = {}
    lines = []
    count = 0
    for i, line in enumerate(io.BytesIO(raw)):
        if i >= 8192:
            raise ProtocolError("limit")
        line = line.removesuffix(b"\n").removesuffix(b"\r")
        if not line:
            if fields or lines:
                count += 1
                if count > MAX_EVENTS:
                    raise ProtocolError("limit")
                yield fields, b"\n".join(lines)
                fields, lines = {}, []
            continue
        if line.startswith(b":"):
            continue
        name, sep, value = line.partition(b":")
        if not sep:
            raise ProtocolError("sse")
        value = value.removeprefix(b" ")
        if name == b"data":
            lines.append(value)
        elif name in (b"event", b"status", b"id"):
            if name in fields:
                raise ProtocolError("sse")
            fields[name] = value
        else:
            raise ProtocolError("sse")
    if fields or lines:
        # One complete terminal JSON may be at EOF without a trailing blank line.
        if count >= MAX_EVENTS:
            raise ProtocolError("limit")
        yield fields, b"\n".join(lines)


def _usage(obj, final):
    if (type(obj) is not dict or not {"input_tokens", "output_tokens", "total_tokens"} <= obj.keys()
            or set(obj) - {"input_tokens", "output_tokens", "total_tokens", "characters"}
            or any(type(n) is not int or not 0 <= n <= 2**31 - 1 for n in obj.values())):
        raise ProtocolError("usage")
    a, b = obj["input_tokens"], obj["output_tokens"]
    if a + b != obj["total_tokens"] or (final and min(a, b) < 1):
        raise ProtocolError("usage")
    return Receipt(a, b)


def decode_response(status, content_type, body, *, cancelled=None):
    """Decode one bounded, buffered HTTP response from the same admitted request."""
    if type(status) is not int or status != 200 or type(content_type) is not str:
        raise ProtocolError("http")
    if content_type.partition(";")[0].strip().lower() != "text/event-stream":
        raise ProtocolError("media_type")
    if type(body) is not bytes or not 1 <= len(body) <= MAX_BODY:
        raise ProtocolError("limit")
    def check():
        if cancelled is not None and cancelled.is_set():
            raise ProtocolError("cancelled")

    check()
    pcm = bytearray()
    previous = Receipt(0, 0)
    final = None
    request_id = None
    sentence_index, in_sentence, has_audio = -1, False, False
    for meta, payload in _events(body):
        check()
        if meta.get(b"event", b"result") != b"result" or meta.get(b"status", b"200").strip() != b"200":
            raise ProtocolError("provider")
        if final is not None:
            raise ProtocolError("after_stop")
        try:
            msg = json.loads(payload.decode("utf-8"), object_pairs_hook=_object,
                             parse_constant=_bad_constant)
        except (ValueError, UnicodeError, RecursionError):
            raise ProtocolError("json") from None
        if type(msg) is not dict or msg.get("code") or msg.get("error") or msg.get("message"):
            raise ProtocolError("provider")
        if "status_code" in msg and (type(msg["status_code"]) is not int or msg["status_code"] != 200):
            raise ProtocolError("provider")
        # Same response only; never return the upstream request ID or accept a mismatched frame.
        rid = msg.get("request_id")
        if type(rid) is not str or not 1 <= len(rid) <= 128 or not rid.isascii() or not rid.isprintable():
            raise ProtocolError("identity")
        if request_id is not None and request_id != rid:
            raise ProtocolError("identity")
        request_id = rid
        out = msg.get("output")
        if type(out) is not dict:
            raise ProtocolError("envelope")
        reason = out.get("finish_reason")
        kind = out.get("type")
        audio = out.get("audio", {})
        if type(audio) is not dict or type(audio.get("data", "")) is not str:
            raise ProtocolError("audio")
        data = audio.get("data", "")
        if reason == "stop":
            if in_sentence or sentence_index < 0 or kind is not None or data or not pcm:
                raise ProtocolError("stop")
        else:
            if reason not in (None, "null") or kind not in ("sentence-begin", "sentence-synthesis", "sentence-end"):
                raise ProtocolError("event")
            sent = out.get("sentence")
            if type(sent) is not dict or type(sent.get("index")) is not int:
                raise ProtocolError("sentence")
            if kind == "sentence-begin":
                if in_sentence or sent["index"] != sentence_index + 1 or data:
                    raise ProtocolError("sentence")
                sentence_index, in_sentence, has_audio = sent["index"], True, False
            elif not in_sentence or sent["index"] != sentence_index:
                raise ProtocolError("sentence")
            elif kind == "sentence-end":
                if data or not has_audio:
                    raise ProtocolError("sentence")
                in_sentence = False
            else:
                if not data or len(data) > (MAX_PCM + 2) // 3 * 4:
                    raise ProtocolError("audio")
                try:
                    chunk = base64.b64decode(data, validate=True)
                except ValueError:
                    raise ProtocolError("audio") from None
                if not chunk or len(pcm) + len(chunk) > MAX_PCM:
                    raise ProtocolError("audio")
                pcm.extend(chunk)
                has_audio = True
        if "usage" in msg or reason == "stop":
            usage = _usage(msg.get("usage"), reason == "stop")
            if usage.input_tokens < previous.input_tokens or usage.output_tokens < previous.output_tokens:
                raise ProtocolError("usage")
            previous = usage
            if reason == "stop":
                final = usage
    check()
    if final is None:
        raise ProtocolError("missing_stop")
    if len(pcm) % 2 or pcm.startswith((b"RIFF", b"OggS", b"ID3", b"fLaC")):
        raise ProtocolError("audio")
    wav = _checked_wav(_wav(RATE, pcm))
    check()
    return Result(wav, final)


def self_check():
    """Synthetic official-shaped four-frame response, not a provider or audio-device probe."""
    request = build_request("fixture-only", "確認します。")
    buf = []
    usage = {"input_tokens": 4, "output_tokens": 7, "total_tokens": 11, "characters": 5}
    for kind, data in (("sentence-begin", ""), ("sentence-synthesis", "AQACAA=="), ("sentence-end", "")):
        msg = {"request_id": "fixture", "output": {"type": kind, "finish_reason": "null",
               "sentence": {"index": 0}, "audio": {"data": data}}}
        if kind == "sentence-end":
            msg["usage"] = usage
        buf.append(msg)
    buf.append({"request_id": "fixture", "output": {"finish_reason": "stop"}, "usage": usage})
    raw = b"".join(b"event:result\ndata:" + json.dumps(m).encode() + b"\n\n" for m in buf)
    result = decode_response(200, "text/event-stream", raw)
    return {"model": MODEL, "voice": VOICE, "route": request.path, "requestsSent": 0,
            "liveVerified": False, "fixturePcmFrames": (len(result.wav)-44)//2,
            "fixtureInputTokens": result.receipt.input_tokens, "fixtureOutputTokens": result.receipt.output_tokens,
            "fixtureListPriceNanoCNY": result.receipt.list_price_nano_cny}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--self-check", required=True, action="store_true")
    parser.parse_args()
    print(json.dumps(self_check(), separators=(",", ":")))

