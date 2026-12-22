"""Inert fixture for the existing isolated Edge acceptance harness. Never accepts a Key or contacts the Internet."""
from contextlib import ExitStack
from datetime import date
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
import json
import os
from pathlib import Path
import ssl
import sys
from tempfile import gettempdir
from threading import Thread
from unittest.mock import patch

from amadeus import web_qwen38_text as codec,web_provider_service as gate,web_successor_current as ui
from amadeus.web_successor_loopback import LoopbackTLS
from amadeus.web_successor_text import SuccessorText
from amadeus.web_cloud_budget import RequestBudget
from tests.successor_budget_fixture import make_ledger


def main():
    if len(sys.argv)!=2:raise ValueError("disposable_fixture_required")
    root=Path(sys.argv[1]).resolve()
    if not root.name.startswith("amadeus-current76-") or root.parent!=Path(gettempdir()).resolve():
        raise ValueError("owned_fixture_temp_required")
    with ExitStack() as stack:
        for clock in ("amadeus.web_cost_reservation._today","amadeus.web_successor_budget._today"):
            stack.enter_context(patch(clock,return_value=date(2026,12,22)))
        moneydir=root/"money98";moneydir.mkdir(mode=0o700);ledger=make_ledger(moneydir)
        count=RequestBudget.create(root/"mock-voice98.sqlite3",daily=2,monthly=5)
        class Provider(BaseHTTPRequestHandler):
            def log_message(self,*a):pass
            def do_POST(self):
                n=int(self.headers.get("Content-Length","0"))
                if not 0<n<=12000 or self.path!=codec.PATH or self.headers.get("Authorization"):
                    self.send_error(400);return
                q=json.loads(self.rfile.read(n))
                if (q.get("model")!=codec.MODEL or len(q.get("messages",[]))!=2 or
                        q["messages"][-1]["content"]!="合成的纸船是什么？" or ledger.status()["unresolved"]!=1):
                    self.send_error(400);return
                answer={"ja":"確認しました。紙を見ます。テストです。","zh":"确认了。看看纸。是测试。"}
                d={"model":codec.MODEL,"choices":[{"finish_reason":"stop","message":{"role":"assistant","content":json.dumps(answer,ensure_ascii=False)}}],
                   "usage":{"prompt_tokens":54,"completion_tokens":24,"total_tokens":78}}
                raw=json.dumps(d,ensure_ascii=False).encode()
                self.send_response(200);self.send_header("Content-Type","application/json")
                self.send_header("Content-Length",str(len(raw)));self.end_headers();self.wfile.write(raw)
        peer=stack.enter_context(ThreadingHTTPServer(("127.0.0.1",0),Provider))
        tls=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER);tls.load_cert_chain(root/"server.pem",root/"server.key")
        peer.socket=tls.wrap_socket(peer.socket,server_side=True)
        thr=Thread(target=peer.serve_forever,daemon=True);thr.start();stack.callback(thr.join,3);stack.callback(peer.shutdown)
        text=SuccessorText(ledger=ledger,transport=LoopbackTLS(peer.server_port,(root/"ca.pem").read_text(encoding="ascii")),
                            workspace="ws-fixture",region=codec.REGION,model=codec.MODEL)
        pair=gate._Pair(root/"state98.db","cloud");stack.callback(pair.stop)
        server=stack.enter_context(ui.profile(pair,os.environ["AMADEUS_CURRENT76_PASSWORD"],root/"server.pem",root/"server.key",
                                               text=text,mock_voice_count=count))
        print(server.origin+"/",flush=True);server.serve_forever()


if __name__=="__main__":main()
