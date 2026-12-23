"""Fresh PC/HTTPS with a synthetic agenda clock and inert model catalog. Not a LAN service."""
from datetime import datetime, timezone, timedelta
from pathlib import Path
import json
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

from amadeus import web_live_replication as pc
from amadeus.web_replica_dialogue import LocalDialogueBackend
from research.clients.web_host_smoke import make_certificate
from tests.test_web_live_replication import _openssl_bin
from tests.test_web_transport import _serve

def main():
    password=sys.stdin.readline().strip()
    if not password.startswith("pc148-") or len(password)<25:raise ValueError("fixture only")
    with TemporaryDirectory(prefix="amadeus-pc148-fixture-") as td:
        tmp=Path(td).resolve();cert,key=make_certificate(_openssl_bin(),tmp);state=tmp/"pc";pc.init_pc(state)
        with patch.object(LocalDialogueBackend,"models",lambda self:[]),pc.open_pc(state,password,cert,key,ollama_models=("synthetic:idle",)) as s:
            n=datetime(2034,4,10,13,20,tzinfo=timezone(timedelta(hours=8)))
            s.replica.store._clock=lambda:int(n.timestamp()*1000)-5000;s.replica.store._anchor=None;s.followup._now=lambda:n
            with _serve(s):
                print(json.dumps({"origin":s.origin,"leaf":cert.read_text(),"day":n.date().isoformat()}),flush=True)
                sys.stdin.readline()

if __name__=="__main__": main()
