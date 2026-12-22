"""Browser-only fixture: source daily handler and real SSE parser; exact endpoint is an in-memory object."""
from contextlib import contextmanager
from datetime import date
import os
from pathlib import Path
import sys
from types import SimpleNamespace
from unittest.mock import patch
from amadeus import web_current_speech as current, web_soft_budget as soft
from amadeus.web_metered_speech import build_metered_speech
from research.clients.web_daily_speech84_fixture import WORKSPACE
from tests.test_web_dashscope_tts import Conn, Reply, sdk_sentence_stream

ORIGIN="https://"+WORKSPACE+".cn-beijing.maas.aliyuncs.com"


@contextmanager
def wire(ledger,*,raw=None,on_read=None):
    transfers=[]
    class Res(Reply):
        def read1(self,n):
            if on_read is not None:on_read()
            return super().read1(n)
    class Wire(Conn):
        def __init__(self,host,port,*,timeout,context):
            if ("https://"+host,port)!=(ORIGIN,443):raise AssertionError("unexpected host")
            super().__init__(Res(sdk_sentence_stream(b"\x01\x00"*24000) if raw is None else raw))
        def request(self,method,path,body,headers):
            if method!="POST" or path!=current.TTS_PATH:raise AssertionError("unexpected method/route")
            transfers.append((body,ledger.status()["unresolved"]))
            super().request(method,path,body,headers)
    with patch("amadeus.web_cloud_tts.http",SimpleNamespace(client=SimpleNamespace(HTTPSConnection=Wire))):
        yield transfers


def make(root):
    ledger=soft.SoftBudget.create(root/"soft.db",yuan=1,origin=ORIGIN,consent=soft.CONSENT,
                                  opening_nano=0,previous_text=0,previous_tts=0)
    backend=build_metered_speech(workspace=WORKSPACE,api_key="not-a-real-credential",soft_ledger=ledger,
                                 yuan=1,consent=soft.CONSENT,preflight=lambda:True,enabled=True)
    return ledger,backend


def main():
    root=Path(sys.argv[1]).resolve()
    with patch("amadeus.web_cost_reservation._today",return_value=date(2026,12,22)):
        ledger,adapter=make(root)
        with wire(ledger), current.fixture(root/"fixture.sqlite3",os.environ.get("AMADEUS_CURRENT76_PASSWORD"),
                                    root/"server.pem",root/"server.key",root/"budget.db",speech_backend=adapter) as srv:
            print(srv.origin+"/",flush=True);srv.serve_forever()


if __name__=="__main__":main()
