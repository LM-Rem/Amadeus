"""Owner-only synthetic administration preview, no production state or API calls."""
from contextlib import contextmanager
from datetime import date
import argparse
import getpass
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from . import web_live_preview
from .web_admin_routes import mount
from .qq_catalog_admin import _save
from .web_memory_agent import MemoryAgentStore


@contextmanager
def open_admin_preview(root,password,cert,key,*,port=0,seed=True):
    root=Path(root).absolute()
    admin_dir=root/"admin"
    qq_state=root/"qq-state"
    qq_creds=root/"qq-creds"
    for p in (admin_dir,qq_state,qq_creds):
        p.mkdir(mode=0o700)
    _save(qq_creds/"qq-config.json",{"version":1,"owner_openid":"synthetic-admin-owner",
        "app_id":"synthetic-admin-app","enabled":False,"allow_voice":False,"allow_proactive":False,"sticker_map":{}})
    with web_live_preview.open_preview(root/"business",password,cert,key,port=port,
                                       avatar_pack=root/"no-personal-avatar") as (server,_):
        with mount(server,admin_dir,qq_dirs=(qq_state,qq_creds)) as ctl:
            if seed:
                server.replica.state("agenda",{"op_id":str(uuid4()),"title":"合成研究回顾","date":date.today().isoformat()})
                op=str(uuid4())
                server.replica.state("_computed_chat",("synthetic",{"op_id":op,"text":"我喜欢喝不加糖的红茶。"},"そうね。｜知道了。"))
                # Synthetic model proposal only, explicitly marked pending; no API call.
                MemoryAgentStore.initialize(ctl.proposals_path,server.replica)
                store=MemoryAgentStore(ctl.proposals_path,server.replica)
                try:
                    turn=store.begin(op,allowed=True)
                    turn.step(json.dumps({"action":"remember","category":"preference","quote":"我喜欢喝不加糖的红茶。"},ensure_ascii=False))
                except ValueError:
                    # A fixture not represented by an eligible completed ordinary source remains absent.
                    pass
            yield server,ctl


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--port",type=int,default=8780)
    args=p.parse_args()
    password=getpass.getpass("请输入至少16位临时后台口令（不回显）：")
    if len(password)<16:raise SystemExit("口令不足16位")
    with TemporaryDirectory(prefix="amadeus-admin-synthetic-") as tmp:
        root=Path(tmp).resolve()
        _,cert,key=web_live_preview._make_ca_and_leaf(root)
        with open_admin_preview(root,password,cert,key,port=args.port) as (server,_):
            print("Amadeus 独立管理台 · 合成预览（临时数据，不连接真实 QQ 或付费 API）",flush=True)
            print(f"先登录 {server.origin}/ ，然后自行访问 {server.origin}/admin",flush=True)
            print("本地测试证书，按 Ctrl+C 停止；关闭后不保留合成数据。",flush=True)
            try:server.serve_forever()
            except KeyboardInterrupt:pass

if __name__=="__main__":main()
