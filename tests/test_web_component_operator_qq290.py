"""Signed installed QQ mount, real native HTTPS worker/mTLS checkpoint.

All paths and secrets are synthetic; replace pinned Tencent transport with
its local fixture. No real network, model or QQ account is used.
"""
import json,os,socket,time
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

class QQ290(TestCase):
    setUpClass=classmethod(fixture.QQ285.setUpClass.__func__)
    setUp=fixture.QQ285.setUp
    sign=fixture.QQ285.sign
    fence=fixture.QQ285.fence
    boot=fixture.QQ285.boot
    serve_peer=fixture.QQ285.serve_peer
    fixture=fixture.QQ285.fixture

    def test_formal_installed_pc_retention_and_cloud_native_worker(self):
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
            put(d/"qq-mount-290.json",core)
        with mock.patch.object(boot,"admin_owned"):
            ci=install(self.cl,"cloud");pi=install(self.pc,"pc")
            pi.provision(self.review282);ci.provision(self.review282);before=self.wire.messages()
            self.assertFalse(before)
            with self.assertRaises(ValueError):pi.provision(self.review282)
            idx=ComponentMemoryIndex.initialize(self.t/"290-index.db",self.cl.store);self.addCleanup(idx.close)
            browser=folder("290-browser");sc,_=make_test_pair(browser);pwd="synthetic-private-password"
            cfg=NS(port=0,cert=sc["cert"],key=sc["key"])
            m=mount.QQCloudMount(ci,self.review282);observations=[];done=Event()
            def serve(lane,stop):
                try:
                    observations.append((lane.on_message(QQInbound("native-290",fixture.OWNER,"fixture290",datetime.now(timezone.utc).isoformat())),lane.process_once()))
                finally:done.set()
            def packet(seq,**kw):
                return dict(dict(version=1,instance=worker,seq=seq,node_name="fixture290",llm_models=[fixture.MODEL],tts_voices=["F1"],asr_models=[],
                    active=None,finish=None,pull=False,memory_plan_models=[fixture.MODEL],history_window_models=[fixture.MODEL],history_window_weights={fixture.MODEL:weight}),**kw)
            with pi.pc_listener(),mock.patch.object(e,"make_pinned_transport",return_value=(self.wire.request,self.gateway.connect)),mock.patch.object(qq.FormalQQ,"serve",serve):
                with internal_browser(cfg,pwd,self.cl.store,idx,self.witness["cloud"],self.cl,m.model,allow_text=False,optional_qq=m) as srv:
                    b=Browser(srv,sc["ca"]);self.assertEqual(b.post("login",{"password":pwd,"device_name":"fixture290"})[0],200)
                    self.assertNotEqual(b.post("current76/new",{"op_id":str(uuid4()),"text":"no web dispatch","confirm_current_text":True})[0],200)
                    def exchange(p,auth=token):
                        with closing(HTTPSConnection("127.0.0.1",srv.server_port,context=b.ssl,timeout=8)) as c:
                            c.request("POST",mount.WORKER,body=json.dumps(p).encode(),headers={"Authorization":"Bearer "+auth,"Content-Type":"application/json"})
                            response=c.getresponse();return response.status,json.loads(response.read())
                    self.assertNotEqual(exchange(packet(1),"z"*32)[0],200)
                    self.assertEqual(exchange(packet(1))[0],200);self.assertEqual(m.model.weights(),(worker,weight))
                    # Real PCBridge heartbeats while waiting for PC checkpoint
                    # and a cold native job; a long test must not let worker
                    # presence expire merely because other Windows tests run.
                    seq=1;job=None;deadline=time.monotonic()+90
                    while time.monotonic()<deadline:
                        seq+=1;status,body=exchange(packet(seq,pull=True));self.assertEqual(status,200,body)
                        job=body["job"]
                        if job is not None or done.wait(.2):break
                    self.assertIsNotNone(job,observations)
                    self.assertEqual(job["kind"],"local_history_llm")
                    self.assertEqual(job["payload"]["expected_weight"],weight)
                    seq+=1;self.assertEqual(exchange(packet(seq,active=dict(id=job["id"],claim=job["claim"]),finish={"result":{"answer":"わかった。｜明白了。"}}))[0],200)
                    self.assertTrue(done.wait(60),observations)
                    self.assertEqual(observations,[("accepted","sent")]);self.assertEqual(len(self.wire.messages()),1)
                    # Removing the externally approved install record revokes
                    # subsequent worker exchange, without creating a new queue.
                    (roots["cloud"]/"qq-mount-290.json").unlink()
                    self.assertFalse(ci.granted())
                    self.assertNotEqual(exchange(packet(seq+1))[0],200)
            with mock.patch.object(boot,"ROOT",roots["cloud"]),mock.patch.object(boot,"admin_owned"):
                with self.assertRaises((ValueError,OSError)):mount.InstalledQQ(self.cl,self.profile,other_ports=())

