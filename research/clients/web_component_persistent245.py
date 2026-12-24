"""Explicit synthetic process harness for #245; not a deployment CLI."""
from argparse import ArgumentParser
import json
import os
from pathlib import Path
import re
import sys

from amadeus.web_component_persistent_host import NodeSpec,persistent_host


def main():
    p=ArgumentParser()
    p.add_argument("--fixture-only",action="store_true",required=True)
    for name in ("state","floor","witness","cert","key","pair","node"):
        p.add_argument("--"+name,required=True)
    p.add_argument("--port",type=int,default=0)
    a=p.parse_args()
    password=sys.stdin.readline().rstrip("\r\n")
    if not a.fixture_only:return 2
    spec=NodeSpec(*(Path(getattr(a,k)) for k in ("state","floor","witness","cert","key")),a.pair,a.node,a.port)
    try:
        with persistent_host(spec,password,allow_start=True,synthetic_fixture=True) as s:
            print(json.dumps({"ready":True,"synthetic":True,"origin":s.origin,"pid":os.getpid()}),flush=True)
            for line in sys.stdin:
                if line.strip()=="STOP":return 0
                return 2
            return 0
    except Exception as exc:
        # No full exception path, credential, data, or source metadata output.
        code=str(exc)
        if re.fullmatch(r"[a-z0-9_]{1,90}",code) is None:code="component_host_refused"
        print(json.dumps({"ready":False,"code":code}),flush=True)
        return 1


if __name__=="__main__":raise SystemExit(main())

