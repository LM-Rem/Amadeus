"""Focused #207 safety regressions. All identities/content/models synthetic."""
import time
from base64 import b64encode
from unittest import TestCase
from uuid import uuid4
from tests import test_web_admin_integration191 as fixture
from tests.test_qq_catalog179 import png


class AdminHardening207(TestCase):
    setUp=fixture.Admin191Tests.setUp
    login=fixture.Admin191Tests.login
    unlock=fixture.Admin191Tests.unlock

    def test_unauthorized_requests_cannot_clear_admin_writes(self):
        self.login();self.unlock()
        c=self.client;csrf=c.csrf;c.csrf=""
        self.assertEqual(c.call("/api/logout",{})[0],403)
        self.assertEqual(c.call("/api/live/private/new",{"op_id":str(uuid4()),"text":"fake","confirm_current_text":True})[0],403)
        c.csrf=csrf
        self.assertEqual(c.api("admin/persona",{"action":"save","expectedRev":0,"personaId":"kurisu-v5","instructions":"合成偏好"})["rev"],1)

    def test_revoke_planning_between_evidence_and_main_dispatch(self):
        self.login();self.unlock()
        c=self.client;s=self.server;calls=[]
        class Local:
            def catalog(self):
                return {"online":True,"node_name":"fixture","llm_models":["fixture-local"],"memory_plan_ready":True,
                        "memory_plan_models":["fixture-local"],"tts_voices":[],"asr_models":[]}
            def run_memory_plan(self,model,prompt,cancel):
                calls.append("plan");return {"queries":["合成研究回顾"],"remember":None}
            def run_llm_motion(self,model,*args,**kwargs):
                calls.append("reply");return "そうね。｜知道了。","neutral","none"
        local=Local();s.live_text._local_pc_executor=local;s.local_pc_executor=local
        s.live_settings.update({"llm":{"provider":"pc_local","model":"fixture-local"}})
        c.api("admin/memory/planner",{"action":"set","expectedRev":0,"enabled":True})
        old=s.live_text._admin_memory_prepare
        def revoke(*args):
            got=old(*args)
            self.assertTrue(got.memory_plan_augmented)
            self.admin.planner({"action":"set","expectedRev":1,"enabled":False})
            return got
        s.live_text._admin_memory_prepare=revoke
        text="核对合成研究回顾。"
        turn=c.api("current76/new",{"op_id":str(uuid4()),"text":text,"confirm_current_text":True})["turn"]
        for _ in range(100):
            row=c.api("current76/show",{"turn":turn})
            if row["status"] in ("done","failed","cancelled"):break
            time.sleep(.03)
        self.assertEqual(row["status"],"failed",row)
        self.assertEqual(calls,["plan"])

    def test_revocation_during_model_reply_rejects_commit(self):
        self.login();self.unlock()
        c=self.client;s=self.server;calls=[];owner=self.admin
        class Local:
            def catalog(self):
                return {"online":True,"node_name":"fixture","llm_models":["fixture-local"],"memory_plan_ready":True,
                        "memory_plan_models":["fixture-local"],"tts_voices":[],"asr_models":[]}
            def run_memory_plan(self,model,prompt,cancel):
                calls.append("plan");return {"queries":["合成研究回顾"],"remember":{"category":"interest","quote":"合成测试"}}
            def run_llm_motion(self,model,*args,**kwargs):
                calls.append("reply")
                owner.planner({"action":"set","expectedRev":1,"enabled":False})
                return "そうね。｜知道了。","neutral","none"
        local=Local();s.live_text._local_pc_executor=local;s.local_pc_executor=local
        s.live_settings.update({"llm":{"provider":"pc_local","model":"fixture-local"}})
        before=len(c.api("state")["messages"])
        c.api("admin/memory/planner",{"action":"set","expectedRev":0,"enabled":True})
        turn=c.api("current76/new",{"op_id":str(uuid4()),"text":"合成测试","confirm_current_text":True})["turn"]
        for _ in range(100):
            row=c.api("current76/show",{"turn":turn})
            if row["status"] in ("done","failed","cancelled"):break
            time.sleep(.03)
        self.assertEqual(row["status"],"failed",row)
        self.assertEqual(calls,["plan","reply"])
        self.assertEqual(len(c.api("state")["messages"]),before)

    def test_review_plan_private_and_reports_no_publication(self):
        self.login();self.unlock();c=self.client
        rev=c.api("admin/stickers",{"action":"list"})["revision"]
        draft=c.api("admin/stickers",{"action":"add","revision":rev,"id":"staged_smile","label":"合成",
                                     "mime":"image/png","data":b64encode(png()).decode()})
        review=c.api("admin/stickers",{"action":"prepare","revision":draft["revision"]})
        self.assertEqual(review["status"],"prepared_not_published")
        self.assertEqual(review["plan"]["added"],["staged_smile"])
        checked=c.api("admin/stickers",{"action":"check","revision":draft["revision"],"sha256":review["sha256"]})
        self.assertEqual(checked["status"],"current_not_published")
        self.assertEqual(c.api("admin/stickers",{"action":"list"})["active"],[])
        c.api("admin/stickers",{"action":"describe","revision":draft["revision"],"id":"staged_smile","label":"合成改动"})
        self.assertNotEqual(c.call("/api/admin/stickers",{"action":"check","revision":draft["revision"],"sha256":review["sha256"]})[0],200)
