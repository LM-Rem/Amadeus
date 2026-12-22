"""Only the local IP is ever dialed. Uses the actual TLS HTTP transport and its fixed, once-only POST."""
import io
import json
from http.client import HTTPSConnection
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from pathlib import Path
import socket
import ssl
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Event,Thread
import unittest
from unittest.mock import patch
from amadeus import web_qwen38_text as route,web_cloud_text as wire
from research.clients.web_host_smoke import make_certificate
from tests.test_web_lan import _OPENSSL


def request(**extra):
    options=dict(model=route.MODEL,workspace="ws-q92-local",region=route.REGION,current_text="看看纸。",consent=route.CONSENT)
    return route.prepare(**(options|extra))


def response(**extra):
    return {"object":"chat.completion","model":route.MODEL,"choices":[{"index":0,"finish_reason":"stop","message":{"role":"assistant",
         "content":json.dumps({"ja":"紙を見ます。","zh":"我看看纸。"},ensure_ascii=False)}}],
         "usage":{"prompt_tokens":42,"completion_tokens":10,"total_tokens":52,"prompt_tokens_details":{"cached_tokens":8,"audio_tokens":0},
                  "completion_tokens_details":{"reasoning_tokens":0,"audio_tokens":0}}}|extra


def data(x):return json.dumps(x,ensure_ascii=False,separators=(",",":")).encode()


class Contract(unittest.TestCase):
    def test_current_input_only_without_default_model_or_use_of_legacy_price(self):
        req=request();q=json.loads(req.body)
        self.assertEqual(req.target,"https://ws-q92-local.cn-beijing.maas.aliyuncs.com/compatible-mode/v1/chat/completions")
        self.assertEqual(set(q),{"model","messages","stream","enable_thinking","enable_search","response_format","n","max_completion_tokens"})
        self.assertEqual(q["messages"],[{"role":"system","content":route.PROMPT},{"role":"user","content":"看看纸。"}])
        self.assertIn("json",route.PROMPT.lower());self.assertEqual(q["max_completion_tokens"],128)
        self.assertIs(q["stream"],False);self.assertIs(q["enable_thinking"],False);self.assertIs(q["enable_search"],False)
        for change in (dict(model="qwen-flash"),dict(model="qwen3.8-flash-latest"),dict(workspace="ws-a/redirect"),
                       dict(current_text=" "),dict(current_text="文"*2000),dict(consent=False),dict(region="global")):
            with self.subTest(change=change),self.assertRaises(ValueError):request(**change)
        from amadeus import web_cost_reservation as legacy
        with self.assertRaises(ValueError):legacy._price(req.target,req.body)
    def test_bilingual_alignment_strict_receipt_and_bounded_variance(self):
        good=route.decode(data(response()));self.assertEqual((good.prompt_tokens,good.completion_tokens,good.cached_tokens),(42,10,8))
        self.assertIn("紙",good.answer)
        d=response();d["usage"].update(completion_tokens=138,total_tokens=180)
        self.assertEqual(route.decode(data(d)).completion_tokens,138)
        d["usage"].update(completion_tokens=139,total_tokens=181)
        with self.assertRaises(ValueError):route.decode(data(d))
        for mutate in (lambda r:r.update(model="qwen-flash"),lambda r:r.pop("usage"), lambda r:r["usage"].update(total_tokens=True),
            lambda r:r["usage"]["prompt_tokens_details"].update(cached_tokens=43),
            lambda r:r["usage"]["completion_tokens_details"].update(audio_tokens=4),
            lambda r:r["usage"].update(cache_creation_input_tokens=2000),
            lambda r:r["choices"][0].update(finish_reason="length"),
            lambda r:r["choices"][0]["message"].update(content=json.dumps({"ja":"only English","zh":"only English"})),
            lambda r:r["choices"][0]["message"].update(reasoning_content="not wanted"),
            lambda r:r["choices"][0]["message"].update(tool_calls=[{}]),
            lambda r:r["choices"][0]["message"].update(content='{"ja":"one","ja":"two","zh":"三"}')):
            r=response();mutate(r)
            with self.assertRaises(ValueError):route.decode(data(r))
        bad=data(response()).replace(b'"model":',b'"model":"qwen-flash","model":')
        with self.assertRaises(ValueError):route.decode(bad)
    def test_price_is_new_undiscounted_and_hold_preserves_billable_receipt(self):
        reviewed=route.review(data(response()))
        self.assertFalse(reviewed.hold);self.assertEqual(reviewed.receipt.gross_nano,42*800+10*2700)
        for malformed in ("length","above_plan"):
            d=response()
            if malformed=="length":d["choices"][0]["finish_reason"]="length"
            else:d["usage"].update(prompt_tokens=4097,total_tokens=4107)
            held=route.review(data(d));self.assertTrue(held.hold);self.assertIsNone(held.answer)
            self.assertGreater(held.receipt.gross_nano,0)
        with self.assertRaises(ValueError):route.review(data(response(model="qwen-flash")))
    def test_default_entry_sends_zero_calls(self):
        p=subprocess.run([sys.executable,"-B","-m","amadeus.web_qwen38_text"],capture_output=True,check=True)
        self.assertIs(json.loads(p.stdout)["liveAdmission"],False)
    @unittest.skipUnless(_OPENSSL,"temporary certificate needed")
    def test_actual_single_post_tls_without_leaving_loopback(self):
        calls=[];req=request()
        class Provider(BaseHTTPRequestHandler):
            def log_message(self,*args):pass
            def do_POST(self):
                body=self.rfile.read(int(self.headers["Content-Length"]))
                calls.append((self.headers.get("Host"),self.path,self.headers.get("Authorization"),body))
                raw=data(response());self.send_response(200);self.send_header("Content-Type","application/json")
                self.send_header("Content-Length",str(len(raw)));self.end_headers();self.wfile.write(raw)
        with TemporaryDirectory() as tmp:
            p=Path(tmp);cert=p/"cert.pem";key=p/"key.pem"
            subprocess.run([_OPENSSL,"req","-x509","-newkey","rsa:2048","-nodes","-days","1",
                "-subj","/CN="+req.host,"-addext","subjectAltName=DNS:"+req.host,"-keyout",str(key),"-out",str(cert)],
                check=True,capture_output=True,timeout=15)
            with ThreadingHTTPServer(("127.0.0.1",0),Provider) as server:
                tls=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER);tls.load_cert_chain(cert,key)
                server.socket=tls.wrap_socket(server.socket,server_side=True);thr=Thread(target=server.serve_forever,daemon=True);thr.start()
                def mapped(host,port,*,timeout,context):
                    self.assertEqual((host,port),(req.host,443))
                    context.load_verify_locations(cafile=str(cert))
                    c=HTTPSConnection(host,port,timeout=timeout,context=context)
                    def local(addr,timeout,source_address=None):
                        self.assertEqual(addr,(req.host,443));return socket.create_connection(("127.0.0.1",server.server_port),timeout)
                    c._create_connection=local;return c
                try:
                    with patch.object(wire,"HTTPSConnection",side_effect=mapped):
                        # The fabricated header value is not an API Key. The socket is forced to the local TLS fixture.
                        raw=wire._https_post(req.host,route.PATH,req.body,"only-an-offline-fixture",wire._Guard(Event(),5))
                finally:server.shutdown();thr.join(4)
        self.assertEqual(calls,[(req.host,route.PATH,"Bearer only-an-offline-fixture",req.body)])
        result=route.decode(raw);self.assertEqual(result.usage()["total_tokens"],52)
