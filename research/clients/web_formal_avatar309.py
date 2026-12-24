"""Owned local browser fixture for #309; no real models, assets or service."""
from contextlib import ExitStack
from pathlib import Path
from sys import argv,stdin
import json,os
from tests.test_web_component_formal_media309 import setup
from tests.test_web_component_formal_dual280 import FormalDual280

def main():
    if os.name!="nt" or argv[1:]!=["--harness"]:raise SystemExit("Windows local diagnostic fixture only")
    pw=stdin.readline().rstrip("\r\n")
    with ExitStack() as s:
        FormalDual280.setUpClass();s.callback(FormalDual280.doClassCleanups)
        h=FormalDual280();h.setUp();s.callback(h.doCleanups)
        cfg,factory,g,p,cert=s.enter_context(setup(h,pw,empty_stage=True,full=True))
        srv=s.enter_context(factory(cfg))
        print(json.dumps({"synthetic":True,"formal309":True,"origin":srv.origin,"leafPem":Path(cert["cert"]).read_text(),"caPem":Path(cert["ca"]).read_text()}),flush=True)
        for command in stdin:
            if command.strip()=="STOP":break
            if command.strip()!="REVOKE":raise ValueError("fixture command")
            with srv.gate:srv.daily.avatar.clear()
            print("revoked",flush=True)
if __name__=="__main__":main()
