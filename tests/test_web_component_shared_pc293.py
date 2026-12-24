"""Signed installed QQ mount, real native HTTPS worker/mTLS checkpoint.

All paths and secrets are synthetic; replace pinned Tencent transport with
its local fixture. No real network, model or QQ account is used.
"""
import json,os,socket,time,base64
from concurrent.futures import ThreadPoolExecutor
from amadeus.web_component_speech import CONSENT
from amadeus.web_component_speech import CONSENT
from tests.test_web_component_daily_compute241 import WAV
from amadeus import web_component_shared_pc293 as shared
from contextlib import closing,ExitStack
from datetime import datetime,timezone
from hashlib import sha256
from http.client import HTTPSConnection
from pathlib import Path
from threading import Event
from types import SimpleNamespace as NS
from unittest import TestCase,mock
from uuid import uuid4

from amadeus import web_component_operator_qq290 as mount,web_component_formal_qq as qq,web_component_formal_activation as a
from amadeus import web_component_formal_web_routes as r,qq_pinned_egress as e
from amadeus.web_component_operator_entry import internal_browser
from amadeus.web_memory_component_index import ComponentMemoryIndex
from amadeus.qq_transport import QQInbound
from research.clients.web_tls_fixture import make_test_pair
from research.clients.web_amf2_runtime213 import Browser
from tests import test_web_component_formal_qq285 as fixture
from tools import component_control_boot282 as boot,component_routes_grant286 as signer

class Shared293(TestCase):
    setUpClass=classmethod(fixture.QQ285.setUpClass.__func__)
    setUp=fixture.QQ285.setUp
    sign=fixture.QQ285.sign
    fence=fixture.QQ285.fence
    boot=fixture.QQ285.boot
    serve_peer=fixture.QQ285.serve_peer
    fixture=fixture.QQ285.fixture

    def test_revoke_web_preserves_qq(self):self.exercise('web')
    def test_revoke_qq_preserves_web(self):self.exercise('qq')
    def test_formal309_shared_asr_with_its_own_consent_and_revocation(self):self.exercise("web",asr=True)
    def exercise(self,revoke,*,asr=False):
        media=None
        if asr:
            from tests.test_web_component_formal_media309 import config
            from amadeus.web_component_formal_dual import FormalDualProfile
            media=config(self,"cloud",None,cloud_asr=True);self.g["config_sha256"]["cloud"]=media.digest
            self.grant=self.sign("boot-grant",self.g);self.profile=FormalDualProfile(self.anchor,self.en,self.grant,self.crypto)
        self.fixture()
        def folder(n):
            p=self.t/n;p.mkdir(mode=0o700);return p
        def put(p,obj):
            p.write_bytes(boot.canonical(obj));os.chmod(p,0o600);return sha256(p.read_bytes()).hexdigest()
        def install(g,node):
            with mock.patch.object(boot,"ROOT",roots[node]),mock.patch.object(boot,"admin_owned") as acl:
                # Explicit test replacement of OS trust root/ACL ONLY. Exact
                # structured grants and all signatures/cold checks are real.
                return mount.InstalledQQ(g,self.profile,other_ports=())
        roots={n:folder("control-"+n) for n in ("pc","cloud")};creds=folder("qq-credentials")
        put(creds/"qq-config.json",dict(version=1,owner_openid=fixture.OWNER,app_id=fixture.APP,enabled=True,allow_voice=True,allow_proactive=True,sticker_map={}))
        (creds/"qq-app-secret").write_bytes(b"synthetic-only-credential");os.chmod(creds/"qq-app-secret",0o600)
        with socket.socket() as sock:sock.bind(("127.0.0.1",0));port=sock.getsockname()[1]
        retention=folder("retained")/"r.db";floor=folder("retainedfloor")/"r.db"
        lane={k:str(v) for k,v in self.lanes["pc"][1].items()};cl={k:str(v) for k,v in self.lanes["pc"][0].items()}
        live=dict(credentials_dir=str(creds),network_pins={},peer_port=port,peer_lane=lane)
        self.payload.update(route="pc-bridge",live_config_sha256=a.digest(live),pc_retention_sha256=a.digest(dict(path=str(retention),floor=str(floor))))
        grant=qq.sign_enrolled_owner(self.profile,self.payload,self.base/"owner",lambda:self.secret,confirmed_digest=a.digest(self.payload))
        token="synthetic-worker-"+uuid4().hex;worker="a"*32;weight="b"*64
        pp=dict(format=r.FMT,boot_binding=self.cl.binding,pair=self.pair,epoch=self.epoch,owner=self.e["roles"]["owner"]["authority"],
                scope=r.PC,route=dict(token_sha256=r.hash_bytes(token.encode()),worker=worker,weights=weight,model=fixture.MODEL,voice="F1"),
                from_ms=self.g["from_ms"],until_ms=self.g["until_ms"])
        webgrant=signer.sign(self.profile,pp,self.base/"owner",r.review(pp),lambda:self.secret)
        for node in roots:
            d=roots[node];core=dict(format=mount.FMT,node=node,qq_grant_sha256=put(d/"qq-owner-grant-290.json",grant),
                                    live_spec_sha256=None,pc_grant_sha256=None,pc_retention=None)
            if node=="pc":core["pc_retention"]=dict(path=str(retention),floor=str(floor),lane=cl,port=port)
            else:
                core["live_spec_sha256"]=put(d/"qq-live-spec-290.json",live)
                core["pc_grant_sha256"]=put(d/"web-pc-grant-286.json",webgrant)
                put(d/"web-routes-286.json",dict(format="amadeus-formal-web-mount-v1",pc_grant_sha256=core["pc_grant_sha256"],paid_grant_sha256=None,budget_path=None,secret_path=None))
            put(d/"qq-mount-290.json",core)
        # A stale/bad feature manifest must never be consulted by the normal
        # combined text/Web-voice mode, even when it exists in the fixed root.
        (roots["cloud"]/"qq-features-294.json").write_bytes(b"invalid-unapproved")
        with mock.patch.object(boot,"admin_owned"):
            ci=install(self.cl,"cloud");pi=install(self.pc,"pc")
            pi.provision(self.review282);ci.provision(self.review282);before=self.wire.messages()
            self.assertFalse(before)
            with self.assertRaises(ValueError):pi.provision(self.review282)
            idx=ComponentMemoryIndex.initialize(self.t/"290-index.db",self.cl.store);self.addCleanup(idx.close)
            browser=folder("290-browser");sc,_=make_test_pair(browser);pwd="synthetic-private-password"
            cfg=NS(port=0,cert=sc["cert"],key=sc["key"])
            m=shared.SharedQQWebMount(ci,self.review282,media_config=media);self.assertIsNone(m.features_install);observations=[];ready=Event();begin=Event();first=Event();second=Event();done=Event()
            def serve(lane,stop):
                ready.set()
                try:
                    while not stop.is_set() and not begin.wait(.1):pass
                    if not stop.is_set():
                        observations.append((lane.on_message(QQInbound("native-293",fixture.OWNER,"fixture293",datetime.now(timezone.utc).isoformat())),lane.process_once()))
                        first.set()
                        if revoke=="qq":
                            while not stop.is_set() and not second.wait(.1):pass
                            if not stop.is_set():
                                lane.on_message(QQInbound("native-293-pending",fixture.OWNER,"do not dispatch after revoke",datetime.now(timezone.utc).isoformat()))
                                lane.process_once()
                finally:done.set()
            def packet(seq,**kw):
                return dict(dict(version=1,instance=worker,seq=seq,node_name="fixture293",llm_models=[fixture.MODEL],tts_voices=["F1"],asr_models=["sensevoice-int8"],
                    active=None,finish=None,pull=False,memory_plan_models=[fixture.MODEL],history_window_models=[fixture.MODEL],history_window_weights={fixture.MODEL:weight}),**kw)
            with pi.pc_listener(),mock.patch.object(e,"make_pinned_transport",return_value=(self.wire.request,self.gateway.connect)),mock.patch.object(qq.FormalQQ,"serve",serve):
                with internal_browser(cfg,pwd,self.cl.store,idx,self.witness["cloud"],self.cl,m.model,allow_text=True,optional_qq=m,optional_media_config=media) as srv:
                    b=Browser(srv,sc["ca"]);self.assertEqual(b.post("login",{"password":pwd,"device_name":"fixture293"})[0],200)
                    seq=0
                    def exchange(**kw):
                        nonlocal seq
                        seq+=1;p=packet(seq,**kw)
                        with closing(HTTPSConnection("127.0.0.1",srv.server_port,context=b.ssl,timeout=30)) as c:
                            c.request("POST",mount.WORKER,body=json.dumps(p).encode(),headers={"Authorization":"Bearer "+token,"Content-Type":"application/json"})
                            response=c.getresponse();return response.status,json.loads(response.read())
                    def job(kind,answer):
                        deadline=time.monotonic()+90;p=None
                        while time.monotonic()<deadline:
                            st,body=exchange(pull=True);self.assertEqual(st,200,body);p=body["job"]
                            if p is not None:break
                            time.sleep(.2)
                        self.assertIsNotNone(p,observations);self.assertEqual(p["kind"],kind)
                        if kind=="local_history_llm":self.assertEqual(p["payload"]["expected_weight"],weight)
                        st,body=exchange(active=dict(id=p["id"],claim=p["claim"]),finish={"result":answer})
                        self.assertEqual(st,200,body)
                    def qq_round():
                        begin.set();job("local_history_llm",{"answer":"わかった。｜明白了。"})
                        self.assertTrue(first.wait(60),observations)
                        self.assertEqual(observations,[("accepted","sent")]);self.assertEqual(len(self.wire.messages()),1)
                    def wave(turn):
                        data=json.dumps({"turn":turn,"index":0,"consent":CONSENT}).encode()
                        with closing(HTTPSConnection("127.0.0.1",srv.server_port,context=b.ssl,timeout=50)) as conn:
                            conn.request("POST","/api/current76/speak",body=data,headers=b.headers)
                            response=conn.getresponse();return response.status,response.read()
                    self.assertEqual(exchange()[0],200);self.assertEqual(m.model.weights(),(worker,weight))
                    until=time.monotonic()+90
                    while not ready.is_set() and time.monotonic()<until:
                        self.assertEqual(exchange()[0],200);ready.wait(.2)
                    self.assertTrue(ready.is_set())
                    def draft(consent=True):
                        headers={**b.headers,"Content-Type":"application/octet-stream"}
                        if consent:headers["X-Amadeus-ASR-Consent"]="recognize-current-pcm-draft-only"
                        with closing(HTTPSConnection("127.0.0.1",srv.server_port,context=b.ssl,timeout=90)) as con:
                            con.request("POST","/api/live/asr",b"\\0\\0"*3200,headers);r0=con.getresponse();return r0.status,json.loads(r0.read())
                    if asr:
                        self.assertEqual(draft(False)[0],403);head=self.cl.store.stats(mode="normal")["head"]
                        with ThreadPoolExecutor(1) as pool:
                            f0=pool.submit(draft);job("asr",{"text":"synthetic draft only"})
                            st,ans=f0.result(60);self.assertEqual((st,ans["text"],ans["draft_only"]),(200,"synthetic draft only",True))
                        self.assertEqual(self.cl.store.stats(mode="normal")["head"],head)
                    else:self.assertNotIn("sensevoice-int8",m.hub.catalog()["asr_models"])
                    if revoke=="qq":
                        qq_round()
                        second.set()
                        # Wait for a QQ native job to be QUEUED, without pulling
                        # it. Revocation must cancel it before a still-valid Web
                        # worker could otherwise claim it.
                        until=time.monotonic()+90;queued=False
                        while time.monotonic()<until:
                            with m.hub._lock:queued=bool(m.hub._jobs)
                            if queued:break
                            self.assertEqual(exchange()[0],200);time.sleep(.2)
                        self.assertTrue(queued)
                        (roots["cloud"]/"qq-mount-290.json").unlink();self.assertFalse(ci.granted())
                        st,body=exchange(pull=True);self.assertEqual(st,200,body);self.assertIsNone(body["job"])
                        self.assertTrue(done.wait(60));self.assertEqual(len(self.wire.messages()),1)
                        # Same worker remains Web-authorized, not the QQ job.
                        self.assertEqual(exchange()[0],200)
                    with ThreadPoolExecutor(1) as pool:
                        future=pool.submit(b.post,"current76/new",{"op_id":str(uuid4()),"text":"ordinary Web shared worker","confirm_current_text":True})
                        job("local_history_llm",{"answer":"こんにちは。｜你好。"})
                        status,data=future.result(60);self.assertEqual(status,200,data);turn=data["turn"]
                        status,data=b.post("current76/show",{"turn":turn});self.assertEqual(status,200,data)
                        self.assertIn("こんにちは",str(data))
                        sound=pool.submit(wave,turn)
                        job("tts",{"wav_b64":base64.b64encode(WAV).decode()})
                        self.assertEqual(sound.result(60),(200,WAV))
                    if revoke=="web":
                        if asr:
                            with ThreadPoolExecutor(1) as pool:
                                pending=pool.submit(draft);until=time.monotonic()+20
                                while not any(j.kind=="asr" for j in list(m.hub._jobs.values())) and time.monotonic()<until:time.sleep(.05)
                                self.assertTrue(any(j.kind=="asr" for j in list(m.hub._jobs.values())))
                                (roots["cloud"]/"web-routes-286.json").unlink()
                                self.assertEqual(exchange(pull=True)[1]["job"],None);self.assertNotEqual(pending.result(60)[0],200)
                        else:(roots["cloud"]/"web-routes-286.json").unlink()
                        self.assertNotEqual(b.post("current76/new",{"op_id":str(uuid4()),"text":"revoked","confirm_current_text":True})[0],200)
                        self.assertTrue(ci.granted());self.assertEqual(exchange()[0],200)
                        # Web scope loss does not cancel QQ or let it use a
                        # different worker; the same broker completes the QQ turn.
                        qq_round()
                        (roots["cloud"]/"qq-mount-290.json").unlink()
                    else:(roots["cloud"]/"web-routes-286.json").unlink()
                    self.assertNotEqual(exchange()[0],200)
