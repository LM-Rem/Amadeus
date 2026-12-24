"""Disposable real browser harness; fixture Ollama transport and silent WAV only."""
from pathlib import Path
from tempfile import TemporaryDirectory
from sys import stdin,argv
import json
from amadeus.web_component_daily import preview
from amadeus.web_live_preview import _make_ca_and_leaf
from amadeus.web_component_speech import ComponentPresentedLoopbackModel
from amadeus import web_voice
from tests.test_web_component_daily_compute241 import fake_ollama,MODEL

def main():
    if argv[1:]!=["--harness"]:raise SystemExit("synthetic harness only")
    password=stdin.readline().rstrip("\r\n")
    # No real model, TTS, media assets or user data; the WAV carries literal zeros.
    with TemporaryDirectory(prefix="amadeus-241-certs-") as tmp,fake_ollama() as fake:
        ca,cert,key=_make_ca_and_leaf(tmp)
        voice=web_voice.MockVoiceBackend()
        voice.synthesize=lambda ja,cancel:web_voice._wav(16000,b"\0\0"*32000)
        with preview(password,cert,key,models=(ComponentPresentedLoopbackModel(MODEL),),voice_backend=voice) as s:
            print(json.dumps({"synthetic":True,"origin":s.origin,"leafPem":Path(cert).read_text(),"caPem":Path(ca).read_text()}),flush=True)
            for line in stdin:
                if line.strip()=="STOP":break
                if line.strip()=="OFFLINE":
                    fake.resident=False;print("offline",flush=True)
                else:raise ValueError("unknown_fixture_command")
if __name__=="__main__":main()