"""Paired native nodes in separate processes, actual signed installed peer + mTLS.
All model vectors and worker replies are synthetic; no real credentials or calls.
"""
import json,multiprocessing as mp,os,socket,time,traceback
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager,ExitStack,closing
from http.client import HTTPSConnection
from hashlib import sha256
from pathlib import Path
from threading import Event
from types import SimpleNamespace as NS
from unittest import TestCase,mock
from uuid import uuid4

from amadeus import web_component_peer_semantic308 as sem,web_component_formal_dual as f,web_component_formal_activation as a
from amadeus import web_component_formal_memory307 as m,web_component_operator_entry as entry
from amadeus.web_component_external_witness import ComponentExternalWitness
from amadeus.web_component_persistent_host import WitnessBoundStore
from amadeus.web_memory_component_index import ComponentMemoryIndex
from amadeus.web_component_multilingual_semantic import SemanticConfig,MultilingualEmbedding
from amadeus.web_amf2_runtime import LoopbackModel,LocalAccess
from amadeus.web_component_bridge_model import ComponentBridgeModel
from amadeus.web_pc_bridge import PCBridgeHub
from tools import component_owner_identity280 as ids,component_control_boot282 as boot,component_memory_grant307 as memsign
from tests import test_web_component_formal_dual280 as fixture
from tests import test_web_component_formal_memory307 as memfx
from research.clients.web_tls_fixture import make_test_pair
from research.clients.web_amf2_runtime213 import Browser

def uid():return str(uuid4())
def put(path,obj):
    path.write_bytes(boot.canonical(obj));os.chmod(path,0o600);return sha256(path.read_bytes()).hexdigest()
def lane(x):return {k:str(v) for k,v in x.items()}
def _pc_process(spec,ready,stop):
    """Own PC native writer/index/listener in a second interpreter."""
    try:
        with ExitStack() as st:
            p=spec;paths={k:Path(v) for k,v in p["paths"].items()}
            crypto=a.OpenSSLVerifier(p["openssl"],p["openssl_sha"])
            anchor=ids.installed_anchor(Path(p["root_public"]),p["root_pin"])
            profile=f.FormalDualProfile(anchor,p["enrollment"],p["boot_grant"],crypto)
            w=ComponentExternalWitness(paths["witness"],p["pair"])
            s=WitnessBoundStore(paths["data"],paths["floor"],pair=p["pair"],node="pc",witness=w);st.callback(s.close)
            led=f.FormalPeerLedger.open(paths["peer"],paths["peerfloor"],profile=profile,node="pc")
            signer=ids.EncryptedIdentitySigner(Path(p["pc_identity"]),"pc",p["enrollment"]["payload"]["roles"]["pc"]["key"],crypto,lambda:p["secret"])
            gate=f.FormalDualGate(s,w,led,profile,node_config_sha256=p["config_sha"],prepared_evidence_sha256=p["evidence_sha"],signer=signer,fence_check=lambda:None)
            st.callback(gate.close);gate.reconcile(p["cloud_port"],p["cloud_client_lane"])
            idx=ComponentMemoryIndex.initialize(Path(p["index"]),s);st.callback(idx.close)
            modelwire=memfx.Wire();st.callback(modelwire.stop)
            # Every HTTP embedding request is to our owned fake Ollama.
            original=MultilingualEmbedding.__init__
            def embed_init(inst,model,digest,dimension,*,cpu=True,port=11434,timeout=6.0):
                original(inst,model,digest,dimension,cpu=cpu,port=modelwire.server.server_port,timeout=timeout)
            st.enter_context(mock.patch.object(MultilingualEmbedding,"__init__",embed_init))
            st.enter_context(mock.patch.object(boot,"_root",return_value=Path(p["control"])))
            st.enter_context(mock.patch.object(boot,"admin_owned"))
            cfg=NS(digest=p["config_sha"],obj={"node":"pc","capabilities":{"llm":{"kind":"pc-local","model":m.MODEL},"memory":p["memory_flags"]}})
            model=LoopbackModel(m.MODEL)
            memory=m.installed(gate,profile,cfg,model);st.callback(memory.close)
            peer=sem.InstalledSemanticPeer(gate,other_ports=(p["cloud_port"],))
            sc=p["browser"];b=NS(port=0,cert=sc["cert"],key=sc["key"])
            with entry.internal_browser(b,"temporary-PC-browser",s,idx,w,gate,model,allow_text=True,
                    optional_memory=memory,optional_semantic_peer=peer) as server:
                day=server.daily
                @contextmanager
                def access():
                    with gate.admitted():memory.check();yield
                result=day.build_semantic(LocalAccess("pc",access))
                ready.put(("ready",result["vectors"],len(modelwire.posts),os.getpid(),day.run.semantic is day.semantic_overlay))
                stop.wait(180)
                ready.put(("closed",len(modelwire.posts),all(k=="embed" and o.get("options",{}).get("num_gpu")==0 for k,o in modelwire.posts)))
    except BaseException:
        ready.put(("error",traceback.format_exc()));raise

class Remote308(TestCase):
    setUpClass=classmethod(fixture.FormalDual280.setUpClass.__func__)
    setUp=fixture.FormalDual280.setUp
    sign=fixture.FormalDual280.sign
    fence=fixture.FormalDual280.fence
    boot=fixture.FormalDual280.boot
    serve_peer=fixture.FormalDual280.serve
    def test_two_process_installed_semantic_bridge_and_stale_offline(self):
        pc=self.boot("pc");cl=self.boot("cloud");srv=self.serve_peer("cloud")
        pc.reconcile(srv.server_port,self.lanes["cloud"][1])
        source=cl.store.references("user",mode="normal")[1][0]
        # Explicit independent grant; same profile, different approving UUID.
        with socket.socket() as sock:
            sock.bind(("127.0.0.1",0));port=sock.getsockname()[1]
        proposal=dict(format=sem.FMT,scope=sem.SCOPE,boot_binding=cl.binding,pair=self.pair,epoch=self.epoch,
                      owner=self.e["roles"]["owner"]["authority"],approval=uid(),from_ms=self.g["from_ms"],until_ms=self.g["until_ms"],
                      channels=["qq","web"],port=port,embedding=sem.fingerprint(SemanticConfig(m.EMBED,memfx.DIGEST,m.DIMS,enabled=True)))
        env=sem.sign_enrolled_owner(self.profile,proposal,self.base/"owner",lambda:self.secret,confirmed_digest=a.digest(proposal))
        self.assertEqual(sem.verify(cl,env),proposal)
        with self.assertRaises(ValueError):sem.verify(cl,{**env,"payload":{**proposal,"port":port+1}})
        roots={}
        for node in ("pc","cloud"):
            root=self.t/("control-"+node);root.mkdir(mode=0o700);roots[node]=root
            pin=put(root/"semantic-peer-grant-308.json",env)
            put(root/"semantic-peer-308.json",dict(format=sem.INSTALL,node=node,grant_sha256=pin,lane=lane(self.lanes["pc"][0 if node=="pc" else 1])))
        flags=memfx.flags(semantic=True)
        p=dict(format=m.FMT,scope="local-pc-ordinary-source-memory",pair=self.pair,epoch=self.epoch,
               owner=self.e["roles"]["owner"]["authority"],boot_binding=cl.binding,config_sha256=self.g["config_sha256"]["pc"],
               model=m.MODEL,weights=memfx.WEIGHTS,features=flags,embedding=dict(model=m.EMBED,digest=memfx.DIGEST,dimension=m.DIMS,
                 cpu=True,maintenance=False,source_scope="ordinary-user-agenda-only"),from_ms=self.g["from_ms"],until_ms=self.g["until_ms"])
        memory=memsign.sign(self.profile,p,self.base/"owner",m.review(p),lambda:self.secret)
        put(roots["pc"]/m.GRANT,memory)
        bdir=self.t/"pc-browser";bdir.mkdir(mode=0o700);pc_browser,_=make_test_pair(bdir)
        child_spec=dict(paths={k:str(v) for k,v in self.files["pc"].items()},openssl=str(self.crypto.path),openssl_sha=self.crypto.sha,
              root_public=str(self.base/"root"/"public.json"),root_pin=self.anchor.pinned_sha256,
              enrollment=self.en,boot_grant=self.grant,pair=self.pair,pc_identity=str(self.base/"pc"),secret=self.secret,
              config_sha=self.g["config_sha256"]["pc"],evidence_sha=self.g["evidence_sha256"]["pc"],cloud_port=srv.server_port,
              cloud_client_lane=lane(self.lanes["cloud"][1]),index=str(self.t/"pc-index.db"),control=str(roots["pc"]),
              memory_flags=flags,browser=lane(pc_browser))
        pc.close();pc.store.close() # only the spawned PC owns its state now.
        ctx=mp.get_context("spawn");ready=ctx.Queue();stop=ctx.Event();proc=ctx.Process(target=_pc_process,args=(child_spec,ready,stop))
        proc.start()
        def cleanup():
            stop.set();proc.join(25)
            if proc.is_alive():proc.terminate();proc.join(5)
            ready.close();ready.join_thread()
        self.addCleanup(cleanup)
        result=ready.get(timeout=100);self.assertEqual(result[0],"ready",result);self.assertEqual(result[1],1);self.assertTrue(result[4]);self.assertNotEqual(result[3],os.getpid())
        with mock.patch.object(boot,"_root",return_value=roots["cloud"]),mock.patch.object(boot,"admin_owned"):
            with self.assertRaisesRegex(ValueError,"separate_private_port"):sem.InstalledSemanticPeer(cl,other_ports=(port,))
            peer=sem.InstalledSemanticPeer(cl,other_ports=())
        index=ComponentMemoryIndex.initialize(self.t/"cl-index.db",cl.store);self.addCleanup(index.close)
        bdir=self.t/"cloud-browser";bdir.mkdir(mode=0o700);sc,_=make_test_pair(bdir)
        cfg=NS(port=0,cert=sc["cert"],key=sc["key"]);hub=PCBridgeHub();model=ComponentBridgeModel(hub,"synthetic-bridge308")
        def packet(seq,**kw):
            return dict(dict(version=1,instance="a"*32,seq=seq,node_name="synthetic-pc308",llm_models=[model.model],
                        memory_plan_models=[model.model],history_window_models=[model.model],history_window_weights={model.model:"b"*64},
                        asr_models=[],tts_voices=[],active=None,finish=None,pull=False),**kw)
        seq=0
        with mock.patch.object(boot,"admin_owned"),entry.internal_browser(cfg,"temporary-cloud-browser",cl.store,index,self.witness["cloud"],cl,model,
                  allow_text=True,optional_semantic_peer=peer) as server:
            run=server.daily.run;overlay=run.semantic;self.assertIs(overlay,peer.active)
            access=LocalAccess("web",cl.admitted);cancel=Event()
            prompt="以前の観測施設に付けていた識別記号を覚えている？"
            # Native lexical may miss the foreign-language paraphrase; the
            # signed PC returns exact Ref and finite score, never original text.
            calls=[];old=overlay._call
            def observed(pkt,timeout):
                self.assertFalse(cl.lock._is_owned());self.assertFalse(cl.store._lock._is_owned())
                calls.append(pkt)
                ans=old(pkt,timeout)
                self.assertNotIn("quote",a._json(ans));self.assertNotIn("text",a._json(ans))
                return ans
            with mock.patch.object(overlay,"_call",side_effect=observed):
                # A changed actual question is refused before embedding; the
                # signed request hash is deliberately tested over real TLS.
                def changed(pkt,timeout):
                    if pkt["query"] is not None:pkt={**pkt,"query":{**pkt["query"],"prompt":"tampered synthetic current question"}}
                    return observed(pkt,timeout)
                with mock.patch.object(overlay,"_call",side_effect=changed):
                    bad=overlay.prepare(access,prompt=prompt,queries=(),roles=sem.RAW_ROLES,cancel=cancel)
                    self.assertEqual(bad.state,"remote_peer_refused")
                calls.clear()
                prepared=overlay.prepare(access,prompt=prompt,queries=(),roles=sem.RAW_ROLES,cancel=cancel)
                self.assertEqual(prepared.state,"candidate",prepared.state);self.assertIn(source,{c.ref for c in prepared.candidates})
                self.assertIsNone(calls[0]["query"]);self.assertEqual(set(calls[1]["query"]),{"channel","prompt","queries","roles","limit"})
                self.assertEqual(calls[1]["query"]["prompt"],prompt)
                self.assertNotIn(prompt,a._json(calls[1]["signed"]))
                with self.assertRaises(ValueError):old(calls[1],3) # challenge already consumed
                with cl.admitted():
                    h=overlay.consume(prepared,(),access,roles=sem.RAW_ROLES,limit=5,cancel=cancel,semantic_query=prompt)
                    self.assertIn(source,h.semantic_only)
                    with self.assertRaises(ValueError):overlay.consume(prepared,(),access,roles=sem.RAW_ROLES,limit=5,cancel=cancel,semantic_query=prompt)
                stale=overlay.prepare(access,prompt=prompt,queries=(),roles=sem.RAW_ROLES,cancel=cancel)
                withdrawn=overlay.prepare(access,prompt=prompt,queries=(),roles=sem.RAW_ROLES,cancel=cancel)
                # Same actual shared bridge and ordinary QQ runtime contract (no live Tencent).
                seq+=1;hub.exchange(packet(seq))
                op=uid()
                with ThreadPoolExecutor(1) as pool:
                    fut=pool.submit(run.generate,LocalAccess("qq",cl.admitted),op_id=op,prompt=prompt,cancel=cancel,semantic_only_opt_in=True)
                    try:
                        deadline=time.monotonic()+40;job=None
                        while time.monotonic()<deadline:
                            if fut.done():fut.result();self.fail("no model job")
                            seq+=1;job=hub.exchange(packet(seq,pull=True))["job"]
                            if job is not None:break
                            time.sleep(.1)
                        self.assertIsNotNone(job);self.assertEqual(job["kind"],"local_history_llm")
                        context=job["payload"]["messages"][0]["content"]
                        self.assertIn("ZK-427",context);self.assertIn("语义",context)
                        seq+=1;hub.exchange(packet(seq,active={"id":job["id"],"claim":job["claim"]},
                            finish={"result":{"answer":"識別記号はZK-427。｜识别记号为ZK-427。"}}))
                        result=fut.result(15)
                        self.assertIn(source,cl.store.describe(result["answer"],mode="normal").parents)
                        self.assertGreaterEqual(result["semanticCandidateCount"],1)
                        self.assertEqual(calls[-1]["query"]["channel"],"qq")
                    finally:cancel.set()
                n=len(calls)
                unindexed=overlay.prepare(access,prompt=prompt,queries=(),roles=sem.ASSISTANT_ROLES,cancel=Event())
                self.assertEqual(unindexed.state,"remote_peer_unindexed");self.assertEqual(len(calls),n)
                # Just-committed cloud turn has not synced to PC. Prepared
                # old revision cannot be consumed and the next hello will
                # refuse before that question leaves the cloud.
                cancel=Event()
                with cl.admitted():
                    h=overlay.consume(stale,(),access,roles=sem.RAW_ROLES,limit=5,cancel=cancel,semantic_query=prompt)
                    self.assertEqual(h.fallback,"remote_peer_stale");self.assertFalse(h.semantic_candidates)
                n=len(calls);unsettled=overlay.prepare(access,prompt=prompt,queries=(),roles=sem.RAW_ROLES,cancel=cancel)
                self.assertEqual(unsettled.state,"remote_peer_unsynced");self.assertEqual(len(calls),n+1);self.assertIsNone(calls[-1]["query"])
                n=len(calls);private=LocalAccess("web",cl.admitted,mode="private")
                self.assertEqual(overlay.prepare(private,prompt=prompt,queries=(),roles=sem.RAW_ROLES,cancel=cancel).state,"remote_peer_unauthorized")
                with self.assertRaises(ValueError):run.generate(private,op_id=uid(),prompt=prompt)
                self.assertEqual(len(calls),n)
                # Actual HTTPS Daily response exposes the lexical fallback,
                # with no new PC query on unconcretely related greeting.
                b=Browser(server,sc["ca"]);self.assertEqual(b.post("login",{"password":"temporary-cloud-browser","device_name":"fixture308"})[0],200)
                with closing(HTTPSConnection("127.0.0.1",server.server_port,context=b.ssl,timeout=10)) as c:
                    c.request("GET","/live.js");r=c.getresponse();js=r.read().decode("utf8")
                    self.assertEqual(r.status,200);self.assertIn("双端记忆尚未同步",js)
                def browser_round(text):
                    nonlocal seq
                    with ThreadPoolExecutor(1) as pool:
                        seq+=1;hub.exchange(packet(seq))
                        fut=pool.submit(b.post,"current76/new",{"op_id":uid(),"text":text,"confirm_current_text":True})
                        until=time.monotonic()+15;job=None
                        while time.monotonic()<until:
                            if fut.done():self.fail(str(fut.result()))
                            seq+=1;job=hub.exchange(packet(seq,pull=True))["job"]
                            if job is not None:break
                            time.sleep(.05)
                        self.assertIsNotNone(job)
                        seq+=1;hub.exchange(packet(seq,active={"id":job["id"],"claim":job["claim"]},
                                            finish={"result":{"answer":"分かった。｜知道了。"}}))
                        st,data=fut.result(12);self.assertEqual(st,200,data)
                    st,show=b.post("current76/show",{"turn":data["turn"]});self.assertEqual(st,200,show);return show["meta"]
                meta=browser_round(prompt)
                self.assertEqual(meta["semantic_recall"],{"source":"lexical","state":"remote_peer_unsynced","partial":True})
                before=len(calls);self.assertNotIn("semantic_recall",browser_round("你好"));self.assertEqual(before,len(calls))
                # PC independent manifest removal stays revoked, even if the
                # cloud knows a previously valid key and current nonce.
                grant_path=roots["pc"]/"semantic-peer-grant-308.json";grant_bytes=grant_path.read_bytes();grant_path.unlink()
                before=len(calls);denied=overlay.prepare(access,prompt=prompt,queries=(),roles=sem.RAW_ROLES,cancel=cancel)
                self.assertEqual(denied.state,"remote_peer_refused");self.assertEqual(len(calls),before+1)
                grant_path.write_bytes(grant_bytes);os.chmod(grant_path,0o600)
                self.assertEqual(overlay.prepare(access,prompt=prompt,queries=(),roles=sem.RAW_ROLES,cancel=cancel).state,"remote_peer_refused")
                # Shutdown only owned synthetic PC. Ordinary cloud lexical
                # is still eligible; there is no retry or external fallback.
                stop.set();proc.join(40);self.assertFalse(proc.is_alive())
                final=ready.get(timeout=5);self.assertEqual(final[0],"closed",final);self.assertTrue(final[2]);self.assertEqual(proc.exitcode,0)
                offline=overlay.prepare(access,prompt=prompt,queries=("ZK-427",),roles=sem.RAW_ROLES,cancel=cancel)
                self.assertEqual(offline.state,"remote_peer_offline")
                with cl.admitted():
                    h=overlay.consume(offline,("ZK-427",),access,roles=sem.RAW_ROLES,limit=5,cancel=cancel,semantic_query=prompt)
                    self.assertIn(source,h.lexical_refs);self.assertFalse(h.semantic_candidates);self.assertTrue(h.partial)
                # Source withdrawn locally after prefetch cannot reappear
                # under a previous valid signed remote reply.
                with cl.admitted():
                    cl.store.withdraw(uid(),"turn",source.operation,mode="normal")
                    h=overlay.consume(withdrawn,(),access,roles=sem.RAW_ROLES,limit=5,cancel=cancel,semantic_query=prompt)
                    self.assertEqual(h.fallback,"remote_peer_stale");self.assertNotIn(source,h.refs)
                # Grant removed locally means no future query or handshake.
                (roots["cloud"]/"semantic-peer-grant-308.json").unlink()
                n=len(calls);self.assertEqual(overlay.prepare(access,prompt=prompt,queries=(),roles=sem.RAW_ROLES,cancel=cancel).state,"remote_peer_unauthorized")
                self.assertEqual(len(calls),n)