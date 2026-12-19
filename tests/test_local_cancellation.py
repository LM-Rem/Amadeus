"""Test-owned loopback verifies release before headers and during a stalled body."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import http.client
import json
from queue import Queue
from threading import Event, Thread
from time import monotonic, sleep
import unittest
from unittest.mock import patch

from amadeus.local import GEMMA, Ollama
from amadeus.persona import LANG


class LocalCancellationTest(unittest.TestCase):
    def exercise(self, headers_first, protocol):
        arrived, unblock, stopped = Event(), Event(), Event()
        outcome, output = Queue(), []
        class Handler(BaseHTTPRequestHandler):
            protocol_version = protocol
            def log_message(self,*args):
                pass
            def do_POST(self):
                self.rfile.read(int(self.headers.get("Content-Length")))
                if not arrived.is_set():
                    if headers_first:
                        self.send_response(200)
                        self.send_header("Connection","close")
                        self.end_headers()
                    arrived.set()
                    unblock.wait(4)
                    return
                payload=(json.dumps({"message":{"content":json.dumps({"ja":"晴れたのね。","zh":"天晴了。"},
                                                            ensure_ascii=False)},"done":True},
                                    ensure_ascii=False)+"\n").encode()
                self.send_response(200)
                self.send_header("Content-Length",str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)
        srv=ThreadingHTTPServer(("127.0.0.1",0),Handler)
        server=Thread(target=srv.serve_forever,kwargs={"poll_interval":.015},daemon=True)
        server.start()
        original=http.client.HTTPConnection
        endpoint=srv.server_port
        def route(host,port,timeout):
            self.assertEqual((host,port),("127.0.0.1",11434))
            return original(host,endpoint,timeout=2)
        model=Ollama(GEMMA)
        body=model.prepare([{"role":"system","content":LANG["dual"]},{"role":"user","content":"合成测试"}])
        def run():
            try:
                model.stream_with_preview(body,output.append,None,stopped)
                outcome.put("not stopped")
            except KeyboardInterrupt:
                outcome.put("stopped")
            except Exception as exc:
                outcome.put(exc)
        worker=Thread(target=run,daemon=True)
        try:
            with patch("amadeus.local.http.client.HTTPConnection",side_effect=route):
                worker.start()
                self.assertTrue(arrived.wait(1))
                sleep(.04)
                t=monotonic()
                stopped.set()
                worker.join(.8)
                self.assertFalse(worker.is_alive(),"this connection was not interrupted")
                self.assertLess(monotonic()-t,.8)
                self.assertEqual(outcome.get_nowait(),"stopped")
                self.assertEqual(output,[])
                fresh=[]
                model.stream(body,fresh.append)
                self.assertEqual(fresh,["晴れたのね。｜天晴了。"])
        finally:
            unblock.set()
            worker.join(2.1)
            srv.shutdown()
            srv.server_close()
            server.join(1)

    def test_cancel_before_first_headers(self):
        self.exercise(False,"HTTP/1.1")

    def test_cancel_while_legacy_close_body_is_stalled(self):
        self.exercise(True,"HTTP/1.0")

    def test_stopped_before_post_never_connects(self):
        stop=Event()
        stop.set()
        with patch("amadeus.local.http.client.HTTPConnection") as link, self.assertRaises(KeyboardInterrupt):
            Ollama(GEMMA).stream_with_preview(b"{}",self.fail,None,stop)
        link.assert_not_called()

