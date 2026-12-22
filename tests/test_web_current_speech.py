"""Real local HTTPS, mock speech only, disposable credentials and archives."""
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path
import json
from unittest.mock import patch
import ssl
from tempfile import TemporaryDirectory
from threading import Event
from unittest import TestCase,skipUnless

from amadeus import web_current_speech as current,web_voice
from amadeus.web_cloud_budget import RequestBudget
from amadeus.web_cost_reservation import CostLedger
from amadeus.web_dashscope_tts import DashScopeTTSBackend
from research.clients.web_daily_speech84_fixture import wire_fixture, WORKSPACE
from research.clients.web_host_smoke import Client,make_certificate,waiting
from tests.test_web_integration import op
from tests.test_web_lan import _OPENSSL
from tests.test_web_transport import _serve


@skipUnless(_OPENSSL,"disposable local TLS fixture required")
class ConfirmedVoice(TestCase):
    def setUp(self):
        self.root=Path(self.enterContext(TemporaryDirectory()))
        self.cert,self.key=make_certificate(_OPENSSL,self.root)
        self.password="synthetic-current-turn-password"
        self.budget=RequestBudget.create(self.root/"counts.db",daily=2,monthly=3)
        self.ctx=ssl.create_default_context(cafile=str(self.cert))

    def start(self,backend=None):
        srv=self.enterContext(current.fixture(self.root/"fixture.db",self.password,self.cert,self.key,
                                              self.budget.path,speech_backend=backend))
        self.enterContext(_serve(srv)); self.s=srv
        self.c=Client(srv.server_port,self.ctx)
        self.assertEqual(self.c.call("/current76")[0],401)
        self.c.login(self.password,"Voice A")
        self.b=Client(srv.server_port,self.ctx)
        self.b.login(self.password,"Voice B")
        waiting(lambda:srv.compute.hub.catalog(),"no fixture model")

    def question(self):
        q=op(text="NEVER_SEND_THE_QUESTION_TO_SPEECH",confirm_current_text=True)
        turn=self.c.api("current76/new",q)["turn"]
        def shown():
            a=self.c.api("current76/show",{"turn":turn})
            return a if a["status"]=="done" else None
        return q,turn,waiting(shown,"no reply segments")

    def speak(self,t,i=0,who=None):
        return (who or self.c).call("/api/current76/speak",{"turn":t,"index":i,"consent":current.CONSENT})

    def test_independent_choice_no_old_data_and_shared_durable_bill_on_each_segment(self):
        seen=[]
        class Synthetic:
            def synthesize(_,ja,cancel):
                seen.append(ja)
                return web_voice.MockVoiceBackend(delay=0).synthesize(ja,cancel)
        self.start(Synthetic())
        self.assertIn(b'current76-open',self.c.call("/")[1])
        self.assertIn(b'id="say-ok"',self.c.call("/current76")[1])
        self.assertIn(b'/api/current76/',self.c.call("/current76.js")[1])
        self.c.api("chat",op(text="NEVER_SEND_OLD_BODY"))
        self.c.api("agenda",op(title="NEVER_SEND_AGENDA",date="2046-02-02"))
        q,t,review=self.question()
        self.assertEqual(review["mode"],"external")  # explicitly injected substitute, no live provider
        self.assertEqual(len(review["parts"]),3)
        self.assertEqual(self.b.api("current76/show",{"turn":t},status=404)["error"],"not_current")
        self.assertEqual(seen,[])
        self.c.api("current76/speak",{"turn":t,"index":1},status=403)
        self.c.api("current76/speak",{"turn":t,"index":1,"consent":current.CONSENT,"text":"override"},status=403)
        self.assertEqual(self.speak(t,-1)[0],409)
        self.assertEqual(self.speak(t,1,self.b)[0],404)
        self.assertEqual(self.budget.usage()["remaining"],2)
        self.assertTrue(self.speak(t,1)[1].startswith(b"RIFF"))
        self.assertEqual(self.speak(t,1)[0],409)
        self.assertTrue(self.speak(t,0)[1].startswith(b"RIFF"))
        self.assertEqual(self.speak(t,2)[0],409)
        self.assertEqual(seen,[review["parts"][1]["ja"],review["parts"][0]["ja"]])
        self.assertEqual(self.budget.usage()["day_tts"],2)
        self.c.api("current76/new",q,status=409)
        self.c.api("current76/stop",{"turn":t})
        self.assertEqual(self.speak(t)[0],404)
        self.assertEqual(RequestBudget(self.budget.path).usage()["remaining"],0)

    def test_new_question_other_message_or_old_receipt_invalidates_grant(self):
        self.start()
        q,t,view=self.question()
        self.assertEqual(view["mode"],"mock")
        self.b.api("chat",op(text="new ordinary turn in second session"))
        self.assertEqual(self.speak(t)[0],409)
        self.c.api("current76/new",q,status=409)
        q,t,_=self.question()
        self.c.api("current76/stop",{"op_id":q["op_id"]})
        self.assertEqual(self.speak(t)[0],404)
        self.assertEqual(self.budget.usage()["day_tts"],0)
        self.c.api("current76/new",op(text="private",confirm_current_text=True,private=True),status=400)
        self.c.api("current76/new",op(text="not confirmed",confirm_current_text=False),status=400)
        self.c.api("logout",{})
        self.assertEqual(self.c.call("/current76.js")[0],401)

    def test_in_flight_revoke_stops_fixture_and_discards_even_late_wav_without_refund(self):
        started,observed,finish=Event(),Event(),Event()
        class Slow:
            def synthesize(_,ja,cancel):
                started.set()
                if cancel.wait(3):observed.set()
                finish.wait(2)
                # Simulate a non-cooperative backend that returns a payload despite cancellation.
                return web_voice.MockVoiceBackend(delay=0).synthesize(ja,Event())
        self.start(Slow())
        _,t,_=self.question()
        with ThreadPoolExecutor(max_workers=1) as pool:
            job=pool.submit(self.speak,t)
            try:
                self.assertTrue(started.wait(2))
                self.assertEqual(self.speak(t)[0],409)
                self.b.api("revoke",{"id":self.c.device})
                self.assertTrue(observed.wait(2))
            finally: finish.set()
            code,body,_=job.result(timeout=4)
            self.assertEqual(code,401)
            self.assertIsInstance(body,dict)
        self.assertEqual(self.budget.usage()["day_tts"],1)


    def strict(self,opening=89):
        self.enterContext(patch("amadeus.web_cost_reservation._today",return_value=date(2026,12,22)))
        cost=CostLedger.create(self.root/"cost.db",opening_fen=opening)
        adapter=current.build_daily_speech(workspace=WORKSPACE,api_key="synthetic-test-key",
                                           cost_ledger=cost,enabled=True)
        return cost,adapter

    def test_daily_paid_profile_requires_explicit_policy_and_rejects_bare_adapter(self):
        cost,adapter=self.strict()
        args=dict(workspace=WORKSPACE,api_key="synthetic-test-key",cost_ledger=cost,enabled=True)
        for extra in (dict(enabled=1),dict(enabled=False),dict(workspace="cn-beijing"),
                      dict(cost_ledger=None),dict(workspace="ws-fake.other"),dict(workspace=WORKSPACE+"@alt")):
            with self.assertRaises(ValueError):current.build_daily_speech(**{**args,**extra})
        raw=DashScopeTTSBackend(workspace=WORKSPACE,model="qwen3-tts-flash",voice="Maia",
                                api_key="never-real",enabled=True,max_requests=1)
        with self.assertRaisesRegex(ValueError,"unreviewed_speech_backend"):
            with current.fixture(self.root/"fixture.db",self.password,self.cert,self.key,self.budget.path,
                                 speech_backend=raw):pass
        self.assertEqual(cost.status()["ttsAttempts"],0)

    def test_daily_provider_uses_exact_confirmed_bytes_and_both_ledgers_no_retry(self):
        cost,adapter=self.strict()
        wires=self.enterContext(wire_fixture(cost))
        self.start(adapter)
        self.c.api("chat",op(text="NEVER_SEND_HISTORY"))
        self.c.api("agenda",op(title="NEVER_SEND_AGENDA",date="2046-02-02"))
        _,t,review=self.question()
        self.assertEqual(review["mode"],current.DAILY_MODE)
        segment=review["parts"][1]
        self.assertEqual(segment["reserveFen"],1)
        payload={"turn":t,"index":1,"consent":current.PAID_CONSENT,"reserveFen":1}
        for invalid in ({"consent":current.CONSENT},{"reserveFen":0},{"reserveFen":True},{"voice":"other"}):
            self.c.api("current76/speak",{**payload,**invalid},status=403)
        self.b.api("current76/speak",payload,status=404)
        self.assertEqual(self.budget.usage()["day_tts"],0);self.assertEqual(wires,[])
        self.assertEqual(cost.status()["ttsAttempts"],0)
        status,wav,_=self.c.call("/api/current76/speak",payload)
        self.assertEqual(status,200); self.assertTrue(wav.startswith(b"RIFF"))
        self.assertEqual(len(wires),1)
        body,fen=wires[0]; self.assertEqual(fen,1)  # already committed inside transport
        self.assertEqual(json.loads(body),{"model":"qwen3-tts-flash","input":{
            "text":segment["ja"],"voice":"Maia","language_type":"Japanese"}})
        self.c.api("current76/speak",payload,status=409)
        self.assertIsNone(review["parts"][0]["reserveFen"])  # parenthesized fixture metadata is not priced
        self.c.api("current76/speak",{**payload,"index":2},status=409)  # exhausted AMC1; no fallback
        self.assertEqual(len(wires),1)
        self.assertEqual(CostLedger(cost.path).status()["remainingFen"],0)
        self.assertEqual(RequestBudget(self.budget.path).usage()["day_tts"],2)

    def test_unknown_response_already_reserved_no_refund_or_retry(self):
        cost,adapter=self.strict()
        wires=self.enterContext(wire_fixture(cost,response=b"data:{bad}\n\n"))
        self.start(adapter); _,t,_=self.question()
        req={"turn":t,"index":1,"consent":current.PAID_CONSENT,"reserveFen":1}
        self.c.api("current76/speak",req,status=409)
        self.c.api("current76/speak",req,status=409)
        self.assertEqual((len(wires),cost.status()["ttsAttempts"],self.budget.usage()["day_tts"]),(1,1,1))

    def test_changed_wire_body_or_stale_card_block_before_connect(self):
        cost,adapter=self.strict(80)
        wires=self.enterContext(wire_fixture(cost))
        with patch.object(adapter,"_speech_request",return_value=({"model":"qwen3-tts-flash","input":{
                "text":"別です。","voice":"Maia","language_type":"Japanese"}},{"Accept":"text/event-stream"})):
            with self.assertRaises(ValueError):adapter.synthesize("元の言葉です。",Event())
        self.assertEqual(cost.status()["ttsAttempts"],0)
        with patch("amadeus.web_cost_reservation._today",return_value=date(2027,1,22)):
            with self.assertRaises(ValueError):adapter.synthesize("元の言葉です。",Event())
        self.assertEqual(wires,[]);self.assertEqual(cost.status()["ttsAttempts"],0)

    def test_runtime_approval_expiration_denies_pre_socket_without_cost(self):
        cost,_=self.strict()
        wires=self.enterContext(wire_fixture(cost))
        adapter=current.build_daily_speech(workspace=WORKSPACE,api_key="synthetic-test-key",
                    cost_ledger=cost,enabled=True,preflight=lambda: False)
        with self.assertRaises(ValueError):adapter.synthesize("こんにちは。",Event())
        self.assertEqual(wires,[]);self.assertEqual(cost.status()["ttsAttempts"],0)
