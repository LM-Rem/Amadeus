"""Owner-operated QQ pairing. Explicit live flag; never sends a message."""
import argparse
import json
import os
from pathlib import Path
import re
from threading import Event, Timer

from amadeus.qq_channel_service import PairingChallenge, PairingTransport, initialize_owner
from amadeus.qq_runtime import secret_reader, read_config
from amadeus.qq_transport import QQGateway


def _private_write(path, data):
    fd=os.open(path,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600)
    with os.fdopen(fd,"w",encoding="utf-8",newline="\n") as f:
        f.write(data);f.flush();os.fsync(f.fileno())


def main(argv=None):
    p=argparse.ArgumentParser(description="Amadeus QQ 只读本人配对；不会发送 QQ 消息、启动模型或启用通讯。")
    p.add_argument("--state",type=Path,required=True)
    p.add_argument("--credentials",type=Path,required=True)
    p.add_argument("--app-id",required=True)
    p.add_argument("--live-pair",action="store_true",help="明确允许三分钟 QQ 网关配对，只读本次随机码")
    a=p.parse_args(argv)
    if not a.live_pair:p.error("必须明确 --live-pair；未连接 QQ")
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,128}",a.app_id):p.error("AppID 格式错误")
    state,creds=a.state.absolute(),a.credentials.absolute()
    if (not state.is_dir() or not creds.is_dir() or state.resolve()!=state or creds.resolve()!=creds
            or state==creds or state in creds.parents or creds in state.parents):p.error("使用独立的既有专用目录")
    if os.name=="posix" and any(d.stat().st_mode&0o077 for d in (state,creds)):p.error("专用目录必须为 0700")
    if any((state/n).exists() or (state/n).is_symlink() for n in ("qq_inbox.sqlite3","qq_dialogue.sqlite3","qq_proactive.sqlite3")) or (creds/"qq-config.json").exists():
        p.error("已有配对记录，拒绝重建")
    challenge=PairingChallenge()
    transport=PairingTransport(challenge,app_id=a.app_id,secret_source=secret_reader(creds/"qq-app-secret"),live=True)
    stop=Event(); matches=[]
    def found(message):
        matches.append(message.sender_id);stop.set()
    timer=Timer(180,stop.set);timer.daemon=True;timer.start()
    print("在本人的 QQ 中向机器人私聊发送以下一次性随机码（不要交给他人）：",flush=True)
    print(challenge.code,flush=True)
    try: result=QQGateway(transport).run(found,stop,max_reconnects=2)
    finally:stop.set();timer.cancel()
    if len(matches)!=1:p.exit(2,"未配对："+str(result)+"。未写配对文件。\n")
    print("已收到对应随机码。只有你本人发出了这条私聊时才继续。",flush=True)
    if input("确认绑定（输入 YES）：").strip()!="YES":p.exit(2,"未授权保存。\n")
    initialize_owner(state,matches[0])
    config={"version":1,"owner_openid":matches[0],"app_id":a.app_id,"enabled":False,"allow_voice":False,"allow_proactive":False,"allow_cloud":False,"proactive_ai":False,"auto_media":False,"proactive_memory":False,"sticker_map":{}}
    _private_write(creds/"qq-config.json",json.dumps(config,indent=2)+"\n")
    if read_config(creds/"qq-config.json")!=config:raise ValueError("qq_config_verification")
    print("配对完成。QQ 通讯、主动消息和语音仍关闭；等待独立验收。")


if __name__=="__main__":main()
