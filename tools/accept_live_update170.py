"""Strict digest, prior UI paths and same-store QQ synthetic slot acceptance."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

from tools.build_live_update170 import verify
from tools.accept_live_update162 import _PROBE as _PRIOR

_QQ = r"""
    # QQ channel composition in same preview store, no real external traffic.
    from amadeus import qq_channel_service, qq_runtime
    qstate=scratch/"qq-channel";qstate.mkdir(mode=0o700)
    qcreds=scratch/"qq-creds";qcreds.mkdir(mode=0o700)
    with qq_runtime.mount_qq(s,qstate,qcreds) as status:need(status["status"]=="not_configured","qq_default_off")
    qq_channel_service.initialize_owner(qstate,"fixture-owner")
    class FixtureLocal:
        def run_llm_motion(self,model,messages,cancel,*,image_b64=None):
            need(model=="fixture170-local" and not cancel.is_set() and image_b64 is None,"qq_model_scope")
            need("fixture149" in repr(messages),"qq_same_web_memory")
            return "こんにちは。｜你好。","smile","none"
    s.live_text._local_pc_executor=FixtureLocal()
    s.live_settings.update({"llm":{"provider":"pc_local","model":"fixture170-local"}})
    sent=[]
    def fake(method,path,headers,body):
        if path=="/app/getAppAccessToken":return 200,{},{"access_token":"synthetic-qq-token","expires_in":120}
        need(path=="/v2/users/fixture-owner/messages" and body["msg_type"]==0,"qq_test_scope")
        sent.append(body);return 200,{},{"id":"synthetic-receipt"}
    q,_=qq_channel_service.build_channel(s,qstate,owner_id="fixture-owner",app_id="synthetic-app",secret_source=lambda:"synthetic-only",enabled=True,request=fake)
    raw={"op":0,"t":"C2C_MESSAGE_CREATE","d":{"author":{"user_openid":"fixture-owner"},"id":"fixture-qq-id","content":"fixture170-QQ ordinary","timestamp":datetime.now(timezone.utc).isoformat()}}
    need(q.on_message(q.transport.accept(raw))=="accepted","qq_inbound_accept")
    need(q.process_once()=="sent" and len(sent)==1,"qq_outbound")
    need("fixture170-QQ ordinary" in str(b.api("state")["messages"]),"qq_same_web_storage")
    need(q.transport.accept(raw) is None and q.process_once()=="empty","qq_repeat")
    need(b.call("/api/qq/send",{})[0]==404,"qq_public_route_forbidden")
    need(q.proactive.status(q.owner)["enabled"] is False,"qq_proactive_default_off")
"""
_ANCHOR='    b.logout()\n\nclass Model'
if _PRIOR.count(_ANCHOR)!=1:raise RuntimeError("previous_probe_changed")
_PROBE=_PRIOR.replace(_ANCHOR,_QQ+"\n"+_ANCHOR,1).replace("sharedCloudRoutesDenied=True)))","sharedCloudRoutesDenied=True,qqSameMemory=True,qqDisabledByDefault=True)))")


def accept(path,expected):
    with tempfile.TemporaryDirectory(prefix="amadeus-slot170-") as folder:
        root=Path(folder).resolve();slot=root/"slot";scratch=root/"scratch";scratch.mkdir(mode=0o700)
        verified=verify(path,expected,extract=slot)
        env={k:v for k,v in os.environ.items() if k.upper() in {
            "PATH","PATHEXT","SYSTEMROOT","WINDIR","COMSPEC","PROGRAMFILES","PROGRAMFILES(X86)","NUMBER_OF_PROCESSORS"}}
        env.update({k:str(scratch) for k in ("TMP","TEMP","TMPDIR","HOME","USERPROFILE","LOCALAPPDATA")})
        run=subprocess.run([sys.executable,"-I","-S","-B","-X","utf8","-c",_PROBE,str(slot),str(scratch)],
            cwd=scratch,env=env,capture_output=True,timeout=90,creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
        if run.returncode:
            code=run.stderr.decode(errors="replace").splitlines()[-1:] or ["probe_failed"]
            raise RuntimeError("isolated product candidate: "+code[0][:180])
        return {**verified,**json.loads(run.stdout.decode("utf-8").splitlines()[-1])}


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("zip");p.add_argument("--sha256",required=True)
    args=p.parse_args();print(json.dumps(accept(args.zip,args.sha256),ensure_ascii=False))
if __name__=="__main__":main()

