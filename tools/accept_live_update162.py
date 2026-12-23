"""Strict digest, prior and shared PC UI slot tests, no service installed."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

from tools.build_live_update162 import verify

from tools.accept_live_update149 import _PROBE as _OLD_PROBE

_SHARED=r"""
# #162 shared shell: actual independent PC HTTPS can load the same UI asset bytes;
# the cloud browser must still use its original cloud scripts, never a PC controller.
replica.init_pc(scratch/"pc-shared162")
with replica.open_pc(scratch/"pc-shared162",pw,cert,key,frontend="shared") as ps,serving(ps):
    p=Browser(ps)
    st,html=p.call("/");need(st==200 and b"data-pc-mode" in html and b"pc_shared157.js" in html and b"pc_shared_media157.js" in html,"shared_pc_shell_missing")
    need(b'src="/live.js"' not in html,"cloud_controller_on_pc")
    st,css=p.call("/live.css");need(st==200 and css==(slot/"clients/live_ui/live.css").read_bytes(),"shared_css_differs")
    for member in ("pc_shared157.css","pc_shared157.js","pc_shared_media157.js"):
        st,raw=p.call("/"+member);need(st==200 and raw==(slot/"clients/live_ui"/member).read_bytes(),"shared_missing_asset")
    need(p.call("/api/session")[0]==401,"shared_anonymous_state")
    p.login();need(p.api("session")["replica_link"] is False,"shared_default_link")
    day=datetime.now(timezone(timedelta(hours=8))).date().isoformat()
    p.api("agenda",{"op_id":str(uuid4()),"title":"fixture162-shared","date":day})
    need("fixture162-shared" in str(p.api("state")["agenda"]),"shared_business_state")
    need(p.call("/_private/replica/exchange",{})[0]==404,"shared_browser_private_node")
    need(p.call("/api/current76/new",{})[0]==404,"shared_cloud_chat_route")
    p.logout()
"""
_ANCHOR="# Explicit v2 candidate separate from the default AMF1 HTTP service, never auto migrated."
if _OLD_PROBE.count(_ANCHOR)!=1:raise RuntimeError("prior_probe_boundary_changed")
_CLOUD_ANCHOR='    for fname in ("reflection127.js","visual128.js","live.js"):'
if _OLD_PROBE.count(_CLOUD_ANCHOR)!=1:raise RuntimeError("cloud_probe_boundary_changed")
_CLOUD_CHECK='    need(b"pc_shared157.js" not in page and b.call("/pc_shared157.js")[0]==404,"pc_controller_exposed_by_cloud")\n'
_PROBE=_OLD_PROBE.replace(_CLOUD_ANCHOR,_CLOUD_CHECK+_CLOUD_ANCHOR).replace(_ANCHOR,_SHARED+"\n"+_ANCHOR).replace("roleLoaded=False)))","roleLoaded=False,sharedPcShell=True,sharedCssByteExact=True,sharedCloudRoutesDenied=True)))")



def accept(path,expected):
    with tempfile.TemporaryDirectory(prefix="amadeus-slot162-") as folder:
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

