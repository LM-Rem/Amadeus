"""Cross-version acceptance: frozen #149 cloud subprocess ↔ shared PC, disposable loopback only."""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import queue
import ssl
import subprocess
import sys
import tempfile
import threading
from uuid import uuid4

SHA149 = "1aa4dd21f2be66954c2ff55e8fc4c50633e7d16590c49d056861d52aac7e1344"
WIRE = ("p9_ledger", "p9_pairing", "p9_pairing_store", "p9_replica", "web_private_tls",
        "web_provider_service", "web_replica", "web_transport")
CLOUD_PASS = "synthetic-cloud-162-pass"
PC_PASS = "synthetic-local-162-pass"


def need(ok, name):
    if not ok:
        raise RuntimeError(name)


def guard_network():
    def hook(event, args):
        if event in {"socket.connect","socket.bind"}:
            need(isinstance(args[1],tuple) and args[1][0]=="127.0.0.1","not_ipv4_loopback")
        elif event=="socket.getaddrinfo":
            need(args[0] in (None,"127.0.0.1"),"external_resolution")
    sys.addaudithook(hook)


def child(root, peer_pin):
    need(root.parent==Path(tempfile.gettempdir()).resolve() and root.name.startswith("amadeus162-compat-"),
         "only_owned_temp_root")
    slot=root/"frozen149"
    sys.path.insert(0,str(slot))
    guard_network()
    from amadeus import web_live_preview as old, web_live_replication as paired
    need(Path(paired.__file__).resolve().is_relative_to(slot) and Path(old.__file__).resolve().is_relative_to(slot),
         "cloud_not_loaded_from_verified_149_slot")
    tls={"ca":root/"nodes/ca.pem","cert":root/"nodes/server.pem","key":root/"nodes/server.key","peer_sha256":peer_pin}
    cert,key=root/"test.cert.pem",root/"test.key.pem"
    with old.open_preview(root/"cloud-state",CLOUD_PASS,cert,key,avatar_pack=root/"absent",synthetic_asr=False) as (s,_):
        with paired.mount_cloud(s.replica,port=0,tls=tls,browser_cert=cert,browser_key=key) as node_port:
            need(s.server_address[0]=="127.0.0.1","not_private_browser")
            t=threading.Thread(target=s.serve_forever,kwargs={"poll_interval":.04},daemon=True);t.start()
            try:
                print(json.dumps({"port":s.server_port,"node":node_port}),flush=True)
                sys.stdin.readline()
            finally:
                s.shutdown();t.join(4);need(not t.is_alive(),"cloud_shutdown_timeout")


@contextmanager
def cloud(root, peer):
    env={k:v for k,v in os.environ.items() if k.upper() in {"SYSTEMROOT","WINDIR","TMPDIR","TEMP","TMP","PATH"}}
    with (root/"cloud162.log").open("wb") as log:
        proc=subprocess.Popen([sys.executable,"-I","-S","-B",str(Path(__file__).resolve()),"--cloud",
                               str(root),peer],cwd=root,env=env,stdin=subprocess.PIPE,stdout=subprocess.PIPE,
                              stderr=log,encoding="utf-8",creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
        try:
            q=queue.Queue()
            threading.Thread(target=lambda:q.put(proc.stdout.readline()),daemon=True).start()
            note=q.get(timeout=20)
            if not note:
                log.flush()
                raise RuntimeError("old_cloud_start_failed: "+(root/"cloud162.log").read_text(errors="replace")[-800:])
            yield json.loads(note)
        finally:
            proc.stdin.close()
            try: proc.wait(timeout=8)
            except subprocess.TimeoutExpired:
                proc.terminate();proc.wait(timeout=4);raise
            finally: proc.stdout.close()
            need(proc.returncode==0,"old_cloud_failed")


def main():
    from amadeus import web_live_replication as current
    from tools.build_live_update149 import verify
    from research.clients.web_host_smoke import Client, make_certificate, waiting
    from research.clients.web_tls_fixture import make_test_pair, _openssl_bin
    from tests.test_web_transport import _serve
    from tests.test_pc_offline_dialogue import MODEL, fake
    repo=Path(__file__).resolve().parents[2]
    bundle=repo/"build/product149"/SHA149[:16]/"Amadeus-Product149-Code.zip"
    guard_network()
    with tempfile.TemporaryDirectory(prefix="amadeus162-compat-") as tmp:
        root=Path(tmp).resolve();slot=root/"frozen149"
        verified=verify(bundle,SHA149,extract=slot)
        for name in WIRE:
            rel=Path("amadeus")/(name+".py")
            need((slot/rel).read_bytes().replace(b"\r\n",b"\n")== (repo/rel).read_bytes().replace(b"\r\n",b"\n"),
                 "wire_source_changed:"+name)
        node=root/"nodes";node.mkdir()
        exe=_openssl_bin();cert,key=make_certificate(exe,root)
        server_tls,pc_tls=make_test_pair(node,exe);ctx=ssl.create_default_context(cafile=str(cert))
        current.init_pc(root/"pc-state")
        def client(port,password):
            c=Client(port,ctx);need(c.call("/api/session")[0]==401,"separate_login");c.login(password,"Synthetic 162");return c
        def op(**args):return dict(op_id=str(uuid4()),**args)
        def check(state):
            need([v["title"] for v in state["agenda"]]==["synthetic pc agenda"],"agenda_not_converged")
            m=state["messages"]
            need(len(m)==4 and all(x in str(m) for x in ("cloud ordinary 162","pc ordinary 162")) and
                 "private cloud 162" not in str(m),"ordinary_history_not_converged")
            return state["agenda"], m
        def snapshot(c,p):
            left,right=c.api("state"),p.api("state")
            need(check(left)==check(right),"different_projected_state")
            # Revision is a local invalidation counter. Applying a received batch increments
            # it once, whereas each original local write may increment it individually.
            return left["revision"],right["revision"]
        def reopen(cfg):
            return current.open_pc(root/"pc-state",PC_PASS,cert,key,frontend="shared",ollama_models=(MODEL,),**cfg)
        with cloud(root,server_tls["peer_sha256"]) as remote:
            c=client(remote["port"],CLOUD_PASS)
            a=c.api("agenda",op(title="cloud seed",date="2034-01-03"))["agenda"][0]["id"]
            for group,text in (("current76","cloud ordinary 162"),("live/private","private cloud 162")):
                turn=c.api(group+"/new",op(text=text,confirm_current_text=True))["turn"]
                waiting(lambda:c.api(group+"/show",{"turn":turn})["status"]=="done","synthetic_cloud_turn")
            with fake(),reopen({"peer_port":remote["node"],"tls":pc_tls}) as s,_serve(s):
                p=client(s.server_port,PC_PASS)
                need(b'data-pc-mode="shared"' in p.call("/")[1],"not_shared_pc")
                waiting(lambda:len(p.api("state")["messages"])==2,"initial_cloud_download")
                need("private cloud 162" not in str(p.api("state")),"private_leak")
                p.api("sync",{"action":"pause"})
                p.api("agenda",op(id=a,title="pc revised",date="2034-01-08"))
                add=op(title="synthetic pc agenda",date="2034-03-02")
                p.api("agenda",add);p.api("agenda",add)
                req=op(mode="ordinary",model=MODEL,text="pc ordinary 162")
                p.api("pc-dialogue/start",req)
                waiting(lambda:p.api("pc-dialogue/show",{k:req[k] for k in ("op_id","mode")})["status"]=="done","pc_turn")
                c.api("delete",op(id=a))
                p.api("sync",{"action":"resume"})
                waiting(lambda:p.api("replica/status")["sync"]["status"]=="synced","resumed",24)
                rev=snapshot(c,p)
                need(not c.api("history",{"id":a})["history"] and not p.api("history",{"id":a})["history"],"tombstone")
        # New #149 process and new PC server instance on ephemeral ports, from the same synthetic files.
        with cloud(root,server_tls["peer_sha256"]) as remote,reopen({"peer_port":remote["node"],"tls":pc_tls}) as s,_serve(s):
            c=client(remote["port"],CLOUD_PASS);p=client(s.server_port,PC_PASS)
            waiting(lambda:p.api("replica/status")["sync"]["status"]=="synced","cold_reconnect",24)
            need(snapshot(c,p)==rev,"cold_persistence")
            need(not c.api("history",{"id":a})["history"] and not p.api("history",{"id":a})["history"],"cold_tombstone")
        print(json.dumps({"ok":True,"frozenCloud":verified["archive_sha256"],"sharedPC":"source",
                          "unchangedWireModules":len(WIRE),"cloudRevision":rev[0],"pcRevision":rev[1],"ordinaryMessages":4,
                          "privateExcluded":True,"cloudAndPCRestart":True,"providerCalls":0,"loopbackOnly":True}))


if __name__=="__main__":
    if len(sys.argv)==4 and sys.argv[1]=="--cloud":
        child(Path(sys.argv[2]).resolve(),sys.argv[3])
    elif len(sys.argv)==1:
        main()
    else:
        raise SystemExit("Run locally with python -B -m research.clients.web_shared_slot_compat162")
