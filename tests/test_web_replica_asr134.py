"""Independent PC real loopback TLS; all audio synthetic, ASR injected, no hardware or real models."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from http.client import HTTPSConnection
import json
from pathlib import Path
import ssl
import tempfile
from threading import Event
import unittest
from unittest.mock import patch
from uuid import uuid4

from amadeus import web_live_replication as pc, web_replica_asr as asr
from research.clients.web_host_smoke import Client, make_certificate
from research.clients.web_tls_fixture import _openssl_bin
from tests.test_web_transport import _serve


class PCASR134TLS(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        ctx=tempfile.TemporaryDirectory(prefix="amadeus-asr134-certs-")
        cls.addClassCleanup(ctx.cleanup)
        cls.cert,cls.key=make_certificate(_openssl_bin(),Path(ctx.name))
        cls.tls=ssl.create_default_context(cafile=str(cls.cert))

    def open(self,enabled=True):
        base=Path(self.enterContext(tempfile.TemporaryDirectory(prefix="amadeus-asr134-"))).resolve()
        root=base/"pc";pc.init_pc(root)
        self.s=self.enterContext(pc.open_pc(root,"synthetic-pc-password-134",self.cert,self.key,
                  ollama_models=("fixture-model",),local_asr=enabled,resource_root=base if enabled else None))
        self.enterContext(_serve(self.s))
        self.a=Client(self.s.server_port,self.tls);self.b=Client(self.s.server_port,self.tls)
        sa=self.a.login("synthetic-pc-password-134","Fixture A");self.b.login("synthetic-pc-password-134","Fixture B")
        self.assertEqual(sa.get("pc_asr",False),enabled)
        self.pcm=b"\x01\x02"*8000
        return root

    def reserve(self,mode="ordinary",client=None):
        capture=str(uuid4());c=client or self.a
        return c.api("pc-dialogue/asr/reserve",{"capture":capture,"mode":mode,"consent":asr.CONSENT})
    def upload(self,offer,*,client=None,data=None,headers=None):
        c=client or self.a;body=self.pcm if data is None else data
        h={"Cookie":c.cookie,"Origin":c.origin,"X-CSRF-Token":c.csrf,"Content-Type":"application/octet-stream",
           "X-Amadeus-Capture":offer["capture"],"X-Amadeus-ASR-Ticket":offer["ticket"],"X-Amadeus-Mode":offer["mode"]}
        if headers:h.update(headers)
        with closing(HTTPSConnection("127.0.0.1",c.port,context=self.tls,timeout=4)) as conn:
            conn.request("POST",asr.PREFIX+"transcribe",body,h)
            with conn.getresponse() as r:return r.status,r.read()
    def raw(self,offer,**kwargs):
        s,b=self.upload(offer,**kwargs);return s,json.loads(b)
    def test_default_off_no_receiver_or_component(self):
        self.open(False);self.assertIsNone(self.s.media)
        self.assertEqual(self.a.call("/asr134.js")[0],404)
        self.assertEqual(self.a.call(asr.PREFIX+"reserve",{})[0],404)
    def test_single_draft_no_db_write_no_model_without_review(self):
        self.open();before=self.a.api("state");p=self.reserve()
        with patch.object(self.s.media,"run_asr",return_value="合成可编辑草稿") as run:
            self.assertFalse(run.called);st,data=self.raw(p);self.assertEqual(st,200)
            self.assertEqual(data,{"capture":p["capture"],"mode":"ordinary","draft":"合成可编辑草稿"})
            self.assertEqual(run.call_args.args[:2],(self.pcm,"auto"))
            self.assertEqual(self.raw(p)[0],409);self.assertEqual(run.call_count,1)
        self.assertEqual(self.a.api("state"),before);self.assertFalse(self.s.pc_asr.permits)
    def test_consent_lane_owner_headers_and_size(self):
        self.open();self.assertEqual(self.a.call(asr.PREFIX+"reserve",{"capture":str(uuid4()),"mode":"ordinary","consent":"none"})[0],409)
        p=self.reserve()
        with patch.object(self.s.media,"run_asr",return_value="草稿") as run:
            self.assertEqual(self.raw(p,client=self.b)[0],409)
            self.assertEqual(self.raw(p,headers={"X-Amadeus-Mode":"private"})[0],409)
            self.assertEqual(self.raw(p,headers={"X-CSRF-Token":"missing"})[0],403)
            self.assertEqual(self.raw(p,data=b"123")[0],400)
            self.assertEqual(self.raw(p,headers={"Content-Type":"audio/wav"})[0],415)
            self.assertFalse(run.called);self.assertEqual(self.raw(p)[0],200)
    def test_expire_and_private_restart_not_reusable(self):
        self.open();now=[0.];self.s.pc_asr.clock=lambda:now[0]
        p=self.reserve();now[0]=28.
        with patch.object(self.s.media,"run_asr",return_value="私密草稿") as run:
            self.assertEqual(self.raw(p)[0],409);self.assertFalse(run.called)
            self.a.api("pc-dialogue/mode",{"mode":"private"});p=self.reserve("private")
            self.assertEqual(self.raw(p)[1]["draft"],"私密草稿")
            p=self.reserve("private");self.a.api("pc-dialogue/mode",{"mode":"ordinary"})
            self.a.api("pc-dialogue/mode",{"mode":"private"});self.assertEqual(self.raw(p)[0],409)
            self.a.api("pc-dialogue/mode",{"mode":"ordinary"});self.assertNotIn("私密草稿",str(self.a.api("state")))
    def delayed(self,kind):
        self.open();p=self.reserve();began,finish=Event(),Event()
        def decoder(pcm,lang,cancel):
            began.set();finish.wait(3);return "不应送达的迟到结果"
        with patch.object(self.s.media,"run_asr",side_effect=decoder),ThreadPoolExecutor(max_workers=1) as pool:
            waiting=pool.submit(self.upload,p)
            try:
                self.assertTrue(began.wait(2))
                if kind=="cancel":
                    self.a.api("pc-dialogue/asr/cancel",p)
                elif kind=="mode":
                    self.a.api("pc-dialogue/mode",{"mode":"private"});self.a.api("pc-dialogue/mode",{"mode":"ordinary"})
                else:self.a.api("logout",{})
                finish.set();st,raw=waiting.result(timeout=4)
                self.assertIn(st,(401,409));self.assertNotIn("迟到结果".encode(),raw)
            finally:finish.set()
        self.assertFalse(self.s.pc_asr.permits)
    def test_cancel_during_local_decode(self):self.delayed("cancel")
    def test_mode_cycle_during_local_decode(self):self.delayed("mode")
    def test_logout_during_local_decode(self):self.delayed("logout")
    def test_missing_local_model_fails_without_fallback(self):
        self.open();p=self.reserve()
        # Only a definitely empty temporary resource root, no model or dependency load.
        st,data=self.raw(p);self.assertEqual(st,503);self.assertIn("local_asr_unavailable",str(data))
        self.assertFalse(self.s.pc_asr.permits)

if __name__=="__main__":unittest.main()

