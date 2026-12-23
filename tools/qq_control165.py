"""Local-only QQ operator commands for a previously bound private state.
Never connects to QQ or models. Runtime mount reads the config on each action.
"""
import argparse
import json
import os
from pathlib import Path
import tempfile
from contextlib import closing
import sqlite3
from amadeus.qq_channel import QQInbox
from amadeus.qq_core import QQConversation
from amadeus.qq_cloud_budget import DailyQQCloudBudget
from amadeus.qq_proactive import QQProactiveOutbox, Policy
from amadeus.qq_runtime import read_config,read_health
from amadeus.qq_catalog_admin import credentials_lock,CatalogError


def _save(path, cfg):
    fd,name=tempfile.mkstemp(prefix=".qq-config-",dir=path.parent)
    try:
        with os.fdopen(fd,"w",encoding="utf-8",newline="\n") as f:
            json.dump(cfg,f,indent=2);f.write("\n");f.flush();os.fsync(f.fileno())
        os.replace(name,path)
    finally:
        if os.path.exists(name):os.unlink(name)


def main(argv=None):
    p=argparse.ArgumentParser(description="只维护已配对 QQ 本机授权状态，不启动 QQ 或模型。")
    p.add_argument("--state",type=Path,required=True);p.add_argument("--credentials",type=Path,required=True)
    p.add_argument("action",choices=("status","enable","disable","voice-on","voice-off","auto-media-on","auto-media-off","proactive-on","proactive-off","proactive-ai-on","proactive-ai-off","proactive-memory-on","proactive-memory-off","proactive-extended-on","proactive-extended-off","cloud-authorize","cloud-revoke","cloud-daily-authorize","cloud-daily-revoke"))
    p.add_argument("--workspace");p.add_argument("--model");p.add_argument("--calls",type=int,default=0)
    p.add_argument("--confirm-ordinary-context",action="store_true")
    a=p.parse_args(argv)
    state,creds=a.state.absolute(),a.credentials.absolute()
    if any(not d.is_dir() or d.resolve()!=d or (os.name=="posix" and d.stat().st_mode&0o077) for d in (state,creds)):
        p.error("invalid private directory")
    try:
        with credentials_lock(creds):return _run_locked(p,a,state,creds)
    except CatalogError as exc:p.error(str(exc))


def _run_locked(p,a,state,creds):
    path=creds/"qq-config.json";cfg=read_config(path);owner=cfg["owner_openid"]
    receipt=state/"qq_dialogue.sqlite3";outboxpath=state/"qq_proactive.sqlite3"
    if not receipt.is_file() or not outboxpath.is_file():p.error("pairing state missing; do not rebuild")
    inbox=QQInbox(state/"qq_inbox.sqlite3",owner)
    QQConversation(None,receipt,owner_id=owner) # read identity, no runtime
    outbox=QQProactiveOutbox(outboxpath,owner,policy=Policy(daily_cap=16,quiet_start=None,quiet_end=None,cooldown_seconds=0) if cfg["proactive_extended"] else Policy())
    daily_path=state/"qq_cloud_daily.sqlite3"
    action=a.action
    if action=="enable":cfg["enabled"]=True
    elif action=="disable":
        cfg["enabled"]=False;_save(path,cfg);inbox.cancel_pending();outbox.set_enabled(owner,False);cfg["allow_proactive"]=False;cfg["auto_media"]=False;cfg["proactive_memory"]=False;cfg["cloud_daily"]=False
        if daily_path.exists():DailyQQCloudBudget(daily_path,owner).revoke()
    elif action in ("voice-on","voice-off"):cfg["allow_voice"]=action=="voice-on"
    elif action in ("auto-media-on","auto-media-off"):cfg["auto_media"]=action=="auto-media-on"
    elif action in ("proactive-on","proactive-off"):
        active=action=="proactive-on"
        # On disable revoke config first; on enable the persisted outbox grants before the config.
        if not active:cfg["allow_proactive"]=False;cfg["proactive_memory"]=False;_save(path,cfg)
        outbox.set_enabled(owner,active);cfg["allow_proactive"]=active
    elif action in ("proactive-ai-on","proactive-ai-off"):
        cfg["proactive_ai"]=action=="proactive-ai-on"
        if not cfg["proactive_ai"]:cfg["proactive_memory"]=False
    elif action in ("proactive-memory-on","proactive-memory-off"):
        if action=="proactive-memory-on" and not (cfg["allow_proactive"] and cfg["proactive_ai"]):p.error("enable proactive and proactive-ai explicitly first")
        cfg["proactive_memory"]=action=="proactive-memory-on"
    elif action in ("proactive-extended-on","proactive-extended-off"):
        cfg["proactive_extended"]=action=="proactive-extended-on"
    elif action=="cloud-daily-authorize":
        if not a.confirm_ordinary_context or a.calls!=16 or cfg["allow_cloud"]:
            p.error("confirm current ordinary text/candidate and exact daily 16; legacy cloud must be off")
        DailyQQCloudBudget.initialize(daily_path,owner,a.model,a.workspace,cap=16)
        cfg["cloud_daily"]=True
    elif action=="cloud-daily-revoke":
        cfg["cloud_daily"]=False;_save(path,cfg)
        if daily_path.exists():DailyQQCloudBudget(daily_path,owner).revoke()
    elif action=="cloud-authorize":
        if cfg["cloud_daily"]:p.error("daily cloud authorization already active")
        if not a.confirm_ordinary_context:p.error("confirm ordinary context and finite quota separately")
        QQConversation.authorize_cloud(receipt,owner_id=owner,workspace=a.workspace,model=a.model,max_calls=a.calls,allow_ordinary_context=True)
        cfg["allow_cloud"]=True
    elif action=="cloud-revoke":
        cfg["allow_cloud"]=False;_save(path,cfg);QQConversation.revoke_cloud(receipt,owner_id=owner)
    if action!="status":_save(path,cfg)
    with closing(sqlite3.connect(receipt.as_uri()+"?mode=ro",uri=True)) as db:
        exists=db.execute("SELECT 1 FROM sqlite_schema WHERE name='cloud_policy'").fetchone()
        cloud=db.execute("SELECT cap,used,live FROM cloud_policy WHERE k=1").fetchone() if exists else None
    daily=None
    if daily_path.exists():
        raw=DailyQQCloudBudget(daily_path,owner).status()
        daily={k:raw[k] for k in ("enabled","cap","used","remaining","day")}
        daily["enabled"]=daily["enabled"] and cfg["cloud_daily"]
    print(json.dumps({"proactiveExtended":cfg["proactive_extended"],"dailyCloud":daily,"enabled":cfg["enabled"],"voice":cfg["allow_voice"],"autoMedia":cfg["auto_media"],"gateway":read_health(state,enabled=cfg["enabled"]),"lastMedia":read_health(state,filename="qq-media-health.json",historical=True),"proactive":outbox.status(owner),"proactiveAI":cfg["proactive_ai"],"proactiveMemory":cfg["proactive_memory"],"cloud":cfg["allow_cloud"],"cloudQuota":None if cloud is None else {"cap":cloud[0],"used":cloud[1],"authorized":bool(cloud[2])},"inbox":inbox.counts()},ensure_ascii=False))


if __name__=="__main__":main()
