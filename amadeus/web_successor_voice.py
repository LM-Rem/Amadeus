"""Next-generation voice transport rehearsal. Default OFF; there is no live-network profile."""
import argparse
import json
from threading import Lock

from . import web_qwen_audio31 as codec
from .web_successor_loopback import LoopbackTLS, ORIGIN, Stopped, one_request
from .web_successor_pricing import meter

PROFILE = "fixture-successor-voice-loopback-v1"
WORKSPACE = "ws-fixture"


class FixtureVoice:
    """Injection only: both a #97 workspace ledger and a pinned loopback transport are required."""
    def __init__(self, *, profile, ledger, transport, timeout=8.):
        from .web_successor_budget import SuccessorLedger
        if profile != PROFILE or type(ledger) is not SuccessorLedger or type(transport) is not LoopbackTLS:
            raise Stopped("explicit_fixture_profile_required")
        self._ledger, self._transport, self._timeout = ledger, transport, timeout
        self._slot = Lock()

    def synthesize(self, ja, cancel_event):
        req = codec.build_request(WORKSPACE, ja)
        target = "https://" + req.host + req.path
        if target != ORIGIN + codec.PATH:
            raise Stopped("invalid_fixture_route")

        def decode(status, mime, raw, control):
            result = codec.decode_response(status, mime, raw, cancelled=control)
            usage = result.receipt
            # The codec already checked the actual terminal JSON total, extra units and stream.
            receipt = meter(codec.MODEL, {"input_tokens":usage.input_tokens, "output_tokens":usage.output_tokens,
                                         "total_tokens":usage.input_tokens+usage.output_tokens})
            return result.wav, receipt

        return one_request(ledger=self._ledger, target=target, path=req.path, headers=dict(req.headers),
                           body=req.body, transport=self._transport, decode=decode,
                           content_type="text/event-stream", max_bytes=codec.MAX_BODY,
                           timeout=self._timeout, cancel=cancel_event, slot=self._slot)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--check", action="store_true", help="print offline configuration; sends no requests")
    p.parse_args()
    print(json.dumps({"model": codec.MODEL, "voice": codec.VOICE, "enabled": False,
                      "requestsSent": 0, "liveSupported": False}, separators=(",",":")))


if __name__ == "__main__":
    main()

