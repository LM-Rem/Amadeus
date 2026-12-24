"""True synthetic pinned mTLS between two isolated component stores."""
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from unittest import TestCase
from uuid import uuid4
import ssl

from amadeus.web_memory_component_store import ComponentStore
from amadeus.web_component_transport import ComponentLink,PeerReceipt,ROUTE,HOST
from amadeus import web_private_tls as tls, web_transport as wire
from research.clients.web_tls_fixture import make_test_pair


class ComponentTransport(TestCase):
    def setUp(self):
        root=Path(self.enterContext(TemporaryDirectory())).resolve()
        self.root=root;pair=str(uuid4());certs=root/"certs";certs.mkdir()
        self.cloud_cfg,self.pc_cfg=make_test_pair(certs)
        self.cloud=ComponentStore.initialize(root/"cloud.db",root/"cloud.floor",pair=pair,node="cloud")
        self.pc=ComponentStore.initialize(root/"pc.db",root/"pc.floor",pair=pair,node="pc")
        self.addCleanup(self.cloud.close);self.addCleanup(self.pc.close)
        self.c=ComponentLink(self.cloud,PeerReceipt.initialize(root/"cloud.receipt",self.cloud))
        self.p=ComponentLink(self.pc,PeerReceipt.initialize(root/"pc.receipt",self.pc))
        self.server=self.enterContext(self.c.listener(port=0,config=self.cloud_cfg))
        self.t=Thread(target=self.server.serve_forever,kwargs={"poll_interval":.02},daemon=True);self.t.start()
        self.addCleanup(self.stop)
    def stop(self):
        self.server.shutdown();self.t.join(2)
    def sync(self):
        for i in range(20):
            s=self.p.sync_once(port=self.server.server_port,config=self.pc_cfg)
            if s["settled"]:return s
        self.fail("did not settle")
    @staticmethod
    def turn(store,text,parents=()):
        return store.append_turn(str(uuid4()),text,"はい。｜合成回复。",context=store.freeze(parents,mode="normal"),mode="normal")
    def post(self,obj,path=ROUTE,headers=None):
        with tls.connect(host=HOST,port=self.server.server_port,**self.pc_cfg) as cl:
            cl.request("POST",path,body=wire.dumps(obj),headers={"Content-Type":"application/json",**(headers or {})})
            with cl.getresponse() as r:
                return r.status,r.read()
    def test_real_batched_exchange_and_reverse_withdrawal(self):
        a,b=self.turn(self.cloud,"最早原话")
        for i in range(29):self.turn(self.cloud,"合成中间"+str(i))
        self.sync()
        newuser,newreply=self.turn(self.pc,"独立子轮",(b,))
        self.sync()
        self.assertEqual(self.cloud.read(newuser,mode="normal"),"独立子轮")
        stale=self.cloud.export(0,mode="normal")
        self.cloud.withdraw(str(uuid4()),"turn",a.operation,mode="normal")
        self.sync()
        self.pc.ingest(stale,authenticated_peer="cloud",mode="normal")
        for s in (self.pc,self.cloud):
            self.assertEqual(s.status(newreply,mode="normal"),"invalid")
            self.assertEqual(s.read(newuser,mode="normal"),"独立子轮")
            self.assertEqual(s.status(a,mode="normal"),"invalid")
        # Receipt survives a Link restart; no replay triggers new appends.
        before=self.pc.stats(mode="normal")["revision"]
        self.p=ComponentLink(self.pc,PeerReceipt(self.root/"pc.receipt",self.pc))
        self.assertTrue(self.sync()["settled"])
        self.assertEqual(self.pc.stats(mode="normal")["revision"],before)
    def test_lost_receipt_resync_is_idempotent(self):
        self.turn(self.pc,"只写入一次")
        request=self.p._offer(0)
        status,_=self.post(request)
        self.assertEqual(status,200) # client did not accept the response
        before=self.cloud.stats(mode="normal")["events"]
        self.sync()
        self.assertEqual(self.cloud.stats(mode="normal")["events"],before)
    def test_wrong_route_origin_pair_and_rollback_denied(self):
        self.turn(self.pc,"before");self.sync();obj=self.p._offer(0)
        self.assertEqual(self.post(obj,"/_private/replica/exchange")[0],404)
        self.assertEqual(self.post(obj,headers={"Origin":"https://127.0.0.1"})[0],403)
        self.assertEqual(self.post({**obj,"pair":str(uuid4())})[0],409)
        self.assertEqual(self.post({**obj,"head":0,"events":[]})[0],409)
        self.assertTrue(self.sync()["settled"])
    def test_wrong_server_pin_rejected_before_request(self):
        wrong=dict(self.pc_cfg);wrong["peer_sha256"]="ab"*32
        with self.assertRaises((ssl.SSLError,OSError)):
            self.p.sync_once(port=self.server.server_port,config=wrong)
        self.assertEqual(self.cloud.stats(mode="normal")["events"],0)
