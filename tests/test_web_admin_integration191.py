"""One real TLS admin mount, synthetic data and providers only."""
from base64 import b64encode,b64decode
from pathlib import Path
import ssl
from tempfile import TemporaryDirectory
from threading import Event
from unittest import TestCase
from uuid import uuid4

from amadeus.web_admin_preview import open_admin_preview
from amadeus.web_admin_stickers import StickerAdmin
from amadeus.qq_catalog_admin import CatalogError,_save
from research.clients.web_host_smoke import Client,make_certificate
from research.clients.web_tls_fixture import _openssl_bin
from tests.test_web_transport import _serve
from tests.test_qq_catalog179 import png,chunk

PW="synthetic-admin-test-password-191"

class Admin191Tests(TestCase):
    def setUp(self):
        self.tmp=Path(self.enterContext(TemporaryDirectory())).resolve()
        try:exe=_openssl_bin()
        except FileNotFoundError as e:self.skipTest(str(e))
        cert,key=make_certificate(exe,self.tmp)
        self.server,self.admin=self.enterContext(open_admin_preview(self.tmp,PW,cert,key))
        self.enterContext(_serve(self.server))
        self.client=Client(self.server.server_port,ssl.create_default_context(cafile=str(cert)))

    def login(self):
        self.client.login(PW,"synthetic admin operator")

    def unlock(self):
        return self.client.api("admin/unlock",{"password":PW})

    def test_hidden_session_csrf_and_sensitive_step_up(self):
        c=self.client
        for path in ("/admin","/admin.css","/admin.js"):
            self.assertEqual(c.call(path)[0],401)
        self.assertEqual(c.call("/api/admin/status",{})[0],401)
        self.assertNotIn(b'href="/admin"',c.call("/")[1])
        self.login()
        page=c.call("/admin")
        self.assertEqual(page[0],200)
        self.assertIn(b"/admin.js",page[1])
        self.assertEqual(c.call("/admin.js")[0],200)
        csrf=c.csrf;c.csrf=""
        self.assertEqual(c.call("/api/admin/status",{})[0],403)
        c.csrf=csrf
        first=c.api("admin/persona",{"action":"get"})
        args={"action":"save","expectedRev":first["rev"],"personaId":"kurisu-v5","instructions":"语气稍微直接。"}
        self.assertEqual(c.call("/api/admin/persona",args)[0],403)
        self.assertEqual(c.call("/api/admin/unlock",{"password":"not the password"})[0],401)
        self.assertTrue(self.unlock()["unlocked"])
        second=c.api("admin/persona",args)
        self.assertEqual(second["rev"],1)
        self.assertIn("语气稍微直接",second["effectivePrompt"])
        self.assertIn("语气稍微直接",self.admin.context_for("合成测试").system_prompt)
        self.assertEqual(c.call("/api/admin/persona",args)[0],409)
        c.api("logout",{})
        self.assertEqual(c.call("/admin")[0],401)
        self.login()
        self.assertEqual(c.call("/api/admin/persona",{**args,"expectedRev":1})[0],403)

    def test_frozen_persona_revision_and_private_suppression(self):
        self.login();self.unlock()
        jobs=self.server.frozen_input_jobs
        def runner(model,prompt,cancel):
            self.assertEqual(jobs.context_for(prompt).persona_revision,0)
            return "こんにちは。｜你好。"
        got=jobs.generate("admin-old","m","hi",Event(),runner)
        self.client.api("admin/persona",{"action":"save","expectedRev":0,"personaId":"kurisu-v5","instructions":"合成风格"})
        with self.assertRaisesRegex(ValueError,"persona_revision_conflict"):
            jobs.take("admin-old","m","hi",got)
        pt=self.client.api("live/private/new",{"op_id":str(uuid4()),"text":"合成私密测试","confirm_current_text":True})
        self.assertIn("turn",pt)
        self.assertEqual(self.client.call("/api/admin/status",{})[0],409)
        self.assertEqual(self.client.call("/api/admin/memory/query",{"query":"红茶"})[0],409)

    def test_opt_in_memory_plan_results_only_after_real_ordinary_commit(self):
        import time
        self.login();self.unlock()
        c=self.client;calls=[];s=self.server
        class Local:
            def catalog(self):
                return {"online":True,"node_name":"synthetic-plan-pc","llm_models":["fixture-local"],
                        "memory_plan_ready":True,"memory_plan_models":["fixture-local"],"tts_voices":[],"asr_models":[]}
            def run_memory_plan(self,model,prompt,cancel):
                calls.append(("plan",prompt))
                return {"queries":["合成研究回顾"],"remember":{"category":"preference","quote":"无糖绿茶"}}
            def run_llm_motion(self,model,messages,cancel,*,image_b64=None):
                calls.append(("reply",messages))
                return "そうね。｜知道了。","neutral","none"
        local=Local()
        s.live_text._local_pc_executor=local;s.local_pc_executor=local
        s.live_settings.update({"llm":{"provider":"pc_local","model":"fixture-local"}})
        self.assertFalse(c.api("admin/memory/planner",{"action":"get"})["enabled"])
        self.assertTrue(c.api("admin/memory/planner",{"action":"set","expectedRev":0,"enabled":True})["enabled"])
        text="我喜欢无糖绿茶，也要准备合成研究回顾。";op=str(uuid4())
        turn=c.api("current76/new",{"op_id":op,"text":text,"confirm_current_text":True})["turn"]
        for _ in range(100):
            status=c.api("current76/show",{"turn":turn})
            if status["status"] in ("done","failed","cancelled"):break
            time.sleep(.03)
        self.assertEqual(status["status"],"done",status)
        self.assertEqual([x[0] for x in calls],["plan","reply"])
        self.assertIn("这些是当前仍有效的普通日程",calls[1][1][0]["content"])
        proposals=c.api("admin/memory/proposals",{"action":"list","state":"pending"})["items"]
        self.assertTrue(any(x["source"]["op_id"]==op and x["quote"]=="无糖绿茶" for x in proposals))
        self.assertFalse(c.api("admin/memory/planner",{"action":"set","expectedRev":1,"enabled":False})["enabled"])

    def test_rag_and_source_approval_are_real_owner_routes(self):
        self.login();c=self.client
        data=c.api("admin/memory/rag",{"queries":["红茶"]})
        self.assertTrue(any("红茶" in h["quote"] for h in data["hits"]))
        pending=c.api("admin/memory/proposals",{"action":"list","state":"pending"})
        self.assertEqual(len(pending["items"]),1)
        ident=pending["items"][0]["id"]
        review={"action":"review","item_id":ident,"decision":"approve"}
        self.assertEqual(c.call("/api/admin/memory/proposals",review)[0],403)
        self.unlock();self.assertEqual(c.api("admin/memory/proposals",review)["state"],"approved")

class Draft191Tests(TestCase):
    def setUp(self):
        root=Path(self.enterContext(TemporaryDirectory())).resolve()
        self.state=root/"state";self.creds=root/"creds"
        self.state.mkdir(mode=0o700);self.creds.mkdir(mode=0o700)
        self.config=self.creds/"qq-config.json"
        _save(self.config,{"version":1,"enabled":True,"owner_openid":"fixture","app_id":"fixture-app",
              "allow_voice":True,"allow_proactive":False,"sticker_map":{}})
        self.admin=StickerAdmin(self.state,self.creds)

    def test_draft_CAS_cleanup_and_no_live_changes(self):
        initial=self.admin.handle({"action":"list"})
        base=self.config.read_bytes()
        extra=chunk(b"tEXt",b"private-metadata\x00secret")
        request={"action":"add","revision":initial["revision"],"id":"smile","label":"合成表情",
                 "mime":"image/png","data":b64encode(png(extra=extra)).decode()}
        added=self.admin.handle(request)
        self.assertTrue(added["pending"]);self.assertEqual(added["active"],[])
        with self.assertRaisesRegex(CatalogError,"conflict"):self.admin.handle(request)
        data=b64decode(self.admin.handle({"action":"preview","id":"smile"})["data"])
        self.assertNotIn(b"private-metadata",data)
        mapped=self.admin.handle({"action":"map","revision":added["revision"],"id":"smile","face":"smile"})
        self.assertEqual(mapped["stickers"][0]["faces"],["smile"])
        with self.assertRaisesRegex(CatalogError,"confirmation|confirm"):
            self.admin.handle({"action":"remove","revision":mapped["revision"],"id":"smile","confirm":"wrong"})
        removed=self.admin.handle({"action":"remove","revision":mapped["revision"],"id":"smile","confirm":"smile"})
        self.assertEqual(removed["stickers"],[])
        self.assertEqual(base,self.config.read_bytes())
        self.assertFalse((self.state/"stickers.json").exists())
        self.assertFalse((self.state/"qq-stickers").exists())

    def test_invalid_upload_and_path_refused(self):
        rev=self.admin.handle({"action":"list"})["revision"]
        for data in ("file:///etc/passwd","not base64!"):
            with self.assertRaises(CatalogError):
                self.admin.handle({"action":"add","revision":rev,"id":"smile","label":"","mime":"image/png","data":data})
        self.assertFalse(self.admin.path.exists())
