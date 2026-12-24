"""Real native storage, enrollment, cold mTLS and native bridge job wire; TLS provider is replaced in-process."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from io import BytesIO
from unittest import TestCase,mock
from uuid import uuid4
import base64,json,time
from amadeus import web_component_formal_web_routes as w
from amadeus.web_component_speech import CONSENT
from amadeus.web_amf2_runtime import LocalAccess
from amadeus.web_component_web_current_cloud import WebCurrentAccess
from tests import test_web_component_formal_dual280 as h
from tests.test_web_component_daily_compute241 import BRIDGE,WAV
from tools import component_routes_grant286 as signer
def uid():return str(uuid4())
class Routes(TestCase):
    setUpClass=classmethod(h.FormalDual280.setUpClass.__func__)
    sign=h.FormalDual280.sign;fence=h.FormalDual280.fence;boot=h.FormalDual280.boot;serve=h.FormalDual280.serve
    def setUp(self):
        h.FormalDual280.setUp(self);self.pc=self.boot("pc");self.cl=self.boot("cloud")
        self.pc.reconcile(self.serve("cloud").server_port,self.lanes["cloud"][1]);self.owner=self.e["roles"]["owner"]["authority"]
        self.session="synthetic-session-286";self.active=True;self.online=False;self.approved=None
        self.token="synthetic-bridge-"+uuid4().hex
    @contextmanager
    def guard(self):
        if not self.active:raise ValueError("session_revoked")
        yield
    def route_grant(self,scope,route):
        p=dict(format=w.FMT,boot_binding=self.cl.binding,pair=self.pair,epoch=self.epoch,owner=self.owner,scope=scope,route=route,from_ms=self.g["from_ms"],until_ms=self.g["until_ms"])
        return signer.sign(self.profile,p,self.base/"owner",w.review(p),lambda:self.secret)
    def pcroute(self):
        return dict(token_sha256=w.hash_bytes(self.token.encode()),worker="a"*32,model=BRIDGE,weights="b"*64,voice="F1")
    def packet(self,seq,*,weight="b"*64,**kw):
        return dict(dict(version=1,instance="a"*32,seq=seq,node_name="fixture",llm_models=[BRIDGE],tts_voices=["F1"],asr_models=[],active=None,finish=None,pull=False,
                   memory_plan_models=[BRIDGE],history_window_models=[BRIDGE],history_window_weights={BRIDGE:weight}),**kw)
    def poll(self,ch,f,seq,kind):
        for _ in range(400):
            if f.done():f.result()
            with ch._hub._lock:
                if ch._hub._jobs:break
            time.sleep(.01)
        job=ch.exchange("Bearer "+self.token,self.packet(seq,pull=True))["job"];self.assertEqual(job["kind"],kind);return job
    def finish(self,ch,j,seq,result):
        ch.exchange("Bearer "+self.token,self.packet(seq,active=dict(id=j["id"],claim=j["claim"]),finish={"result":result}))
    def channel(self):
        return w.FormalPCChannel(self.cl,self.route_grant(w.PC,self.pcroute()),owner=self.owner,access=LocalAccess("web",self.guard),session=self.session)
    def test_registered_worker_local_text_and_source_only_voice(self):
        ch=self.channel();ch.exchange("Bearer "+self.token,self.packet(1))
        with ThreadPoolExecutor(1) as pool:
            future=pool.submit(ch.generate,op_id=uid(),prompt="合成新的问题。")
            j=self.poll(ch,future,2,"local_history_llm");self.assertEqual(j["payload"]["messages"][-1]["content"],"合成新的问题。")
            self.assertEqual(j["payload"]["expected_weight"],"b"*64)
            self.finish(ch,j,3,{"answer":"そうね。｜是啊。","face":"surprise","motion":"random3"})
            turn=future.result(5);self.assertEqual(turn["pose"],("surprise","random3"));self.assertTrue(turn["voice_bound"])
            future=pool.submit(ch.speak,turn["turn"],0,CONSENT)
            j=self.poll(ch,future,4,"tts");self.assertEqual(j["payload"],{"text":"そうね。","voice":"F1"})
            self.finish(ch,j,5,{"wav_b64":base64.b64encode(WAV).decode()});self.assertEqual(future.result(5),WAV)
        with self.assertRaises(ValueError):ch.speak(turn["turn"],0,CONSENT)
        self.active=False
        with self.assertRaisesRegex(ValueError,"session_revoked"):ch.exchange("Bearer "+self.token,self.packet(6))
    def test_unauthorized_drift_and_missing_model_never_dispatch(self):
        p=self.route_grant(w.PC,self.pcroute());args=dict(owner=self.owner,access=LocalAccess("web",self.guard),session=self.session)
        with self.assertRaises(ValueError):w.FormalPCChannel(self.cl,self.route_grant(w.PC,self.pcroute()),**dict(args,owner=uid()))
        p["payload"]["route"]["weights"]="c"*64
        with self.assertRaises(ValueError):w.FormalPCChannel(self.cl,p,**args)
        c=self.channel()
        with self.assertRaises(ValueError):c.exchange("Bearer "+"z"*32,self.packet(1))
        with self.assertRaises(ValueError):c.exchange("Bearer "+self.token,self.packet(1,instance="d"*32))
        c.exchange("Bearer "+self.token,self.packet(1,weight="e"*64))
        with self.assertRaises(ValueError):c.exchange("Bearer "+self.token,self.packet(1))
        with self.assertRaises(ValueError):c.generate(op_id=uid(),prompt="do not dispatch")
        self.assertFalse(c._hub._jobs)
        self.cl.close()
        with self.assertRaisesRegex(ValueError,"closed"):c.exchange("Bearer "+self.token,self.packet(2))
    def cloud(self):
        path=self.t/"web-budget";p=self.route_grant(w.CLOUD,dict(host="ws-isolated.cn-beijing.maas.aliyuncs.com",model="qwen-flash",budget=uid(),path_sha256=w.hash_bytes(str(path).encode()),
                  credential_sha256=w.hash_bytes(b"disposable-fixture-token"),daily=1,monthly=3,review="each-current-turn"))
        ledger=w.WebTextLedger.provision(path,self.cl,p);x=WebCurrentAccess(self.owner,self.session,self.guard,lambda _:1,lambda:self.online,lambda v:v is self.approved)
        return p,ledger,x,w.FormalPaidText(self.cl,p,ledger=ledger,access=x,secret=lambda:"disposable-fixture-token")
    def test_paid_requires_separate_budget_and_current_only_wire(self):
        p,ledger,x,ch=self.cloud()
        with self.assertRaises(ValueError):w.FormalPaidText(self.cl,p,ledger=object(),access=x,secret=lambda:"never-used")
        with self.assertRaises(ValueError):w.WebTextLedger.provision(ledger.path,self.cl,p)
        self.online=None
        with self.assertRaises(ValueError):ch.prepare(uid(),"hello")
        self.online=False;op=uid();self.approved=v=ch.prepare(op,"合成当前新输入。")
        parsed=json.dumps({"model":"qwen-flash","choices":[{"finish_reason":"stop","message":{"role":"assistant","content":json.dumps({"ja":"そうね。","zh":"是啊。"},ensure_ascii=False)}}]}).encode()
        response=mock.MagicMock(status=200);response.read.return_value=parsed
        response.getheader.side_effect=lambda n,d="":{"Content-Type":"application/json"}.get(n,d)
        with mock.patch.object(w,"HTTPSConnection") as factory:
            c=factory.return_value;c.getresponse.return_value.__enter__.return_value=response
            res=ch.execute(v);self.assertEqual(res["history"],0);factory.assert_called_once()
            args,kw=c.request.call_args;self.assertEqual(args,("POST",w._PATH));msgs=json.loads(kw["body"])["messages"]
            self.assertEqual([m["role"] for m in msgs],["system","user"]);self.assertEqual(msgs[-1]["content"],v.current_text);self.assertNotIn("ZK-427",kw["body"].decode())
            v=ch.prepare(uid(),"new charge denied");self.approved=v
            with self.assertRaisesRegex(ValueError,"budget_exhausted"):ch.execute(v)
            self.assertEqual(c.request.call_count,1);ledger.check(op)
    def test_current_only_without_confirmation_or_after_logout(self):
        p,ledger,x,ch=self.cloud();v=ch.prepare(uid(),"do not send")
        with mock.patch.object(w,"HTTPSConnection") as network:
            with self.assertRaisesRegex(ValueError,"review_required"):ch.execute(v)
            network.assert_not_called()
            self.approved=v=ch.prepare(uid(),"pending")
            self.active=False
            with self.assertRaisesRegex(ValueError,"session_revoked"):ch.execute(v)
            network.assert_not_called()

    def test_spend_before_uncertain_send_survives_reopen_and_never_retries(self):
        p,ledger,x,ch=self.cloud();self.approved=v=ch.prepare(uid(),"合成断线验收。")
        with mock.patch.object(w,"HTTPSConnection") as network:
            network.return_value.request.side_effect=TimeoutError()
            with self.assertRaises(TimeoutError):ch.execute(v)
            network.return_value.request.assert_called_once()
        again=w.WebTextLedger(ledger.path,self.cl,p)
        reopened=w.FormalPaidText(self.cl,p,ledger=again,access=x,secret=lambda:"disposable-fixture-token")
        again.check(v.operation);self.approved=v2=reopened.prepare(v.operation,v.current_text)
        with mock.patch.object(w,"HTTPSConnection") as network:
            with self.assertRaisesRegex(ValueError,"attempt_spent"):reopened.execute(v2)
            network.assert_not_called()

    def test_key_binding_and_revoked_between_tls_connect_and_post(self):
        p,ledger,x,ch=self.cloud()
        wrong=w.FormalPaidText(self.cl,p,ledger=ledger,access=x,secret=lambda:"different-fake-key")
        self.approved=v=wrong.prepare(uid(),"wrong dedicated key")
        with mock.patch.object(w,"HTTPSConnection") as network:
            with self.assertRaisesRegex(ValueError,"paid_key_mismatch"):wrong.execute(v)
            network.return_value.request.assert_not_called()
        ledger.check(v.operation)

    def test_revocation_during_connect_blocks_secret_and_post(self):
        p,ledger,x,ch=self.cloud()
        key=mock.Mock(return_value="disposable-fixture-token")
        ch=w.FormalPaidText(self.cl,p,ledger=ledger,access=x,secret=key);self.approved=v=ch.prepare(uid(),"should not leave")
        with mock.patch.object(w,"HTTPSConnection") as net:
            net.return_value.connect.side_effect=lambda:setattr(self,"active",False)
            with self.assertRaisesRegex(ValueError,"session_revoked"):ch.execute(v)
            key.assert_not_called();net.return_value.request.assert_not_called()
        ledger.check(v.operation)

    def test_real_operator_https_login_original_worker_protocol_and_csrf(self):
        from contextlib import closing
        from types import SimpleNamespace as NS
        from http.client import HTTPSConnection
        from research.clients.web_amf2_runtime213 import Browser
        from research.clients.web_tls_fixture import make_test_pair
        from amadeus.web_memory_component_index import ComponentMemoryIndex
        from amadeus.web_component_operator_entry import internal_browser,Unavailable
        root=self.t/"http";root.mkdir(mode=0o700);sc,_=make_test_pair(root)
        cfg=NS(port=0,cert=sc["cert"],key=sc["key"]);pw="private-synthetic-browser-pass"
        ix=ComponentMemoryIndex.initialize(self.t/"http.idx",self.cl.store);self.addCleanup(ix.close)
        route=self.route_grant(w.PC,self.pcroute());mount=w.FormalRouteMount(self.cl,pc_grant=route)
        with internal_browser(cfg,pw,self.cl.store,ix,self.cl.witness,self.cl,Unavailable(),allow_text=False,optional_web_routes=mount) as server:
            b=Browser(server,sc["ca"]);self.assertNotEqual(b.post("formal-web/open",{})[0],200)
            self.assertEqual(b.post("login",{"password":pw,"device_name":"synthetic"})[0],200)
            with closing(HTTPSConnection("127.0.0.1",server.server_port,context=b.ssl,timeout=5)) as web:
                web.request("GET","/formal-web",headers=b.headers);page=web.getresponse()
                self.assertEqual(page.status,200);self.assertIn("确认发送并计一次".encode(),page.read());self.assertIn("media-src blob:",page.getheader("Content-Security-Policy"))
            csrf=b.headers.pop("X-CSRF-Token");self.assertEqual(b.post("formal-web/open",{})[0],403)
            b.headers["X-CSRF-Token"]=csrf;self.assertEqual(b.post("formal-web/open",{}),(200,dict(pc=True,paid_text=False,cloud_tts=False)))
            def worker(body):
                with closing(HTTPSConnection("127.0.0.1",server.server_port,context=b.ssl,timeout=5)) as c:
                    c.request("POST",mount.WORKER,json.dumps(body).encode(),{"Content-Type":"application/json","Authorization":"Bearer "+self.token})
                    r=c.getresponse();return r.status,json.loads(r.read())
            self.assertEqual(worker(self.packet(1))[0],200)
            with ThreadPoolExecutor(1) as pool:
                f=pool.submit(b.post,"formal-web/text",{"op_id":uid(),"text":"合成测试。"})
                for _ in range(350):
                    if f.done():self.fail(str(f.result()))
                    with mount._pc._hub._lock:
                        if mount._pc._hub._jobs:break
                    time.sleep(.01)
                status,reply=worker(self.packet(2,pull=True));self.assertEqual(status,200);j=reply["job"]
                self.assertEqual(j["kind"],"local_history_llm")
                status,_=worker(self.packet(3,active=dict(id=j["id"],claim=j["claim"]),
                                finish={"result":{"answer":"そうね。｜是啊。","face":"surprise","motion":"random3"}}))
                self.assertEqual(status,200);status,out=f.result(10)
                self.assertEqual((status,out["pose"],out["text"]),(200,["surprise","random3"],"そうね。｜是啊。"))
            self.assertNotEqual(b.post("formal-web/paid/review",{"op_id":uid(),"text":"inert"})[0],200)
            self.assertEqual(b.post("logout",{})[0],200);self.assertNotEqual(worker(self.packet(4))[0],200)

    def test_install_manifest_and_offline_budget_real_cli(self):
        from tools import component_control_boot282 as boot
        from contextlib import redirect_stdout
        from io import StringIO
        from pathlib import Path
        d=self.t/"install-control";d.mkdir(mode=0o700);path=self.t/"fresh-budget"
        rf=d/"route";dp=d/"draft";sg=d/"web-paid-grant-286.json";en=d/"en";bg=d/"bg";h.put(en,self.en);h.put(bg,self.grant)
        h.put(rf,dict(host="ws-isolated.cn-beijing.maas.aliyuncs.com",model="qwen-flash",budget=uid(),path_sha256=w.hash_bytes(str(path).encode()),
                     credential_sha256=w.hash_bytes(b"fixture-key"),daily=2,monthly=3,review="each-current-turn"))
        args=["--root-public",str(self.base/"root"/"public.json"),"--root-pin",self.anchor.pinned_sha256,"--enrollment",str(en),"--boot-grant",str(bg),
              "--openssl",str(self.crypto.path),"--openssl-sha256",self.crypto.sha]
        with redirect_stdout(StringIO()),mock.patch.object(signer.ids,"_ask",return_value=self.secret):
            self.assertEqual(signer.main(["prepare","--scope",w.CLOUD,"--route-file",str(rf),"--from-ms",str(self.g["from_ms"]),
                                         "--until-ms",str(self.g["until_ms"]),"--out-new",str(dp),*args]),0)
            self.assertEqual(signer.main(["inspect","--proposal",str(dp)]),0);review=w.review(signer.ids._read(dp))
            self.assertEqual(signer.main(["sign","--proposal",str(dp),"--owner-directory",str(self.base/"owner"),"--confirm-sha256",review,
                                         "--out-new",str(sg),*args]),0)
            self.assertEqual(signer.main(["provision-budget","--new-budget-path",str(path),"--signed-route",str(sg),"--confirm-sha256",review,*args]),0)
            self.assertEqual(signer.main(["provision-budget","--new-budget-path",str(path),"--signed-route",str(sg),"--confirm-sha256",review,*args]),1)
        pc=d/"web-pc-grant-286.json";h.put(pc,self.route_grant(w.PC,self.pcroute()))
        man=d/"web-routes-286.json";payload={"format":"amadeus-formal-web-mount-v1","pc_grant_sha256":w.hash_bytes(pc.read_bytes()),
                                              "paid_grant_sha256":None,"budget_path":None,"secret_path":None};h.put(man,payload)
        # OS privilege harness replaced only at the fixture-root boundary, never changes trusted OS paths.
        with mock.patch.object(boot,"_root",return_value=d),mock.patch.object(boot,"admin_owned") as check,mock.patch.object(w,"HTTPSConnection") as network:
            mount=w.installed_mount(self.cl);self.assertTrue(isinstance(mount,w.FormalRouteMount));network.assert_not_called()
            self.assertGreaterEqual(check.call_count,2);pc.write_bytes(pc.read_bytes()+b" ")
            with self.assertRaisesRegex(ValueError,"grant_drift"):w.installed_mount(self.cl)
            check.side_effect=ValueError("admin permissions denied")
            with self.assertRaisesRegex(ValueError,"admin permissions denied"):w.installed_mount(self.cl)

    def test_original_random_worker_pins_within_authenticated_session(self):
        r=self.pcroute();r["worker"]="pin-first-authenticated-session"
        c=w.FormalPCChannel(self.cl,self.route_grant(w.PC,r),owner=self.owner,access=LocalAccess("web",self.guard),session=self.session)
        with self.assertRaisesRegex(ValueError,"web_pc_worker"):c.exchange("Bearer "+self.token,self.packet(1,weight="f"*64))
        c.exchange("Bearer "+self.token,self.packet(1))
        with self.assertRaisesRegex(ValueError,"web_pc_worker"):c.exchange("Bearer "+self.token,self.packet(2,instance="d"*32))
        self.assertEqual(c._worker,"a"*32)
