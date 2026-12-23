"""Provider boundary only: deterministic in-memory transport; no live or billed requests."""
from datetime import date
import json
from threading import Event
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from amadeus import web_daily_live as live


class CloudRoute(unittest.TestCase):
    def setUp(self):
        self.policy = live.LivePolicy("soft-text-tts", "ws-fixture", "192.0.2.2", 100, date(2099, 1, 1))
        self.calls = []
        self.pair = {"ja": "こんにちは。", "zh": "你好。"}
        self.out = live._LiveText(self.policy, "sk-fixture-testing-only-12345", transport=self.post)
        self.out._settings_store = Mock()
        self.out._settings_store.get.return_value = {"llm": {"provider": "pc_local", "model": "fixture"}}
        self.out._dispatch_override = Mock(side_effect=AssertionError("unexpected custom/PC dispatch"))
        self.cancel = Event()

    def post(self, host, path, body, token, guard):
        self.calls.append(("post", host, path, json.loads(body)))
        model = self.policy.text_model
        content = json.dumps(self.pair, ensure_ascii=False)
        return json.dumps({"model":model, "choices":[{"finish_reason":"stop","message":{
            "role":"assistant", "content":content}}]}, ensure_ascii=False).encode()

    def guard(self, model, host, path):
        self.calls.append(("grant", model, host, path))

    def run_daily(self, guard=None, **extra):
        return self.out.generate(self.policy.text_model, "早上好", self.cancel, job="job-fixture",
                                 server_default_guard=guard or self.guard, qq_force_server_default=True, **extra)

    def msgs(self, **extra):
        c = dict({"kind":"agenda", "candidate":"下午核对安排"}, **extra)
        return [{"role":"system", "content":"LOCAL-ONLY-SYSTEM"},
                {"role":"user","content":json.dumps(c, ensure_ascii=False)}]

    def decision(self, msgs=None, guard=None):
        return self.out.qq_cloud_decision(self.msgs() if msgs is None else msgs, self.cancel,
                                          server_default_guard=guard or self.guard)

    def test_stateless_single_request_fixed_route_even_when_web_pc_or_custom(self):
        self.out._context_provider = Mock(return_value=SimpleNamespace(private=False,
            system_prompt="HIDDEN-MEMORY", history_messages=[{"role":"user","content":"OLD-HISTORY"}]))
        for provider in ("pc_local", "some_custom", "server_default"):
            with self.subTest(provider=provider):
                self.calls.clear()
                self.out._settings_store.get.return_value = {"llm":{"provider":provider, "model":"OTHER"}}
                self.assertEqual(self.run_daily(), "こんにちは。｜你好。")
                self.assertEqual([x[0] for x in self.calls], ["grant","post"])
                self.assertEqual(self.calls[0][1:], (self.policy.text_model, self.policy.host,
                                                    "/compatible-mode/v1/chat/completions"))
                self.assertEqual(self.calls[1][1:3], self.calls[0][2:])
                frame=self.calls[1][3]
                self.assertEqual(frame["model"],self.policy.text_model)
                self.assertEqual(frame["messages"][1], {"role":"user","content":"早上好"})
                self.assertEqual(len(frame["messages"]), 2)
                self.assertIn("Amadeus", frame["messages"][0]["content"])
                dump=json.dumps(frame)
                self.assertNotIn("HIDDEN-MEMORY",dump);self.assertNotIn("OLD-HISTORY",dump)
        self.out._settings_store.get.assert_not_called()
        self.out._dispatch_override.assert_not_called()

    def test_frozen_input_withdrawal_is_conservative_but_cloud_metadata_has_no_history(self):
        ctx = live.live_ctx.LiveContext("PRIVATE-LOCAL-HEADER",
            ({"role": "user", "content": "LOCAL-OLD"},), "lab", 1, 1,
            ("local-source",), 1, "memory", False, (("local-id", 1),))
        meta = Mock()
        self.out = live._LiveText(self.policy, "sk-fixture-testing-only-12345", transport=self.post,
                                  context_provider=lambda _: ctx, meta_store=meta)
        jobs, model = self.out.input_jobs, self.policy.text_model
        ans = jobs.generate("jid", model, "早上好", self.cancel,
            lambda m,p,c: self.out.generate(m,p,c,job="jid",server_default_guard=self.guard,
                                            qq_force_server_default=True))
        self.assertEqual(jobs.take("jid", model, "早上好", ans), ctx.input_versions)
        published = meta.put_job.call_args.args[-1]
        self.assertEqual((published["sources"],published["history_turns"],published["context_mode"]),
                         ([],0,"stateless"))
        request = json.dumps(self.calls[-1][-1])
        self.assertNotIn("LOCAL",request);self.assertNotIn("local-source",request)

    def test_successor_stack_uses_only_current_model_and_token_limit(self):
        from dataclasses import replace
        self.policy = replace(self.policy,stack="successor-2027")
        self.out = live._LiveText(self.policy, "sk-fixture-testing-only-12345", transport=self.post)
        self.pair = self.out._QQ_SILENCE
        self.assertEqual(self.decision(), "今は黙っておく。｜沉默：SILENCE。")
        frame = self.calls[-1][-1]
        self.assertEqual(frame["model"], self.policy.text_model)
        self.assertNotIn("max_tokens",frame)
        self.assertEqual(frame["max_completion_tokens"],80)

    def test_force_never_autopermits_or_accepts_sidecar_media_or_pc_only(self):
        for args in [dict(qq_force_server_default=True),dict(qq_force_server_default=1),
                     dict(qq_force_server_default=True,pc_only=True,server_default_guard=self.guard),
                     dict(qq_force_server_default=True,qq_job=object(),server_default_guard=self.guard),
                     dict(qq_force_server_default=True,image_bytes=b"x",server_default_guard=self.guard)]:
            with self.subTest(keys=args.keys()), self.assertRaises(ValueError):
                self.out.generate(self.policy.text_model,"你好",self.cancel,**args)
        self.out._context_provider = Mock(return_value=SimpleNamespace(private=True))
        with self.assertRaisesRegex(ValueError,"cloud_not_authorized"):self.run_daily()
        self.assertFalse(self.calls)

    def test_revoked_or_false_or_cancelled_pre_wire(self):
        for ex in ("cloud_quota_exhausted","cloud_not_authorized","cloud_route_mismatch"):
            guard=Mock(side_effect=ValueError(ex))
            with self.assertRaisesRegex(ValueError,ex):self.run_daily(guard)
            guard.assert_called_once()
        with self.assertRaisesRegex(ValueError,"cloud_not_authorized"):
            self.run_daily(lambda *args: False)
        with self.assertRaisesRegex(ValueError,"cancelled"):
            self.run_daily(lambda *args: self.cancel.set())
        self.assertFalse(self.calls)

    def test_busy_or_precancelled_do_not_charge(self):
        self.out._slot.acquire()
        try:
            with self.assertRaisesRegex(ValueError,"worker_busy"):self.run_daily()
        finally:self.out._slot.release()
        self.cancel.set()
        with self.assertRaisesRegex(ValueError,"cancelled"):self.run_daily()
        with self.assertRaisesRegex(ValueError,"cancelled"):self.decision()
        self.assertFalse(self.calls)

    def test_timeout_never_retry_and_no_provider_switch(self):
        self.out._post=Mock(side_effect=TimeoutError("mock"))
        with self.assertRaisesRegex(ValueError,"timeout"):self.run_daily()
        self.assertEqual([x[0] for x in self.calls], ["grant"])
        self.out._post.assert_called_once();self.out._dispatch_override.assert_not_called()

    def test_browser_and_legacy_explicit_cloud_unchanged(self):
        self.out._dispatch_override=Mock(return_value=("PC-ANSWER","neutral","none"))
        self.assertEqual(self.out.generate(self.policy.text_model,"你好",self.cancel), "PC-ANSWER")
        with self.assertRaisesRegex(ValueError,"cloud_route_mismatch"):
            self.out.generate(self.policy.text_model,"你好",self.cancel,server_default_guard=self.guard)
        self.out._dispatch_override.assert_called_once();self.assertFalse(self.calls)

    def test_proactive_sends_only_current_candidate_and_fixed_system(self):
        self.out._context_provider=Mock(side_effect=AssertionError("no memory lookup"))
        self.pair=self.out._QQ_SEND
        self.assertEqual(self.decision(),"今なら送っていい。｜发送：SEND。")
        frame=self.calls[-1][3]
        self.assertEqual([x[0] for x in self.calls],["grant","post"])
        self.assertNotIn("LOCAL-ONLY-SYSTEM",json.dumps(frame))
        self.assertEqual(json.loads(frame["messages"][-1]["content"]),{"kind":"agenda","candidate":"下午核对安排"})
        self.assertLessEqual(frame["max_tokens"],80)
        self.out._settings_store.get.assert_not_called();self.out._context_provider.assert_not_called()

    def test_only_exact_send_can_authorize(self):
        for pair in [self.out._QQ_SILENCE, dict(self.out._QQ_SEND,target="arbitrary"),
                     {"ja":["今なら送っていい。"],"zh":["发送：SEND。"]}, self.pair]:
            self.pair=pair
            self.assertEqual(self.decision(),"今は黙っておく。｜沉默：SILENCE。")
        self.assertEqual(len(self.calls),8)

    def test_proactive_rejects_history_identity_private_images_long_inputs(self):
        bad = [[],self.msgs()+self.msgs(),self.msgs(private=True),self.msgs(owner="xx"),
               self.msgs(source_id="xx"), self.msgs(kind="unknown"),self.msgs(candidate=" "),
               self.msgs(candidate="x"*301),self.msgs(candidate=[]),self.msgs(kind=[]),
               [self.msgs()[0],{"role":"user","content":"{}","images":["x"]}],
               [self.msgs()[0],{"role":"user","content":'{"kind":"agenda","kind":"interest","candidate":"x"}'}]]
        for msgs in bad:
            with self.subTest(msgs=msgs),self.assertRaises(ValueError):self.decision(msgs)
        with self.assertRaisesRegex(ValueError,"cloud_not_authorized"):
            self.out.qq_cloud_decision(self.msgs(),self.cancel,server_default_guard=None)
        self.assertFalse(self.calls)


if __name__ == "__main__": unittest.main()
