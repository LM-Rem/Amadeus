"""AMF1 + real browser protocol on private loopback. No provider DNS, Key, money, or outside network."""
from datetime import date,datetime,timedelta
import io
import json
import os
from pathlib import Path
import shutil
import socket
import ssl
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import zipfile
from uuid import uuid4
from amadeus import web_provider_profile85 as prof,web_provider_service as gate
from amadeus import web_daily_provider85 as daily, web_provider_ledger85 as ledger,web_current_speech as current
from tools import build_daily_service85 as kit,daily_bundle85 as rt
from research.clients.web_host_smoke import Client,make_certificate,waiting
from research.clients.web_daily_speech84_fixture import WORKSPACE,wire_fixture
from research.clients.web_metered_speech89_fixture import wire
from tests.test_web_transport import _serve


def doc(mode,**change):
    return dict(dict(version=2,mode=mode,workspace=WORKSPACE,approvedIPv4="93.184.216.34",capFen=100,
          risk=prof.RISK,credentialScope=prof.KEY_SCOPE,content={prof.STRICT:prof.CURRENT_AUDIO,prof.SOFT:prof.CURRENT_TEXT,
          prof.BOTH:prof.CURRENT_BOTH}[mode],validUntil=datetime.now(prof.ZONE).date().isoformat(),
          ownerApproved=True,openingCostsReconciled=True,exclusiveEgress=True),**change)


class Shape(unittest.TestCase):
    def test_only_reviewed_unexpired_single_ip_and_exact_content(self):
        for mode in prof.MODES:
            p=prof.parse(json.dumps(doc(mode)));e=prof.egress_plan(p)
            self.assertIn(p.address+"/32",e["egress85.conf"]);self.assertIn("hosts: files\n",e["nsswitch85.conf"])
            self.assertEqual(e["hosts85"].splitlines(),["127.0.0.1 localhost",p.address+" "+p.host])
        for extra in (dict(approvedIPv4="0.0.0.0"),dict(approvedIPv4="127.0.0.1"),dict(approvedIPv4="::1"),
                      dict(approvedIPv4="93.184.216.34/24"),dict(ownerApproved=False),dict(credentialScope="shared"),
                      dict(capFen=True),dict(validUntil="1999-01-01"),dict(workspace="ws-a.example.org"),dict(content=prof.CURRENT_AUDIO),
                      dict(exclusiveEgress=False),dict(openingCostsReconciled=False),dict(secret="unwanted")):
            with self.subTest(extra=extra),self.assertRaises(ValueError):prof.parse(json.dumps(doc(prof.SOFT,**extra)))
        with self.assertRaises(ValueError):prof.parse((kit.D/"provider-policy.example.json").read_bytes())
    def test_archive_contains_fixed_acl_only_code_and_reproducible_manifest(self):
        # #85 is a reviewed historical slot, not a build of the evolving worktree.
        # Extending shared provider/voice source must NOT silently re-pin this release.
        frozen=kit.ROOT/"build/daily-service85/bbc07503d64836d6/Amadeus-Daily85-Offline.zip"
        raw=kit.base._read(frozen,kit.base.MAX_ZIP)
        self.assertEqual(kit.base._sha(raw),"bbc07503d64836d60db04c02d8820ef4e70761a12568493e03c7efc0b6574acc")
        h="db72bdbf85ca9a8c1db5b4453fae8f1b1b95ddc554d0023f1b7e3a7d39a6d4c6"
        files,new=kit.additions();pins=kit.source(kit.D/kit.PIN)
        if json.loads(pins)=={n:kit.base._sha(v) for n,v in {**files,**new}.items()}:
            self.assertEqual((raw,h),kit.package());self.assertEqual((raw,h),kit.package())
        else:
            with self.assertRaisesRegex(ValueError,"unreviewed_current_sources"):kit.package()
        with zipfile.ZipFile(io.BytesIO(raw)) as outer:
            self.assertEqual(outer.read(kit.PIN),pins)
            self.assertEqual(kit.base._archive({n:outer.read(n) for n in outer.namelist()}),raw)
            self.assertNotIn("prepare.sh",outer.namelist())
            with zipfile.ZipFile(io.BytesIO(outer.read(rt.BUNDLE))) as inner:
                self.assertEqual(kit.base._sha(outer.read(rt.BUNDLE)),h)
                self.assertEqual(set(inner.namelist()),set(rt.MEMBERS)|{rt.MANIFEST})
                self.assertEqual(inner.read(kit.compat.GATE),kit.originals()[0][kit.compat.GATE])
                self.assertFalse(any(n.startswith("assets/") or n.endswith((".pem",".sqlite3",".moc3")) for n in inner.namelist()))


@unittest.skipUnless(sys.platform.startswith("linux") and os.geteuid()!=0 and shutil.which("openssl"),"nonroot Linux private modes")
class Local(unittest.TestCase):
    def setUp(self):
        self.root=Path(self.enterContext(TemporaryDirectory())).resolve()
        self.s=self.root/"state";self.c=self.root/"creds";self.s.mkdir(mode=0o700);self.c.mkdir(mode=0o700)
        cert,key=make_certificate(shutil.which("openssl"),self.root);self.trust=ssl.create_default_context(cafile=str(cert))
        self.password="synthetic-test-password-85"
        for n,v in (("cert.pem",cert.read_bytes()),("key.pem",key.read_bytes()),("password",self.password.encode())):
            self.cred(n,v)
        self.enterContext(patch("amadeus.web_cost_reservation._today",return_value=date(2026,12,22)))
        lookup=socket.getaddrinfo
        def offline(h,*args,**kw):
            if h!="127.0.0.1":raise AssertionError("fixture_offline")
            return lookup(h,*args,**kw)
        self.enterContext(patch("socket.getaddrinfo",side_effect=offline))
        gate.init(self.s)

    def cred(self,n,v):
        f=self.c/n;f.write_bytes(v);f.chmod(0o400)
    def setup_profile(self,mode):
        d=doc(mode);self.cred("provider-policy.json",json.dumps(d).encode());self.cred("dashscope.key",b"synthetic-not-a-secret-85")
        p=prof.parse(json.dumps(d))
        if mode==prof.STRICT:ledger.create(self.s,p,opening_fen=0)
        else:ledger.create(self.s,p,opening_nano=0,previous_text=0,previous_tts=0)
        with self.assertRaises(ValueError):ledger.create(self.s,p,opening_fen=0)
        with self.assertRaises(ValueError):daily.status(self.s,self.c) # ordinary resolver was NOT service-pinned
        self.enterContext(patch.object(prof,"verify_resolver",return_value=None)) # synthetic wire from here
        return daily._open_ledger(self.s,p)
    def start(self):
        server=self.enterContext(daily.open_service(self.s,self.c,port=0));self.enterContext(_serve(server))
        c=Client(server.server_port,self.trust);self.assertEqual(c.call("/current76")[0],401)
        c.login(self.password,"fixture 85");self.assertIn(b"current76-open",c.call("/")[1])
        waiting(lambda:server.compute.hub.catalog(),"offline catalog")
        return c
    def turn(self,c):
        t=c.api("current76/new",{"op_id":str(uuid4()),"text":"Paper test","confirm_current_text":True})["turn"]
        def shown():
            a=c.api("current76/show",{"turn":t})
            if a["status"] not in ("queued","running","done"):raise AssertionError("generation: "+a["status"])
            return a if a["status"]=="done" else None
        return t,waiting(shown,"no current turn")
    def fake(self,h,path,body,token,guard):
        self.assertEqual(h,WORKSPACE+".cn-beijing.maas.aliyuncs.com")
        self.assertEqual(path,"/compatible-mode/v1/chat/completions")
        messages=json.loads(body)["messages"];self.assertEqual((len(messages),messages[-1]["content"]),(2,"Paper test"))
        return json.dumps({"model":"qwen-flash","usage":{"prompt_tokens":42,"completion_tokens":8,"total_tokens":50},"choices":[
             {"finish_reason":"stop","message":{"role":"assistant","content":json.dumps({"ja":"紙を見ます。","zh":"我看看纸。"},ensure_ascii=False)}}]}).encode()
    def test_mock_no_fee_store(self):
        self.assertEqual(daily.status(self.s,self.c)["profile"],"mock");c=self.start();t,r=self.turn(c)
        self.assertEqual(r["mode"],"mock");self.assertFalse((self.s/daily.SOFT_DB).exists())
        self.assertTrue(c.api("current76/speak",{"turn":t,"index":0,"consent":current.CONSENT}).startswith(b"RIFF"))
    def test_strict_opt_in_after_confirm(self):
        money=self.setup_profile(prof.STRICT)
        seen=self.enterContext(wire_fixture(money));c=self.start();t,r=self.turn(c)
        i=next(i for i,a in enumerate(r["parts"]) if a["reserveFen"])
        c.api("current76/speak",{"turn":t,"index":i,"consent":current.CONSENT},status=403)
        q=dict(turn=t,index=i,consent=current.PAID_CONSENT,reserveFen=r["parts"][i]["reserveFen"])
        self.assertTrue(c.api("current76/speak",q).startswith(b"RIFF"));c.api("current76/speak",q,status=409)
        self.assertEqual(len(seen),1)
    def test_soft_text_only_or_shared_soft_voice(self):
        # Combined is the same server, AMF1, pending balance and authenticated turn, not parallel demos.
        from amadeus.web_metered_speech import SEGMENT_CONSENT
        money=self.setup_profile(prof.BOTH);seen=self.enterContext(wire(money))
        text=self.enterContext(patch("amadeus.web_cloud_text._https_post",side_effect=self.fake))
        c=self.start();self.assertIn(b"budget85-note",c.call("/provider73")[1])
        self.assertIn(b"budget85-note",c.call("/current76")[1]);t,r=self.turn(c)
        self.assertEqual((text.call_count,money.status()["meteredInputTokens"],r["mode"]),(1,42,"beijing-soft"))
        i=next(i for i,a in enumerate(r["parts"]) if a["estimateNano"])
        q=dict(turn=t,index=i,consent=SEGMENT_CONSENT,planYuan=1,estimateNano=r["parts"][i]["estimateNano"])
        c.api("current76/speak",{**q,"estimateNano":0},status=403);self.assertEqual(len(seen),0)
        self.assertTrue(c.api("current76/speak",q).startswith(b"RIFF"));c.api("current76/speak",q,status=409)
        self.assertEqual((len(seen),money.status()["ttsAttempts"],money.status()["unresolved"]),(1,1,0))
    def test_soft_text_without_voice_and_invalid_receipt_latches(self):
        money=self.setup_profile(prof.SOFT);text=self.enterContext(patch("amadeus.web_cloud_text._https_post",side_effect=self.fake))
        c=self.start();t,r=self.turn(c);self.assertEqual(r["mode"],"mock")
        def invalid(*a,**k):
            obj=json.loads(self.fake(*a,**k));del obj["usage"];return json.dumps(obj).encode()
        text.side_effect=invalid
        with self.assertRaises(AssertionError):self.turn(c)
        self.assertEqual((money.status()["unresolved"],text.call_count),(1,2))
