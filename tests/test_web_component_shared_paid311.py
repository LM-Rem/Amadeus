"""Real signed cloud Web+QQ gate and one worker; all paid transport mocked, no external requests."""
from contextlib import closing
from http.client import HTTPSConnection
from hashlib import sha256
from types import SimpleNamespace as NS
from uuid import uuid4
from unittest import TestCase,mock
from pathlib import Path
from datetime import datetime,timezone
import json,os,socket,time
from amadeus import web_component_shared_pc293 as shared,web_component_shared_paid311 as paid
from amadeus import web_component_operator_qq290 as mount,web_component_formal_qq as qq,web_component_formal_activation as a
from amadeus import web_component_formal_web_routes as r,qq_pinned_egress as e
from amadeus.web_component_operator_entry import internal_browser
from amadeus.web_memory_component_index import ComponentMemoryIndex
from research.clients.web_tls_fixture import make_test_pair
from research.clients.web_amf2_runtime213 import Browser
from tests import test_web_component_formal_qq285 as fixture
from tools import component_control_boot282 as boot,component_routes_grant286 as signer

def uid():return str(uuid4())
def put(p,obj):
    p.write_bytes(boot.canonical(obj));p.chmod(0o600);return sha256(p.read_bytes()).hexdigest()

class SharedPaid311(TestCase):
    setUpClass=classmethod(fixture.QQ285.setUpClass.__func__)
    setUp=fixture.QQ285.setUp
    sign=fixture.QQ285.sign
    fence=fixture.QQ285.fence
    boot=fixture.QQ285.boot
    serve_peer=fixture.QQ285.serve_peer
    fixture=fixture.QQ285.fixture
    def folder(self,name):
        p=self.t/name;p.mkdir(mode=0o700);return p
    def test_manual_unknown_new_policy_and_independent_revocation(self):self.exercise("each-current-turn-when-unavailable")
    def test_existing_policy_never_equates_unknown_with_confirmed_offline(self):self.exercise("each-current-turn")
    def exercise(self,policy):
        modern=policy.endswith("when-unavailable")
        self.fixture();roots={n:self.folder("ctl-"+n) for n in ("pc","cloud")};creds=self.folder("qq-creds")
        put(creds/"qq-config.json",dict(version=1,owner_openid=fixture.OWNER,app_id=fixture.APP,enabled=True,allow_voice=True,allow_proactive=True,sticker_map={}))
        (creds/"qq-app-secret").write_bytes(b"synthetic-only-credential");(creds/"qq-app-secret").chmod(0o600)
        with socket.socket() as sock:sock.bind(("127.0.0.1",0));port=sock.getsockname()[1]
        retention=self.folder("retained")/"r.db";floor=self.folder("retainedfloor")/"r.db"
        lane={k:str(v) for k,v in self.lanes["pc"][1].items()};cl={k:str(v) for k,v in self.lanes["pc"][0].items()}
        live=dict(credentials_dir=str(creds),network_pins={},peer_port=port,peer_lane=lane)
        self.payload.update(route="pc-bridge",live_config_sha256=a.digest(live),pc_retention_sha256=a.digest(dict(path=str(retention),floor=str(floor))))
        grant=qq.sign_enrolled_owner(self.profile,self.payload,self.base/"owner",lambda:self.secret,confirmed_digest=a.digest(self.payload))
        token="synthetic-worker-"+uuid4().hex;worker="a"*32;weight="b"*64
        common=dict(format=r.FMT,boot_binding=self.cl.binding,pair=self.pair,epoch=self.epoch,owner=self.e["roles"]["owner"]["authority"],
                    from_ms=self.g["from_ms"],until_ms=self.g["until_ms"])
        pp=dict(common,scope=r.PC,route=dict(token_sha256=r.hash_bytes(token.encode()),worker=worker,weights=weight,model=fixture.MODEL,voice=None))
        webgrant=signer.sign(self.profile,pp,self.base/"owner",r.review(pp),lambda:self.secret)
        budget_path=self.folder("web-only-budget")/"new.db";keypath=self.folder("web-only-key")/"key"
        key="synthetic-web-only-key";keypath.write_text(key,encoding="ascii");keypath.chmod(0o600)
        cp=dict(common,scope=r.CLOUD,route=dict(host="llm-311.cn-beijing.maas.aliyuncs.com",model="qwen-flash",budget=uid(),
                path_sha256=r.hash_bytes(str(budget_path).encode()),credential_sha256=r.hash_bytes(key.encode()),daily=2,monthly=3,review=policy))
        paid_grant=signer.sign(self.profile,cp,self.base/"owner",r.review(cp),lambda:self.secret)
        ledger=r.WebTextLedger.provision(budget_path,self.cl,paid_grant)
        for node,d in roots.items():
            core=dict(format=mount.FMT,node=node,qq_grant_sha256=put(d/"qq-owner-grant-290.json",grant),
                      live_spec_sha256=None,pc_grant_sha256=None,pc_retention=None)
            if node=="pc":core["pc_retention"]=dict(path=str(retention),floor=str(floor),lane=cl,port=port)
            else:
                core["live_spec_sha256"]=put(d/"qq-live-spec-290.json",live)
                core["pc_grant_sha256"]=put(d/"web-pc-grant-286.json",webgrant)
                put(d/"web-routes-286.json",dict(format="amadeus-formal-web-mount-v1",pc_grant_sha256=core["pc_grant_sha256"],
                    paid_grant_sha256=put(d/"web-paid-grant-286.json",paid_grant),budget_path=str(budget_path),secret_path=str(keypath)))
            put(d/"qq-mount-290.json",core)
        def install(g,node):
            with mock.patch.object(boot,"ROOT",roots[node]),mock.patch.object(boot,"admin_owned"):
                return mount.InstalledQQ(g,self.profile,other_ports=())
        path=roots["cloud"]/"web-paid-grant-286.json"
        def synthetic_windows_install(m,doc):
            def read():
                raw=path.read_bytes();return sha256(raw).hexdigest(),boot.json_bytes(raw)
            return paid.SharedPaidWeb(m,doc,read_grant=read,secret_reader=lambda:key,
                read_manifest=lambda:boot.json_bytes((roots["cloud"]/"web-routes-286.json").read_bytes()))
        with mock.patch.object(boot,"admin_owned"):
            ci=install(self.cl,"cloud");pi=install(self.pc,"pc");pi.provision(self.review282);ci.provision(self.review282)
            # The production installer is POSIX-only. Windows tests still use
            # the real signed object, actual isolated ledger and browser path.
            if os.name=="nt":
                with mock.patch.object(paid,"installed",side_effect=synthetic_windows_install):m=shared.SharedQQWebMount(ci,self.review282)
            else:m=shared.SharedQQWebMount(ci,self.review282)
            self.assertIsNotNone(m.paid_web)
            idx=ComponentMemoryIndex.initialize(self.t/"index311.db",self.cl.store);self.addCleanup(idx.close)
            sc,_=make_test_pair(self.folder("https311"));cfg=NS(port=0,cert=sc["cert"],key=sc["key"]);pw="fixture-password-only"
            parsed=json.dumps({"model":"qwen-flash","choices":[{"finish_reason":"stop","message":{"role":"assistant","content":json.dumps({"ja":"はい、そうよ。","zh":"是啊，没错。"})}}]}).encode()
            response=mock.MagicMock(status=200);response.read.return_value=parsed
            response.getheader.side_effect=lambda n,d="":{"Content-Type":"application/json"}.get(n,d)
            def no_external_qq(lane,stop):stop.wait(3)
            with pi.pc_listener(),mock.patch.object(e,"make_pinned_transport",return_value=(self.wire.request,self.gateway.connect)),mock.patch.object(qq.FormalQQ,"serve",no_external_qq),mock.patch.object(r,"HTTPSConnection") as net:
                net.return_value.getresponse.return_value.__enter__.return_value=response
                with internal_browser(cfg,pw,self.cl.store,idx,self.witness["cloud"],self.cl,m.model,allow_text=True,optional_qq=m) as srv:
                    b=Browser(srv,sc["ca"])
                    self.assertNotEqual(b.post("formal-web/open",{})[0],200)
                    self.assertEqual(b.post("login",{"password":pw,"device_name":"fixture311"})[0],200)
                    with closing(HTTPSConnection("127.0.0.1",srv.server_port,context=b.ssl,timeout=8)) as c:
                        c.request("GET","/",headers=b.headers);res=c.getresponse()
                        self.assertEqual(res.status,200);self.assertIn(b'href="/formal-web"',res.read())
                    self.assertEqual(b.post("formal-web/open",{}),(200,{"pc":False,"paid_text":True,"cloud_tts":False}))
                    text="本轮合成独立云文字";op=uid()
                    self.assertNotEqual(b.post("formal-web/paid/send",{"ticket":"bad","body_sha256":"a"*64,"confirm_current_charge":True})[0],200)
                    st,rev=b.post("formal-web/paid/review",{"op_id":op,"text":text});net.assert_not_called()
                    if modern:
                        self.assertEqual(st,200,rev);self.assertEqual((rev["pc_state"],rev["history"]),("unknown",0))
                        self.assertEqual(rev["current_text"],text)
                        st,out=b.post("formal-web/paid/send",{"ticket":rev["ticket"],"body_sha256":rev["body_sha256"],"confirm_current_charge":True})
                        self.assertEqual(st,200,out);net.assert_called_once();ledger.check(op)
                        data=json.loads(net.return_value.request.call_args.kwargs["body"]);msgs=data["messages"]
                        self.assertEqual(len(msgs),2);self.assertEqual(msgs[-1]["content"],text)
                        self.assertNotEqual(b.post("formal-web/paid/send",{"ticket":rev["ticket"],"body_sha256":rev["body_sha256"],"confirm_current_charge":True})[0],200)
                        net.assert_called_once()
                    else:self.assertNotEqual(st,200);net.assert_not_called()
                    def worker_exchange(seq,*,closing_packet=False):
                        p=dict(version=1,instance=worker,seq=seq,node_name="fixture311",llm_models=[] if closing_packet else [fixture.MODEL],
                            tts_voices=[],asr_models=[],active=None,finish=None,pull=not closing_packet,history_window_models=[] if closing_packet else [fixture.MODEL],
                            memory_plan_models=[] if closing_packet else [fixture.MODEL],history_window_weights={} if closing_packet else {fixture.MODEL:weight})
                        with closing(HTTPSConnection("127.0.0.1",srv.server_port,context=b.ssl,timeout=15)) as c:
                            c.request("POST",mount.WORKER,body=json.dumps(p).encode(),headers={"Authorization":"Bearer "+token,"Content-Type":"application/json"})
                            resp=c.getresponse();return resp.status,json.loads(resp.read())
                    self.assertEqual(worker_exchange(1)[0],200)
                    self.assertTrue(m.pc_online())
                    self.assertNotEqual(b.post("formal-web/paid/review",{"op_id":uid(),"text":"not while online"})[0],200)
                    self.assertEqual(worker_exchange(2,closing_packet=True)[0],200)
                    self.assertIs(m.pc_online(),False)
                    st,rev=b.post("formal-web/paid/review",{"op_id":uid(),"text":"已认证离线"});self.assertEqual(st,200,rev)
                    self.assertEqual(rev["pc_state"],"offline")
                    if modern:
                        # Independently revoke Web-to-PC without touching the paid binding or QQ grant.
                        manifest=roots["cloud"]/"web-routes-286.json";obj=boot.json_bytes(manifest.read_bytes());obj["pc_grant_sha256"]="f"*64;put(manifest,obj)
                        self.assertFalse(m.web_available());self.assertTrue(m.paid_web.granted());self.assertTrue(m.qq_granted())
                        self.assertEqual(b.post("formal-web/open",{} )[0],200)
                        st,rev=b.post("formal-web/paid/review",{"op_id":uid(),"text":"独立收费授权还存在"});self.assertEqual(st,200,rev)
                    # Windows fixture readers may briefly hold a non-delete-shared handle.
                    # This is the owned synthetic grant only; bounded wait, no force-clear.
                    until=time.monotonic()+3
                    while True:
                        try:path.unlink();break
                        except PermissionError:
                            if os.name!="nt" or time.monotonic()>=until:raise
                            time.sleep(.025)
                    self.assertNotEqual(b.post("formal-web/paid/send",{"ticket":rev["ticket"],"body_sha256":rev["body_sha256"],"confirm_current_charge":True})[0],200)
                    self.assertFalse(m.paid_web.granted());self.assertEqual(m.web_available(),not modern);self.assertTrue(m.qq_granted())
                    self.assertEqual(worker_exchange(3)[0],200)
                    self.assertEqual(net.call_count,1 if modern else 0)
