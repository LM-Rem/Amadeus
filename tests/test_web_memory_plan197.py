"""Memory planner: strictly bounded one-request ordinary-turn opt-in, no real Ollama."""
from concurrent.futures import ThreadPoolExecutor
import json
from threading import Event
import time
import unittest
from unittest.mock import patch
from amadeus import web_memory_plan as plan
from amadeus.web_pc_bridge import LocalPCExecutor, PCBridgeHub


MODEL = "gemma4:12b-it-q4_K_M"
WORDS = "上次定在哪天？我喜欢慢跑。"
PLAN = {"queries":["上次安排"],"remember":{"category":"preference","quote":"我喜欢慢跑"}}
NONE = {"queries":[],"remember":None}


class Plan(unittest.TestCase):
    def setUp(self):
        self.pc=LocalPCExecutor()
        self.tags={"models":[{"name":MODEL,"size":8300000,"digest":"a"*64,"details":{"format":"gguf"}}]}
        self.ps={"models":[]}
        self.show={"model_info":{"general.architecture":"fixture"},"capabilities":["completion"]}
        self.pc._ollama_get=lambda path:self.tags if path=="/api/tags" else self.ps
        self.pc._ollama_post=lambda *args,**kwargs:self.show
        self.pc.discover_tts=lambda:[]
        self.pc.discover_asr=lambda:[]
        self.assertTrue(self.pc.catalog(refresh=True)["memory_plan_ready"])
        self.response={"model":MODEL,"done":True,"done_reason":"stop","message":{"role":"assistant","content":json.dumps(PLAN)}}
        self.requests=[]
        ctx=patch("amadeus.web_pc_bridge.HTTPConnection")
        self.connector=ctx.start()
        self.addCleanup(ctx.stop)
        self.conn=self.connector.return_value
        self.conn.request.side_effect=lambda *args,**kw:self.requests.append((args,kw))
        self.conn.getresponse.return_value.status=200
        self.conn.getresponse.return_value.read.side_effect=lambda limit:json.dumps(self.response).encode()[:limit]
        self.cancel=Event()

    def test_local_one_request_to_loopback_current_text_only(self):
        result=self.pc.execute_job({"kind":"memory_plan","payload":{"model":MODEL,"prompt":WORDS}},self.cancel)
        self.assertEqual(result,PLAN)
        self.connector.assert_called_once_with("127.0.0.1",11434,timeout=25.0)
        self.assertEqual(len(self.requests),1)
        (method,path),kw=self.requests[0]
        self.assertEqual((method,path),("POST","/api/chat"))
        req=json.loads(kw["body"])
        self.assertEqual(req["messages"],[{"role":"system","content":plan.SYSTEM},{"role":"user","content":WORDS}])
        self.assertFalse(req["stream"]);self.assertNotIn("tools",req);self.assertEqual(req["format"],"json")

    def test_local_only_metadata_alias_and_stale_snapshot(self):
        # Repoint a public local name to remote or remove evidence. Cached proof must not stick.
        self.tags["models"][0]["remote_model"]="elsewhere";self.pc.catalog(refresh=True)
        self.assertEqual(self.pc.run_memory_plan(MODEL,WORDS,self.cancel),NONE)
        self.tags["models"][0].pop("remote_model");self.show["remote_host"]="https://fake.invalid"
        self.assertFalse(self.pc.catalog(refresh=True)["memory_plan_ready"])
        self.tags["models"][0]["digest"]="b"*64;self.show.pop("remote_host")
        self.assertTrue(self.pc.catalog(refresh=True)["memory_plan_ready"])
        self.pc._cat_ts-=30
        self.assertEqual(self.pc.run_memory_plan(MODEL,WORDS,self.cancel),NONE)
        self.assertFalse(self.requests)

    def test_model_name_unknown_cloud_embedding_and_private_fields(self):
        for m in ("some:cloud","my-cloud-stub","embedding:1b","unknown","../model","",True):
            self.assertEqual(self.pc.run_memory_plan(m,WORDS,self.cancel),NONE)
        for extra in ({"private":True},{"history":["OLD"]},{"path":"x"},{"image_b64":"data"}):
            self.assertEqual(self.pc.execute_job({"kind":"memory_plan","payload":{
                "model":MODEL,"prompt":WORDS,**extra}},self.cancel),NONE)
        for txt in (None,True,"","   ","x"*2001,"x\0y","x\udfff"):
            self.assertEqual(self.pc.run_memory_plan(MODEL,txt,self.cancel),NONE)
        self.assertFalse(self.requests)

    def test_strict_fields_limits_and_verbatim_quote(self):
        for raw in (None,{},dict(PLAN,tool="read"),dict(PLAN,queries="x"),dict(PLAN,queries=["a","b","c"]),
                    dict(PLAN,queries=[False]), dict(PLAN,queries=["a"*65]),dict(PLAN,queries=["a","a"]),
                    dict(PLAN,queries=["https://example.invalid"]),dict(PLAN,queries=["../docs"]),
                    dict(PLAN,remember={"category":"secret","quote":"我喜欢"}),
                    dict(PLAN,remember={"category":"fact","quote":"我爱猫"}),
                    dict(PLAN,remember={"category":"fact","quote":"我喜欢","target":"x"})):
            with self.subTest(raw=raw):self.assertEqual(plan.parse_plan(raw,WORDS),NONE)
        self.assertEqual(plan.parse_plan(PLAN,WORDS),PLAN)
        self.assertEqual(plan.parse_plan({"queries":["a"*64,"b"*64],"remember":None},WORDS)["queries"],["a"*64,"b"*64])
        self.assertEqual(plan.parse_plan(dict(PLAN,remember={"category":"fact","quote":"a"*161}),"a"*2000),NONE)

    def test_bad_envelope_tool_calls_duplicate_keys_never_retry(self):
        for override in ({"error":"bad"},{"model":"elsewhere"},{"done":False},{"done_reason":"length"},
                         {"message":{"role":"assistant","content":json.dumps(PLAN),"tool_calls":[{}]}},
                         {"message":{"role":"assistant","content":'{"queries":[],"queries":["a"],"remember":null}'}},
                         {"message":{"role":"assistant","content":"outside json"}},
                         {"message":{"role":"assistant","content":"x"*20000}}):
            with self.subTest(keys=override.keys()):
                obj=self.response.copy();self.response.update(override)
                n=len(self.requests)
                self.assertEqual(self.pc.run_memory_plan(MODEL,WORDS,self.cancel),NONE)
                self.assertEqual(len(self.requests),n+1);self.response=obj

    def test_cancel_before_and_during_generation(self):
        self.cancel.set()
        self.assertEqual(self.pc.run_memory_plan(MODEL,WORDS,self.cancel),NONE);self.assertFalse(self.requests)
        self.cancel.clear()
        self.conn.request.side_effect=lambda *a,**kw:self.cancel.set()
        self.assertEqual(self.pc.run_memory_plan(MODEL,WORDS,self.cancel),NONE)
        self.conn.request.assert_called_once()

    def _pkt(self,**kw):
        return dict({"version":1,"instance":"a"*32,"seq":1,"node_name":"PC","llm_models":[MODEL],
            "tts_voices":[],"asr_models":[],"active":None,"finish":None,"pull":True},**kw)

    def test_v1_old_bridge_and_unknown_model_do_not_queue_or_send(self):
        hub=PCBridgeHub()
        hello=hub.exchange(self._pkt())
        self.assertTrue(hello["accept_memory_plan_catalog"]);self.assertFalse(hub.catalog()["memory_plan_ready"])
        self.assertEqual(hub.run_memory_plan(MODEL,WORDS,self.cancel),NONE)
        self.assertIsNone(hub.exchange(self._pkt())["job"]);self.assertFalse(self.requests)
        with self.assertRaisesRegex(ValueError,"invalid_bridge_catalog"):hub.exchange(self._pkt(memory_plan_models=["unknown"]))

    def drive_hub(self, finished, replace=False):
        hub=PCBridgeHub()
        pkt=self._pkt(memory_plan_models=[MODEL]);hub.exchange(pkt)
        with ThreadPoolExecutor(1) as pool:
            fut=pool.submit(hub.run_memory_plan,MODEL,WORDS,self.cancel,timeout=2.0)
            try:
                end=time.monotonic()+1
                # Wait for queue creation before poll/downgrade.
                while time.monotonic()<end:
                    with hub._lock:
                        if hub._jobs:break
                    time.sleep(.002)
                if replace:
                    self.assertIsNone(hub.exchange(self._pkt(instance="b"*32))["job"])
                    return fut.result(2)
                job=hub.exchange(pkt)["job"];self.assertEqual(job["kind"],"memory_plan")
                self.assertEqual(set(job["payload"]),{"model","prompt"})
                out=finished(job)
                hub.exchange(dict(pkt,active={"id":job["id"],"claim":job["claim"]},finish={"result":out},pull=False))
                return fut.result(2)
            finally:self.cancel.set()

    def test_real_hub_job_worker_roundtrip(self):
        self.assertEqual(self.drive_hub(lambda j:self.pc.execute_job(j,self.cancel)),PLAN)
        self.assertEqual(len(self.requests),1)

    def test_hub_validates_worker_return_independently(self):
        self.assertEqual(self.drive_hub(lambda j:dict(PLAN,remember={"category":"fact","quote":"fabricated"})),NONE)

    def test_worker_downgrade_queued_plan_not_released(self):
        self.assertEqual(self.drive_hub(lambda _:self.fail("unexpected"), replace=True),NONE)


if __name__=="__main__":unittest.main()
