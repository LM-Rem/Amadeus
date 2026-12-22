"""Isolated AMF1 runtime fixture for browser-local role integration; no provider or asset file access."""
import os
from pathlib import Path
import sys

from amadeus import web_current_speech, web_daily_avatar, web_provider_service, web_unified
from amadeus.web_cloud_budget import RequestBudget


def main(folder):
    tmp = Path(folder)
    pair = web_provider_service._Pair(tmp / "synthetic-amf1.sqlite3", "cloud")
    try:
        with web_unified.make_browser(pair, os.environ["AMADEUS_CURRENT76_PASSWORD"], tmp / "server.pem",
                                       tmp / "server.key", 0, local_memory=False) as s:
            s.RequestHandlerClass = web_provider_service._Handler
            s.provider_enabled = False
            s.cookie_name = "__Host-amadeus_daily86_" + str(s.server_port)
            with web_current_speech.mount(s, RequestBudget(tmp / "budget.db")), web_daily_avatar.mount(s):
                print(s.origin + "/", flush=True)
                s.serve_forever()
    finally:
        pair.stop()


if __name__ == "__main__":
    main(sys.argv[1])
