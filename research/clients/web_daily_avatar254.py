"""Isolated real Edge empty-role fixture; no actual Cubism or private assets."""
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from sys import stdin,argv
import json
from amadeus import web_voice
from amadeus.web_component_avatar import ComponentAvatar,FIXTURE
from amadeus.web_component_daily import preview
from amadeus.web_component_speech import ComponentPresentedLoopbackModel
from amadeus.web_live_preview import _make_ca_and_leaf
from tests.test_web_component_daily_compute241 import MODEL,fake_ollama

def main():
    if argv[1:]!=["--harness"]:raise SystemExit("fixture only")
    pw=stdin.readline().rstrip("\r\n")
    with TemporaryDirectory(prefix="amadeus-254-certs-") as tmp,fake_ollama():
        ca,cert,key=_make_ca_and_leaf(tmp)
        p=Path(tmp)/"empty-fixture.av86";p.write_bytes(FIXTURE)
        role=ComponentAvatar(p,sha256(FIXTURE).hexdigest(),fixture=True)
        voice=web_voice.MockVoiceBackend()
        voice.synthesize=lambda ja,cancel:web_voice._wav(16000,b"\0\0"*32000)
        model=ComponentPresentedLoopbackModel(MODEL)
        with preview(pw,cert,key,models=(model,),voice_backend=voice,avatar_backend=role) as s:
            print(json.dumps({"synthetic":True,"origin":s.origin,"leafPem":Path(cert).read_text(),"caPem":Path(ca).read_text()}),flush=True)
            for line in stdin:
                if line.strip()=="STOP":break
                if line.strip()=="REVOKE":
                    with s.gate:role.clear()
                    print("revoked",flush=True)
                else:raise ValueError("unknown_fixture_command")
if __name__=="__main__":main()
