"""True disposable TLS CSR/cert issuance, pinned loopback and owner-enrolled dual challenge."""
from contextlib import closing
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from unittest import TestCase
import os,ssl
from tests import test_web_component_formal_dual280 as base
from tools import component_tls_workflow304 as w
from amadeus import web_component_formal_dual as f,web_component_formal_activation as a,web_private_tls as tls
class Handler(BaseHTTPRequestHandler):
    def log_message(self,*args):pass
    def do_GET(self):
        self.send_response(200);self.send_header("Content-Length","2");self.end_headers();self.wfile.write(b"ok")
class Workflow304(TestCase):
    setUpClass=classmethod(base.FormalDual280.setUpClass.__func__)
    sign=base.FormalDual280.sign;fence=base.FormalDual280.fence;boot=base.FormalDual280.boot;serve=base.FormalDual280.serve
    def setUp(self):
        if self._testMethodName=="test_full_eight_leaf_real_ca_and_signed_pair":base.FormalDual280.setUp(self)
        # Real protected test roots, kept outside source/installed control. On
        # Windows the default Temp ancestors are not suitable for secret files.
        root=Path.home().resolve() if os.name=="nt" else None
        self.folder=Path(self.enterContext(TemporaryDirectory(prefix="amadeus304-test-",dir=root))).resolve()
        self.seen=[];self.paths={};self.request={}
        for n in w.HOSTS:
            self.paths[n]=self.folder/("node-"+n)
            self.request[n]=w.create_requests(n,self.paths[n],self.folder/(n+".public.json"),self.crypto,
                       lambda s:s,self.seen.append)
    def test_full_eight_leaf_real_ca_and_signed_pair(self):
        req=self.request
        self.assertEqual([len(req[n]["roles"]) for n in w.HOSTS],[4,4])
        keys=[v["spki_sha256"] for n in w.HOSTS for v in req[n]["roles"].values()];self.assertEqual(len(set(keys)),8)
        issued=w.issue(self.folder/"offline-ca",self.folder/"issued.json",req["pc"]["csr_bundle"],req["pc"]["sha256"],
                 req["cloud"]["csr_bundle"],req["cloud"]["sha256"],30,self.crypto,lambda s:s,lambda:self.secret,self.seen.append)
        doc=w.validate_issued(w.decode_json((self.folder/"issued.json").read_bytes()))
        self.assertEqual(len(doc["lanes"]),5);self.assertEqual(sum(len(x["certs"]) for x in doc["lanes"].values()),8)
        self.assertNotIn(self.secret,str(self.seen));self.assertNotIn("PRIVATE KEY",str(self.seen))
        self.assertNotIn(b"PRIVATE KEY",(self.folder/"issued.json").read_bytes())
        result={}
        for n in w.HOSTS:
            out=self.folder/(n+".config.json")
            w.install_public(self.paths[n],n,req[n]["csr_bundle"],req[n]["sha256"],issued["certificate_bundle"],issued["sha256"],out,
                  self.crypto,lambda v:v,self.seen.append)
            result[n]=w.decode_json(out.read_bytes())
            self.assertFalse(result[n]["starts_service"]);self.assertFalse(result[n]["trust_installed"])
            # Browser leaf chain accepted in runtime SSL context.
            ctx=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            ctx.load_cert_chain(result[n]["target"]["browser_cert"],result[n]["target"]["browser_key"],password=lambda:"")
        self.assertEqual(result["pc"]["qq"]["lane"],result["pc"]["setup"]["server_lane"])
        self.assertEqual(result["cloud"]["qq"]["peer_lane"],result["cloud"]["setup"]["client_lane"])
        # Native sync uses a distinct trust root and local keys, real mTLS.
        def mtls(n):
            s=result[n]["sync"];return dict(ca=s["ca"],cert=s["cert"],key=s["key"],peer_sha256=s["peer_pin"])
        srv=tls.make_server(Handler,host="127.0.0.1",port=0,**mtls("cloud"));t=Thread(target=srv.serve_forever,kwargs={"poll_interval":.02},daemon=True);t.start()
        self.addCleanup(srv.server_close);self.addCleanup(t.join,3);self.addCleanup(srv.shutdown)
        with tls.connect(host="127.0.0.1",port=srv.server_port,**mtls("pc")) as conn:
            conn.request("GET","/")
            with conn.getresponse() as response:self.assertEqual(response.read(),b"ok")
        wrong=result["pc"]["setup"]["client_lane"]
        with self.assertRaises(OSError):tls.connect(host="127.0.0.1",port=srv.server_port,**wrong)
        # New TLS pins feed the actual signed owner-enrolled dual startup.
        for n in w.HOSTS:
            lane=doc["lanes"]["admit-"+n]
            self.e["lanes"][n]={"ca_pin":lane["ca_pin"],"server_pin":lane["certs"]["admit-"+n+"-server"]["cert_pin"],
                                "client_pin":lane["certs"]["admit-"+n+"-client"]["cert_pin"]}
            peer="cloud" if n=="pc" else "pc"
            self.lanes[n]=(result[n]["setup"]["server_lane"],result[peer]["setup"]["client_lane"])
        self.en=self.sign("enrollment",self.e);self.g["enrollment"]=a.digest(self.en);self.grant=self.sign("boot-grant",self.g)
        self.profile=f.FormalDualProfile(self.anchor,self.en,self.grant,self.crypto)
        pc=self.boot("pc");cl=self.boot("cloud");server=self.serve("cloud")
        pc.reconcile(server.server_port,result["pc"]["setup"]["client_lane"])
        self.assertIsNone(pc.require_ready());self.assertIsNone(cl.require_ready())
        # Reverse direction uses separately pinned leaf and CA.
        reverse=self.serve("pc");cl.reconcile(reverse.server_port,result["cloud"]["setup"]["client_lane"])
        self.assertIsNone(cl.require_ready())
        # Reuse the already issued and locally installed files is forbidden.
        with self.assertRaises(ValueError):w.install_public(self.paths["pc"],"pc",req["pc"]["csr_bundle"],req["pc"]["sha256"],
             issued["certificate_bundle"],issued["sha256"],self.folder/"new-config.json",self.crypto,lambda s:s,self.seen.append)
    def test_refusal_unreviewed_csr_or_existing_target(self):
        req=self.request;target=self.folder/"should-not-create"
        with self.assertRaisesRegex(ValueError,"digest_mismatch"):
            w.issue(target,self.folder/"unused.json",req["pc"]["csr_bundle"],"0"*64,req["cloud"]["csr_bundle"],req["cloud"]["sha256"],30,
                self.crypto,lambda s:s,lambda:self.fail("password"),self.seen.append)
        self.assertFalse(target.exists())
        with self.assertRaisesRegex(ValueError,"review_required"):
            w.issue(target,self.folder/"unused.json",req["pc"]["csr_bundle"],req["pc"]["sha256"],req["cloud"]["csr_bundle"],req["cloud"]["sha256"],30,
                self.crypto,lambda s:"no",lambda:self.fail("password"),self.seen.append)
        self.assertFalse(target.exists())
        with self.assertRaises(ValueError):w.create_requests("pc",self.paths["pc"],self.folder/"different.json",self.crypto,lambda s:s,self.seen.append)
