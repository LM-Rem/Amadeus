"""QQ ordinary adapter, synthetic providers only. One full HTTPS Web→QQ→Web/AMF1 check."""
from contextlib import closing
from datetime import date
from pathlib import Path
import sqlite3
import ssl
import tempfile
from threading import Event, Thread
import time
from types import SimpleNamespace
import unittest
from unittest import mock
from uuid import uuid4

from amadeus import qq_core as qq, web_daily_live as live, web_live_context as context
from amadeus import web_live_preview as preview, web_live_providers as providers, web_provider_service as gate
from research.clients.web_host_smoke import Client, make_certificate, waiting
from research.clients.web_tls_fixture import _openssl_bin
from tests.test_web_transport import _serve


OWNER = "test_owner_167"
MODEL = "synthetic-pc-test"
TEXT = "QQ 合成测试文本"
ANSWER = "こんにちは。｜你好。"


class Local:
    def __init__(self):
        self.calls = []
        self.run = None

    def run_llm_motion(self, model, messages, cancel, *, image_b64=None):
        self.calls.append((model, messages, image_b64))
        if self.run:
            self.run()
        return ANSWER, "smile", "none"


def op(**kw):
    return {"op_id": str(uuid4()), **kw}


class Core167(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        pair = gate._Pair(self.tmp / "business.db", "cloud")
        self.addCleanup(pair.stop)
        policy = live.LivePolicy("soft-text-tts", "llm-preview00", "127.0.0.1", 1, date(2099, 1, 1))
        meta = context.TurnMetaStore()
        self.forbidden = mock.Mock(side_effect=AssertionError("real/default routes forbidden"))
        llm = live._LiveText(policy, preview._SYNTH_KEY, transport=self.forbidden, meta_store=meta,
                             context_provider=lambda p: context.build_live_context(pair, p))
        self.settings = providers.LiveSettingsStore(self.tmp / "settings.json")
        self.settings.update({"llm": {"provider": "pc_local", "model": MODEL}})
        self.local = Local()
        llm._settings_store = self.settings
        llm._local_pc_executor = self.local
        self.s = SimpleNamespace(replica=pair, store=pair.store, live_policy=policy, live_text=llm,
                                 live_meta=meta, frozen_input_jobs=llm.input_jobs)
        self.path = self.tmp / "receipts.db"
        self.now = 1700000000
        qq.QQConversation.initialize(self.path, owner_id=OWNER)
        self.c = self.open()
        self.e = ("fixture_msg_167", OWNER, TEXT, self.now)

    def open(self, enabled=True):
        return qq.QQConversation(self.s, self.path, owner_id=OWNER, enabled=enabled, clock=lambda: self.now)

    def test_c2c_private_disabled_stale_and_non_owners_do_not_touch_any_ledger(self):
        m,u,t,stamp = self.e
        self.assertEqual(self.open(False).handle(*self.e)["status"], "disabled")
        for args, kwargs in [((m,u,t,stamp),{"private":True}), ((m,u,t,stamp),{"private":0}),
                             ((m,u,t,stamp),{"event_type":"GROUP_AT_MESSAGE_CREATE"}),
                             ((m,"impostor",t,stamp),{}), ((m,u,t,stamp-240),{}),
                             ((m,u,t,stamp+31),{}), ((m,u,t,"2024-03-01T00:00"),{}),
                             ((m,u,t,None),{}), ((m,u,"",stamp),{}), (("with space",u,t,stamp),{})]:
            self.assertNotEqual(self.c.handle(*args, **kwargs)["status"], "reply")
        self.assertEqual(self.s.replica.state()["messages"], [])
        with closing(sqlite3.connect(self.path)) as db:
            self.assertEqual(db.execute("select count(*) from receipt").fetchone(), (0,))
        self.assertFalse(self.local.calls)

    def test_event_commits_once_across_restart_and_receipt_contains_no_text(self):
        reply = self.c.handle(*self.e)
        self.assertEqual((reply["ja"], reply["zh"], reply["face"], reply["motion"]),
                         ("こんにちは。", "你好。", "smile", "none"))
        self.assertTrue(self.c.is_visible(reply["op_id"]))
        self.assertEqual(self.open().handle(*self.e), {"status":"duplicate"})
        self.assertEqual(self.c.handle(self.e[0], OWNER, "replacement", self.now), {"status":"duplicate"})
        self.assertEqual(len(self.local.calls), 1)
        wire = self.s.store.export(0)
        self.assertEqual(len(wire), 1)
        self.assertNotIn(OWNER, repr(wire))
        self.assertEqual(wire[0]["body"]["answer"], ANSWER)
        for token in (TEXT, ANSWER, OWNER, self.e[0]):
            self.assertNotIn(token.encode("utf-8"), self.path.read_bytes())
        self.forbidden.assert_not_called()

    def test_duplicate_in_flight_and_crash_before_or_after_commit_never_replays(self):
        started, release = Event(), Event()
        def block():
            started.set()
            release.wait(4)
        self.local.run = block
        replies = []
        th = Thread(target=lambda: replies.append(self.c.handle(*self.e)), daemon=True)
        th.start()
        try:
            self.assertTrue(started.wait(4))
            self.assertEqual(self.open().handle(*self.e)["status"], "held")
        finally:
            release.set(); th.join(4)
        self.assertEqual(replies[0]["status"], "reply")
        self.local.run = None
        for n, field in [("precommit", "generate"), ("postcommit", "_mark")]:
            target = self.s.live_text if n == "precommit" else self.c
            with mock.patch.object(target, field, side_effect=SystemExit("simulated process loss")):
                with self.assertRaises(SystemExit):
                    self.c.handle(n, OWNER, TEXT, self.now)
            self.assertEqual(self.open().handle(n, OWNER, TEXT, self.now), {"status":"held"})
        self.assertEqual(len(self.local.calls), 2)
        self.assertEqual(len(self.s.replica.state()["messages"]), 4)

    def test_current_context_shares_prior_memory_and_is_withheld_on_source_change(self):
        self.s.replica.state("chat", op(text="Web prior"))
        item = self.s.replica.state("agenda", op(title="项目测试安排", date="2034-01-25"))["agenda"][0]["id"]
        r = self.c.handle(*self.e)
        selected_model, messages, visual = self.local.calls[0]
        self.assertEqual(selected_model, MODEL)
        self.assertIn("项目测试安排", messages[0]["content"])
        self.assertIn("Web prior", repr(messages[1:-1]))
        self.assertIsNone(visual)
        self.assertIn(TEXT, str(context.query_memory_evidence(self.s.replica, TEXT)))
        self.assertIn(TEXT, repr(context.build_live_context(self.s.replica, "web next").history_messages))
        self.assertTrue(self.c.is_visible(r["op_id"]))
        self.local.run = lambda: self.s.replica.state("delete", op(id=item))
        got = self.c.handle("second-message", OWNER, "after edit", self.now)
        self.assertEqual(got, {"status":"stale_input_sources"})
        self.assertFalse(self.c.is_visible(r["op_id"]))
        self.assertNotIn("after edit", repr(self.s.replica.state()["messages"]))

    def test_disable_cancels_before_memory_and_never_enables_payment(self):
        self.settings.update({"llm":{"provider":"server_default"}})
        self.assertEqual(self.c.handle(*self.e), {"status":"local_route_required"})
        self.settings.update({"llm":{"provider":"pc_local","model":MODEL}})
        self.local.run = self.c.disable
        self.assertNotEqual(self.c.handle("midflight",OWNER,TEXT,self.now)["status"], "reply")
        self.assertEqual(self.s.replica.state()["messages"], [])
        self.assertEqual(self.open().handle("midflight",OWNER,TEXT,self.now)["status"],"held")
        self.forbidden.assert_not_called()
        speech = live._DynamicLiveSpeech(mock.Mock(), self.settings, local_exec=mock.Mock())
        with self.assertRaisesRegex(ValueError, "local_route_required"):
            speech.synthesize("テスト。", Event(), pc_only=True)
        speech._default.synthesize.assert_not_called()
        self.settings.update({"tts":{"provider":"pc_local","voice":"F1"}})
        speech.synthesize("テスト。", Event(), pc_only=True)
        speech._local_exec.run_tts.assert_called_once()
        speech._default.synthesize.assert_not_called()

    def test_missing_or_wrong_binding_cannot_repair_or_overwrite(self):
        with self.assertRaises(FileExistsError):
            qq.QQConversation.initialize(self.path,owner_id=OWNER)
        with self.assertRaisesRegex(ValueError, "invalid_receipt_store"):
            qq.QQConversation(self.s,self.path,owner_id="different")
        self.path.rename(self.tmp / "quarantine.db")
        self.assertEqual(self.c.handle(*self.e), {"status":"receipt_unavailable"})
        self.assertFalse(self.path.exists())
        self.assertFalse(self.local.calls)

    def test_cloud_explicit_grant_and_per_event_selection_no_fallback_never_replenishes(self):
        self.settings.update({"llm":{"provider":"server_default"}})
        cloud = lambda: qq.QQConversation(self.s,self.path,owner_id=OWNER,enabled=True,cloud_enabled=True,
                                          clock=lambda:self.now)
        ask = lambda c,i: c.handle(i,OWNER,TEXT,self.now,cloud_requested=True)
        authorize = lambda **kwargs: qq.QQConversation.authorize_cloud(self.path,owner_id=OWNER,
                    workspace="llm-preview00",model="qwen-flash",max_calls=1,**kwargs)
        self.assertEqual(ask(cloud(),"no-policy"),{"status":"cloud_not_authorized"})
        with self.assertRaisesRegex(ValueError,"invalid_cloud_authorization"):
            authorize()
        authorize(allow_ordinary_context=True)
        with self.assertRaisesRegex(ValueError,"already_set"):
            authorize(allow_ordinary_context=True)
        self.assertEqual(ask(self.c,"instance-closed"),{"status":"cloud_not_authorized"})
        self.assertEqual(cloud().handle("no-prefix",OWNER,TEXT,self.now),{"status":"local_route_required"})
        # Even with both flags, no arbitrary provider, silent substitution or second invocation.
        self.settings.update({"llm":{"provider":"pc_local","model":MODEL}})
        self.assertEqual(ask(cloud(),"wrong-route"),{"status":"cloud_route_mismatch"})
        self.settings.update({"llm":{"provider":"server_default"}})
        self.assertFalse(self.local.calls)
        self.forbidden.assert_not_called()
        self.s.replica.state("chat",op(text="ordinary approved cloud context"))
        wire = mock.Mock(wraps=preview._make_synthetic_text_transport("qwen-flash"))
        self.s.live_text._post = wire
        change = ask(cloud(),"allowed")
        self.assertEqual(change["status"],"reply")
        self.assertTrue(self.c.is_visible(change["op_id"]))
        self.assertIn("ordinary approved cloud context",wire.call_args.args[2].decode())
        self.assertEqual(ask(cloud(),"allowed"),{"status":"duplicate"})
        self.assertEqual(ask(cloud(),"spent"),{"status":"cloud_quota_exhausted"})
        self.assertEqual(wire.call_count,1)

    def test_cloud_requested_but_wrong_workspace_or_model_never_contacts_provider(self):
        qq.QQConversation.authorize_cloud(self.path,owner_id=OWNER,workspace="ws-another-fixture",
                                          model="qwen3.8-flash",max_calls=1,allow_ordinary_context=True)
        c = qq.QQConversation(self.s,self.path,owner_id=OWNER,enabled=True,cloud_enabled=True,
                              clock=lambda:self.now)
        self.settings.update({"llm":{"provider":"server_default"}})
        self.assertEqual(c.handle(*self.e,cloud_requested=True),{"status":"cloud_route_mismatch"})
        self.assertFalse(self.s.replica.state()["messages"])
        self.forbidden.assert_not_called()
        with closing(sqlite3.connect(self.path)) as db:
            self.assertEqual(db.execute("select used from cloud_policy").fetchone(),(0,))

    def test_live_mount_grant_rechecked_at_admission_even_when_changed_after_construction(self):
        qq.QQConversation.authorize_cloud(self.path,owner_id=OWNER,workspace="llm-preview00",
                                          model="qwen-flash",max_calls=1,allow_ordinary_context=True)
        grant = mock.Mock(return_value=True)
        c = qq.QQConversation(self.s,self.path,owner_id=OWNER,enabled=True,cloud_enabled=True,
                              cloud_grant=grant,clock=lambda:self.now)
        self.settings.update({"llm":{"provider":"server_default"}})
        grant.side_effect = [False, None, 1, RuntimeError("synthetic grant disappeared")]
        for i in range(4):
            self.assertEqual(c.handle("dynamic"+str(i),OWNER,TEXT,self.now,cloud_requested=True),
                             {"status":"cloud_not_authorized"})
        self.assertEqual(grant.call_count,4)
        self.forbidden.assert_not_called()
        with closing(sqlite3.connect(self.path)) as db:
            self.assertEqual(db.execute("select used from cloud_policy").fetchone(),(0,))

    def test_cloud_unknown_failures_keep_reservation_and_explicit_revoke(self):
        qq.QQConversation.authorize_cloud(self.path,owner_id=OWNER,workspace="llm-preview00",
                                          model="qwen-flash",max_calls=1,allow_ordinary_context=True)
        c = qq.QQConversation(self.s,self.path,owner_id=OWNER,enabled=True,cloud_enabled=True,
                              clock=lambda:self.now)
        self.settings.update({"llm":{"provider":"server_default"}})
        self.s.live_text._post = mock.Mock(side_effect=TimeoutError("fake provider; never sent"))
        self.assertEqual(c.handle(*self.e,cloud_requested=True),{"status":"held"})
        self.assertEqual(c.handle(*self.e,cloud_requested=True),{"status":"held"})
        self.assertEqual(c.handle("other",OWNER,"other",self.now,cloud_requested=True),
                         {"status":"cloud_quota_exhausted"})
        self.assertFalse(self.s.replica.state()["messages"])
        self.s.live_text._post.assert_called_once()
        self.c.revoke_cloud(self.path,owner_id=OWNER)
        self.assertEqual(c.handle("after-revoke",OWNER,"other",self.now,cloud_requested=True),
                         {"status":"cloud_not_authorized"})

    def test_real_https_browser_and_amf1_wire_with_synthetic_local_model(self):
        try:
            exe = _openssl_bin()
        except FileNotFoundError as err:
            self.skipTest(str(err))
        cert, key = make_certificate(exe, self.tmp)
        pw = "synthetic-web-test-only-167"
        with preview.open_preview(self.tmp/"preview", pw, cert, key,
                                  avatar_pack=self.tmp/"absent") as (s,_), _serve(s):
            client = Client(s.server_port, ssl.create_default_context(cafile=str(cert)))
            self.assertEqual(client.call("/api/state")[0],401)
            client.login(pw,"Fixture")
            client.api("agenda",op(title="QQ可见的日程",date="2034-02-01"))
            for group, text in (("current76","web ordinary sentinel"),("live/private","private-only sentinel")):
                turn=client.api(group+"/new",op(text=text,confirm_current_text=True))["turn"]
                waiting(lambda:client.api(group+"/show",{"turn":turn})["status"]=="done",group)
            s.live_settings.update({"llm":{"provider":"pc_local","model":MODEL}})
            s.live_text._local_pc_executor = self.local
            c = qq.QQConversation(s,self.path,owner_id=OWNER,enabled=True,clock=lambda:self.now)
            r = c.handle(*self.e)
            self.assertEqual(r["status"],"reply")
            model, messages, _ = self.local.calls[0]
            self.assertIn("web ordinary sentinel",repr(messages))
            self.assertNotIn("private-only sentinel",repr(messages))
            self.assertIn(TEXT,repr(client.api("state")["messages"]))
            self.assertIn(TEXT,repr(client.api("live/memory/query",{"query":TEXT})))
            recovered = gate._Pair(self.tmp/"test-peer.db","pc")
            try:
                recovered.store.ingest(s.store.export(0))
                self.assertIn(TEXT,str(recovered.state()["messages"]))
                self.assertNotIn("private-only sentinel",str(recovered.state()["messages"]))
            finally:
                recovered.stop()
            self.assertEqual(client.call("/api/qq",{})[0],404)

