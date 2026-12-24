"""Owned temp fixture-only native/mTLS child, never a production CLI."""
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from uuid import uuid4
import sys,json,subprocess,os,time
from amadeus import web_component_dual_witness as dual,web_component_formal_activation as a
from amadeus.web_component_online_witness import _root
from amadeus.web_memory_component_store import ComponentStore
from amadeus.web_component_external_witness import ComponentExternalWitness

def cfg_tls(x):return {k:Path(v) if k in ("ca","cert","key") else v for k,v in x.items()}
def run(root,node):
    root=_root(root);need=dual.need;need(node in dual.NODES,"dual_fixture_node")
    cfg=json.loads((root/"fixture.json").read_text("utf8"))
    c=cfg["nodes"][node];paths=[Path(c[k]) for k in ("data","floor","witness","peer","peer_floor","sign_key")]
    _root(root,paths)
    crypto=a.OpenSSLVerifier(Path(cfg["openssl"]),cfg["openssl_sha"]);anchor=a.TrustAnchor(**cfg["anchor"])
    profile=dual.DualProfile(anchor,cfg["enrollment"],cfg["risk"],crypto,int(time.time()*1000))
    def signer(raw):
        with TemporaryDirectory(dir=root,prefix="sign-") as d:
            d=Path(d);msg=d/"msg";sig=d/"sig";msg.write_bytes(raw)
            subprocess.run([str(crypto.path),"pkeyutl","-sign","-inkey",str(c["sign_key"]),"-rawin","-in",str(msg),"-out",str(sig)],
                cwd=d,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,check=True,timeout=10,
                creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
            return sig.read_bytes().hex()
    e,_=profile.validate();s=ComponentStore(Path(c["data"]),Path(c["floor"]),pair=e["pair"],node=node)
    w=ComponentExternalWitness(Path(c["witness"]),e["pair"])
    ledger=dual.DualLedger(Path(c["peer"]),Path(c["peer_floor"]),profile=profile,node=node,synthetic_root=root)
    try:
        session=dual.DualSession(s,w,ledger,profile,signer=signer,synthetic_root=root)
        client=cfg_tls(c["client_tls"]);server_cfg=cfg_tls(c["server_tls"]);captured=[]
        original=session._call
        def call(env,port,config):
            if env["payload"]["kind"]=="confirm":captured[:]=[(env,port)]
            return original(env,port,config)
        session._call=call
        with session.listener(server_cfg) as server:
            thread=Thread(target=server.serve_forever,kwargs={"poll_interval":.02},daemon=True);thread.start()
            print(json.dumps({"port":server.server_port,"status":session.status()}),flush=True)
            try:
                for line in sys.stdin:
                    try:
                        r=json.loads(line);action=r["action"]
                        if action=="close":print('{"closed":true}',flush=True);break
                        if action=="status":out={"runtime":session.status(),"native":session.local(),"retained":ledger.report()["retained"]}
                        elif action=="reconcile":out=session.reconcile(r["port"],client)
                        elif action=="replay":
                            need(bool(captured),"no_captured_confirm");out=original(captured[0][0],captured[0][1],client)
                        elif action=="append":
                            u,a_=session.append_turn(str(uuid4()),"合成独立双域原话","はい。｜合成回答。",context=s.freeze([],mode="normal"),mode="normal")
                            out={"op":u.operation,"head":s.stats(mode="normal")["head"]}
                        elif action=="withdraw":session.withdraw(str(uuid4()),"turn",r["op"]);out={"withdrawn":True}
                        elif action=="gate":out=session.source_gate()
                        elif action=="export":out={"batch":s.export(r["after"],mode="normal")}
                        elif action=="ingest":
                            # Explicit owned-fixture maintenance transfer by
                            # test harness only. No real sync/admission route.
                            s.ingest(r["batch"],authenticated_peer=session.peer,mode="normal");w.assess(s,advance=True)
                            out={"received":s.stats(mode="normal")["received"]}
                        else:raise ValueError("dual_fixture_action")
                        print(json.dumps(out,ensure_ascii=True),flush=True)
                    except Exception as exc:
                        code=str(exc);print(json.dumps({"error":code if code.isascii() and code.replace("_","").isalnum() and len(code)<=80 else type(exc).__name__}),flush=True)
            finally:server.shutdown();thread.join(2)
    finally:s.close()
if __name__=="__main__":
    if len(sys.argv)!=3:raise SystemExit("owned fixture root and node only")
    try:run(Path(sys.argv[1]),sys.argv[2])
    except Exception as exc:
        code=str(exc);print(json.dumps({"error":code if code.isascii() and code.replace("_","").isalnum() and len(code)<=80 else type(exc).__name__}),flush=True);raise SystemExit(1)
