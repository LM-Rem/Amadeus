"""The actual signed #282 browser, disposable identities, empty local data; no provider/asset."""
from contextlib import ExitStack,closing,contextmanager
from copy import deepcopy
from hashlib import sha256
from http.client import HTTPSConnection
from pathlib import Path,PurePosixPath,PureWindowsPath
from types import SimpleNamespace as NS
from unittest import TestCase,mock
import json,os,tempfile

from amadeus import web_component_formal_dual as dual,web_component_operator_host as op
from amadeus import web_component_formal_media309 as media
from amadeus.web_component_daily import Handler
from amadeus.web_component_avatar import ComponentAvatar,CONSENT,FIXTURE
from amadeus.web_component_operator_entry import internal_browser,Unavailable
from amadeus.web_memory_component_index import ComponentMemoryIndex
from amadeus.web_component_speech import ComponentPresentedLoopbackModel
from amadeus.web_voice import _wav
from research.clients.web_amf2_runtime213 import Browser
from tests import test_web_component_formal_dual280 as support
from tests.test_web_component_daily_compute241 import MODEL,fake_ollama

def config(h,node,role,*,full=False,cloud_asr=False,perception=False):
    t=PurePosixPath("/tmp/amadeus-fixture309") if node=="cloud" and os.name=="nt" else PureWindowsPath("C:/fixture309") if node=="pc" and os.name!="nt" else h.t;tag=lambda x:str(t/x)
    d=dict(format=op.FORMAT,purpose="formal-plan",pair=h.pair,epoch=h.epoch,node=node,
           platform="windows" if node=="pc" else "linux",fixture_root=None,witness_mode="dual-node-mutual",
           target=dict(state=tag("state"),floor=tag("floor/db"),witness=tag("outside/db"),browser_cert=tag("crt"),browser_key=tag("key"),browser_port=19443),
           sync=dict(receipt=tag("native-receipt/db"),ca=tag("sync-ca"),cert=tag("sync-crt"),key=tag("sync-key"),local_pin="a"*64,peer_pin="b"*64,
                     port=19450,poll_seconds=5 if node=="pc" else None),
           legacy={k:tag("legacy" if k=="directory" else "old-"+k) for k in ("directory","business","sync","cold_business","cold_sync","freeze")},
           qq=None if node=="pc" else dict(policy="preserve-held-no-send",files={k:tag("q"+k) for k in op.QQ_FIELDS},cold={k:tag("coldq"+k) for k in op.QQ_FIELDS}),
           release=dict(artifact=tag("bundle.zip"),sha256="c"*64),selection=dict(policy="all_eligible",classification_sha256="d"*64,selection_sha256="e"*64,manifest=tag("selected")),
           activation={k:tag(k) for k in ("record","cold_backup_manifest","peer_readiness","old_writer_proof")})
    d["capabilities"]=dict(llm=dict(kind="pc-local",model=MODEL) if full else dict(kind="disabled",model=None),
        speech=dict(kind="pc-local-voice",voice="F1") if full else dict(kind="disabled",voice=None),
        asr=dict(kind="disabled",model=None),vision=dict(kind="disabled"),avatar=dict(kind="local-pinned",path=str(role),sha256=sha256(role.read_bytes()).hexdigest()) if role else dict(kind="disabled",path=None,sha256=None),
        memory=dict.fromkeys(("planner","summary","token_meter","semantic"),False))
    if perception:
        from tests.test_web_component_perception246 import MODEL as VMODEL
        d["capabilities"].update(llm=dict(kind="pc-local",model=VMODEL),vision=dict(kind="pc-local-vision"),asr=dict(kind="pc-local-sensevoice",model="sensevoice-int8"))
    if cloud_asr:d["capabilities"]["asr"]=dict(kind="pc-bridge-sensevoice",model="sensevoice-int8")
    return op.parse_config(d)

def synthetic_pack():
    pins={"model":{},"runtime":{}};raw=bytearray(b"AMR86V1!"+bytes((33,0,0,0)))
    for group,length in (("model",30),("runtime",3)):
        for i in range(length):
            data=f"synthetic-only-{group}-{i}".encode()
            pins[group][f"{i:02d}"]=sha256(data).hexdigest()
            raw.extend(len(data).to_bytes(4,"little")+data)
    return bytes(raw),pins

@contextmanager
def setup(h,pw,*,empty_stage=False,full=False,perception=False):
    node="pc" if os.name=="nt" or perception else "cloud";peer="cloud" if node=="pc" else "pc"
    # The desktop sandbox TEMP ancestry has deliberately shared application ACLs.
    # Use a fresh, disposable owner-only directory under LOCALAPPDATA for the real
    # Windows DACL test. No existing Amadeus asset or real data is opened.
    base_dir=Path.home()/"AppData"/"Local" if os.name=="nt" else h.t
    folder=Path(h.enterContext(tempfile.TemporaryDirectory(prefix="amadeus-test309-role-",dir=base_dir))).resolve();p=folder/"private.av86"
    data,pins=synthetic_pack();p.write_bytes(FIXTURE if empty_stage else data);p.chmod(0o600)
    cfg=config(h,node,None if perception else p,full=full,perception=perception)
    h.g["config_sha256"][node]=cfg.digest
    h.grant=h.sign("boot-grant",h.g);h.profile=dual.FormalDualProfile(h.anchor,h.en,h.grant,h.crypto)
    g=h.boot(node);h.boot(peer);opposite=h.serve(peer);g.reconcile(opposite.server_port,h.lanes[peer][1])
    cert=h.lanes[node][0];srv_cfg=NS(port=0,cert=cert["cert"],key=cert["key"])
    with ExitStack() as stack:
        idx=ComponentMemoryIndex.initialize(h.t/"s5-index.db",g.store);stack.callback(idx.close)
        stack.enter_context(mock.patch("amadeus.web_component_avatar._pins",return_value=pins))
        if full:
            stack.enter_context(fake_ollama());model=ComponentPresentedLoopbackModel(MODEL)
            stack.enter_context(mock.patch("amadeus.web_voice.F1VoiceBackend.available",return_value=True))
            stack.enter_context(mock.patch("amadeus.web_voice.F1VoiceBackend.synthesize",return_value=_wav(16000,b"\0\0"*32000)))
        elif perception:
            from tests.test_web_component_perception246 import fake_vision,MODEL as VMODEL,LocalFixture
            stack.enter_context(fake_vision());model=ComponentPresentedLoopbackModel(VMODEL)
            stack.enter_context(mock.patch.object(media,"LocalPCExecutor",LocalFixture))
            stack.enter_context(mock.patch("amadeus.web_component_perception.find_spec",return_value=object()))
        else:model=Unavailable()
        if empty_stage:  # diagnostic frame is injected ONLY by this test, never an operator setting
            stack.enter_context(mock.patch.object(media,"_role",side_effect=lambda path,pin:ComponentAvatar(path,pin,fixture=True)))
        factory=lambda picked:internal_browser(srv_cfg,pw,g.store,idx,h.witness[node],g,model,allow_text=full or perception,optional_media_config=picked)
        yield cfg,factory,g,p,cert

def get(b,path,headers=None):
    with closing(HTTPSConnection("127.0.0.1",b.server.server_port,context=b.ssl,timeout=10)) as c:
        c.request("GET",path,headers={**b.headers,**(headers or {})});r=c.getresponse()
        return r.status,dict(r.getheaders()),r.read()

class Formal309(TestCase):
    @classmethod
    def setUpClass(cls):
        support.FormalDual280.setUpClass();cls.addClassCleanup(support.FormalDual280.doClassCleanups)
    def setUp(self):
        self.h=support.FormalDual280();self.h.setUp();self.addCleanup(self.h.doCleanups)
        self.pw="disposable-only-media-309"
    def test_real_signed_tls_require_login_consent_short_lease_and_unchanged_private_asset(self):
        with setup(self.h,self.pw) as (cfg,factory,g,p,cert),factory(cfg) as server:
            b=Browser(server,cert["ca"]);other=Browser(server,cert["ca"])
            self.assertEqual(get(b,"/api/live-avatar-pack")[0],401)
            for browser in (b,other):self.assertEqual(browser.post("login",dict(password=self.pw,device_name="test"))[0],200)
            self.assertNotEqual(b.post("live/avatar/authorize",dict(consent="wrong"))[0],200)
            st,grant=b.post("live/avatar/authorize",dict(consent=CONSENT));self.assertEqual(st,200,grant)
            headers={"X-Amadeus-Avatar-Lease":grant["lease"]}
            self.assertEqual(get(other,"/api/live-avatar-pack",headers)[0],409)
            self.assertEqual(get(b,"/api/live-avatar-pack")[0],409)
            self.assertNotEqual(get(b,"/api/live-avatar-pack",{**headers,"Forwarded":"for=example"})[0],200)
            st,hs,raw=get(b,"/api/live-avatar-pack",headers);self.assertEqual(st,200);self.assertEqual(raw,p.read_bytes())
            self.assertEqual(hs["ETag"],grant["etag"]);self.assertIn("no-store",hs["Cache-Control"])
            st,hs,_=get(b,"/live-stage-frame");self.assertEqual(st,200);self.assertIn("frame-ancestors 'self'",hs["Content-Security-Policy"])
            self.assertEqual(b.post("live/avatar/check",dict(lease=grant["lease"],turn=None))[0],200)
            self.assertEqual(b.post("live/avatar/release",dict(lease=grant["lease"]))[0],200)
            self.assertEqual(get(b,"/api/live-avatar-pack",headers)[0],409)
            st,grant=b.post("live/avatar/authorize",dict(consent=CONSENT));self.assertEqual(st,200)
            p.write_bytes(raw[:-1]+bytes([raw[-1]^1]))
            self.assertNotEqual(get(b,"/api/live-avatar-pack",{"X-Amadeus-Avatar-Lease":grant["lease"]})[0],200)
            self.h.bad[g.node]=True
            self.assertEqual(get(b,"/live-stage-frame")[0],503)
    def test_different_config_digest_cannot_attach_and_default_does_not_probe(self):
        with setup(self.h,self.pw) as (cfg,factory,g,p,cert):
            other=deepcopy(cfg.obj);other["capabilities"]["avatar"]["sha256"]="f"*64
            with mock.patch.object(media,"_role",side_effect=AssertionError("unguarded read")),self.assertRaisesRegex(ValueError,"owner_config_mismatch"):
                with factory(op.parse_config(other)):pass
            with mock.patch.object(media,"_role",side_effect=AssertionError("disabled media")),factory(None) as s:
                b=Browser(s,cert["ca"]);self.assertNotEqual(get(b,"/api/live-avatar-pack")[0],200);self.assertIsNone(s.daily.avatar)
    def test_same_formal_browser_pc_asr_and_confirmed_vision_no_media_history(self):
        from tests.test_web_component_perception246 import DailyPerception,uid
        helpers=DailyPerception()
        with setup(self.h,self.pw,perception=True) as (cfg,factory,g,p,cert),factory(cfg) as server:
            b=Browser(server,cert["ca"]);self.assertEqual(b.post("login",dict(password=self.pw,device_name="test"))[0],200)
            head=g.store.stats(mode="normal")["head"]
            self.assertEqual(helpers.asr(b,consent=False)[0],403)
            status,draft,*_=helpers.asr(b);self.assertEqual(status,200,draft);self.assertTrue(draft["draft_only"])
            opid=uid();self.assertEqual(helpers.frame(b,opid,consent=False)[0],403);self.assertEqual(helpers.frame(b,opid)[0],200)
            status,result=helpers.new(b,opid,"合成图里有什么？",media=True);self.assertEqual(status,200,result)
            status,shown=b.post("current76/show",{"turn":result["turn"]});self.assertEqual(status,200,shown);self.assertTrue(shown["meta"]["media_ephemeral"])
            self.assertEqual(g.store.stats(mode="normal")["head"],head)
            server.daily.run.backend.bind_reviewed_weights("c"*64)
            self.assertIsNone(server.daily.perception.vision.ticket())
            self.assertNotEqual(helpers.frame(b,uid())[0],200)
    def test_cloud_vision_cannot_ride_existing_text_or_voice_authority(self):
        caps={"asr":dict(kind="disabled"),"speech":dict(kind="disabled"),"vision":dict(kind="pc-bridge-vision"),"avatar":dict(kind="disabled")}
        with self.assertRaisesRegex(ValueError,"local_media_only"):media.validate_caps({"node":"cloud","capabilities":caps})
