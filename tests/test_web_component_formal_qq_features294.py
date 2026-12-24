"""QQ active ledger inheritance and actual original fake protocol -- never Tencent."""
from copy import deepcopy
from contextlib import closing
from datetime import datetime,timedelta,timezone
from unittest import TestCase
from unittest.mock import patch
from pathlib import Path
from threading import Thread
from uuid import uuid4
from hashlib import sha256
import json,sqlite3,struct,time,zlib

from amadeus import web_component_formal_qq as q
from amadeus import web_component_formal_qq_features as f
from amadeus import web_component_formal_activation as a
from amadeus import web_component_cold_capture as cold
from amadeus import web_component_qq_peer_checkpoint as peer
from amadeus.web_component_qq_proactive import agenda_body
from amadeus.qq_proactive import QQProactiveOutbox,Policy
from amadeus.qq_media import StickerCatalog,_chunk
from tests import test_web_component_formal_qq285 as b
from tests import test_web_component_cold_capture281 as c
from tests.test_web_component_persistent_qq249 import PCM,SILK

uid=lambda:str(uuid4())
OWNER=b.OWNER


class QQ294(TestCase):
    setUpClass=classmethod(b.QQ285.setUpClass.__func__)
    setUp=b.QQ285.setUp
    sign=b.QQ285.sign
    fence=b.QQ285.fence
    boot=b.QQ285.boot
    serve_peer=b.QQ285.serve_peer
    fixture=b.QQ285.fixture
    mount=b.QQ285.mount
    event=b.QQ285.event

    def prepare(self):
        self.synthetic_qq_action={"voice":True,"sticker_id":"private-test"}
        before=c.Capture281.full
        def seed(cap):
            budget=cap.b.status()
            for i in range(1,14):
                cap.b.debit("prior-old-"+str(i),budget["model"],budget["host"],budget["path"])
            path=cap.q/cold.QQ["proactive"]
            out=QQProactiveOutbox(path,OWNER,policy=Policy(daily_cap=16,quiet_start=None,quiet_end=None,cooldown_seconds=0))
            out.set_enabled(OWNER,True)
            now=int(time.time())
            with out._tx() as db:
                for i in range(15):
                    h=sha256(("old-intent-"+str(i)).encode()).hexdigest()
                    db.execute("INSERT INTO intents VALUES(?,?,?,?,?,'sent',?)",(h,"agenda",h,h,now+86400,now))
            return before(cap)
        with patch.object(c.Capture281,"full",seed):self.fixture()
        q.provision(self.profile,self.grant,self.cl,cold_review=self.review282)
        _,binding=q.validated(self.profile,self.grant)
        self.catalog_dir=self.t/"qq-stickers";self.catalog_dir.mkdir(mode=0o700)
        png=b"\x89PNG\r\n\x1a\n"+_chunk(b"IHDR",struct.pack(">IIBBBBB",1,1,8,6,0,0,0))+_chunk(b"IDAT",zlib.compress(b"\0\x11\x22\x33\xff"))+_chunk(b"IEND",b"")
        (self.catalog_dir/"test.png").write_bytes(png)
        self.catalog=StickerCatalog(self.catalog_dir,{"private-test":"test.png"})
        base={"format":f.FORMAT,"qq_grant":binding,"from_ms":self.payload["from_ms"],"until_ms":self.payload["until_ms"]}
        p=dict(base,scope=f.FEATURES,approval=uid(),voice="F1",stickers=f.catalog_manifest(self.catalog),
                auto_media=True,proactive=True,followup=True)
        self.feature=f.sign_enrolled_owner(self.profile,self.grant,p,self.base/"owner",lambda:self.secret,confirmed_digest=a.digest(p))
        budget=self.c.b.status()
        cp=dict(base,scope=f.CLOUD,approval=uid(),model=budget["model"],host=budget["host"],path=budget["path"],fallback=True)
        self.cloud=f.sign_grant(self.profile,self.grant,cp,self.sign_qq,confirmed_digest=a.digest(cp))
        self.media_ok=True;self.cloud_ok=True;self.online=True;self.voice_calls=[]
        self.today=datetime.now(timezone(timedelta(hours=8))).date().isoformat()

    def attachment(self,lane,**kw):
        def voice(ja,cancel,*,pc_only):
            self.assertTrue(pc_only);self.assertFalse(cancel.is_set());self.voice_calls.append(ja);return PCM
        def provider(host,path,body,event,before_post):
            before_post()
            _,_,obj=self.wire.request("POST","/fixture-cloud",{},json.loads(body))
            return json.dumps(obj,ensure_ascii=False).encode()
        return f.FeatureAttachment(lane,self.feature,still_granted=lambda:self.media_ok,stickers=self.catalog,
            fixture_voice=voice,fixture_encoder=lambda pcm,rate:SILK,pc_online=lambda:self.online,
            cloud_grant=self.cloud,cloud_still_granted=lambda:self.cloud_ok,cloud_provider=provider,**kw)

    def test_real_legacy_cap_same_generation_media_and_followup(self):
        self.prepare()
        x=self.t/"pc-feature-floor";y=self.t/"pc-feature-other";x.mkdir(mode=0o700);y.mkdir(mode=0o700)
        args=dict(gate=self.pc,profile=self.profile,grant=self.grant)
        peer.PCRetention.provision(x/"retained",y/"floor",**args)
        with peer.PCRetention(x/"retained",y/"floor",**args) as retained,self.mount() as lane:
            wit=peer.PCWitness(self.pc,retained)
            srv=wit.listener(self.lanes["pc"][0]);worker=Thread(target=srv.serve_forever,kwargs={"poll_interval":.02},daemon=True);worker.start()
            def close():
                srv.shutdown();srv.server_close();worker.join(4)
            self.addCleanup(close)
            lane.attach_peer(srv.server_port,self.lanes["pc"][1])
            before=retained.report()
            feat=self.attachment(lane);feat.install();self.assertFalse(lane._enabled);self.assertEqual(self.wire.messages(),[])
            self.assertEqual(lane.budget.status()["used"],14)
            lane.enable()
            self.assertTrue(feat.outbox.status(lane.owner)["enabled"])
            with self.cl.admitted():
                lane.run.store.append_agenda(uid(),uid(),agenda_body("合成主动验收",self.today,followup="active"),mode="normal")
            self.assertEqual(feat.tick(),"sent")
            self.assertEqual(len(self.wire.messages()),1)
            with self.cl.admitted():
                lane.run.store.append_agenda(uid(),uid(),agenda_body("合成下一安排",self.today,followup="active"),mode="normal")
            self.assertEqual(feat.tick(),"daily_limit")
            self.assertEqual(feat.outbox.status(lane.owner)["counts"]["sent"],16)
            self.assertEqual(self.event(lane,"ordinary-local","QQ跟进｜兴趣｜合成日程｜"+self.today+"｜继续关注合成项目"),"sent_media")
            self.assertEqual(len(self.calls),1)
            self.assertEqual(len(self.voice_calls),1);self.assertEqual(len(self.wire.uploads()),2)
            replied=self.wire.messages()[1:]
            self.assertEqual([p["msg_seq"] for p in replied],[1,2,3])
            self.assertEqual([p["msg_type"] for p in replied],[0,7,7])
            self.assertEqual([p["msg_id"] for p in replied],["ordinary-local"]*3)
            self.assertIn("private-test",self.calls[-1]["messages"][0]["content"])
            self.assertTrue(any(c.kind=="interest" for c in feat.sources.candidates()))
            self.assertEqual(self.event(lane,"cloud-15","/cloud 合成测试"),"sent")
            self.assertEqual(lane.budget.status()["used"],15)
            self.online=False
            self.assertEqual(self.event(lane,"cloud-16","合成当前文字"),"sent")
            self.assertEqual(lane.budget.status()["used"],16)
            self.assertEqual(len(self.wire.cloud),2);self.assertEqual(len(self.calls),1)
            status=self.event(lane,"cloud-17","/cloud 合成额外请求")
            self.assertNotIn(status,("sent","sent_media"))
            self.assertEqual(len(self.wire.cloud),2);self.assertEqual(lane.budget.status()["used"],16)
            self.assertEqual(len(self.wire.uploads()),2)
            self.assertGreater(retained.report()["sequence"],before["sequence"])
            self.cloud_ok=False;self.online=True
            status=self.event(lane,"cloud-revoked","/cloud 不允许的合成请求")
            self.assertNotIn(status,("sent","sent_media"))
            self.assertEqual(len(self.wire.cloud),2)
            self.media_ok=False
            with self.assertRaises(ValueError):feat.enable()
            self.assertIsNotNone(lane.permission(lane.owner))
            self.assertEqual(feat.tick(),"disabled")
            self.assertEqual(self.event(lane,'media-revoked','ordinary chat after media revoke'),'sent')
            self.assertEqual(len(self.wire.uploads()),2)
        self.assertEqual(q._hashes(self.c.dst["cloud"]/"qq"),self.payload["files_sha256"])

    def test_signature_catalog_scope_and_default_closed(self):
        self.prepare()
        with self.mount() as lane:
            bad=deepcopy(self.feature);bad["payload"]["voice"]="amadeus"
            with self.assertRaises(ValueError):f.verify_grant(self.profile,self.grant,bad)
            bad=deepcopy(self.cloud);bad["payload"]["model"]="qwen3.8-flash"
            with self.assertRaises(ValueError):f.verify_grant(self.profile,self.grant,bad,f.CLOUD)
            self.assertFalse(lane.transport.allow_proactive)
            lane.enable()
            self.assertEqual(self.event(lane,"text-default","普通合成问题"),"sent")
            self.assertEqual(len(self.wire.uploads()),0);self.assertEqual(len(self.wire.cloud),0)
        with self.mount() as lane:
            (self.catalog_dir/"test.png").write_bytes(b"invalid image")
            with self.assertRaises(ValueError):self.attachment(lane)
            self.assertFalse(lane.transport.allow_proactive)


class QQCloudBoundary294(TestCase):
    def test_real_wire_adapter_guard_no_network(self):
        from contextlib import nullcontext
        from tempfile import TemporaryDirectory
        from threading import Event
        from types import SimpleNamespace
        from amadeus.web_component_current_cloud import _request
        import os
        with TemporaryDirectory(prefix="amadeus-qq294-key-fixture-") as td:
            root=Path(td).resolve();key=root/"synthetic-key";raw=b"synthetic-key-not-real"
            key.write_bytes(raw)
            if os.name=="posix":key.chmod(0o600)
            calls=[];checks=[];ok=[True]
            host="llm-fixture294.cn-beijing.maas.aliyuncs.com";path="/compatible-mode/v1/chat/completions";model="qwen-flash"
            lane=SimpleNamespace(_live=True,owner="fixture",guard=nullcontext,permission=lambda x:"allowed" if ok[0] else None)
            scope=SimpleNamespace(lane=lane,c={"model":model,"host":host,"path":path,"credential_file":str(key),
                                  "credential_sha256":sha256(raw).hexdigest()},cloud_allowed=lambda:ok[0])
            provider=f.SignedCurrentProvider(scope)
            class Response:
                status=200
                def getheader(self,k,default=None):return "application/json" if k=="Content-Type" else default
                def read(self,n):return b"{}"
                def __enter__(self):return self
                def __exit__(self,*args):pass
            class Connection:
                def __init__(self,host_,port,*,context,timeout):
                    self.sock=SimpleNamespace(settimeout=lambda _:None)
                    if (host_,port)!=(host,443):raise AssertionError("wrong fixed route")
                def connect(self):pass
                def set_debuglevel(self,n):pass
                def request(self,method,route,*,body,headers):calls.append((method,route,body,headers["Authorization"]))
                def getresponse(self):return Response()
                def close(self):pass
            body=_request(model,host,path,"合成当前轮")
            with patch.object(f,"HTTPSConnection",Connection):
                self.assertEqual(provider(host,path,body,Event(),lambda:checks.append("reserved")),b"{}")
                self.assertEqual(len(calls),1);self.assertEqual(checks,["reserved"])
                self.assertEqual(calls[0][:3],("POST",path,body))
                # Do not post after permission is withdrawn at the independently
                # checked pre-POST budget boundary.
                def revoke():ok[0]=False
                with self.assertRaises(ValueError):provider(host,path,body,Event(),revoke)
                self.assertEqual(len(calls),1)
                ok[0]=True;scope.c["credential_sha256"]="0"*64
                with self.assertRaisesRegex(ValueError,"qq_cloud_key_mismatch"):provider(host,path,body,Event(),lambda:None)
                self.assertEqual(len(calls),1)
                with self.assertRaises(ValueError):provider("wrong.example",path,body,Event(),lambda:None)
                self.assertEqual(len(calls),1)
