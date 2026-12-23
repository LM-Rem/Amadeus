"""Strict digest, prior UI paths, shared QQ cloud daily budget and synthetic slot acceptance."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

from tools.build_live_update189 import verify
from tools.accept_live_update181 import _PROBE as _PRIOR

_QQ = r"""
    from amadeus.qq_cloud_budget import DailyQQCloudBudget
    from amadeus.qq_proactive import Policy
    from amadeus import web_live_preview as pv
    path=s.live_text._path;model=s.live_text._model;host=s.live_text._host
    workspace=host.split(".")[0]
    daily_path=qstate/"qq_cloud_daily.sqlite3"
    DailyQQCloudBudget.initialize(daily_path,"fixture-owner",model,workspace,cap=16)
    budget=DailyQQCloudBudget(daily_path,"fixture-owner")
    check=Policy(daily_cap=16,quiet_start=None,quiet_end=None,cooldown_seconds=0)
    provider_calls=[]
    synthetic=pv._make_synthetic_text_transport(model)
    def reply_only(h,p,body,*args,**kwargs):
        need("fixture189-current" in body.decode() and "fixture170-QQ ordinary" not in body.decode(),"qq_cloud_current_only")
        need(budget.status()["used"]==1,"qq_cloud_predebit")
        provider_calls.append(1)
        return synthetic(h,p,body,*args,**kwargs)
    s.live_text._post=reply_only
    q3,_=qq_channel_service.build_channel(s,qstate,owner_id="fixture-owner",app_id="synthetic-app",secret_source=lambda:"synthetic-only",enabled=True,request=fake,cloud_grant=lambda:True,daily_cloud_budget=budget,proactive_policy=check)
    need(q3.proactive.policy.daily_cap==16 and not q3.proactive.policy.window(datetime.now(timezone.utc).timestamp())[0],"qq_unrestricted_policy")
    now=datetime.now(timezone.utc).timestamp()
    a=q3.conversation.handle("fixture189-explicit","fixture-owner","fixture189-current",now,cloud_requested=True)
    need(a["status"]=="reply" and provider_calls==[1],"qq_cloud_explicit")
    need(q3.conversation.handle("fixture189-explicit","fixture-owner","fixture189-current",now,cloud_requested=True)["status"]=="duplicate","qq_cloud_duplicate")
    for i in range(15): budget.debit("fixture189:"+str(i),model,host,path)
    need(budget.status()["used"]==16,"qq_shared_cap")
    denied=q3.conversation.handle("fixture189-over","fixture-owner","fixture189-current",now,cloud_requested=True)
    need(denied["status"]=="cloud_quota_exhausted" and provider_calls==[1],"qq_17th_denied")
"""

_ANCHOR='    b.logout()\n\nclass Model'
if _PRIOR.count(_ANCHOR)!=1:raise RuntimeError("previous_probe_changed")
_PROBE=_PRIOR.replace(_ANCHOR,_QQ+"\n"+_ANCHOR,1).replace("qqFollowupDefaultOff=True)))","qqFollowupDefaultOff=True,qqDailyBudget=True,qqCloudCurrentOnly=True)))")


def accept(path,expected):
    with tempfile.TemporaryDirectory(prefix="amadeus-slot189-") as folder:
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

