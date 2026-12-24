"""Isolated source-slot acceptance for native component memory and Memory Lab."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from tools.build_live_update244 import verify
from tools.accept_live_update231 import _PROBE as _PRIOR

_EXTRA=r"""
from contextlib import contextmanager,ExitStack
from amadeus.web_component_daily import preview as daily_preview
from amadeus.web_component_transport import ComponentLink,PeerReceipt
from research.clients.web_tls_fixture import make_test_pair
@contextmanager
def paired244(password,cert,key,root):
    ident=str(uuid4());tlsroot=root/"tls-pair";tlsroot.mkdir()
    cloudcfg,pccfg=make_test_pair(tlsroot)
    with ExitStack() as stack:
        pc=stack.enter_context(daily_preview(password,cert,key,pair=ident,node="pc"))
        cloud=stack.enter_context(daily_preview(password,cert,key,pair=ident,node="cloud"))
        a=ComponentLink(pc.daily.store,PeerReceipt.initialize(root/"pc.receipt",pc.daily.store))
        b=ComponentLink(cloud.daily.store,PeerReceipt.initialize(root/"cloud.receipt",cloud.daily.store))
        network=stack.enter_context(b.listener(port=0,config=cloudcfg))
        owned={pc.server_port,cloud.server_port,network.server_port};ports.update(owned)
        t=threading.Thread(target=network.serve_forever,kwargs={"poll_interval":.02},daemon=True);t.start()
        def sync():
            for _ in range(32):
                if a.sync_once(port=network.server_port,config=pccfg)["settled"]:return
            raise ValueError("replica_not_settled")
        try:yield pc,cloud,sync
        finally:
            network.shutdown();t.join(3);ports.difference_update(owned)
from amadeus.web_live_preview import _make_ca_and_leaf
from amadeus.web_component_admin import mount
from amadeus.web_component_capacity_gate import ComponentCapacityGate
from amadeus.web_component_current_cloud import ComponentCloudCurrent
from amadeus import web_component_qq_dialogue, web_component_qq_proactive, web_component_speech, web_memory_semantic

class Browser244:
    def __init__(self,server,ca):
        self.server=server;self.context=ssl.create_default_context(cafile=str(ca));self.cookie="";self.csrf=""
    def call(self,route,data=None):
        hdr={"Connection":"close"}
        if self.cookie:hdr["Cookie"]=self.cookie
        if data is not None:
            hdr.update({"Origin":self.server.origin,"Content-Type":"application/json","X-CSRF-Token":self.csrf})
        with closing(HTTPSConnection("127.0.0.1",self.server.server_port,context=self.context,timeout=8)) as conn:
            conn.request("GET" if data is None else "POST",route,None if data is None else json.dumps(data).encode(),hdr)
            with conn.getresponse() as res:
                raw=res.read(2_000_000)
                if route=="/api/login" and res.status==200:
                    jar=SimpleCookie();jar.load(res.getheader("Set-Cookie"));morsel,=jar.values();self.cookie=morsel.key+"="+morsel.value
                    self.csrf=json.loads(raw)["csrf"]
                return res.status,raw

root244=scratch/"component-daily244";root244.mkdir(mode=0o700)
certroot=root244/"cert";certroot.mkdir(mode=0o700)
ca,leaf,key=_make_ca_and_leaf(str(certroot));pw="synthetic-candidate244-password"
with paired244(pw,leaf,key,root244) as (pc244,cloud244,sync244):
    adminroot=root244/"admin";adminroot.mkdir(mode=0o700)
    mount(pc244,adminroot)
    a244,b244=Browser244(pc244,ca),Browser244(cloud244,ca)
    need(a244.call("/admin")[0]==401,"native_admin_auth")
    for c244 in (a244,b244):
        need(c244.call("/api/login",{"device_name":"synthetic244","password":pw})[0]==200,"native_daily_login")
    need(a244.call("/admin")[0]==200 and a244.call("/admin.css")[0]==200,"native_admin_assets")
    need(a244.call("/api/admin/status",{})[0]==200,"native_admin_status")
    state244=json.loads(a244.call("/api/admin/persona",{"action":"get"})[1]);need(state244["applied"],"native_persona_binding")
    op244=str(uuid4());need(a244.call("/api/current76/new",{"op_id":op244,"text":"FixtureMemory244","confirm_current_text":True})[0]==200,"native_daily_message")
    sync244();need(b"FixtureMemory244" in b244.call("/api/state")[1],"native_daily_two_node")
    need(b"FixtureMemory244" in a244.call("/api/admin/memory/query",{"query":"FixtureMemory244"})[1],"native_admin_search")
    need(a244.call("/api/admin/unlock",{"password":pw})[0]==200,"native_admin_stepup")
    rev244=json.loads(a244.call("/api/admin/memory/query",{"query":"FixtureMemory244"})[1])["revision"]
    need(a244.call("/api/admin/memory/turn/delete",{"revision":rev244,"origin":"pc","op_id":op244,"confirm":"delete","withdraw_op":str(uuid4())})[0]==200,"native_admin_withdraw")
    sync244();need(b"FixtureMemory244" not in b244.call("/api/state")[1],"native_admin_withdraw_sync")
    need(a244.call("/api/live/private/mode",{"enabled":True})[0]==200 and a244.call("/api/admin/status",{})[0]==409,"native_admin_private")
    need(a244.call("/api/live/private/mode",{"enabled":False})[0]==200,"native_private_exit")
"""
_ANCHOR="for n,m in sys.modules.copy().items():"
if _PRIOR.count(_ANCHOR)!=1:raise RuntimeError("previous_probe_changed")
_PROBE=_PRIOR.replace(_ANCHOR,_EXTRA+"\n"+_ANCHOR,1).replace(
    "extractiveSummaryDependency=True)))",
    "extractiveSummaryDependency=True,nativeDailyTwoNode=True,nativeAdminPersona=True,nativeAdminWithdrawal=True)))")


def accept(path,expected):
    with tempfile.TemporaryDirectory(prefix="amadeus-slot244-") as folder:
        root=Path(folder).resolve();slot=root/"slot";scratch=root/"scratch";scratch.mkdir(mode=0o700)
        verified=verify(path,expected,extract=slot)
        env={k:v for k,v in os.environ.items() if k.upper() in {
            "PATH","PATHEXT","SYSTEMROOT","WINDIR","COMSPEC","PROGRAMFILES","PROGRAMFILES(X86)","NUMBER_OF_PROCESSORS"}}
        env.update({k:str(scratch) for k in ("TMP","TEMP","TMPDIR","HOME","USERPROFILE","LOCALAPPDATA")})
        probe=scratch/"synthetic_probe244.py";probe.write_text(_PROBE,encoding="utf-8")
        run=subprocess.run([sys.executable,"-I","-S","-B","-X","utf8",str(probe),str(slot),str(scratch)],
            cwd=scratch,env=env,capture_output=True,timeout=150,creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
        if run.returncode:
            code=run.stderr.decode(errors="replace").splitlines()[-1:] or ["probe_failed"]
            raise RuntimeError("isolated product candidate: "+code[0][:180])
        return {**verified,**json.loads(run.stdout.decode("utf-8").splitlines()[-1])}


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("zip");p.add_argument("--sha256",required=True)
    args=p.parse_args();print(json.dumps(accept(args.zip,args.sha256),ensure_ascii=False))
if __name__=="__main__":main()