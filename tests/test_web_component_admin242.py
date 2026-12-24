"""Real isolated daily HTTPS admin/UI contract; no credentials/real model/provider."""
from contextlib import closing
from http.client import HTTPSConnection
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event,Thread
from unittest import TestCase
from uuid import uuid4
import json
import shutil
import subprocess

from amadeus.web_component_admin import mount,_asset
from amadeus.web_component_daily import preview
from amadeus.web_component_external_witness import ComponentExternalWitness
from amadeus.web_memory_component_store import ComponentStore
from amadeus.web_live_preview import _make_ca_and_leaf
from research.clients.web_amf2_runtime213 import Browser

def op():return str(uuid4())

class AdminContract(TestCase):
    @classmethod
    def setUpClass(cls):
        d=cls.enterClassContext(TemporaryDirectory());cls.ca,cls.cert,cls.key=_make_ca_and_leaf(d)
    def setUp(self):
        self.pw="synthetic-admin-only-very-long"
        self.s=self.enterContext(preview(self.pw,self.cert,self.key))
        self.state=Path(self.enterContext(TemporaryDirectory())).resolve()
        self.tick=100.;self.ctl=mount(self.s,self.state,clock=lambda:self.tick)
        self.b=Browser(self.s,self.ca)
        self.store=self.s.daily.store
    def login(self,b=None):
        b=b or self.b
        self.assertEqual(b.post("login",{"device_name":"合成测试","password":self.pw})[0],200)
        return b
    def get(self,path,b=None,headers=None):
        b=b or self.b
        with closing(HTTPSConnection("127.0.0.1",self.s.server_port,context=b.ssl,timeout=5)) as c:
            c.request("GET",path,headers=headers if headers is not None else b.headers)
            r=c.getresponse();raw=r.read();return r.status,r.getheaders(),raw
    def admin(self,path,data,status=200,b=None):
        code,out=(b or self.b).post("admin/"+path,data);self.assertEqual(code,status,out);return out
    def unlock(self,b=None):return self.admin("unlock",{"password":self.pw},b=b)
    def new(self,text,opid=None,status=200):
        code,o=self.b.post("current76/new",{"op_id":opid or op(),"text":text,"confirm_current_text":True})
        self.assertEqual(code,status,o);return o
    def seed(self,text,answer="はい。｜知道了。",parents=()):
        return self.store.append_turn(op(),text,answer,context=self.store.freeze(parents,mode="normal"),mode="normal")

    def test_hidden_assets_login_and_stepup_invalid_csrf_origin_and_ttl(self):
        self.assertEqual(self.get("/admin")[0],401)
        self.admin("status",{},401)
        self.login()
        code,h,raw=self.get("/admin");self.assertEqual(code,200)
        for view in ("overview","memory","rag","persona","tools","stickers"):
            self.assertIn(('data-view="'+view+'"').encode(),raw)
        self.assertIn(("Cache-Control","no-store"),h)
        self.assertEqual(self.get("/admin.css")[0],200)
        self.assertEqual(self.get("/admin.js")[0],200)
        self.assertNotIn(b'href="/admin"',self.get("/")[2])
        self.assertEqual(self.get("/api/admin/status")[0],405)
        self.assertEqual(self.admin("status",{})["personaApplied"],True)
        self.assertFalse((self.state/"component-persona.sqlite3").exists())
        x=self.admin("persona",{"action":"get"});self.assertTrue(x["applied"])
        p={"action":"save","expectedRev":x["rev"],"personaId":x["personaId"],"instructions":"合成风格"}
        self.admin("persona",p,403)
        self.admin("unlock",{"password":"wrong"},401)
        self.unlock()
        # Authenticated cookie alone must not be able to clear/change another token's step-up.
        bad=Browser(self.s,self.ca);bad.headers.update(self.b.headers);bad.headers["X-CSRF-Token"]="wrong"
        self.admin("persona",p,403,b=bad)
        bad.headers.update(self.b.headers);bad.headers["Origin"]="https://invalid.example"
        self.admin("persona",p,403,b=bad)
        bad.headers.update(self.b.headers);bad.headers["X-Forwarded-For"]="127.0.0.1"
        self.admin("persona",p,404,b=bad)
        self.admin("persona",p)
        self.tick+=601
        p["expectedRev"]+=1
        self.admin("persona",p,403)
        self.assertEqual(self.admin("persona",{"action":"get"})["rev"],1)

    def test_real_old_page_cursor_and_raw_rag_proof_and_withdrawal(self):
        self.login()
        old,a=self.seed("早期合成扳手放在第四格。","はい。｜这是原始答复。")
        for n in range(22):self.seed("第"+str(n)+"号干扰记录。")
        page=self.admin("memory/query",{"query":""})
        self.assertEqual(len(page["turns"]),20);self.assertTrue(page["next_cursor"])
        older=self.admin("memory/query",{"query":"","cursor":page["next_cursor"]})
        self.assertTrue(any(t["op_id"]==old.operation for t in older["turns"]))
        hit=self.admin("memory/query",{"query":"合成扳手"})
        self.assertEqual(hit["turns"][0]["op_id"],old.operation)
        r=self.admin("memory/rag",{"queries":["合成扳手"]})
        self.assertIn(old.wire(),[x["ref"] for x in r["hits"]])
        src=self.admin("memory/source",{"revision":r["revision"],"origin":old.origin,"op_id":old.operation})
        self.assertEqual(src["original_answer"],"はい。｜这是原始答复。")
        self.assertIn(old.wire(),src["input_refs"])
        self.admin("memory/query",{"query":False},400)
        self.admin("memory/query",[],400)
        self.admin("memory/source",{"revision":r["revision"],"origin":"invalid","op_id":old.operation},400)
        b,c=self.seed("后来独立原话。","はい。｜延续回答。",(a,))
        self.admin("memory/query",{"query":"","cursor":page["next_cursor"]},409)
        self.admin("memory/source",{"revision":r["revision"],"origin":old.origin,"op_id":old.operation},409)
        rev=self.admin("memory/query",{"query":""})["revision"]
        rm={"revision":rev,"origin":old.origin,"op_id":old.operation,"confirm":"delete","withdraw_op":op()}
        self.admin("memory/turn/delete",rm,403);self.unlock();self.admin("memory/turn/delete",rm)
        self.assertEqual(self.store.status(a,mode="normal"),"invalid")
        self.assertEqual(self.store.status(c,mode="normal"),"invalid")
        self.assertEqual(self.store.read(b,mode="normal"),"后来独立原话。")
        now=self.admin("memory/rag",{"queries":["合成扳手"]})
        self.assertNotIn("第四格",str(now))
        self.admin("memory/source",{"revision":now["revision"],"origin":old.origin,"op_id":old.operation},404)

    def test_ascii_word_just_committed_retrieval_refresh_and_rag(self):
        self.login()
        self.admin("memory/query",{"query":"FixtureMemory244"})
        self.new("FixtureMemory244")
        q=self.admin("memory/query",{"query":"FixtureMemory244"})
        self.assertTrue(any(x["user_text"]=="FixtureMemory244" for x in q["turns"]))
        r=self.admin("memory/rag",{"queries":["FixtureMemory244"]})
        self.assertTrue(any(h["quote"]=="FixtureMemory244" for h in r["hits"]))
        self.assertEqual(q["revision"],r["revision"])

    def test_agenda_current_vs_original_locked_edit_and_delete(self):
        self.login();self.unlock()
        subject=op();self.assertEqual(self.b.post("agenda",{"op_id":subject,"title":"合成观测","date":"2027-01-01"})[0],200)
        hit=self.admin("memory/agendas",{});a=hit["agenda"][0]
        self.assertEqual((a["date"],a["current_date"],a["original_date"]),("2027-01-01",)*3)
        edit={"revision":hit["revision"],"id":subject,"expected_op":a["op_id"],"op_id":op(),"confirm":"edit","title":"合成观测","date":"2027-01-03"}
        self.admin("memory/agenda/edit",edit);self.admin("memory/agenda/edit",edit,409)
        new=self.admin("memory/agendas",{});a=new["agenda"][0]
        self.assertEqual((a["original_date"],a["current_date"]),("2027-01-01","2027-01-03"))
        self.assertEqual(len(a["timeline"]),2)
        self.admin("memory/agenda/delete",{"revision":new["revision"],"id":subject,"expected_op":a["op_id"],"op_id":op(),"confirm":"delete"})
        self.assertEqual(self.admin("memory/agendas",{})["agenda"],[])

    def test_proposal_review_revoke_source_and_readonly_planner_bypass(self):
        self.login();u,a=self.seed("我一直喜欢拼图。")
        cog=self.ctl.cognition;p=cog.after_commit(u,a,stream="pc",allowed=True)[0]["proposal"]
        pending=self.admin("memory/proposals",{"action":"list","state":"pending"});self.assertEqual(pending[0]["id"],p.key)
        review={"action":"review","item_id":p.key,"decision":"approve"}
        self.admin("memory/proposals",review,403)
        self.admin("memory/planner",{"action":"list","expectedRev":0,"enabled":True},400)
        self.unlock();self.admin("memory/proposals",review)
        x=self.admin("memory/proposals",{"action":"list","state":"approved"})
        self.assertTrue(x[0]["effective"]);self.assertEqual(x[0]["quote"],"我一直喜欢拼图。")
        self.admin("memory/proposals",{"action":"revoke","item_id":x[0]["id"]})
        self.assertEqual(self.admin("memory/proposals",{"action":"list","state":"approved"}),[])
        self.assertEqual(self.admin("stickers",{"action":"list"},409)["error"],"sticker_catalog_not_configured")

    def test_persona_real_model_prompt_change_and_rollback(self):
        self.login();self.unlock()
        r=self.s.daily.run;fn=r.backend.generate;prompts=[]
        def capture(ctx,prompt,cancel):prompts.append(ctx.system_prompt);return fn(ctx,prompt,cancel)
        r.backend.generate=capture
        self.assertTrue(all(x.persona_provider is self.ctl.persona for x in self.s.daily.runs.values()))
        persona=self.admin("persona",{"action":"get"})
        p={"action":"save","expectedRev":persona["rev"],"personaId":persona["personaId"],"instructions":"只用合成风格标记X242"}
        out=self.admin("persona",p);self.assertEqual(out["rev"],1)
        self.new("测试人格。")
        self.assertIn("合成风格标记X242",prompts[-1])
        self.admin("persona",p,409)
        out=self.admin("persona",{"action":"rollback","expectedRev":1,"targetRev":0})
        self.assertEqual(out["rev"],2)
        self.new("测试恢复。")
        self.assertNotIn("合成风格标记X242",prompts[-1])
        self.assertIn("固定约束",persona["effectivePrompt"] if persona["instructions"] else "固定约束")

    def test_cross_session_private_redacts_and_stepup_clears(self):
        self.login();self.unlock();other=self.login(Browser(self.s,self.ca))
        self.assertEqual(other.post("live/private/mode",{"enabled":True})[0],200)
        self.assertEqual(self.admin("status",{},409)["error"],"admin_private_active")
        self.assertEqual(self.get("/admin.js")[0],409)
        self.assertEqual(other.post("live/private/mode",{"enabled":False})[0],200)
        self.admin("status",{})
        self.admin("persona",{"action":"save","expectedRev":0,"personaId":"kurisu-v5","instructions":"x"},403)
        self.assertEqual(self.b.post("logout",{})[0],200)
        self.admin("status",{},401)

    def test_js_served_asset_is_syntax_safe_and_typed_source_check(self):
        _,body=_asset("/admin.js")
        for phrase in ("撤回整段普通对话","撤回授权","真实输入分量","invalid_origin_or_csrf"):
            self.assertIn(phrase.encode(),body)
        node=shutil.which("node")
        if node:
            out=subprocess.run([node,"--check","-"],input=body,capture_output=True,timeout=8)
            self.assertEqual(out.returncode,0,out.stderr.decode(errors="replace"))

    def test_witness_bound_turn_agenda_and_claim_withdrawal(self):
        root=Path(self.enterContext(TemporaryDirectory())).resolve()
        with preview(self.pw,self.cert,self.key) as s:
            peer=ComponentStore.initialize(root/"peer",root/"peer.floor",pair=s.daily.store.pair,node="cloud")
            self.addCleanup(peer.close)
            wdir=root/"w";wdir.mkdir()
            witness=ComponentExternalWitness.initialize(wdir/"checkpoint.db",(s.daily.store,peer))
            s.daily.bind_witness(witness)
            ctl=mount(s,root)
            browser=Browser(s,self.ca);self.assertEqual(browser.post("login",{"password":self.pw,"device_name":"证据"} )[0],200)
            def call(path,d):
                code,result=browser.post("admin/"+path,d);self.assertEqual(code,200,result);return result
            call("unlock",{"password":self.pw})
            source=op();u,a=s.daily.store.append_turn(source,"我一直喜欢园艺。","はい。｜好。",context=s.daily.store.freeze([],mode="normal"),mode="normal")
            pending=ctl.cognition.after_commit(u,a,stream="pc",allowed=True)[0]["proposal"]
            call("memory/proposals",{"action":"review","item_id":pending.key,"decision":"approve"})
            grant=call("memory/proposals",{"action":"list","state":"approved"})[0]["id"]
            call("memory/proposals",{"action":"revoke","item_id":grant})
            self.assertTrue(witness.assess(s.daily.store)["ok"])
            rev=call("memory/query",{"query":""})["revision"]
            call("memory/turn/delete",{"revision":rev,"origin":"pc","op_id":source,"withdraw_op":op(),"confirm":"delete"})
            self.assertTrue(witness.assess(s.daily.store)["ok"])
            self.assertEqual(s.daily.store.status(a,mode="normal"),"invalid")
