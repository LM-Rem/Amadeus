"""#217 synthetic actual two-SQLite long-chain benchmark; all files temporary."""
from argparse import ArgumentParser
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter
from uuid import uuid4

from amadeus.web_memory_component_store import ComponentStore


def run(turns=10000):
    with TemporaryDirectory(prefix="amadeus-component-217-bench-") as root:
        p=Path(root);pair=str(uuid4())
        a=ComponentStore.initialize(p/"a.sqlite",p/"a.floor",pair=pair,node="cloud")
        b=ComponentStore.initialize(p/"b.sqlite",p/"b.floor",pair=pair,node="pc")
        try:
            t=perf_counter()
            users=[];ass=[];refs=()
            for i in range(turns):
                u,v=a.append_turn(str(uuid4()),f"合成独立输入 {i}",f"合成回应 {i}",
                    context=a.freeze(refs,mode="normal"),mode="normal")
                users.append(u);ass.append(v);refs=(v,)
            append=perf_counter()-t
            t=perf_counter();after=0
            while True:
                packet=a.export(after,mode="normal")
                if not packet:break
                after=b.ingest(packet,authenticated_peer="cloud",mode="normal")
            sync=perf_counter()-t
            st=b.stats(mode="normal")
            assert st["components"]==2*turns and st["edges"]==2*turns-1
            assert b.status(ass[-1],mode="normal")=="eligible"
            rev,recent=b.recent_turns(mode="normal",limit=3)
            assert recent[0][1].ref==ass[-1]
            old=a.export(0,mode="normal")
            t=perf_counter();b.withdraw(str(uuid4()),"turn",users[0].operation,mode="normal")
            a.ingest(b.export(mode="normal"),authenticated_peer="pc",mode="normal")
            withdraw=perf_counter()-t
            # Check all graph states and exact record access without copying old ancestors.
            for s in (a,b):
                st=s.stats(mode="normal")
                assert st["states"]["eligible"]==turns-1 and st["states"]["invalid"]==turns+1
                assert s.read(users[-1],mode="normal")==f"合成独立输入 {turns-1}"
                assert s.status(ass[-1],mode="normal")=="invalid"
            b.ingest(old,authenticated_peer="cloud",mode="normal")
            t=perf_counter();b.rebuild(mode="normal");rebuild=perf_counter()-t
            assert b.stats(mode="normal")["states"]=={"eligible":turns-1,"invalid":turns+1}
            assert b.status(ass[-1],mode="normal")=="invalid"
            b.close();b=ComponentStore(b.path,b.floor,pair=pair,node="pc")
            assert b.status(users[-1],mode="normal")=="eligible"
            assert b.status(ass[-1],mode="normal")=="invalid"
            return {"turns":turns,"components":2*turns,"edges":2*turns-1,
                   "independentUsersAfterWithdrawal":turns-1,"invalidAfterWithdrawal":turns+1,
                   "appendSeconds":round(append,3),"peerReplaySeconds":round(sync,3),
                   "withdrawBothSeconds":round(withdraw,3),"peerRebuildSeconds":round(rebuild,3),
                   "peerDbMiB":round(b.path.stat().st_size/2**20,2),"externalCalls":0}
        finally:a.close();b.close()


if __name__=="__main__":
    parser=ArgumentParser();parser.add_argument("--turns",type=int,default=10000)
    print(json.dumps(run(parser.parse_args().turns)),flush=True)

