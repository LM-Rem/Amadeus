"""Beijing provider profiles: fixture transports only, no account or paid inference."""
import io
import json
import threading
from contextlib import redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from amadeus.web_cloud_budget import RequestBudget, wrap_text_backend
from amadeus.web_dashscope_text import DashScopeTextBackend, main

_ENDPOINT = "https://ws-synthetic.cn-beijing.maas.aliyuncs.com/compatible-mode/v1/chat/completions"
_CFG = dict(endpoint=_ENDPOINT, model="qwen-flash", api_key="synthetic-only-secret",
            enabled=True, max_requests=7)
_PAIR = '{"ja":"明日ですよ。","zh":"就是明天。"}'


def reply(model="qwen-flash", content=_PAIR, reason="stop", **fields):
    msg = {"role":"assistant","content":content,**fields}
    return json.dumps({"model":model,"choices":[{"finish_reason":reason,"message":msg}]}).encode()


class DashScopeTextProfileTests(unittest.TestCase):
    def setUp(self):
        self.dns = self.enterContext(patch("socket.getaddrinfo", side_effect=AssertionError("no network")))
        self.addCleanup(self.dns.assert_not_called)

    def test_offline_preflight_character_vs_general_models(self):
        for name, ready in (("qwen-plus",True),("qwen-flash",True),("qwen-plus-character",False)):
            out=io.StringIO()
            with redirect_stdout(out), patch("amadeus.web_dashscope_text.os.environ", {}):
                main(["--model",name])
            data=json.loads(out.getvalue())
            self.assertEqual(data["eligibleForExplicitAdapter"],ready)
            self.assertEqual((data["requestsSent"],data["liveVerified"]),(0,False))
        with self.assertRaisesRegex(ValueError,"character_protocol_not_verified"):
            DashScopeTextBackend(**{**_CFG,"model":"qwen-plus-character"})

    def test_region_label_exact_model_and_optin_fail_closed(self):
        path="/compatible-mode/v1/chat/completions"
        for target in ("https://foo.invalid"+path,"https://api.example.com/?v="+_ENDPOINT,
                       _ENDPOINT+"?", _ENDPOINT+"#abc", _ENDPOINT.replace("cn-beijing","ap-southeast-1"),
                       _ENDPOINT.replace("ws-synthetic","trial"),_ENDPOINT.replace("ws-synthetic","ws-a.invalid"),
                       _ENDPOINT.replace("https://","http://"),_ENDPOINT.replace("ws-synthetic","host@ws-synthetic")):
            with self.subTest(target=target), self.assertRaises(ValueError):
                DashScopeTextBackend(**{**_CFG,"endpoint":target})
        env={"AMADEUS_LLM_MODEL":"qwen-plus","AMADEUS_LLM_ENDPOINT":_ENDPOINT,
             "AMADEUS_LLM_ENABLED":"1","AMADEUS_LLM_MAX_REQUESTS":"1",
             "AMADEUS_LLM_API_KEY":"not-real-value"}
        self.assertEqual(DashScopeTextBackend.from_env(env).models(), ["qwen-plus"])
        for k,v in (("MODEL","qwen-plus-latest"),("MAX_REQUESTS","0"),("ENABLED","0"),
                    ("API_KEY",""),("ENDPOINT","")):
            with self.assertRaises(ValueError):
                DashScopeTextBackend.from_env({**env,"AMADEUS_LLM_"+k:v})

    def test_fixed_bilingual_shape_role_and_no_history_tools_or_search(self):
        for name in ("qwen-plus","qwen-flash"):
            sent=[]
            def transport(host,path,body,key,guard):
                sent.append(json.loads(body))
                return reply(model=name)
            q=DashScopeTextBackend(**{**_CFG,"model":name,"transport":transport})
            self.assertEqual(q.generate(name,'本轮合成问题。',threading.Event()),"明日ですよ。｜就是明天。")
            req,=sent
            self.assertEqual(set(req),{"model","stream","n","max_tokens","messages","response_format",
                                       "enable_search","enable_thinking"})
            self.assertFalse(req["enable_thinking"] or req["enable_search"] or req["stream"])
            self.assertEqual(req["response_format"],{"type":"json_object"})
            self.assertEqual(len(req["messages"]),2)
            system,user=req["messages"]
            self.assertEqual(user,{"role":"user","content":"本轮合成问题。"})
            self.assertIn("JSON",system["content"]); self.assertIn("Amadeus",system["content"])
            self.assertNotIn("本轮合成问题",system["content"])
            self.assertNotIn("synthetic-only-secret",json.dumps(req))
            self.assertLessEqual(req["max_tokens"],512)

    def test_wrong_alias_tools_invalid_bilingual_reply_or_length_refused_no_retry(self):
        for raw in (reply(model="qwen-flash-2025-07-28"),reply(model="qwen-plus"),reply(reason="length"),
                    reply(tool_calls=[{"id":"test"}]),reply(content="这里不是 JSON。"),
                    reply(content='{"ja":"3日ですよ。","zh":"是4日。"}'),
                    reply(content='{"ja":"明日ですよ。","zh":"就是明天。","motion":"walk"}'),
                    reply(content='{"ja":"only english","zh":"明天。"}')):
            called=[]
            def wire(*args):
                called.append(True)
                return raw
            q=DashScopeTextBackend(**{**_CFG,"transport":wire})
            with self.assertRaisesRegex(ValueError,"generation_failed"):
                q.generate("qwen-flash","合成问题",threading.Event())
            self.assertEqual(called,[True])

    def test_shared_budget_cancel_and_no_silent_model_or_retry(self):
        with TemporaryDirectory() as tmp:
            ledger=RequestBudget.create(Path(tmp).resolve()/"usage.db",daily=1,monthly=1)
            seen=threading.Event(); release=threading.Event(); cancel=threading.Event()
            calls=[]
            def wire(host,path,body,key,guard):
                calls.append(json.loads(body)["model"])
                seen.set(); release.wait(3)
                return reply()
            q=wrap_text_backend(DashScopeTextBackend(**{**_CFG,"transport":wire}),ledger)
            errors=[]
            def generate():
                try: q.generate("qwen-flash","本轮合成消息。",cancel)
                except ValueError as e: errors.append(str(e))
            th=threading.Thread(target=generate); th.start()
            try:
                self.assertTrue(seen.wait(2)); cancel.set(); th.join(2)
                self.assertFalse(th.is_alive()); self.assertEqual(errors,["cancelled"])
            finally:
                release.set(); th.join(2)
            with self.assertRaisesRegex(ValueError,"budget_exhausted"):
                q.generate("qwen-flash","另一个合成问题。",threading.Event())
            self.assertEqual(ledger.usage()["day_text"],1); self.assertEqual(calls,["qwen-flash"])

class UnifiedDashScopeRouteTests(unittest.TestCase):
    def test_cli_to_browser_to_budgeted_provider_is_synthetic_and_single_turn_only(self):
        import os
        import ssl
        from queue import Queue
        from amadeus import web_unified
        from research.clients.web_host_smoke import Client, make_certificate, operation_id, waiting
        from tests.test_web_lan import _OPENSSL
        if not _OPENSSL:
            self.skipTest("local OpenSSL required")
        with TemporaryDirectory() as tmp:
            path = Path(tmp).resolve()
            cert, key = make_certificate(_OPENSSL, path)
            ledger = RequestBudget.create(path/"budget.db", daily=1, monthly=2)
            env = {"AMADEUS_UNIFIED_PASSWORD":"synthetic-preview-browser-password", "AMADEUS_LLM_ENABLED":"1",
                   "AMADEUS_LLM_ENDPOINT":_ENDPOINT, "AMADEUS_LLM_MODEL":"qwen-flash",
                   "AMADEUS_LLM_API_KEY":"synthetic-only-secret","AMADEUS_LLM_MAX_REQUESTS":"2"}
            args = ["--node","cloud","--db",str(path/"cloud.db"),"--cert",str(cert),"--key",str(key),
                    "--port","0","--text-api","dashscope","--budget-ledger",str(ledger.path)]
            made, errors, calls = Queue(), [], []
            factory = web_unified.make_browser
            def capture(*a, **kw):
                s = factory(*a, **kw); made.put(s); return s
            def provider(host, route, body, token, guard):
                calls.append(json.loads(body)); return reply()
            def run():
                try: web_unified.main(args)
                except BaseException as exc: errors.append(type(exc).__name__)
            with patch.dict(os.environ, env), patch.object(web_unified,"make_browser",capture), patch(
                    "amadeus.web_cloud_text._https_post",side_effect=provider):
                th=threading.Thread(target=run, daemon=True); th.start()
                server=made.get(timeout=6)
                try:
                    self.assertEqual(calls, [])
                    client=Client(server.server_port,ssl.create_default_context(cafile=str(cert)))
                    client.login(env["AMADEUS_UNIFIED_PASSWORD"], "Synthetic browser")
                    client.api("agenda",{"op_id":operation_id(),"title":"NOT-TO-PROVIDER","date":"2030-12-23"})
                    waiting(lambda:client.api("compute").get("models")==["qwen-flash"], "model unavailable")
                    op=operation_id()
                    client.api("compute/start", {"op_id":op,"model":"qwen-flash","text":"这条合成问题。"})
                    waiting(lambda:client.api("compute/status", {"op_id":op})["status"]=="done","no result")
                    text=next(r["text"] for r in client.api("state")["messages"] if r["role"]=="assistant")
                    self.assertEqual(text,"明日ですよ。｜就是明天。")
                    self.assertEqual(len(calls),1)
                    self.assertNotIn("NOT-TO-PROVIDER",json.dumps(calls))
                    self.assertEqual(ledger.usage()["remaining"],0)
                finally:
                    server.shutdown(); th.join(5)
            self.assertFalse(th.is_alive()); self.assertEqual(errors,[])
