"""Opt-in Beijing DashScope Qwen3-TTS based on the published HTTP/SSE contract.

Only the in-band 24 kHz signed PCM is consumed. Provider result URLs are never
fetched, retained, logged, or returned to the browser. No enrollment API.
"""
import argparse
import base64
import io
import json
import os
import re
from decimal import Decimal

from .web_cloud_tts import CloudTTSBackend, _VoiceDetail
from .web_voice import MAX_WAV_SECONDS, _checked_wav, _wav

MODEL = "qwen3-tts-flash"
VOICES = ("Maia", "Vivian", "Chelsie", "Cherry", "Serena")
_ROUTE = "/api/v1/services/aigc/multimodal-generation/generation"
_SUFFIX = ".cn-beijing.maas.aliyuncs.com"
_LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")
_MAX_PCM = 24000 * 2 * MAX_WAV_SECONDS


def _target(workspace):
    if not isinstance(workspace, str) or not _LABEL.fullmatch(workspace):
        raise ValueError("invalid_voice_config")
    return workspace + _SUFFIX, 443, _ROUTE


def _settings(model, voice):
    if model != MODEL or voice not in VOICES:
        raise ValueError("invalid_voice_config")


# Only constant codes may cross the worker boundary. Never pass through free-form values.
PROVIDER_CODES = frozenset({
    "InvalidApiKey", "invalid_api_key", "AccessDenied", "access_denied", "Model.AccessDenied",
    "Workspace.AccessDenied", "Arrearage", "AllocationQuota.FreeTierOnly", "InvalidParameter",
    "ModelNotFound", "NotFound", "Throttling", "Throttling.AllocationQuota", "InternalError",
    "BailianGateway.Workspace.NotAuthorised", "DataInspectionFailed", "ServiceUnavailable",
})
LOCAL_CODES = frozenset({"LOCAL_HTTP_ERROR", "LOCAL_MEDIA_TYPE", "LOCAL_HTTP_RESPONSE",
                         "LOCAL_SSE_SHAPE", "LOCAL_SSE_INCOMPLETE", "LOCAL_AUDIO",
                         "LOCAL_PROVIDER_ERROR"})
SHAPE_CODES = frozenset({"LOCAL_SSE_LIMIT", "LOCAL_SSE_JSON", "LOCAL_SSE_ENVELOPE",
                         "LOCAL_SSE_OUTPUT_TYPE", "LOCAL_SSE_AUDIO_TYPE", "LOCAL_SSE_DATA_TYPE",
                         "LOCAL_SSE_EMPTY_CHUNK", "LOCAL_SSE_FINISH_REASON", "LOCAL_SSE_STATUS",
                         "LOCAL_SSE_EVENT_CONFLICT", "LOCAL_SSE_AFTER_STOP", "LOCAL_SSE_DONE_MARKER"})
DIAGNOSTIC_CODES = LOCAL_CODES | SHAPE_CODES | PROVIDER_CODES
_SAFE_STATUSES = frozenset({200, 201, 202, 204, 301, 302, 303, 307, 308, 400, 401, 402, 403,
                            404, 405, 408, 409, 413, 415, 422, 429, 500, 502, 503, 504})


def _provider_code(message, fallback):
    if isinstance(message, dict):
        value = message.get("code")
        if not value and isinstance(message.get("error"), dict):
            value = message["error"].get("code")
        if type(value) is str and len(value) <= 64 and value in PROVIDER_CODES:
            return value
    return fallback


def _sse_wav(raw):
    pcm = bytearray()
    finished = False
    events = 0
    lines = []
    event_type = b""
    status = None

    def fail(code):
        raise _VoiceDetail(200, code)

    def dispatch():
        nonlocal events, finished
        # The native HTTP SDK uses the JSON payload for audio/metadata; event names
        # other than error do not define the successful payload schema. Never return them.
        error_event = event_type in (b"error", b"task-failed", b"failed")
        if not lines:
            if error_event or status not in (None, 200):
                fail("LOCAL_PROVIDER_ERROR")
            return
        if finished:
            fail("LOCAL_SSE_AFTER_STOP")
        if events >= 1024:
            fail("LOCAL_SSE_LIMIT")
        events += 1
        body = b"\n".join(lines)
        if body.strip() == b"[DONE]":
            fail("LOCAL_SSE_DONE_MARKER")  # not a substitute for a native audio stop
        try:
            msg = json.loads(body)
        except (ValueError, RecursionError):
            fail("LOCAL_SSE_JSON")
        if not isinstance(msg, dict):
            fail("LOCAL_SSE_ENVELOPE")
        if (error_event or status not in (None, 200) or msg.get("status_code", 200) != 200
                or msg.get("code") or msg.get("error") or msg.get("message")):
            fail(_provider_code(msg, "LOCAL_PROVIDER_ERROR"))
        out = msg.get("output")
        if out is None:
            # Status/usage-only frames carry no audio and never complete synthesis.
            if "output" in msg or "usage" in msg or "request_id" in msg:
                return
            fail("LOCAL_SSE_ENVELOPE")
        if not isinstance(out, dict):
            fail("LOCAL_SSE_OUTPUT_TYPE")
        audio = out.get("audio")
        if audio is not None and not isinstance(audio, dict):
            fail("LOCAL_SSE_AUDIO_TYPE")
        data = None if audio is None else audio.get("data")
        if data is not None and not isinstance(data, str):
            fail("LOCAL_SSE_DATA_TYPE")
        reason = out.get("finish_reason")
        if reason not in (None, "", "null", "stop"):
            fail("LOCAL_SSE_FINISH_REASON")
        if data:
            try:
                piece = base64.b64decode(data, validate=True)
            except ValueError:
                fail("LOCAL_AUDIO")
            if not piece or len(pcm) + len(piece) > _MAX_PCM:
                fail("LOCAL_AUDIO")
            pcm.extend(piece)
        elif out.get("type") == "sentence-synthesis" and reason != "stop":
            fail("LOCAL_SSE_EMPTY_CHUNK")  # do not silently drop a declared audio segment
        # Metadata-only sentence-begin/end can have neither audio nor finish_reason.
        # SDK treats decoded audio and stop independently; one frame may contain both.
        if reason == "stop":
            if not pcm or len(pcm) % 2:
                fail("LOCAL_AUDIO")
            finished = True

    # HTTP already bounds the body; preserve the same limit for direct fixtures too.
    if not isinstance(raw, bytes) or len(raw) > 1536 * 1024:
        fail("LOCAL_SSE_LIMIT")
    stream = io.BytesIO(raw.removeprefix(b"\xef\xbb\xbf").replace(b"\r\n", b"\n").replace(b"\r", b"\n"))
    for number, line in enumerate(stream):
        if number >= 8192:
            fail("LOCAL_SSE_LIMIT")
        line = line.removesuffix(b"\n")
        if not line:
            dispatch()
            lines.clear()
            event_type = b""
            status = None
            continue
        if finished and not line.startswith(b":"):
            fail("LOCAL_SSE_AFTER_STOP")  # no trailing partial/extra event after the terminal stop
        if line.startswith(b":HTTP_STATUS/"):
            name, value = b"status", line[13:]
        else:
            name, _, value = line.partition(b":")
            value = value.removeprefix(b" ")
        if name == b"event":
            if event_type and value != event_type:
                fail("LOCAL_SSE_EVENT_CONFLICT")
            event_type = value
        elif name == b"status":
            value = value.strip(b" \t")
            if not re.fullmatch(rb"[1-5][0-9]{2}", value):
                fail("LOCAL_SSE_STATUS")
            new_status = int(value)
            if status is not None and new_status != status:
                fail("LOCAL_SSE_STATUS")
            status = new_status
        elif name == b"data":
            lines.append(value)
        # Standard comments, id, retry and extension fields carry no audio.
    # Official SDK dispatches a pending frame at HTTP EOF. Complete JSON, explicit stop
    # and nonempty aligned bounded PCM are still mandatory. Truncated response != success.
    if lines or event_type or status is not None:
        dispatch()
    if not finished:
        fail("LOCAL_SSE_INCOMPLETE")
    return _checked_wav(_wav(24000, pcm))


class DashScopeTTSBackend(CloudTTSBackend):
    _parse_endpoint = staticmethod(_target)
    _response_types = frozenset({"text/event-stream"})
    _max_response = 1536 * 1024
    _min_response = 1
    _decode = staticmethod(_sse_wav)

    def __init__(self, *, workspace, model, voice, api_key, enabled=False, max_requests=0, timeout=20.,
                 diagnostics=False):
        if type(diagnostics) is not bool:
            raise ValueError("invalid_voice_config")
        self._diagnostics = diagnostics
        _settings(model, voice)
        super().__init__(endpoint=workspace, model=model, voice=voice, api_key=api_key,
                         enabled=enabled, max_requests=max_requests, timeout=timeout)

    def _inspect_response(self, req, res, check):
        if not self._diagnostics:
            return
        status = res.status if type(res.status) is int and res.status in _SAFE_STATUSES else None
        mime = res.getheader("Content-Type", "").partition(";")[0].strip().lower()
        fallback = ("LOCAL_HTTP_ERROR" if status != 200 else
                    "LOCAL_HTTP_RESPONSE" if mime == "text/event-stream" else "LOCAL_MEDIA_TYPE")
        req.detail = status, fallback
        if (status not in {200, 400, 401, 402, 403, 404, 405, 408, 409, 413, 415, 422, 429, 500, 502, 503, 504}
                or mime not in {"application/json", "application/problem+json"}
                or res.getheader("Content-Encoding", "identity").lower() != "identity"):
            return
        # Bounded, deadline/cancel-aware inspection of a small structured error only.
        # Never inspect/return HTTP headers beyond framing, signed URLs, provider messages or IDs.
        size = res.getheader("Content-Length")
        tx = res.getheader("Transfer-Encoding", "").lower()
        if tx not in ("", "chunked") or (tx and size is not None) or (size is not None and (
                not re.fullmatch(r"[0-9]{1,4}", size) or int(size) > 4096)):
            return
        data = bytearray()
        while len(data) <= 4096:
            check()
            piece = res.read1(4097 - len(data))
            if not piece:
                break
            data.extend(piece)
        if len(data) <= 4096 and (size is None or len(data) == int(size)):
            try:
                obj = json.loads(data)
                req.detail = status, _provider_code(obj, fallback)
            except (ValueError, RecursionError):
                pass

    def _speech_request(self, ja):
        return ({"model": self._model, "input": {"text": ja, "voice": self._voice,
                                                 "language_type": "Japanese"}},
                {"Accept": "text/event-stream", "X-DashScope-SSE": "enable"})

    @classmethod
    def from_env(cls, environ=None):
        env = os.environ if environ is None else environ
        if env.get("AMADEUS_TTS_ENABLED") != "1" or env.get("AMADEUS_TTS_ENDPOINT"):
            raise ValueError("invalid_voice_config")
        count = env.get("AMADEUS_TTS_MAX_REQUESTS", "")
        if not isinstance(count, str) or not re.fullmatch(r"[0-9]{1,3}", count):
            raise ValueError("invalid_voice_config")
        return cls(enabled=True, max_requests=int(count), workspace=env.get("AMADEUS_TTS_WORKSPACE"),
                   model=env.get("AMADEUS_TTS_MODEL"), voice=env.get("AMADEUS_TTS_VOICE"),
                   api_key=env.get("AMADEUS_TTS_API_KEY"))


def main(argv=None):
    parser = argparse.ArgumentParser(description="Offline Beijing Qwen3-TTS profile check; never reads keys or sends requests.")
    parser.add_argument("--workspace", required=True, help="workspace ID (use a synthetic ID for rehearsal)")
    parser.add_argument("--voice", required=True, choices=VOICES)
    parser.add_argument("--billable-characters", type=int, default=10000, help="hypothetical provider-metered units")
    args = parser.parse_args(argv)
    try:
        _target(args.workspace)
        if not 0 <= args.billable_characters <= 10**9:
            raise ValueError
    except ValueError:
        parser.exit(2, "invalid_voice_config\n")
    print(json.dumps({"configuredShapeOnly": True, "liveVerified": False, "requestsSent": 0,
                      "region": "cn-beijing", "model": MODEL, "systemVoice": args.voice,
                      "estimatedListPriceCNY": str(Decimal("0.8") * args.billable_characters / 10000)}))


if __name__ == "__main__":
    main()
