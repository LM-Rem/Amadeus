"""Independent Web current-only adapter; real loopback HTTPS, literal silence only."""
from contextlib import closing
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event, RLock, Thread
from unittest import TestCase
from unittest.mock import patch
from uuid import uuid4
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from http.client import HTTPSConnection
import base64
import json
import sqlite3
import ssl

from amadeus.qq_cloud_budget import DailyQQCloudBudget
from amadeus.web_cloud_budget import RequestBudget
from amadeus.web_daily_live import _UnlimitedBudget
from amadeus.web_component_web_current_cloud import (
    ComponentWebCurrentCloud, WebAttemptJournal, WebCurrentAccess, WebRoute, FixtureHTTPSProvider)
from amadeus.web_component_current_cloud import PROMPT
from amadeus.web_memory_component_store import ComponentStore
from amadeus.web_live_preview import _make_ca_and_leaf
from amadeus import web_voice, web_dashscope_tts, web_qwen_audio31


def uid():
    return str(uuid4())


class WebCurrent267(TestCase):
    @classmethod
    def setUpClass(cls):
        tls = cls.enterClassContext(TemporaryDirectory())
        cls.ca, cls.cert, cls.key = _make_ca_and_leaf(tls)

    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        pair = uid()
        self.store = ComponentStore.initialize(self.root/"web.db", self.root/"web.floor", pair=pair, node="cloud")
        self.peer = ComponentStore.initialize(self.root/"pc.db", self.root/"pc.floor", pair=pair, node="pc")
        self.addCleanup(self.store.close)
        self.addCleanup(self.peer.close)
        self.budget = RequestBudget.create(self.root/"count.sqlite", daily=4, monthly=8)
        DailyQQCloudBudget.initialize(self.root/"qq.sqlite", "qq-owner", "qwen-flash", "llm-qq-test", 16)
        self.qq = DailyQQCloudBudget(self.root/"qq.sqlite", "qq-owner")
        self.owner = "fixture-owner"
        self.route = WebRoute("qwen-flash", "llm-fixture267.cn-beijing.maas.aliyuncs.com")
        self.jpath = self.root/"attempts.sqlite"
        self.journal = WebAttemptJournal.initialize(self.jpath, self.store, self.budget, self.route, self.owner,
                                                   synthetic_fixture=True)
        self.online = False
        self.epoch = 1
        self.approved = None
        self.gate = RLock()
        self.calls = []
        self.before = self.after = None
        self.no_guard = self.twice = False
        tc = self

        class Provider(BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def do_POST(self):
                raw = self.rfile.read(int(self.headers["Content-Length"]))
                q = json.loads(raw)
                tc.calls.append((self.path, q, tc.budget.usage()))
                if self.path.endswith("/chat/completions"):
                    data = json.dumps({"model": q["model"], "object": "chat.completion", "choices": [
                        {"index": 0, "finish_reason": "stop", "message": {"role": "assistant",
                         "content": json.dumps({"ja": "はい。確認します。", "zh": "明白。确认一下。"}, ensure_ascii=False)}}],
                        "usage": {"prompt_tokens": 100, "completion_tokens": 10, "total_tokens": 110}},
                        ensure_ascii=False).encode()
                    mime = "application/json"
                else:
                    # Literal zero PCM, no voice/music synthesis or actual provider.
                    audio = base64.b64encode(b"\0"*800).decode("ascii")
                    if q["model"] == web_dashscope_tts.MODEL:
                        msgs = [{"output":{"type":"sentence-begin"}},
                                {"output":{"type":"sentence-synthesis","audio":{"data":audio}}},
                                {"output":{"finish_reason":"stop"}}]
                    else:
                        usage = {"input_tokens":4,"output_tokens":7,"total_tokens":11,"characters":5}
                        msgs = [{"request_id":"fixture","output":{"type":kind,"finish_reason":"null",
                                 "sentence":{"index":0},"audio":{"data":content}}}
                                for kind,content in (("sentence-begin",""),("sentence-synthesis",audio),("sentence-end",""))]
                        msgs[-1]["usage"] = usage
                        msgs.append({"request_id":"fixture","output":{"finish_reason":"stop"},"usage":usage})
                    data = b"".join(b"event:result\ndata:"+json.dumps(m).encode()+b"\n\n" for m in msgs)
                    mime = "text/event-stream"
                self.send_response(200)
                self.send_header("Content-Type", mime)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

        class FixtureServer(ThreadingHTTPServer):
            def handle_error(self, request, client_address):
                # Before-POST gates may deliberately close a valid TLS connection.
                import sys
                if not isinstance(sys.exc_info()[1], (ConnectionResetError, BrokenPipeError)):
                    super().handle_error(request, client_address)

        self.server = FixtureServer(("127.0.0.1", 0), Provider)
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(self.cert, self.key)
        self.server.socket = context.wrap_socket(self.server.socket, server_side=True)
        self.client_tls = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        self.client_tls.load_verify_locations(cafile=self.ca)
        self.thread = Thread(target=self.server.serve_forever, kwargs={"poll_interval":.02}, daemon=True)
        self.thread.start()
        self.addCleanup(self.stop_server)
        self._actual_transport = FixtureHTTPSProvider.__call__
        self.enterContext(patch.object(FixtureHTTPSProvider,"__call__",autospec=True,side_effect=self.provider))
        self.adapter = self.open()

    def stop_server(self):
        self.server.shutdown()
        self.thread.join(2)
        self.server.server_close()

    def provider(self, fixture, host, path, body, event, before_post):
        self.assertEqual(host, self.route.host)
        def guard():
            if self.before:
                self.before(event)
            if not self.no_guard:
                before_post()
            if self.twice:
                before_post()
        result=self._actual_transport(fixture,host,path,body,event,guard)
        if self.after:
            self.after(event)
        return result

    def open(self, **kw):
        opts = dict(owner=self.owner, route=self.route, provider=FixtureHTTPSProvider(self.route,port=self.server.server_port,ca=self.ca), text_enabled=True,
                    tts_enabled=True, synthetic_fixture=True)
        opts.update(kw)
        return ComponentWebCurrentCloud(self.store, self.journal, **opts)

    def access(self, **kw):
        data = dict(owner=self.owner, session="synthetic-session", guard=lambda:self.gate,
                    permission_stamp=lambda owner:self.epoch if owner == self.owner else None,
                    pc_online=lambda:self.online, confirmed=lambda x:x is self.approved)
        data.update(kw)
        return WebCurrentAccess(**data)

    def review(self, op=None, text="当前合成原话"):
        return self.adapter.review_text(self.access(), op_id=op or uid(), prompt=text)

    def execute(self, review, *, access=None, **kw):
        self.approved = review
        return self.adapter.execute(access or self.access(), review, **kw)

    def speak(self, index):
        return self.execute(self.adapter.review_speech(self.access(), index=index))

    def seed(self):
        return self.store.append_turn(uid(), "禁止云发送的旧合成原话", "はい。｜历史旧回复。",
                                      context=self.store.freeze([], mode="normal"), mode="normal")

    def sync(self):
        for a,b in ((self.store,self.peer),(self.peer,self.store)):
            after=b.stats(mode="normal")["received"]
            while batch:=a.export(after,mode="normal"):
                b.ingest(batch,authenticated_peer=a.node,mode="normal")
                after+=len(batch)

    def test_real_https_only_current_messages_and_same_turn_japanese_no_qq_debit(self):
        old = self.seed()
        self.budget.reserve("text")  # existing Web usage must remain counted
        review = self.review(text="本轮批准输入")
        self.assertEqual(review.exact_text,"本轮批准输入")
        self.assertEqual(len(self.calls),0)
        result = self.execute(review)
        self.assertEqual(result["route"],"web_cloud_current_only")
        self.assertEqual(result["history"],0)
        p,q,state=self.calls[0]
        self.assertEqual(q["messages"], [{"role":"system","content":PROMPT},{"role":"user","content":"本轮批准输入"}])
        self.assertEqual(state["day_text"],2)
        self.assertNotIn("旧合成原话",repr(q))
        self.assertNotIn("fixture-owner",repr(q))
        self.assertEqual(self.store.describe(result["answer"],mode="normal").parents,(result["user"],))
        wav=self.speak(1)
        self.assertEqual(wav[44:],b"\0"*800)
        p,q,state=self.calls[1]
        self.assertEqual(q,{"model":"qwen3-tts-flash","input":{"text":"確認します。","voice":"Maia","language_type":"Japanese"}})
        self.assertEqual(state["day_tts"],1)
        self.assertEqual(self.qq.status()["used"],0)
        self.sync()
        self.assertEqual(self.peer.read(result["answer"],mode="normal"),"はい。確認します。｜明白。确认一下。")
        self.peer.withdraw(uid(),"turn",result["user"].operation,mode="normal")
        self.sync()
        self.assertEqual(self.store.status(result["answer"],mode="normal"),"invalid")
        self.assertEqual(self.store.status(old[1],mode="normal"),"eligible")
        with self.assertRaises(ValueError):self.adapter.review_speech(self.access(),index=0)
        self.assertEqual(len(self.calls),2)

    def test_default_off_and_legacy_unlimited_qq_real_production_are_denied(self):
        off=ComponentWebCurrentCloud(self.store,self.journal,owner=self.owner,route=self.route,
                                    provider=FixtureHTTPSProvider(self.route,port=self.server.server_port,ca=self.ca),synthetic_fixture=True)
        with self.assertRaisesRegex(ValueError,"disabled"):off.review_text(self.access(),op_id=uid(),prompt="合成")
        with self.assertRaisesRegex(ValueError,"fixture_only"):self.open(synthetic_fixture=False)
        with self.assertRaisesRegex(ValueError,"host_required"):self.open(provider=lambda *args:None)
        for budget in (_UnlimitedBudget(),self.qq):
            with self.assertRaisesRegex(ValueError,"existing_count_budget_required"):
                WebAttemptJournal.initialize(self.root/"never",self.store,budget,self.route,self.owner,synthetic_fixture=True)
        with self.assertRaises(ValueError):WebRoute("invented","llm-fixture267.cn-beijing.maas.aliyuncs.com")
        for kw in ({"channel":"qq"},{"channel":"pc"},{"mode":"private"},{"reason":"local_timeout"},{"owner":"wrong"}):
            with self.assertRaisesRegex(ValueError,"ordinary_explicit_only"):
                self.adapter.review_text(self.access(**kw),op_id=uid(),prompt="合成")
        for self.online in (True,None,0,"offline"):
            with self.assertRaisesRegex(ValueError,"offline_unproven"):self.review()
        self.assertEqual(self.calls,[])
        self.assertEqual(self.budget.usage()["day_text"],0)

    def test_exact_review_and_session_revocation_before_charge(self):
        r=self.review()
        with self.assertRaisesRegex(ValueError,"review_required"):
            self.adapter.execute(self.access(),r)
        r=self.review()
        tampered=replace(r,exact_text="另一条")
        with self.assertRaisesRegex(ValueError,"review_required"):self.execute(tampered)
        self.epoch+=1
        with self.assertRaisesRegex(ValueError,"review_required"):self.execute(r)
        r=self.review()
        with self.assertRaisesRegex(ValueError,"review_required"):self.execute(r,access=self.access(session="changed"))
        self.assertEqual(self.calls,[])
        self.assertEqual(self.budget.usage()["day_text"],0)

    def test_expired_review_and_invalidated_route_cannot_charge(self):
        time=[100.0]
        self.adapter=self.open(clock=lambda:time[0])
        r=self.review()
        time[0]+=91
        with self.assertRaisesRegex(ValueError,"review_required"):self.execute(r)
        r=self.review()
        self.adapter.configure(text_enabled=False,tts_enabled=True)
        with self.assertRaisesRegex(ValueError,"disabled"):self.execute(r)
        self.assertEqual(self.budget.usage()["day_text"],0)
        self.assertEqual(self.calls,[])

    def test_shared_existing_count_exhaustion_and_per_segment_no_repeat(self):
        self.budget.reserve("text")
        self.budget.reserve("tts")
        self.execute(self.review())
        self.speak(0)
        self.assertEqual(self.budget.usage()["remaining"],0)
        with self.assertRaisesRegex(ValueError,"attempt_already_spent"):self.speak(0)
        with self.assertRaisesRegex(ValueError,"budget_exhausted"):self.speak(1)
        with self.assertRaisesRegex(ValueError,"attempt_already_spent"):self.speak(1)
        self.assertEqual(len(self.calls),2)
        self.assertEqual(self.qq.status()["used"],0)

    def test_timeout_after_actual_post_no_retry_even_reopen_later_day(self):
        r=self.review()
        def fail(_):raise TimeoutError("uncertain fixture")
        self.after=fail
        with self.assertRaises(TimeoutError):self.execute(r)
        self.assertEqual(self.store.references("user",mode="normal")[1],())
        now=self.budget._now()+timedelta(days=1)
        with patch.object(RequestBudget,"_now",return_value=now):
            self.budget=RequestBudget(self.budget.path)
            self.journal=WebAttemptJournal(self.jpath,self.store,self.budget,self.route,self.owner,synthetic_fixture=True)
            self.adapter=self.open()
            with self.assertRaisesRegex(ValueError,"attempt_already_spent"):
                self.execute(self.review(op=r.operation))
        self.assertEqual(len(self.calls),1)

    def test_prepost_source_epoch_and_online_change_zero_body_spent(self):
        r=self.review()
        self.before=lambda e:setattr(self,"online",True)
        with self.assertRaisesRegex(ValueError,"offline_unproven"):self.execute(r)
        self.online=False
        r=self.review()
        self.before=lambda e:self.seed()
        with self.assertRaisesRegex(ValueError,"stale_component_context"):self.execute(r)
        r=self.review()
        self.before=lambda e:setattr(self,"epoch",2)
        with self.assertRaisesRegex(ValueError,"not_authorized"):self.execute(r)
        self.assertEqual(self.calls,[])
        self.assertEqual(self.budget.usage()["day_text"],3)

    def test_late_text_or_voice_after_revocation_never_commit_or_play(self):
        r=self.review()
        self.after=lambda e:self.adapter.invalidate()
        with self.assertRaisesRegex(ValueError,"disabled|not_authorized"):self.execute(r)
        self.assertEqual(self.store.references("user",mode="normal")[1],())
        self.after=None
        result=self.execute(self.review())
        self.after=lambda e:self.store.withdraw(uid(),"turn",result["user"].operation,mode="normal")
        with self.assertRaises(ValueError):self.speak(0)
        self.assertEqual(self.store.status(result["answer"],mode="normal"),"invalid")
        self.assertEqual(self.budget.usage()["day_tts"],1)
        self.assertEqual(len(self.calls),3)

    def test_same_source_not_old_history_or_arbitrary_tts_and_cancel(self):
        self.seed()
        with self.assertRaisesRegex(ValueError,"current_source_required"):self.adapter.review_speech(self.access(),index=0)
        self.execute(self.review())
        with self.assertRaises(ValueError):self.adapter.review_speech(self.access(),index=100)
        r=self.adapter.review_speech(self.access(),index=0)
        cancel=Event();cancel.set()
        with self.assertRaisesRegex(ValueError,"disabled"):self.execute(r,cancel=cancel)
        self.assertEqual(self.budget.usage()["day_tts"],0)
        self.adapter.invalidate()
        with self.assertRaisesRegex(ValueError,"current_source_required"):self.adapter.review_speech(self.access(),index=0)

    def test_guard_missing_duplicate_and_ledger_rollback_deny(self):
        self.no_guard=True
        with self.assertRaisesRegex(ValueError,"guard_missing"):self.execute(self.review())
        self.no_guard=False;self.twice=True
        with self.assertRaisesRegex(ValueError,"duplicate_transport"):self.execute(self.review())
        self.twice=False
        def rollback(_):
            with closing(sqlite3.connect(self.budget.path)) as db,db:
                db.execute("DELETE FROM usage")
        self.before=rollback
        with self.assertRaisesRegex(ValueError,"budget_rollback"):self.execute(self.review())
        self.assertEqual(len(self.calls),1)
        self.assertEqual(self.store.references("user",mode="normal")[1],())
        with self.assertRaisesRegex(ValueError,"budget_rollback"):
            WebAttemptJournal(self.jpath,self.store,self.budget,self.route,self.owner,synthetic_fixture=True)

    def test_real_successor_shape_explicit_fixed_route_and_silence(self):
        self.route=WebRoute("qwen3.8-flash","llm-fixture267.cn-beijing.maas.aliyuncs.com")
        self.journal=WebAttemptJournal.initialize(self.root/"successor.sqlite",self.store,self.budget,self.route,self.owner,
                                                synthetic_fixture=True)
        self.adapter=self.open()
        self.execute(self.review())
        self.assertEqual(self.calls[0][1]["model"],self.route.model)
        self.assertIn("max_completion_tokens",self.calls[0][1])
        self.assertNotIn("max_tokens",self.calls[0][1])
        wav=self.speak(0)
        self.assertEqual(wav[44:],b"\0"*800)
        self.assertEqual(self.calls[1][1]["input"]["voice"],web_qwen_audio31.VOICE)
        self.assertEqual(self.calls[1][1]["input"]["text"],"はい。")
        self.assertEqual(self.calls[1][0],web_qwen_audio31.PATH)
        self.assertEqual(self.qq.status()["used"],0)
