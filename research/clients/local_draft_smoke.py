"""Windows ordinary local submit failure: editable unsent retry, never auto-send."""
from argparse import ArgumentParser
from gc import collect
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import sqlite3
import sys
from tempfile import TemporaryDirectory
from threading import Event, Thread
from time import monotonic,sleep
from unittest.mock import patch
from contextlib import closing, contextmanager, nullcontext
from types import SimpleNamespace

from amadeus import desktop
from amadeus.core import Refused
from amadeus.local import GEMMA, Ollama

LOCAL_FAILURE = "合成回环失败：没有有效回复。"
SUBMITTED = "请判断实验台上的纸该如何对折。"
NEW_DRAFT = "这句是还未发送的新草稿。"


@contextmanager
def http_failure():
    """First POST gets no header; second succeeds. GET never enables sending."""
    release = Event()
    posted, checked = [], []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_args):
            pass

        def reply(self, value, content_type):
            body = (json.dumps(value, ensure_ascii=False) + "\n").encode()
            self.send_response(200)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            answers = {"/api/version": {"version": "synthetic"},
                       "/api/tags": {"models": [{"model": GEMMA}]},
                       "/api/ps": {"models": []}}
            if self.path not in answers:
                return self.send_error(404)
            checked.append(self.path)
            self.reply(answers[self.path], "application/json")

        def do_POST(self):
            size = int(self.headers.get("Content-Length", 0))
            if self.path != "/api/chat" or not 0 < size <= 1048576:
                return self.send_error(400)
            data = json.loads(self.rfile.read(size))
            if data.get("model") != GEMMA or not data.get("format"):
                return self.send_error(400)
            posted.append(data["messages"][-1]["content"])
            if len(posted) == 1:
                release.wait(5)
                return
            if len(posted) != 2:
                return self.send_error(400)
            pair = {"ja": "紙は真ん中で折って。", "zh": "从中间把纸对折。"}
            self.reply({"message": {"content": json.dumps(pair, ensure_ascii=False)},
                        "done": True, "done_reason": "stop"}, "application/x-ndjson")

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        service = SimpleNamespace(port=server.server_port, start_for=lambda model: model == GEMMA,
                                  close=lambda: None)
        try:
            yield service, posted, checked, release
        finally:
            release.set()
            server.shutdown()
            thread.join(2)


def run(*, http=False):
    repo=Path(__file__).resolve().parents[2]
    args=re.search(r"-m amadeus.desktop ([^\r\n]+)",(repo/"Amadeus-Live2D.cmd").read_text("ascii"))[1].split()
    actual=desktop.Window
    entered, release=Event(),Event()
    fault=["failure"]
    errors=[]

    def send(_model,_request,emit,_preview,stop):
        entered.set()
        if fault[0]=="partial":
            emit("紙を半分に折ってみて。｜试着把纸对折。\n")
        if not release.wait(5):
            raise AssertionError("fixture was not released")
        if stop.is_set():
            raise KeyboardInterrupt()
        raise Refused(LOCAL_FAILURE)

    with (http_failure() if http else nullcontext()) as fixture, \
            TemporaryDirectory(prefix="amadeus-draft-failure-") as directory:
        path=Path(directory)/"Amadeus"/"p1.sqlite3"

        def launch(root,session,style,**options):
            root.withdraw()
            ui=actual(root,session,style,**options)
            assert Path(session.path)==path and style=="F1"
            ui.voiced.set(False)
            root.report_callback_exception=lambda _kind,value,_tb:errors.append(value)

            def until(condition, seconds=6):
                end=monotonic()+seconds
                while monotonic()<end:
                    root.update()
                    if errors:
                        raise errors[0]
                    if condition():
                        return
                    sleep(.008)
                raise AssertionError("local draft smoke timed out")

            def rows():
                with closing(sqlite3.connect(path)) as db:
                    return db.execute("SELECT question,status,answer FROM turns ORDER BY rowid").fetchall()

            def launch_turn(mode):
                fault[0]=mode
                entered.clear()
                release.clear()
                assert not ui.entry.get()
                ui.entry.insert(0,SUBMITTED)
                ui.send_btn.invoke()
                until(entered.is_set)

            def verify_http():
                _, posted, checked, release_http = fixture
                ui.entry.insert(0, SUBMITTED)
                ui.send_btn.invoke()
                until(lambda: len(posted) == 1)
                until(lambda:not ui.busy)
                actual = ui.log.get("1.0", "end")
                assert "本机 Ollama 答复超时" in actual, actual[-100:]
                assert ui.entry.get() == SUBMITTED and "草稿已放回" in ui.status.get()
                assert rows() == [(SUBMITTED, "failed", "")]
                release_http.set()
                ui.readiness_btn.invoke()
                assert ui.readiness_panel is not None
                ui.readiness_panel.win.withdraw()
                until(lambda:"已登记目标模型" in ui.readiness_panel.model.get())
                assert "检查时未驻留" in ui.readiness_panel.model.get()
                assert checked == ["/api/version", "/api/tags", "/api/ps"]
                assert len(posted) == 1 and ui.entry.get() == SUBMITTED
                ui.close_readiness()
                until(lambda:not ui.busy)
                assert len(posted) == 1
                ui.send_btn.invoke()
                until(lambda: len(posted) >= 2 and not ui.busy)
                saved = rows()
                assert len(posted) == 2 and all(SUBMITTED in q for q in posted)
                assert saved[0] == (SUBMITTED, "failed", "")
                assert saved[1][:2] == (SUBMITTED, "done") and "从中间把纸对折" in saved[1][2]
                assert ui.entry.get() == ""
                print("Live2D local HTTP draft: precise timeout -> 3 read-only GETs -> explicit one-POST retry PASS",
                      flush=True)

            def verify():
                try:
                    until(lambda:not ui.busy)
                    if http:
                        return verify_http()
                    launch_turn("failure")
                    release.set()
                    until(lambda:not ui.busy)
                    assert ui.entry.get()==SUBMITTED and "草稿已放回" in ui.status.get()
                    assert rows()==[(SUBMITTED,"failed","")]
                    ui.entry.delete(0,"end")

                    launch_turn("failure")
                    ui.entry.insert(0,NEW_DRAFT)
                    release.set()
                    until(lambda:not ui.busy)
                    assert ui.entry.get()==NEW_DRAFT and len(rows())==2
                    ui.entry.delete(0,"end")

                    launch_turn("cancel")
                    ui.stop()
                    release.set()
                    until(lambda:not ui.busy)
                    assert not ui.entry.get() and rows()[-1]==(SUBMITTED,"stopped","")

                    launch_turn("partial")
                    until(lambda:"试着把纸对折" in ui.log.get("1.0","end"))
                    release.set()
                    until(lambda:not ui.busy)
                    assert not ui.entry.get() and rows()[-1][1]=="failed" and rows()[-1][2]

                    launch_turn("failure")
                    release.set()
                    until(lambda:not ui.busy)
                    assert ui.entry.get()==SUBMITTED
                    ui.privacy.invoke()
                    until(lambda:not ui.busy and ui.private)
                    assert not ui.entry.get() and ui.pending_local_draft is None and len(rows())==5
                    ui.privacy.invoke()
                    until(lambda:not ui.busy and not ui.private)
                    assert not ui.entry.get() and ui.pending_local_draft is None
                    assert all(q==SUBMITTED for q,_,_ in rows())
                    print("Live2D local draft: restore, protect new typing, Esc, partial, private, never auto-send OK",flush=True)
                except BaseException as exc:
                    errors.append(exc)
                finally:
                    release.set()
                    ui.close()
            with patch.object(ui.avatar,"show",lambda:None), \
                 patch.object(ui.speaker,"submit",side_effect=AssertionError("muted fixture should not speak")):
                root.after(100,verify)
                root.mainloop()
            root.mainloop=lambda:None
            return ui

        def short_connection(host, port, *, timeout):
            assert host == "127.0.0.1" and port == fixture[0].port
            return HTTPConnection(host, port, timeout=.24 if timeout == 120 else timeout)

        service = fixture[0] if http else SimpleNamespace(port=11434, start_for=lambda _model:True, close=lambda:None)
        transport = (patch("amadeus.local.http.client.HTTPConnection", short_connection) if http
                     else patch.object(Ollama, "stream_with_preview", send))
        with patch.dict(os.environ,{"LOCALAPPDATA":directory}),patch.object(sys,"argv",["desktop",*args]), \
             patch.object(desktop,"Window",launch),patch.object(desktop,"LocalOllama",return_value=service), \
             patch.object(desktop,"JapaneseVoice",side_effect=Refused("试验不初始化固定声")), transport:
            desktop.main()
        if errors:
            raise errors[0]
    collect()


if __name__=="__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--http-timeout", action="store_true",
                        help="use real loopback HTTP, not a stubbed model adapter")
    run(http=parser.parse_args().http_timeout)
