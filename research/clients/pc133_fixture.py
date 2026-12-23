"""Isolated browser fixture for the actual PC listener; never probes or opens a real model."""
import array
from io import BytesIO
import json
from math import sin,tau
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import time
from unittest.mock import patch
import wave
from amadeus import web_live_replication as replica
from amadeus.web_replica_dialogue import LocalDialogueBackend
from research.clients.web_host_smoke import make_certificate
from tests.test_web_live_replication import _openssl_bin
from tests.test_web_transport import _serve

def main():
    password=sys.stdin.readline().strip()
    if not password.startswith("pc133-") or len(password)<24: raise ValueError("fixture password required")
    with TemporaryDirectory(prefix="amadeus-pc133-host-") as td:
        tmp=Path(td).resolve(); cert,key=make_certificate(_openssl_bin(),tmp)
        pc=tmp/"pc"; replica.init_pc(pc); model="synthetic-pc:133"
        fail_next=[False]
        def reply(_self,m,ctx,prompt,cancel):
            assert m==model and prompt.startswith("合成") and not cancel.is_set()
            from amadeus.web_daily_live import _normalize_bilingual
            if "--speech139" in sys.argv:
                fail_next[0]=prompt.endswith("预取失败")
                return _normalize_bilingual("一つ目よ。二つ目よ。三つ目よ。","这是第一段。这是第二段。这是第三段。"),"shy","random1"
            return _normalize_bilingual("一つ目よ。二つ目よ。","这是第一段。这是第二段。"),"shy","random1"
        out=BytesIO(); rate=24000
        with wave.open(out,"wb") as outw:
            outw.setparams((1,2,rate,0,"NONE","not compressed"))
            outw.writeframes(array.array("h",(int(10000*sin(tau*260*x/rate)) for x in range(rate*(8 if "--call146" in sys.argv else 2)))).tobytes())
        def voice(v,ja,stop):
            assert v=="F1" and ja in ("一つ目よ。","二つ目よ。","三つ目よ。")
            time.sleep(.38 if "--speech139" in sys.argv else .12)
            if fail_next[0] and ja=="二つ目よ。": raise ValueError("synthetic unavailable")
            if stop.is_set(): raise ValueError("stopped")
            return out.getvalue()
        with patch.object(LocalDialogueBackend,"models",lambda self:[model]),patch.object(LocalDialogueBackend,"reply",reply):
            with replica.open_pc(pc,password,cert,key,ollama_models=(model,),tts_voices=("F1",),local_asr="--call146" in sys.argv) as server:
                server.media.run_tts=voice
                if "--call146" in sys.argv:
                    def asr(pcm,lang,cancel):
                        assert len(pcm)>3200 and lang=="auto" and not cancel.is_set()
                        return "合成插话草稿"
                    server.media.run_asr=asr
                with _serve(server):
                    print(json.dumps({"origin":server.origin,"leaf":Path(cert).read_text(),"synthetic":True}),flush=True)
                    sys.stdin.readline()

if __name__=="__main__": main()
