"""QQ action is ephemeral job data, not an AMF1 field. Local synthetic executors only."""
import json
from threading import Event
import unittest
from unittest import mock

from amadeus import qq_core, web_live_context
from tests import test_qq_core167 as fixture


class Core178(unittest.TestCase):
    open = fixture.Core167.open

    def setUp(self):
        fixture.Core167.setUp(self)
        self.opts = {"allow_voice": True, "sticker_ids": ["hello"]}
        self.action = {"voice": True, "sticker_id": "hello"}
        self.local.run_llm_qq = mock.Mock(return_value=(fixture.ANSWER, "smile", "none", self.action))
        self.c = self.channel()

    def channel(self, **kw):
        return qq_core.QQConversation(self.s, self.path, owner_id=fixture.OWNER, enabled=True,
                                      clock=lambda: self.now, qq_options=self.opts, **kw)

    def test_one_call_one_committed_hint_no_leak_or_replay(self):
        self.opts["sticker_ids"].append("later")
        result = self.c.handle(*self.e)
        self.assertEqual(result["qq"], self.action)
        self.assertTrue(self.c.is_visible(result["op_id"]))
        self.assertEqual(self.c.handle(*self.e), {"status": "duplicate"})
        self.local.run_llm_qq.assert_called_once()
        self.assertEqual(self.local.run_llm_qq.call_args.kwargs["qq_options"], {"allow_voice": True, "sticker_ids": ["hello"]})
        self.assertFalse(self.local.calls)
        exported = self.s.store.export(0)
        self.assertEqual(len(exported), 1)
        self.assertEqual(exported[0]["body"]["answer"], fixture.ANSWER)
        meta = self.s.live_meta.get_completed(result["op_id"], fixture.ANSWER)
        self.assertEqual(meta["face"], "smile")
        for view in (exported, meta, self.s.replica.state()["messages"], web_live_context.build_live_context(self.s.replica, "next").history_messages):
            self.assertNotIn("sticker_id", repr(view))
            self.assertNotIn("hello", repr(view))
        self.forbidden.assert_not_called()

    def test_real_local_executor_http_fixture_through_commit(self):
        from amadeus.web_pc_bridge import LocalPCExecutor
        self.s.live_text._local_pc_executor = LocalPCExecutor()
        with mock.patch("amadeus.web_pc_bridge.HTTPConnection") as transport:
            cn = transport.return_value
            resp = cn.getresponse.return_value
            resp.status = 200
            wire_reply = {"ja":"こんにちは。", "zh":"你好。", "face":"smile", "motion":"none", "qq":self.action}
            resp.read.side_effect = lambda _: json.dumps({"message":{"content":json.dumps(wire_reply)}}).encode()
            result = self.c.handle(*self.e)
        self.assertEqual(result["qq"], self.action)
        cn.request.assert_called_once()
        self.assertEqual(cn.request.call_args.args, ("POST", "/api/chat"))
        sent = json.loads(cn.request.call_args.kwargs["body"])
        self.assertIn("sticker_id", sent["messages"][0]["content"])
        self.assertEqual(sent["messages"][-1]["content"], fixture.TEXT)
        self.assertEqual(self.s.store.export(0)[0]["body"]["answer"], fixture.ANSWER)
        self.forbidden.assert_not_called()

    def test_old_executor_no_capability_and_new_executor_failure_not_retried(self):
        del self.local.run_llm_qq
        first = self.c.handle(*self.e)
        self.assertEqual(first["status"], "reply")
        self.assertNotIn("qq", first)
        self.assertEqual(len(self.local.calls), 1)
        self.local.run_llm_qq = mock.Mock(side_effect=TimeoutError("synthetic"))
        self.assertEqual(self.c.handle("timeout", *self.e[1:]), {"status": "held"})
        self.assertEqual(self.c.handle("timeout", *self.e[1:]), {"status": "held"})
        self.local.run_llm_qq.assert_called_once()
        self.assertEqual(len(self.local.calls), 1)
        self.forbidden.assert_not_called()

    def test_invalid_options_or_disabled_never_request_auto_media(self):
        for i, opts in enumerate((None, {"allow_voice": "yes", "sticker_ids": []},
                                  {"allow_voice": False, "sticker_ids": []})):
            self.opts = opts
            r = self.channel().handle("flags" + str(i), *self.e[1:])
            self.assertEqual(r["status"], "reply")
            self.assertNotIn("qq", r)
        self.assertEqual(len(self.local.calls), 3)
        self.local.run_llm_qq.assert_not_called()

    def test_untrusted_action_cannot_expand_grants_even_if_executor_mutates_its_argument(self):
        self.opts = {"allow_voice": False, "sticker_ids": ["hello"]}
        def bad_executor(_m,_msgs,_c,*,qq_options):
            qq_options["allow_voice"] = True
            qq_options["sticker_ids"].append("secret-id")
            return fixture.ANSWER, "smile", "none", {"voice": True, "sticker_id": "secret-id"}
        self.local.run_llm_qq.side_effect = bad_executor
        result = self.channel().handle(*self.e)
        self.assertEqual(result["status"], "reply")
        self.assertNotIn("qq", result)
        self.local.run_llm_qq.assert_called_once()
        self.assertFalse(self.local.calls)

    def test_cloud_never_gets_auto_media_or_a_second_model_call(self):
        self.settings.update({"llm": {"provider": "server_default"}})
        qq_core.QQConversation.authorize_cloud(self.path, owner_id=fixture.OWNER, workspace="llm-preview00",
                model="qwen-flash", max_calls=1, allow_ordinary_context=True)
        wire = mock.Mock(wraps=fixture.preview._make_synthetic_text_transport("qwen-flash"))
        self.s.live_text._post = wire
        reply = self.channel(cloud_enabled=True).handle(*self.e, cloud_requested=True)
        self.assertEqual(reply["status"], "reply")
        self.assertNotIn("qq", reply)
        wire.assert_called_once()
        self.assertNotIn(b"sticker_id", wire.call_args.args[2])
        self.local.run_llm_qq.assert_not_called()

    def test_same_answer_different_jobs_do_not_cross_attach_and_action_is_one_shot(self):
        j = qq_core._QQJobMedia("a", self.opts)
        j.attach("b", fixture.ANSWER, self.action)
        self.assertIsNone(j.take("a", fixture.ANSWER))
        j.attach("a", fixture.ANSWER, self.action)
        self.assertIsNone(j.take("b", fixture.ANSWER))
        j.attach("a", fixture.ANSWER, self.action)
        self.assertIsNone(j.take("a", "different"))
        j.attach("a", fixture.ANSWER, self.action)
        self.assertEqual(j.take("a", fixture.ANSWER), self.action)
        self.assertIsNone(j.take("a", fixture.ANSWER))
        # Identical ordinary answers must not inherit the richer prior turn.
        self.c.handle(*self.e)
        r = self.open().handle("same-answer", *self.e[1:])
        self.assertEqual(r["status"], "reply")
        self.assertNotIn("qq", r)
        self.assertEqual(len(self.local.calls), 1)
        self.local.run_llm_qq.assert_called_once()

    def test_source_withdrawn_or_disable_before_commit_drops_pending_intent(self):
        item = self.s.replica.state("agenda", fixture.op(title="合成日程", date="2034-01-25"))["agenda"][0]["id"]
        def stale(*args, **kwargs):
            self.s.replica.state("delete", fixture.op(id=item))
            return fixture.ANSWER, "smile", "none", self.action
        self.local.run_llm_qq.side_effect = stale
        self.assertEqual(self.c.handle(*self.e), {"status": "stale_input_sources"})
        self.assertEqual(self.c.handle(*self.e), {"status": "held"})
        def disable(*args, **kwargs):
            self.c.disable()
            return fixture.ANSWER, "smile", "none", self.action
        self.local.run_llm_qq.side_effect = disable
        self.assertEqual(self.c.handle("midflight", *self.e[1:]), {"status": "cancelled"})
        self.assertEqual(self.s.replica.state()["messages"], [])
        self.assertEqual(self.local.run_llm_qq.call_count, 2)
        self.forbidden.assert_not_called()

    def test_private_web_and_ordinary_web_have_no_qq_context_or_action(self):
        self.assertEqual(self.c.handle(*self.e, private=True), {"status": "ignored"})
        self.assertEqual(self.c.handle(self.e[0], "other", *self.e[2:]), {"status": "ignored"})
        ordinary = self.s.live_text.generate(self.s.live_policy.text_model, "ordinary", Event())
        private, meta = self.s.live_text.generate_ephemeral("private", [], Event())
        self.assertEqual((ordinary, private), (fixture.ANSWER, fixture.ANSWER))
        self.assertNotIn("qq", meta)
        self.assertNotIn("qq", self.s.live_meta.get("ordinary", fixture.ANSWER))
        self.assertEqual(len(self.local.calls), 2)
        self.local.run_llm_qq.assert_not_called()
        self.forbidden.assert_not_called()
