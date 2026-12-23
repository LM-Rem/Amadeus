"""After trusted hash verification, start only an extracted slot's isolated local synthetic preview."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

from tools.build_live_update123 import verify

# Isolated Python: no checkout, site packages, startup hook, secret environment or real role.
_PROBE=r"""
from contextlib import closing
from http.client import HTTPSConnection
from http.cookies import SimpleCookie
import json,os,socket,ssl,sys,threading,time
from pathlib import Path
from uuid import uuid4

slot=Path(sys.argv[1]).resolve();scratch=Path(sys.argv[2]).resolve()
sys.path.insert(0,str(slot))
def audit(event,args):
    if event=="socket.connect" and (not isinstance(args[1],tuple) or args[1][0]!="127.0.0.1"):
        raise PermissionError("nonloopback_blocked")
    if event=="socket.getaddrinfo" and args[0] not in (None,"127.0.0.1"):
        raise PermissionError("external_resolution_blocked")
sys.addaudithook(audit)
from amadeus import persona, web_daily_live as live, web_live_preview as preview, web_live_replication as replica
from amadeus import web_live_recovery as recovery, web_preview_guard as guard, web_live_proactive, web_live_context
def need(ok,error):
    if not ok: raise RuntimeError(error)
def inside(p):return Path(p).resolve().is_relative_to(slot)
for n,m in sys.modules.copy().items():
    if n=="amadeus" or n.startswith("amadeus."): need(inside(m.__file__),"mixed_runtime_slot")
need(live._live_ui_root()==slot/"clients"/"live_ui","wrong_ui_root")
need(all(persona.load_card(v) for v in persona.CARDS),"missing_persona")
ca,cert,key=preview._make_ca_and_leaf(scratch)
pw="synthetic-local-release-"+uuid4().hex
sslctx=ssl.create_default_context(cafile=str(ca))
with preview.open_preview(scratch/"state",pw,cert,key,avatar_pack=scratch/"no-private-role",synthetic_asr=False) as (srv,avatar):
    need(not avatar,"unexpected_role")
    thread=threading.Thread(target=srv.serve_forever,kwargs={"poll_interval":.05},daemon=True)
    thread.start();cookie="";csrf="";port=srv.server_port
    try:
        def call(route,data=None):
            hdr={"Connection":"close"}
            if cookie:hdr["Cookie"]=cookie
            if data is not None:
                hdr.update({"Content-Type":"application/json","Origin":srv.origin})
                if csrf:hdr["X-CSRF-Token"]=csrf
            with closing(HTTPSConnection("127.0.0.1",port,context=sslctx,timeout=4)) as c:
                c.request("GET" if data is None else "POST",route,None if data is None else json.dumps(data).encode(),hdr)
                with c.getresponse() as res:
                    return res.status,res.read(2_000_000),res.getheader("Set-Cookie")
        need(call("/api/session")[0]==401,"anonymous_session")
        status,page,_=call("/");need(status==200 and b"live.js" in page,"daily_page")
        status,js,_=call("/live.js");need(status==200 and js==(slot/"clients/live_ui/live.js").read_bytes(),"wrong_script")
        status,raw,cookiehdr=call("/api/login",{"password":pw,"device_name":"Synthetic slot check"});need(status==200,"login")
        csrf=json.loads(raw)["csrf"];jar=SimpleCookie();jar.load(cookiehdr); morsel,=jar.values();cookie=morsel.key+"="+morsel.value
        status,stage,_=call("/live-stage-frame");need(status==200 and b"__SCRIPT__" not in stage,"stage_compose")
        need(call("/api/agenda",{"op_id":str(uuid4()),"title":"fixture123","date":"2032-12-23"})[0]==200,"agenda_write")
        status,raw,_=call("/api/live/memory/query",{"query":"fixture123"});need(status==200 and b"fixture123" in raw,"agenda_evidence")
        need(call("/api/logout",{})[0]==200 and call("/api/session")[0]==401,"logout")
    finally:
        srv.shutdown();thread.join(3);need(not thread.is_alive(),"owned_listener_still_live")
replica.init_pc(scratch/"pc")
with replica.open_pc(scratch/"pc",pw,cert,key) as pc: need(not pc.linked,"unexpected_peer")
print(json.dumps({"slot":"isolated","moduleOrigins":"inside","entry":"https-loopback-synthetic","anonymous":401,
 "login":200,"agendaEvidence":True,"roleLoaded":False,"stageCompiled":True,"pcStartsUnpaired":True,
 "logout":401,"externalProviderCalls":0}))
"""


def accept(path,expected):
    with tempfile.TemporaryDirectory(prefix="amadeus-live123-check-") as tmp:
        root=Path(tmp).resolve()
        slot=root/"slot";scratch=root/"isolated";scratch.mkdir(mode=0o700)
        verified=verify(path,expected,extract=slot)
        env={k:v for k,v in os.environ.items() if k.upper() in {
            "PATH","PATHEXT","SYSTEMROOT","WINDIR","COMSPEC","PROGRAMFILES","PROGRAMFILES(X86)","NUMBER_OF_PROCESSORS"}}
        env.update({k:str(scratch) for k in ("TMP","TEMP","TMPDIR","HOME","USERPROFILE","LOCALAPPDATA")})
        result=subprocess.run([sys.executable,"-I","-S","-B","-X","utf8","-c",_PROBE,str(slot),str(scratch)],
                             cwd=scratch,env=env,capture_output=True,timeout=90,
                             creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
        if result.returncode:
            # Never log HTTP payloads or credentials. The controlled fixture only reports final error code.
            code=result.stderr.decode(errors="replace").splitlines()[-1:] or ["probe_failed"]
            raise RuntimeError("isolated candidate: "+code[0][:180])
        return {**verified,**json.loads(result.stdout.decode("utf-8").splitlines()[-1])}


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("zip");p.add_argument("--sha256",required=True)
    args=p.parse_args();print(json.dumps(accept(args.zip,args.sha256),ensure_ascii=False))


if __name__=="__main__":main()

