"""Contract integration for ordinary daily Web under ephemeral s5: real HTTPS, synthetic only."""
from contextlib import closing
from http.client import HTTPSConnection
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from uuid import uuid4
from threading import Event,Thread
import json
from amadeus.web_component_daily import preview
from amadeus.web_live_preview import _make_ca_and_leaf
from research.clients.web_amf2_runtime213 import Browser

def op():return str(uuid4())
class Contract(TestCase):
    @classmethod
    def setUpClass(cls):
        d=cls.enterClassContext(TemporaryDirectory());cls.ca,cls.cert,cls.key=_make_ca_and_leaf(d)
    def setUp(self):
        self.pw="a-synthetic-only-password";self.s=self.enterContext(preview(self.pw,self.cert,self.key))
        self.b=Browser(self.s,self.ca)
        self.assertEqual(self.b.post("login",{"device_name":"合成电脑","password":self.pw})[0],200)
    def get(self,path,*,browser=None):
        b=browser or self.b
        with closing(HTTPSConnection("127.0.0.1",self.s.server_port,context=b.ssl,timeout=5)) as c:
            c.request("GET",path,headers=b.headers);r=c.getresponse();body=r.read()
            return r.status,json.loads(body) if r.getheader("Content-Type","").startswith("application/json") else body
    def post(self,path,data):
        status,out=self.b.post(path,data);self.assertEqual(status,200,out);return out
    def new(self,text,private=False):
        return self.post("live/private/new" if private else "current76/new",{"op_id":op(),"text":text,"confirm_current_text":True})["turn"]

    def test_daily_source_current76_parts_auth_and_local_only_settings(self):
        self.assertIn(b'id="chat-form"',self.get("/")[1]);self.assertIn(b"stars-sm",self.get("/live.css")[1])
        self.assertEqual(self.get("/api/live/status")[1]["text_model"],"synthetic-daily232")
        self.assertEqual(self.get("/api/live/settings")[1]["llm"]["provider"],"pc_local")
        data=self.post("live/settings",{"llm":{"provider":"pc_local","model":"synthetic-daily232","base_url":"","vision":"off"}})
        self.assertNotIn("cloud",data["presets"]["llm"])
        self.assertEqual(self.b.post("live/settings",{"llm":{"provider":"server_default","model":"online"}})[0],409)
        key=self.new("普通消息。");parts=self.post("current76/show",{"turn":key})["parts"];self.assertTrue(parts[0]["ja"] and parts[0]["zh"])
        self.assertIn("普通消息。",str(self.get("/api/state")[1]))
        item=self.post("live/memory/query",{"query":"普通消息"})["turns"][0];self.assertEqual(item["user_text"],"普通消息。")
        self.post("logout",{});self.assertEqual(self.get("/api/state")[0],401)
        self.assertEqual(self.b.post("current76/show",{"turn":key})[0],401)

    def test_private_modes_sessions_stale_receipts_no_secondary_store(self):
        other=Browser(self.s,self.ca);other.post("login",{"device_name":"第二个临时会话","password":self.pw})
        key=self.new("普通来源。");self.assertEqual(other.post("current76/show",{"turn":key})[0],404)
        self.post("live/private/mode",{"enabled":True})
        self.assertEqual(self.get("/api/state")[1]["messages"],[])
        self.assertEqual(self.b.post("current76/show",{"turn":key})[0],404)
        self.assertEqual(self.b.post("current76/new",{"op_id":op(),"text":"不可混入","confirm_current_text":True})[0],409)
        pk=self.new("私密试验，不要进入库。",True)
        self.assertTrue(self.post("live/private/show",{"turn":pk})["meta"]["private"])
        self.assertTrue(self.get("/api/session")[1]["private_mode"])  # daily UI restores this on reload
        self.assertEqual(self.b.post("live/memory/query",{"query":""})[0],403)
        self.post("live/private/mode",{"enabled":False});self.assertEqual(self.b.post("live/private/show",{"turn":pk})[0],404)
        self.assertNotIn("私密试验",str(self.get("/api/state")[1]))
        self.assertEqual(len(self.s.daily.store.references("user",mode="normal")[1]),1)

    def test_agenda_revision_original_current_and_withdrawal(self):
        key=op();data={"op_id":key,"date":"2027-01-02","title":"合成散步"}
        got=self.post("agenda",data);self.assertEqual(key,got["id"]);self.post("agenda",data)
        edit={"op_id":op(),"id":key,"date":"2027-01-05","title":"合成散步"};self.post("agenda",edit);self.post("agenda",edit)
        mem=self.post("live/memory/query",{"query":"散步"})["agenda"][0]
        self.assertEqual((mem["original_date"],mem["current_date"]),("2027-01-02","2027-01-05"))
        self.assertEqual(len(self.post("history",{"id":key})["history"]),2)
        remembered=self.new("回忆：合成散步");shown=self.post("current76/show",{"turn":remembered})
        self.assertIn("2027-01-05",shown["parts"][0]["zh"]);self.assertEqual(shown["meta"]["agenda_count"],1)
        self.post("delete",{"id":key,"op_id":op()});self.assertFalse(self.get("/api/state")[1]["agenda"])
        self.assertFalse(self.post("history",{"id":key})["history"]);self.assertNotEqual(self.b.post("agenda",edit)[0],200)
        self.assertNotEqual(self.b.post("current76/show",{"turn":remembered})[0],200)
        ms=self.get("/api/state")[1]["messages"];self.assertEqual([(x["role"],x["text"]) for x in ms],[("user","回忆：合成散步")])
        r=self.post("live/memory/query",{"query":"合成散步"})["turns"]
        self.assertTrue(r);self.assertNotIn("2027-01-05",str(r))

    def test_two_distinct_daily_http_stores_mtls_edits_withdrawal_private_never_transferred(self):
        from research.clients.web_daily_component232 import paired
        with paired(self.pw,self.cert,self.key) as (pc,cloud,sync):
            desk=Browser(pc,self.ca);remote=Browser(cloud,self.ca)
            for browser in (desk,remote):self.assertEqual(browser.post("login",{"password":self.pw,"device_name":"独立临时页"})[0],200)
            def put(browser,path,data):
                code,out=browser.post(path,data);self.assertEqual(code,200,out);return out
            def chat(browser,path,text):
                return put(browser,path,{"op_id":op(),"text":text,"confirm_current_text":True})["turn"]
            key=op();put(desk,"agenda",{"op_id":key,"date":"2027-02-02","title":"合成观星"})
            put(desk,"live/private/mode",{"enabled":True});chat(desk,"live/private/new","私密天象原话")
            put(desk,"live/private/mode",{"enabled":False});sync()
            self.assertNotEqual(pc.daily.store.path,cloud.daily.store.path)
            self.assertNotIn("私密天象原话",str(put(remote,"live/memory/query",{"query":"天象"})))
            turn=chat(remote,"current76/new","回忆：合成观星");date=put(remote,"current76/show",{"turn":turn})
            self.assertIn("2027-02-02",date["parts"][0]["zh"])
            put(remote,"agenda",{"id":key,"op_id":op(),"date":"2027-02-07","title":"合成观星"});sync()
            self.assertNotEqual(remote.post("current76/show",{"turn":turn})[0],200)
            meta=put(desk,"live/memory/query",{"query":"观星"})["agenda"][0]
            self.assertEqual((meta["original_date"],meta["current_date"]),("2027-02-02","2027-02-07"))
            put(desk,"delete",{"id":key,"op_id":op()});sync()
            for browser in (desk,remote):
                result=put(browser,"live/memory/query",{"query":"观星"})
                self.assertFalse(result["agenda"]);self.assertEqual(result["turns"][0]["user_text"],"回忆：合成观星")

    def test_pending_ordinary_answer_cannot_commit_after_entering_private_mode(self):
        started,release=Event(),Event();fn=self.s.daily.run.backend.generate
        def slow(*args):started.set();release.wait(4);return fn(*args)
        self.s.daily.run.backend.generate=slow;result=[]
        t=Thread(target=lambda:result.append(self.b.post("current76/new",{"op_id":op(),"text":"验证并发模式变更。","confirm_current_text":True})[0]))
        t.start()
        try:
            self.assertTrue(started.wait(3));self.post("live/private/mode",{"enabled":True})
        finally:release.set();t.join(4)
        self.assertEqual(result,[409]);self.assertEqual(len(self.s.daily.store.references("user",mode="normal")[1]),0)
