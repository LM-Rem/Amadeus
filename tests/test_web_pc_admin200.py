"""Real PC-independent HTTPS owner sessions, private lanes and AMF1 events; every model/state is synthetic."""
from pathlib import Path
import ssl
from tempfile import TemporaryDirectory
from threading import Event
import unittest
from unittest.mock import patch
from uuid import uuid4

from amadeus import web_live_replication as pc, web_pc_admin as admin
from amadeus.web_admin_persona import PersonaAdmin
from research.clients.web_host_smoke import Client, make_certificate, waiting
from research.clients.web_tls_fixture import _openssl_bin
from tests.test_web_transport import _serve

PW="synthetic-pc-admin-local-only"
MODEL=admin._MODEL


class PCAdmin200(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try: exe=_openssl_bin()
        except FileNotFoundError as e:raise unittest.SkipTest(str(e))
        t=TemporaryDirectory();cls.addClassCleanup(t.cleanup)
        cls.cert,cls.key=make_certificate(exe,Path(t.name).resolve())
        cls.tls=ssl.create_default_context(cafile=str(cls.cert))

    def setUp(self):
        self.root=Path(self.enterContext(TemporaryDirectory())).resolve()
        self.s,self.ctl=self.enterContext(admin.open_pc_admin_preview(self.root,PW,self.cert,self.key))
        self.enterContext(_serve(self.s))
        self.client=Client(self.s.server_port,self.tls)

    def login(self,c=None):
        c=c or self.client
        c.login(PW,"PC fixture")
        return c

    def new(self,c,mode,text):
        op=str(uuid4())
        r=c.api("pc-dialogue/start",{"op_id":op,"mode":mode,"model":MODEL,"text":text})
        self.assertEqual(r["status"],"running")
        return {"mode":mode,"op_id":op}

    def wait(self,c,op):
        def poll():
            r=c.api("pc-dialogue/show",op)
            return r if r["status"]!="running" else None
        return waiting(poll,"PC dialogue")

    def persona(self,c,key,rev=0):
        return c.api("admin/persona",{"action":"save","expectedRev":rev,"personaId":"kurisu-v5","instructions":key})

    def test_direct_static_and_post_require_pc_session_origin_and_csrf(self):
        c=self.client
        self.assertEqual(c.call("/admin")[0],401)
        self.assertEqual(c.call("/api/admin/status",{})[0],401)
        self.login()
        self.assertEqual(c.call("/admin")[0],200)
        self.assertNotIn(b'href="/admin"',c.call("/")[1])
        self.assertTrue(c.api("session")["pc_dialogue"])
        orig=c.csrf;c.csrf=None
        self.assertEqual(c.call("/api/admin/status",{})[0],403)
        c.csrf=orig
        self.assertTrue(c.api("admin/status",{})["ready"])
        self.assertEqual(c.call("/api/admin/stickers",{"action":"list"})[0],409)
        self.assertFalse(c.api("admin/memory/planner",{"action":"get"})["enabled"])

    def test_pc_sources_rag_and_proposal_review_use_ordinary_replica_only(self):
        c=self.login()
        r=c.api("admin/memory/query",{"query":"读书"})
        t=r["turns"][0]
        self.assertEqual(t["origin"],"pc")
        original=c.api("admin/memory/source",{"revision":r["revision"],"origin":"pc","op_id":t["op_id"]})
        self.assertEqual(original["original_answer"],"分かった。｜知道了。")
        hits=c.api("admin/memory/rag",{"queries":["读书"]})["hits"]
        self.assertTrue(any("读书" in h["quote"] and h["origin"]=="pc" for h in hits))
        pending=c.api("admin/memory/proposals",{"action":"list","state":"pending"})
        self.assertEqual(len(pending["items"]),1)
        data={"action":"review","item_id":pending["items"][0]["id"],"decision":"approve"}
        self.assertEqual(c.call("/api/admin/memory/proposals",data)[0],403)
        c.api("admin/unlock",{"password":PW})
        self.assertEqual(c.api("admin/memory/proposals",data)["state"],"approved")
        self.assertEqual(c.call("/api/admin/memory/planner",{"action":"set","enabled":True,"expectedRev":0})[0],409)

    def test_any_pc_private_room_blocks_every_admin_and_mode_change_invalidates_unlock(self):
        c=self.login()
        other=self.login(Client(self.s.server_port,self.tls))
        c.api("admin/unlock",{"password":PW})
        badcsrf=other.csrf;other.csrf=None
        self.assertEqual(other.call("/api/pc-dialogue/mode",{"mode":"private"})[0],403)
        other.csrf=badcsrf
        self.persona(c,"before-private")
        other.api("pc-dialogue/mode",{"mode":"private"})
        for path,data in (("/admin",None),("/api/admin/status",{}),("/api/admin/persona",{"action":"get"}),
                          ("/api/admin/memory/query",{"query":""}),("/api/admin/memory/rag",{"queries":["研究"]})):
            self.assertEqual(c.call(path,data)[0],409)
        other.api("pc-dialogue/mode",{"mode":"ordinary"})
        self.assertEqual(c.call("/admin")[0],200)
        self.assertEqual(c.call("/api/admin/persona",{"action":"save","expectedRev":0,"personaId":"kurisu-v5","instructions":"x"})[0],403)

    def test_persona_profile_applies_to_frozen_real_pc_turns_without_private_store_reads(self):
        c=self.login();c.api("admin/unlock",{"password":PW});self.persona(c,"use-local-style")
        seen=[]
        def reply(model,ctx,prompt,cancel):
            seen.append(ctx);return "分かった。｜明白了。","neutral","none"
        self.s.dialogue.backend.reply=reply
        ordinary=self.new(c,"ordinary","普通合成")
        self.assertEqual(self.wait(c,ordinary)["status"],"done")
        self.assertIn("use-local-style",seen[0].system_prompt)
        self.assertEqual(seen[0].persona_revision,1)
        stored=PersonaAdmin(self.root/"pc-admin-synthetic-settings"/"admin-persona.sqlite3").get()
        self.assertEqual((stored["rev"],stored["instructions"]),(1,"use-local-style"))
        c.api("pc-dialogue/mode",{"mode":"private"})
        with patch("amadeus.web_live_context.build_live_context",side_effect=AssertionError("private read ordinary memory")):
            private=self.new(c,"private","仅私密的合成文字")
            self.assertEqual(self.wait(c,private)["status"],"done")
        self.assertTrue(seen[1].private)
        self.assertIn("use-local-style",seen[1].system_prompt)
        self.assertNotIn("合成电脑研究日程",seen[1].system_prompt)
        self.assertNotIn("仅私密",repr(self.s.replica.state()["messages"]))

    def test_profile_edited_mid_generation_never_commits_old_turn(self):
        c=self.login();c.api("admin/unlock",{"password":PW})
        started,finish=Event(),Event()
        def wait_reply(model,ctx,prompt,cancel):
            started.set();finish.wait(5);return "古い答えです。｜这是旧答复。","neutral","none"
        self.s.dialogue.backend.reply=wait_reply
        op=self.new(c,"ordinary","stale PC turn")
        try:
            self.assertTrue(started.wait(3))
            self.persona(c,"different")
        finally:finish.set()
        r=self.wait(c,op)
        self.assertEqual((r["status"],r["error"]),("failed","stale_persona"))
        self.assertNotIn("stale PC turn",repr(self.s.replica.state()["messages"]))

    def test_restart_same_isolated_node_persists_admin_only_never_adopts_another_pc(self):
        root=self.root/"second-synthetic";root.mkdir(mode=0o700)
        with admin.open_pc_admin_preview(root,PW,self.cert,self.key,seed=False) as (s,ctl),_serve(s):
            c=self.login(Client(s.server_port,self.tls))
            c.api("admin/unlock",{"password":PW})
            self.persona(c,"second-pc-only")
        # Opening the original PC node and remounting only its own marked local settings works.
        pcdir=root/"pc-admin-synthetic-replica";settings=root/"pc-admin-synthetic-settings"
        with pc.open_pc(pcdir,PW,self.cert,self.key,frontend="shared",ollama_models=(MODEL,)) as s:
            s.dialogue.backend=admin._SyntheticPC()
            with self.assertRaisesRegex(ValueError,"isolated_pc_admin_required"):
                with admin.mount_pc_admin(s,self.root/"pc-admin-synthetic-settings"):pass
            with patch.object(s,"linked",True),self.assertRaisesRegex(ValueError,"isolated_pc_admin_required"):
                with admin.mount_pc_admin(s,settings):pass
            with admin.mount_pc_admin(s,settings),_serve(s):
                c=self.login(Client(s.server_port,self.tls))
                info=c.api("admin/persona",{"action":"get"})
                self.assertEqual((info["rev"],info["instructions"]),(1,"second-pc-only"))
                # A fresh login after restart does not inherit previous ten-minute unlock.
                self.assertEqual(c.call("/api/admin/persona",{"action":"rollback","expectedRev":1,"targetRev":0})[0],403)
        self.assertEqual(self.login().api("admin/persona",{"action":"get"})["rev"],0)

    def test_normal_open_pc_never_mounts_admin_or_reuses_preview_dir(self):
        with self.assertRaisesRegex(ValueError,"fresh_pc_admin_preview_required"):
            with admin.open_pc_admin_preview(self.root,PW,self.cert,self.key):pass
        other=self.root/"ordinary";pc.init_pc(other)
        with pc.open_pc(other,PW,self.cert,self.key,frontend="shared") as s,_serve(s):
            c=Client(s.server_port,self.tls);self.login(c)
            self.assertEqual(c.call("/admin")[0],404)
            self.assertEqual(c.call("/api/admin/status",{})[0],404)
            with self.assertRaisesRegex(ValueError,"isolated_pc_admin_required"):
                with admin.mount_pc_admin(s,self.root):pass
