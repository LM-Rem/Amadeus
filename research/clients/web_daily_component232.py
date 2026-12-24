"""Disposable HTTPS daily UI with synthetic memory only. No real DB paths or network switches."""
from contextlib import contextmanager,ExitStack
from threading import Thread
from uuid import uuid4
from pathlib import Path
from tempfile import TemporaryDirectory
from amadeus.web_component_daily import preview
from amadeus.web_live_preview import _make_ca_and_leaf
import json,secrets,sys,subprocess

@contextmanager
def paired(password,cert,key):
    from research.clients.web_tls_fixture import make_test_pair
    from amadeus.web_component_transport import ComponentLink,PeerReceipt
    # Both stores are created privately by preview(), NOT copies or live directories.
    with TemporaryDirectory(prefix="amadeus-232-pair-") as tmp,ExitStack() as stack:
        ident=str(uuid4());root=Path(tmp).resolve();(root/"tls").mkdir();cloudcfg,pccfg=make_test_pair(root/"tls")
        pc=stack.enter_context(preview(password,cert,key,pair=ident,node="pc"))
        cloud=stack.enter_context(preview(password,cert,key,pair=ident,node="cloud"))
        a=ComponentLink(pc.daily.store,PeerReceipt.initialize(root/"pc.receipt",pc.daily.store))
        b=ComponentLink(cloud.daily.store,PeerReceipt.initialize(root/"cloud.receipt",cloud.daily.store))
        network=stack.enter_context(b.listener(port=0,config=cloudcfg))
        t=Thread(target=network.serve_forever,kwargs={"poll_interval":.02},daemon=True);t.start()
        def sync():
            for _ in range(32):
                if a.sync_once(port=network.server_port,config=pccfg)["settled"]:return
            raise ValueError("replica_not_settled")
        try:yield pc,cloud,sync
        finally:network.shutdown();t.join(3)

def main():
    harness=sys.argv[1:]==["--harness"]
    if sys.argv[1:] and not harness:raise SystemExit("Only optional --harness accepted")
    password=sys.stdin.readline().rstrip("\r\n") if harness else secrets.token_urlsafe(18)
    with TemporaryDirectory(prefix="amadeus-232-certs-") as tmp:
        ca,cert,key=_make_ca_and_leaf(tmp)
        if harness:
            with paired(password,cert,key) as (s,peer,sync):
                print(json.dumps({"synthetic":True,"origin":s.origin,"peerOrigin":peer.origin,
                                  "leafPem":Path(cert).read_text(),"caPem":Path(ca).read_text()}),flush=True)
                ticks=0
                for cmd in sys.stdin:
                    if cmd.strip()=="STOP":break
                    if cmd.strip()!="SYNC":raise ValueError("unknown_fixture_command")
                    sync();ticks+=1;print("synced:"+str(ticks),flush=True)
            return
        with preview(password,cert,key) as s:
            # Same owner-only admin shell; temporary sidecar follows this preview's lifetime.
            from amadeus.web_component_admin import mount
            adminroot=Path(tmp).resolve()/"component-admin";adminroot.mkdir(mode=0o700)
            mount(s,adminroot)
            print("本机临时合成日用页："+s.origin+"\n仅此临时入口的口令："+password+
                  "\n隐藏维护后台（可直接改地址访问）："+s.origin+"/admin"+"\n资料随本次退出而删除，不连接真实模型或账号。",flush=True)
            from research.clients.web_memory_lab225 import edge_path,pin
            exe=edge_path()
            if not exe:
                print("此系统没有检测到 Edge。请使用独立浏览器配置，仅信任该临时证书；回车结束。",flush=True)
                sys.stdin.readline();return
            proc=subprocess.Popen([exe,"--user-data-dir="+str(Path(tmp)/"separate-profile"),"--no-first-run",
                "--no-default-browser-check","--disable-background-networking","--disable-sync","--disable-extensions",
                "--no-proxy-server","--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1",
                "--ignore-certificate-errors-spki-list="+pin(cert),"--new-window",s.origin+"/"])
            try:proc.wait()
            except KeyboardInterrupt:proc.terminate();proc.wait(timeout=8)
if __name__=="__main__":main()
