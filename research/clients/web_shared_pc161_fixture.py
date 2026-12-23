"""#161: two new independent loopback origins and no production/cost/microphone dependency."""
from array import array
from contextlib import ExitStack
from io import BytesIO
import json
from math import sin, tau
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch
import wave

from amadeus import web_live_preview as cloud, web_live_replication as pc
from amadeus.web_daily_live import _normalize_bilingual
from amadeus.web_replica_dialogue import LocalDialogueBackend
from research.clients.web_host_smoke import make_certificate
from tests.test_web_live_replication import _openssl_bin
from tests.test_web_transport import _serve


def main():
    password = sys.stdin.readline().strip()
    if not password.startswith("ui161-") or len(password) < 29:
        raise ValueError("fixture password required")
    model = "fixture-161:local"

    def reply(_self, name, ctx, prompt, cancelled):
        assert name == model and prompt == "合成界面验收" and not cancelled.is_set()
        return _normalize_bilingual("テストの一文よ。次も続くわ。","这是合成界面验收。下一句继续。"), "shy", "random1"

    stream = BytesIO()
    with wave.open(stream, "wb") as wav:
        wav.setparams((1, 2, 24000, 0, "NONE", "not compressed"))
        wav.writeframes(array("h", (int(6300 * sin(tau * 250 * i / 24000)) for i in range(2 * 24000))).tobytes())

    def voice(voice_name, text, cancelled):
        assert voice_name == "F1" and text and not cancelled.is_set()
        return stream.getvalue()

    with TemporaryDirectory(prefix="amadeus-shared161-") as td, ExitStack() as stack:
        tmp = Path(td).resolve()
        cert, key = make_certificate(_openssl_bin(), tmp)
        pc_state = tmp / "pc"; pc.init_pc(pc_state)
        stack.enter_context(patch.object(LocalDialogueBackend, "models", lambda _self: [model]))
        stack.enter_context(patch.object(LocalDialogueBackend, "reply", reply))
        local = stack.enter_context(pc.open_pc(pc_state, password, cert, key, frontend="shared",
                                               ollama_models=(model,), tts_voices=("F1",)))
        local.media.run_tts = voice
        hosted, _ = stack.enter_context(cloud.open_preview(tmp / "cloud", password, cert, key,
                                        avatar_pack=tmp / "no-private-avatar", with_local_pc=False,
                                        synthetic_asr=False))
        for service in (local, hosted):
            assert service.server_address[0] == "127.0.0.1"
            stack.enter_context(_serve(service))
        print(json.dumps(dict(pc=local.origin, cloud=hosted.origin, leaf=cert.read_text(), synthetic=True)),
              flush=True)
        sys.stdin.readline()


if __name__ == "__main__":
    main()
