"""Spawn-real two-process component replication fixture (no production path argument)."""
from contextlib import contextmanager
import json
import multiprocessing as mp
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from uuid import uuid4

from amadeus.web_memory_component_store import ComponentStore,Ref
from amadeus.web_component_transport import PeerReceipt,ComponentLink
from .web_tls_fixture import make_test_pair


def _turn(s,text,refs=()):
    return s.append_turn(str(uuid4()),text,"はい。｜合成答复。",context=s.freeze(refs,mode="normal"),mode="normal")


def _cloud(pipe,root,pair,config,reopen):
    # Child only initialized by the parent fixture, no production entry.
    root=Path(root)
    if not (root/"SYNTHETIC_226").is_file():raise ValueError("synthetic_only")
    if reopen:
        s=ComponentStore(root/"cloud.db",root/"witness"/"cloud.floor",pair=pair,node="cloud")
        receipt=PeerReceipt(root/"witness"/"cloud.receipt",s)
    else:
        s=ComponentStore.initialize(root/"cloud.db",root/"witness"/"cloud.floor",pair=pair,node="cloud")
        receipt=PeerReceipt.initialize(root/"witness"/"cloud.receipt",s)
    try:
        link=ComponentLink(s,receipt)
        with link.listener(port=0,config=config) as server:
            t=Thread(target=server.serve_forever,kwargs={"poll_interval":.02},daemon=True);t.start()
            try:
                pipe.send((server.server_port,os.getpid()))
                while True:
                    cmd=pipe.recv()
                    if cmd[0]=="seed" and not reopen:
                        u,a=_turn(s,"合成原始经历")
                        pipe.send((u.wire(),a.wire(),s.export(0,mode="normal")))
                    elif cmd[0]=="withdraw":
                        s.withdraw(str(uuid4()),"turn",Ref.from_wire(cmd[1]).operation,mode="normal")
                        pipe.send(True)
                    elif cmd[0]=="status":
                        result=tuple(s.status(Ref.from_wire(v),mode="normal") for v in cmd[1:])
                        pipe.send(result)
                    elif cmd[0]=="rebuild":
                        s.rebuild(mode="normal");pipe.send(True)
                    elif cmd[0]=="stop":
                        pipe.send(True);break
                    else:
                        raise ValueError("synthetic_command_required")
            finally:
                server.shutdown();t.join(2)
    finally:
        pipe.close();s.close()


def _recv(pipe):
    if not pipe.poll(20):raise TimeoutError("synthetic_child_timeout")
    return pipe.recv()


@contextmanager
def _child(root,pair,cfg,reopen=False):
    context=mp.get_context("spawn")
    parent,child=context.Pipe()
    process=context.Process(target=_cloud,args=(child,str(root),pair,cfg,reopen),name="amadeus-component226-fixture")
    process.start();child.close()
    try:
        port,pid=_recv(parent)
        assert pid!=os.getpid()
        yield parent,port,pid
        parent.send(("stop",))
        assert _recv(parent) is True
    finally:
        parent.close()
        process.join(4)
        if process.is_alive():
            process.terminate();process.join(4)
        if process.is_alive():raise RuntimeError("owned_test_child_did_not_stop")
    if process.exitcode!=0:raise RuntimeError("component_child_failed")


def run():
    with TemporaryDirectory(prefix="amadeus-component226-") as tmp:
        root=Path(tmp).resolve();(root/"SYNTHETIC_226").write_text("synthetic only\n",encoding="ascii")
        w=root/"witness";w.mkdir();certs=root/"certs";certs.mkdir()
        pair=str(uuid4());cloudcfg,pccfg=make_test_pair(certs)
        pc=ComponentStore.initialize(root/"pc.db",w/"pc.floor",pair=pair,node="pc")
        try:
            link=ComponentLink(pc,PeerReceipt.initialize(w/"pc.receipt",pc))
            def sync(port):
                for _ in range(10):
                    info=link.sync_once(port=port,config=pccfg)
                    if info["settled"]:return
                raise RuntimeError("component_fixture_did_not_settle")
            with _child(root,pair,cloudcfg) as (p,port,pid):
                p.send(("seed",));u,a,old=_recv(p);first=Ref.from_wire(u);answer=Ref.from_wire(a)
                sync(port)
                child_u,child_a=_turn(pc,"合成独立用户原话",(answer,))
                sync(port)
                p.send(("status",child_u.wire(),child_a.wire()))
                assert _recv(p)==("eligible","eligible")
                p.send(("withdraw",u));assert _recv(p)
                sync(port)
                pc.ingest(old,authenticated_peer="cloud",mode="normal")
                assert pc.status(child_a,mode="normal")=="invalid"
                assert pc.read(child_u,mode="normal")=="合成独立用户原话"
            # Both processes independently reopen their own credentials/ledgers.
            pc.close()
            pc=ComponentStore(root/"pc.db",w/"pc.floor",pair=pair,node="pc")
            link=ComponentLink(pc,PeerReceipt(w/"pc.receipt",pc))
            with _child(root,pair,cloudcfg,True) as (p,port,pid2):
                sync(port)
                p.send(("rebuild",));assert _recv(p)
                pc.rebuild(mode="normal");sync(port)
                p.send(("status",first.wire(),child_u.wire(),child_a.wire()))
                assert _recv(p)==("invalid","eligible","invalid")
                assert pc.status(first,mode="normal")=="invalid"
                assert pc.status(child_a,mode="normal")=="invalid"
                assert pc.read(child_u,mode="normal")=="合成独立用户原话"
            return {"synthetic":True,"separateProcesses":True,"coldReopen":True,
                    "withdrawAndReplay":True,"independentUserRetained":True,"realModels":0,"providerCalls":0}
        finally:
            pc.close()


def main():
    import sys
    if len(sys.argv)!=1:raise SystemExit("synthetic fixture only; no path options")
    print(json.dumps(run(),ensure_ascii=False))


if __name__=="__main__":
    mp.freeze_support()
    main()
