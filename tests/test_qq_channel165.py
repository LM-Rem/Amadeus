"""Composition tests against real daily core with synthetic transports only."""
from datetime import datetime, timezone, date
from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase, mock
import tempfile
import sqlite3
from contextlib import closing
from uuid import uuid4

from amadeus import qq_channel_service as service, qq_channel as channel_mod, qq_media as media
from amadeus import qq_proactive as proactive, web_daily_live as live, web_live_context as context
from amadeus import web_live_preview as preview, web_live_providers as providers, web_provider_service as gate
from tests import test_qq_core167 as core_fixture, test_qq_transport166 as transport_fixture, test_qq_media168 as media_fixture

OWNER="synthetic-owner-165"


class Channel165(TestCase):
    def setUp(self):
        self.temp=Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.state=self.temp/"channel";self.state.mkdir(mode=0o700)
        self.pair=gate._Pair(self.temp/"business.db","cloud")
        self.addCleanup(self.pair.stop)
        policy=live.LivePolicy("soft-text-tts","llm-preview00","127.0.0.1",1,date(2099,1,1))
        meta=context.TurnMetaStore()
        self.forbidden=mock.Mock(side_effect=AssertionError("external provider forbidden"))
        llm=live._LiveText(policy,preview._SYNTH_KEY,transport=self.forbidden,meta_store=meta,context_provider=lambda p:context.build_live_context(self.pair,p))
        settings=providers.LiveSettingsStore(self.temp/"settings.json")
        settings.update({"llm":{"provider":"pc_local","model":"synthetic-pc165"},"tts":{"provider":"pc_local","voice":"F1"}})
        self.local=core_fixture.Local();llm._settings_store=settings;llm._local_pc_executor=self.local
        self.speech=mock.Mock(); self.speech.synthesize.return_value=media_fixture.wavebytes(b"\0\0"*4800,24000)
        self.server=SimpleNamespace(replica=self.pair,store=self.pair.store,live_policy=policy,live_meta=meta,live_text=llm,frozen_input_jobs=llm.input_jobs,current76=SimpleNamespace(speech=self.speech))
        self.now=datetime.fromisoformat("2026-12-23T17:00:00+08:00").timestamp()
        self.wire=transport_fixture.Wire()
        service.initialize_owner(self.state,OWNER)

    def open(self,**kw):
        return service.build_channel(self.server,self.state,enabled=True,owner_id=OWNER,app_id="synthetic-app",secret_source=lambda:"fake-secret",request=self.wire.request,clock=lambda:self.now,**kw)[0]

    def inbound(self,c,id="m1",text="QQ 合成问答",owner=OWNER):
        event=transport_fixture.incoming(id,owner=owner,text=text)
        event["d"]["timestamp"]=datetime.fromtimestamp(self.now,timezone.utc).isoformat()
        return c.transport.accept(event)

    def posts(self):
        return [(path,body) for method,path,headers,body in self.wire.calls if path.endswith("/messages") or path.endswith("/files")]

    def test_pairing_code_one_owner_read_only(self):
        challenge=service.PairingChallenge(clock=lambda:self.now)
        t=service.PairingTransport(challenge,app_id="synthetic",secret_source=lambda:"fake",request=self.wire.request)
        wrong=transport_fixture.incoming(owner="someone",text="not code")
        self.assertIsNone(t.accept(wrong))
        correct=transport_fixture.incoming(owner=OWNER,text=challenge.code)
        group=dict(correct,t="GROUP_AT_MESSAGE_CREATE")
        self.assertIsNone(t.accept(group))
        got=t.accept(correct);self.assertEqual(got.sender_id,OWNER);self.assertEqual(got.text,"")
        self.assertIsNone(t.accept(correct));self.assertFalse(t.send(OWNER,content="hi").ok);self.assertEqual(self.wire.calls,[])

    def test_actual_core_text_voice_sticker_and_durable_replay(self):
        self.pair.state("chat",{"op_id":str(uuid4()),"text":"Web先前记忆"})
        root=self.temp/"qq-stickers";root.mkdir();(root/"smile.png").write_bytes(media_fixture.png())
        catalog=media.StickerCatalog(root,{"smile":"smile.png"})
        c=self.open(allow_voice=True,stickers=catalog,face_to_sticker={"smile":"smile"},silk_encoder=lambda pcm,rate:media_fixture.FIXTURE)
        self.assertIsNone(self.inbound(c,id="wrong",owner="stranger"))
        self.assertEqual(c.on_message(self.inbound(c,text="/voice QQ合成请求")),"accepted")
        # Receiver can restart before worker claim, queued text is durable.
        c=self.open(allow_voice=True,stickers=catalog,face_to_sticker={"smile":"smile"},silk_encoder=lambda pcm,rate:media_fixture.FIXTURE)
        self.assertEqual(c.process_once(),"sent")
        self.assertEqual(c.inbox.counts(),{"done":1})
        posts=self.posts();self.assertEqual([x[1].get("msg_type") for x in posts if x[0].endswith("/messages")],[0,7,7])
        self.assertEqual([x[1]["file_type"] for x in posts if x[0].endswith("/files")],[3,1])
        self.assertTrue(all(OWNER in path for path,body in posts))
        self.assertEqual(self.speech.synthesize.call_args.kwargs,{"pc_only":True})
        self.assertIn("Web先前记忆",repr(self.local.calls[0][1]))
        self.assertIn("QQ合成请求",repr(self.pair.state()["messages"]))
        self.assertNotIn("/voice",repr(self.pair.state()["messages"]))
        self.assertEqual(c.on_message(self.inbound(c,text="改写")),"duplicate")
        self.assertEqual(c.process_once(),"empty");self.assertEqual(len(self.local.calls),1)
        with closing(sqlite3.connect(c.inbox.path)) as db:
            self.assertEqual(db.execute("SELECT text,message_id,sender,timestamp FROM inbox").fetchall(),[(None,None,None,None)])
        self.forbidden.assert_not_called()

    def test_unknown_delivery_and_claim_never_replayed(self):
        c=self.open();self.wire.replies[f"/v2/users/{OWNER}/messages"]=TimeoutError()
        self.assertEqual(c.on_message(self.inbound(c)),"accepted")
        self.assertEqual(c.process_once(),"text_unknown")
        self.assertEqual(c.inbox.counts(),{"uncertain":1})
        c=self.open();self.assertEqual(c.on_message(self.inbound(c)),"duplicate")
        self.assertEqual(c.on_message(self.inbound(c,"m2")),"accepted")
        self.assertIsNotNone(c.inbox.claim()) # process dies between claim and generation
        c=self.open();self.assertEqual(c.process_once(),"empty")
        self.assertEqual(c.on_message(self.inbound(c,"m2")),"duplicate")
        self.assertEqual(len(self.local.calls),1);self.assertEqual(len(self.posts()),1)

    def test_stale_and_paid_path_fail_closed(self):
        c=self.open()
        item=self.inbound(c)
        self.now+=250;self.assertEqual(c.on_message(item),"stale")
        self.server.live_text._settings_store.update({"llm":{"provider":"server_default"}})
        self.assertEqual(c.on_message(self.inbound(c,"m2")),"accepted")
        self.assertEqual(c.process_once(),"not_replied")
        self.assertEqual(len(self.posts()),1);self.assertIn("本次没有调用云端模型",self.posts()[0][1]["content"]);self.forbidden.assert_not_called()
        with self.assertRaisesRegex(channel_mod.ChannelError,"already_bound"):
            service.initialize_owner(self.state,OWNER)

    def test_proactive_explicit_gate_and_real_receipt(self):
        c=self.open(allow_proactive=True)
        candidate=proactive.Candidate("agenda","synthetic-id","r1",int(self.now)+5000,"合成日程提醒")
        self.assertEqual(c.proactive.offer(OWNER,candidate),"disabled")
        c.proactive.set_enabled(OWNER,True)
        self.assertEqual(c.proactive.offer(OWNER,candidate),"queued")
        self.assertEqual(c.dispatch_proactive(resolve=lambda k,s:candidate,permitted=lambda o:False),"unconfirmed_permission")
        self.assertFalse(self.posts())
        self.assertEqual(c.dispatch_proactive(resolve=lambda k,s:candidate,permitted=lambda o:True),"sent")
        self.assertNotIn("msg_id",self.posts()[0][1]);self.assertEqual(len(self.posts()),1)
        self.assertNotEqual(c.dispatch_proactive(resolve=lambda k,s:candidate,permitted=lambda o:True),"sent")

    def test_mount_default_off_and_config_requires_live_approval(self):
        from amadeus.qq_runtime import mount_qq
        import json, os
        creds=self.temp/"creds";creds.mkdir(mode=0o700)
        with mount_qq(self.server,self.state,creds) as status:self.assertEqual(status["status"],"not_configured")
        path=creds/"qq-config.json"
        cfg={"version":1,"owner_openid":OWNER,"app_id":"synthetic-app","enabled":False,"allow_voice":False,"allow_proactive":False,"sticker_map":{}}
        path.write_text(json.dumps(cfg),encoding="utf-8");os.chmod(path,0o600)
        with mount_qq(self.server,self.state,creds) as status:self.assertEqual(status["status"],"disabled")
        cfg["enabled"]=True;path.write_text(json.dumps(cfg),encoding="utf-8")
        with mount_qq(self.server,self.state,creds) as status:self.assertEqual(status["status"],"live_not_approved")
        self.assertEqual(self.wire.calls,[])

    def test_revocation_prevents_queued_or_late_send(self):
        c=self.open();c.grant=lambda:True
        self.assertEqual(c.on_message(self.inbound(c)),"accepted")
        c.grant=lambda:False
        self.assertEqual(c.process_once(),"disabled");self.assertFalse(self.local.calls)
        c.grant=lambda:True
        self.local.run=lambda:setattr(c,"grant",lambda:False)
        self.assertEqual(c.process_once(),"disabled_after_generation")
        self.assertFalse(self.posts());self.assertEqual(len(self.local.calls),1)

    def test_cloud_command_requires_explicit_finite_grant(self):
        from amadeus.qq_core import QQConversation
        self.server.live_text._settings_store.update({"llm":{"provider":"server_default"}})
        c=self.open(allow_cloud=True)
        self.assertEqual(c.on_message(self.inbound(c,"m1","/cloud 合成云测试")),"accepted")
        self.assertEqual(c.process_once(),"not_replied");self.forbidden.assert_not_called()
        QQConversation.authorize_cloud(self.state/"qq_dialogue.sqlite3",owner_id=OWNER,workspace="llm-preview00",model="qwen-flash",max_calls=1,allow_ordinary_context=True)
        wire=mock.Mock(wraps=preview._make_synthetic_text_transport("qwen-flash"));self.server.live_text._post=wire
        self.assertEqual(c.on_message(self.inbound(c,"m2","普通文字无前缀")),"accepted")
        self.assertEqual(c.process_once(),"not_replied");wire.assert_not_called()
        self.assertEqual(c.on_message(self.inbound(c,"m3","/cloud 合成云测试")),"accepted")
        self.assertEqual(c.process_once(),"sent");wire.assert_called_once()
        self.assertEqual(c.on_message(self.inbound(c,"m4","/cloud 第二次请求")),"accepted")
        self.assertEqual(c.process_once(),"not_replied");wire.assert_called_once()
        self.assertIn("次数已用完",self.posts()[-1][1]["content"])
        self.assertIn("合成云测试",repr(self.pair.state()["messages"]))
        self.assertNotIn("/cloud",repr(self.pair.state()["messages"]))

    def test_operator_control_is_offline_and_does_not_rebind(self):
        import json,os,io
        from contextlib import redirect_stdout
        from tools.qq_control165 import main
        creds=self.temp/"controls";creds.mkdir(mode=0o700)
        path=creds/"qq-config.json"
        cfg={"version":1,"owner_openid":OWNER,"app_id":"synthetic-app","enabled":False,"allow_voice":False,"allow_proactive":False,"sticker_map":{},"allow_cloud":False}
        path.write_text(json.dumps(cfg),encoding="utf-8");os.chmod(path,0o600)
        def control(action,*args):
            out=io.StringIO()
            with redirect_stdout(out):main(["--state",str(self.state),"--credentials",str(creds),action,*args])
            return json.loads(out.getvalue())
        self.assertFalse(control("status")["enabled"])
        self.assertTrue(control("enable")["enabled"])
        self.assertTrue(control("voice-on")["voice"])
        self.assertTrue(control("proactive-on")["proactive"]["enabled"])
        self.assertFalse(control("proactive-off")["proactive"]["enabled"])
        r=control("cloud-authorize","--workspace","llm-preview00","--model","qwen-flash","--calls","1","--confirm-ordinary-context")
        self.assertEqual(r["cloudQuota"],{"cap":1,"used":0,"authorized":True})
        self.assertFalse(control("cloud-revoke")["cloudQuota"]["authorized"])
        self.assertFalse(control("disable")["enabled"])
        self.assertEqual(self.wire.calls,[])

    def test_private_presence_is_body_free(self):
        manager=context.PrivateTurnManager(mock.Mock())
        self.assertFalse(manager.private_present())
        manager._histories["synthetic-session"]=[("private secret","private answer")]
        self.assertIs(manager.private_present(),True)
        manager.drop_session("synthetic-session")
        self.assertFalse(manager.private_present())
