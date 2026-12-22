"""Offline browser fixture: actual provider adapter/strict ledgers, but injected TLS transport + synthetic SSE."""
from contextlib import contextmanager
from datetime import date
from pathlib import Path
import sys
import os
from types import SimpleNamespace
from unittest.mock import patch

from amadeus import web_current_speech as current
from amadeus.web_cost_reservation import CostLedger
from tests.test_web_dashscope_tts import Conn, Reply, sdk_sentence_stream

WORKSPACE="ws-synthetic-daily84"


@contextmanager
def wire_fixture(ledger,*,response=None):
    """Intercept only this module's HTTP dependency; never let a failed match fall through."""
    wire=[]
    class Wire(Conn):
        def __init__(self,host,port,*,timeout,context):
            if (host,port)!=(WORKSPACE+".cn-beijing.maas.aliyuncs.com",443):
                raise AssertionError("fixture target mismatch")
            super().__init__(Reply(response if response is not None else sdk_sentence_stream(b"\x06\x00"*24000)))
        def request(self,method,path,body,headers):
            if method!="POST" or path!=current.TTS_PATH or type(body) is not bytes:
                raise AssertionError("unexpected request")
            wire.append((body,ledger.status()["reservedTtsFen"]))
            return super().request(method,path,body,headers)
    with patch("amadeus.web_cloud_tts.http", SimpleNamespace(client=SimpleNamespace(HTTPSConnection=Wire))):
        yield wire


def main(argv=None):
    if argv is None: argv=sys.argv[1:]
    if len(argv)!=1: raise ValueError("one temporary directory required")
    root=Path(argv[0]).resolve()
    # A specific test date, not a date override in the service. Never inspect user Key or provider env.
    with patch("amadeus.web_cost_reservation._today",return_value=date(2026,12,22)):
        ledger=CostLedger.create(root/"cost84.db",opening_fen=89)
        with wire_fixture(ledger):
            adapter=current.build_daily_speech(workspace=WORKSPACE,api_key="not-a-real-credential",
                                              cost_ledger=ledger,enabled=True)
            with current.fixture(root/"fixture.sqlite3",os.environ.get("AMADEUS_CURRENT76_PASSWORD"),
                                 root/"server.pem",root/"server.key",root/"budget.db",speech_backend=adapter) as srv:
                print(srv.origin+"/",flush=True);srv.serve_forever()


if __name__=="__main__":main()
