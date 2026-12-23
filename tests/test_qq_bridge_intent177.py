"""QQ media hints are ephemeral, permission-bounded and never a second model request."""
import copy
from concurrent.futures import ThreadPoolExecutor
import json
from threading import Event
import time
import unittest
from unittest.mock import patch

from amadeus.qq_intent import normalize_options, parse_action
from amadeus.web_pc_bridge import LocalPCExecutor, PCBridgeHub

OPTS = {"allow_voice": True, "sticker_ids": ("smile", "shy_2")}
ACTION = {"voice": True, "sticker_id": "shy_2"}
NONE = {"voice": False, "sticker_id": None}
PAIR = {"ja": "おはよう。", "zh": "早上好。", "face": "smile", "motion": "neutral"}
ANSWER = "おはよう。｜早上好。"
MSGS = [{"role": "system", "content": "固定角色"}, {"role": "user", "content": "早上好"}]


class OptionTests(unittest.TestCase):
    def test_exact_catalog(self):
        self.assertEqual(normalize_options(OPTS), {"allow_voice": True, "sticker_ids": ["smile", "shy_2"]})
        self.assertEqual(parse_action(ACTION, OPTS), ACTION)
        for raw in [None, 1, False, [], "smile", {}, {"voice": True}, {"sticker_id": "shy_2"},
                    dict(ACTION, recipient="other"), dict(ACTION, path="folder/x"),
                    dict(ACTION, voice=1), dict(ACTION, voice="false"),
                    dict(ACTION, sticker_id=["shy_2"]), dict(ACTION, sticker_id="../x.png")]:
            with self.subTest(raw=raw):
                self.assertEqual(parse_action(raw, OPTS), NONE)

    def test_catalog_cannot_inject_or_change_limits(self):
        for opts in [True, [], None, dict(OPTS, target="other"), dict(OPTS, allow_voice=1),
                     dict(OPTS, sticker_ids="shy_2"), dict(OPTS, sticker_ids=list(range(33))),
                     dict(OPTS, sticker_ids=["shy_2", "../x"]), dict(OPTS, sticker_ids=[None]),
                     dict(OPTS, sticker_ids=["a" * 33]), dict(OPTS, sticker_ids=["模型"]),
                     dict(OPTS, sticker_ids=["https://example.org"]), dict(OPTS, sticker_ids=["x\nhello"])]:
            with self.subTest(opts=opts):
                self.assertIsNone(normalize_options(opts))
                self.assertEqual(parse_action(ACTION, opts), NONE)

    def test_permission_intersection(self):
        self.assertEqual(parse_action(ACTION, {"allow_voice": False, "sticker_ids":["shy_2"]}),
                         {"voice": False, "sticker_id": "shy_2"})
        self.assertEqual(parse_action(ACTION, {"allow_voice": True, "sticker_ids":[]}),
                         {"voice": True, "sticker_id": None})


class BridgeTests(unittest.TestCase):
    def setUp(self):
        self.pc = LocalPCExecutor()
        self.msgs = copy.deepcopy(MSGS)
        self.response = dict(PAIR, qq=ACTION)
        self.requests = []
        conn = self.enter_patch()
        conn.request.side_effect = self.capture
        conn.getresponse.return_value.status = 200
        conn.getresponse.return_value.read.side_effect = lambda limit: json.dumps(
            {"message": {"content": json.dumps(self.response, ensure_ascii=False)}}).encode()

    def enter_patch(self):
        ctx = patch("amadeus.web_pc_bridge.HTTPConnection")
        cls = ctx.start()
        self.addCleanup(ctx.stop)
        return cls.return_value

    def capture(self, method, path, *, body, headers):
        self.assertEqual((method, path), ("POST", "/api/chat"))
        self.requests.append(json.loads(body))

    def one(self, **options):
        return self.pc.execute_job({"kind": "llm", "payload": dict(
            model="fixture", messages=self.msgs, **options)}, Event())

    def test_no_prompt_or_hint_for_existing_web_or_private_jobs(self):
        result = self.one()
        self.assertNotIn("qq", result)
        self.assertEqual(self.requests[0]["messages"], MSGS)
        direct = self.pc.run_llm("fixture", self.msgs, Event())
        self.assertEqual((len(direct), direct[0]), (2, ANSWER))
        self.assertEqual(self.requests[1]["messages"], MSGS)
        self.assertEqual(self.msgs, MSGS)

    def test_qq_prompt_once_no_context_or_vision_mutation(self):
        r = self.one(qq_options=OPTS, image_b64="fixture")
        self.assertEqual(r["qq"], ACTION)
        self.assertEqual((r["ja"], r["zh"]), (PAIR["ja"], PAIR["zh"]))
        self.assertEqual(len(self.requests), 1)
        body = self.requests[0]
        self.assertEqual(body["messages"][1], dict(MSGS[1], images=["fixture"]))
        self.assertIn('["smile","shy_2"]', body["messages"][0]["content"])
        self.assertEqual(self.msgs, MSGS)

    def test_invalid_absent_or_disallowed_hint_never_breaks_text(self):
        for raw in [None, "shy_2", dict(ACTION, target="x"), dict(ACTION, sticker_id="../x.png")]:
            self.response = dict(PAIR, qq=raw)
            r = self.one(qq_options=OPTS)
            self.assertEqual((r["ja"], r["zh"], r["qq"]), (PAIR["ja"], PAIR["zh"], NONE))
        self.response = {"reply": PAIR, "qq": ["bad"]}
        self.assertEqual(self.one(qq_options=OPTS)["zh"], PAIR["zh"])
        self.response = dict(PAIR)
        self.assertEqual(self.one(qq_options=OPTS)["qq"], NONE)
        self.assertEqual(len(self.requests), 6)

    def test_no_permissions_no_hint_prompt_but_valid_reply(self):
        r = self.one(qq_options={"sticker_ids": [], "allow_voice": False})
        self.assertEqual((r["qq"], self.requests[-1]["messages"]), (NONE, MSGS))
        r = self.one(qq_options=dict(OPTS, sticker_ids=["../evil"]))
        self.assertEqual((r["qq"], self.requests[-1]["messages"]), (NONE, MSGS))

    def roundtrip(self, worker, opts=OPTS):
        hub = PCBridgeHub()
        pkt = {"version": 1, "instance": "0" * 32, "seq": 1, "node_name": "test",
               "llm_models": ["fixture"], "tts_voices": [], "asr_models": [],
               "active": None, "finish": None, "pull": True}
        hub.exchange(pkt)
        cancel = Event()
        with ThreadPoolExecutor(1) as pool:
            fut = pool.submit(hub.run_llm_qq, "fixture", self.msgs, cancel, qq_options=opts)
            try:
                start = time.monotonic()
                while time.monotonic() - start < 1.5:
                    job = hub.exchange(pkt)["job"]
                    if job:
                        break
                    time.sleep(.002)
                else:
                    self.fail("no llm job")
                self.assertEqual(job["kind"], "llm")
                result = worker(job, cancel)
                done = hub.exchange(dict(pkt, active={"id":job["id"],"claim":job["claim"]},
                                         finish={"result":result}, pull=False))
                self.assertTrue(done["finished"])
                return fut.result(timeout=2)
            finally:
                cancel.set()

    def test_v1_exchange_new_hub_new_worker(self):
        out = self.roundtrip(self.pc.execute_job)
        self.assertEqual((len(out), out[0], out[3]), (4, ANSWER, ACTION))
        self.assertEqual(len(self.requests), 1)

    def test_v1_exchange_new_hub_old_worker(self):
        def old_worker(job, cancel):
            job = copy.deepcopy(job)
            del job["payload"]["qq_options"]  # old worker reads only model/messages/image
            return self.pc.execute_job(job, cancel)
        out = self.roundtrip(old_worker)
        self.assertEqual((out[0], out[3]), (ANSWER, NONE))
        self.assertEqual([r["messages"] for r in self.requests], [MSGS])

    def test_hub_checks_worker_hints_again(self):
        out = self.roundtrip(lambda *args: dict(PAIR, qq=ACTION),
                             opts={"allow_voice": False, "sticker_ids": ["smile"]})
        self.assertEqual((out[0], out[3]), (ANSWER, NONE))
        out = self.roundtrip(lambda *args: dict(PAIR, qq=dict(ACTION, recipient="other")))
        self.assertEqual((out[0], out[3]), (ANSWER, NONE))

    def test_late_result_discarded_when_cancellation_races_finish(self):
        hub, cancel = PCBridgeHub(), Event()
        def finish(*_):
            cancel.set()
            return dict(PAIR, qq=ACTION)
        with patch.object(hub, "_dispatch", side_effect=finish) as dispatch:
            with self.assertRaisesRegex(ValueError, "cancelled"):
                hub.run_llm_qq("fixture", self.msgs, cancel, qq_options=OPTS)
        dispatch.assert_called_once()

    def test_no_resurrection_after_cancel(self):
        cancel = Event()
        cancel.set()
        with self.assertRaisesRegex(ValueError, "ollama_failed|cancelled"):
            self.pc.run_llm_qq("fixture", self.msgs, cancel, qq_options=OPTS)
        self.assertEqual(len(self.requests), 0)


if __name__ == "__main__":
    unittest.main()
