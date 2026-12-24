"""Real Edge fixture harness only; silent fake capture and synthetic local model."""
from base64 import b64encode
from pathlib import Path
from tempfile import TemporaryDirectory
from sys import argv,stdin
from unittest.mock import patch
import json

from amadeus import web_voice
from amadeus.web_component_daily import preview
from amadeus.web_component_perception import ComponentPerception,ComponentLocalASR,ComponentLocalVision
from amadeus.web_component_speech import ComponentPresentedLoopbackModel
from amadeus.web_live_preview import _make_ca_and_leaf
from tests.test_web_component_perception246 import MODEL,JPEG,LocalFixture,fake_vision


def main():
    if argv[1:]!=["--harness"]:raise SystemExit("fixture harness only")
    pw=stdin.readline().rstrip("\r\n")
    with TemporaryDirectory(prefix="amadeus-246-certs-") as tmp, fake_vision(),patch("amadeus.web_component_perception.find_spec",return_value=object()):
        ca,cert,key=_make_ca_and_leaf(tmp)
        # No real mic access, no audible tone; fake capture reads this literal silence only.
        wav=Path(tmp)/"silent-fake-capture.wav"
        wav.write_bytes(web_voice._wav(16000,b"\0\0"*64000))
        model=ComponentPresentedLoopbackModel(MODEL);asr=ComponentLocalASR(LocalFixture())
        p=ComponentPerception(asr=asr,vision=ComponentLocalVision(model))
        with preview(pw,cert,key,models=(model,),perception_backend=p) as s:
            print(json.dumps({"synthetic":True,"origin":s.origin,"leafPem":Path(cert).read_text(),"caPem":Path(ca).read_text(),
                              "silentCapture":str(wav),"jpeg":b64encode(JPEG).decode()}),flush=True)
            for line in stdin:
                if line.strip()=="STOP":break
                raise ValueError("unknown_fixture_command")
if __name__=="__main__":main()
