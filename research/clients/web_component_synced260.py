"""Independent fixture-only process harness for the persistent s5 sync host.
No real service flags, SSH, credential discover or other filesystem discovery.
"""
from argparse import ArgumentParser
from pathlib import Path
import json,os,re,sys
from amadeus.web_component_persistent_host import NodeSpec
from amadeus.web_component_synced_host import SyncSpec,FixtureApproval,prepare_fixture,synced_fixture_host

def main():
    p=ArgumentParser()
    p.add_argument("--fixture-only",required=True,action="store_true")
    for name in ("state","floor","witness","browser-cert","browser-key","pair","node","peer",
                 "receipt","ca","sync-cert","sync-key","own-pin","peer-pin","plan-digest"):
        p.add_argument("--"+name,required=True)
    p.add_argument("--sync-port",required=True,type=int)
    p.add_argument("--poll-seconds",type=float)
    args=p.parse_args();pw=sys.stdin.readline().rstrip("\r\n")
    def path(name):return Path(getattr(args,name))
    node=NodeSpec(path("state"),path("floor"),path("witness"),path("browser_cert"),path("browser_key"),args.pair,args.node)
    sync=SyncSpec(args.pair,args.node,args.peer,path("receipt"),path("ca"),path("sync_cert"),path("sync_key"),
                  args.own_pin,args.peer_pin,args.sync_port,poll_seconds=args.poll_seconds)
    def code(exc):
        v=str(exc)
        return v if re.fullmatch(r"[a-z0-9_]{1,70}",v) else "sync_fixture_refused"
    try:
        observed=prepare_fixture(node,sync,synthetic_fixture=True)
        with synced_fixture_host(node,sync,pw,plan=observed,approval=FixtureApproval(args.plan_digest),synthetic_fixture=True) as (s,c):
            print(json.dumps({"ready":True,"fixture_only":True,"origin":s.origin,"syncPort":c.port,"pid":os.getpid(),
                              "production_allowed":False,"status":c.status()}),flush=True)
            for line in sys.stdin:
                cmd=line.strip()
                if cmd=="STOP":return 0
                try:
                    if cmd=="SYNC":out=c.catch_up()
                    elif cmd=="ONCE":out=c.once()
                    elif cmd=="STATUS":out=c.status()
                    elif cmd=="PAUSE":c.pause();out=c.status()
                    elif cmd=="RESUME":c.resume();out=c.status()
                    else:raise ValueError("unknown_sync_command")
                    print(json.dumps({"ok":True,"status":out}),flush=True)
                except Exception as exc:
                    print(json.dumps({"ok":False,"code":code(exc)}),flush=True)
            return 0
    except Exception as exc:
        print(json.dumps({"ready":False,"code":code(exc)}),flush=True);return 1

if __name__=="__main__":raise SystemExit(main())
