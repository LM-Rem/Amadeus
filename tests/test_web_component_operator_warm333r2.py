"""Real warm cloud peer loss/recovery, strict authenticated error refusal.
Only disposable native stores, identities, TCP/HTTPS loopback and synthetic text.
"""
from contextlib import ExitStack,closing
from http.client import HTTPSConnection
from pathlib import Path
import socket,ssl
from threading import Thread
from types import SimpleNamespace as NS
from unittest import TestCase,mock
from uuid import uuid4

from amadeus import web_private_tls as tls
from amadeus.web_component_operator_entry import internal_browser,poll_admitted_peer,Unavailable
from amadeus.web_component_operator_services import advance,maintenance,signed_listener
from amadeus.web_component_synced_host import SyncSpec
from amadeus.web_component_transport import PeerReceipt
from amadeus.web_component_persistent_host import _ServiceLease
from amadeus.web_memory_component_index import ComponentMemoryIndex
from amadeus.p9_pilot import certificate_id
from research.clients.web_tls_fixture import make_test_pair,_leaf
from research.clients.web_amf2_runtime213 import Browser
from tests import test_web_component_formal_dual280 as support


class WarmErrors333r2(TestCase):
    def test_only_transport_handshake_marker_is_recoverable(self):
        gate,native=mock.Mock(),mock.Mock()
        gate.reconcile.side_effect=tls.ColdPeerUnavailable("cold_peer_transport_unavailable")
        poll_admitted_peer(gate,19444,{},native)
        native.exchange.assert_not_called()
        gate.require_ready.assert_called_once()

    def test_authentication_and_post_handshake_failures_propagate(self):
        for error in (ValueError("activation_bad_signature"),ValueError("enrolled_dual_tls_pin_binding"),
                      ssl.SSLCertVerificationError("bad_leaf"),ssl.SSLError("TLS alert"),
                      ConnectionRefusedError("post-handshake transport"),ConnectionAbortedError("post-handshake abort"),
                      ConnectionResetError("post-handshake reset"),ssl.SSLEOFError("post-handshake EOF"),
                      TimeoutError("post-handshake timeout")):
            with self.subTest(kind=type(error)):
                gate,native=mock.Mock(),mock.Mock()
                gate.reconcile.side_effect=error
                with self.assertRaises(type(error)) as caught:poll_admitted_peer(gate,19444,{},native)
                self.assertIs(caught.exception,error)
                native.exchange.assert_not_called()
                gate.require_ready.assert_not_called()

    def test_transport_failure_does_not_skip_existing_gate_checks(self):
        for err,recovered in (("enrolled_dual_peer_withdrawal_pending",True),
                              ("enrolled_dual_cold_peer_required",True),
                              ("enrolled_dual_fence_required",False)):
            gate,native=mock.Mock(),mock.Mock()
            gate.reconcile.side_effect=tls.ColdPeerUnavailable("cold_peer_transport_unavailable")
            gate.require_ready.side_effect=ValueError(err)
            if recovered:poll_admitted_peer(gate,19444,{},native)
            else:
                with self.assertRaisesRegex(ValueError,err):poll_admitted_peer(gate,19444,{},native)
            gate.require_ready.assert_called_once()


class WarmWire333r2(TestCase):
    @classmethod
    def setUpClass(cls):
        support.FormalDual280.setUpClass();cls.addClassCleanup(support.FormalDual280.doClassCleanups)

    def fixture(self):
        h=support.FormalDual280();h.setUp();self.addCleanup(h.doCleanups)
        return h,h.boot("pc"),h.boot("cloud")

    def listener(self,stack,gate,lane):
        srv=signed_listener(gate,lane,0);stack.callback(srv.server_close)
        th=Thread(target=srv.serve_forever,kwargs={"poll_interval":.02},daemon=True);th.start()
        stack.callback(lambda:(srv.shutdown(),th.join(4)))
        return srv

    def test_actual_warm_cloud_eof_browser_write_and_native_recovery(self):
        h,pc,cloud=self.fixture()
        with ExitStack() as st:
            ps=self.listener(st,pc,h.lanes["pc"][0]);cs=self.listener(st,cloud,h.lanes["cloud"][0])
            with closing(socket.socket(socket.AF_INET,socket.SOCK_STREAM)) as so:
                so.bind(("127.0.0.1",0));sync_port=so.getsockname()[1]
            sd=h.t/"warm-native-tls";sd.mkdir(mode=0o700);sc,cc=make_test_pair(sd)
            native={}
            for node,other,g,local,peer in (("cloud","pc",cloud,sc,cc),("pc","cloud",pc,cc,sc)):
                d=h.t/(node+"-warm-receipt");d.mkdir(mode=0o700);rp=d/"receipt.db";store=h.stores[node]
                PeerReceipt.initialize(rp,store);lease=st.enter_context(_ServiceLease(store.path.parent))
                cfg=NS(node=node,pair=h.pair,state=store.path.parent,floor=store.floor,
                       witness=h.witness[node].path,cert=h.lanes[node][0]["cert"])
                spec=SyncSpec(h.pair,node,other,rp,local["ca"],local["cert"],local["key"],
                              certificate_id(local["cert"]),certificate_id(peer["cert"]),sync_port)
                native[node]=st.enter_context(maintenance(spec,cfg,g,lease))
            self.assertTrue(advance(pc,cs.server_port,h.lanes["cloud"][1],native["pc"]))
            poll_admitted_peer(cloud,ps.server_port,h.lanes["pc"][1],native["cloud"])
            self.assertIsNone(cloud.require_ready())
            d=h.t/"warm-browser";d.mkdir(mode=0o700);bc,_=make_test_pair(d)
            idx=ComponentMemoryIndex.initialize(h.t/"warm-index.db",h.stores["cloud"]);st.callback(idx.close)
            cfg=NS(port=0,cert=bc["cert"],key=bc["key"])
            pw="synthetic-warm-browser-pass"
            with internal_browser(cfg,pw,h.stores["cloud"],idx,h.witness["cloud"],cloud,Unavailable(),allow_text=False) as server:
                b=Browser(server,bc["ca"])
                self.assertEqual(b.post("login",{"password":pw,"device_name":"synthetic"})[0],200)
                def get(path):
                    with closing(HTTPSConnection("127.0.0.1",server.server_port,context=b.ssl,timeout=5)) as c:
                        c.request("GET",path,headers=b.headers);res=c.getresponse();return res.status,res.read()

                # Real TCP accepts a forwarded ClientHello, then shuts down
                # the TLS handshake with empty EOF, like a vanished SSH target.
                raw=st.enter_context(closing(socket.socket(socket.AF_INET,socket.SOCK_STREAM)))
                raw.settimeout(5);raw.bind(("127.0.0.1",0));raw.listen(1)
                server_code=[]
                def gone():
                    with closing(raw.accept()[0]) as peer:
                        peer.settimeout(5)
                        if peer.recv(65536):
                            peer.shutdown(socket.SHUT_WR)
                            try:
                                while peer.recv(65536):pass
                            except (ConnectionResetError,ConnectionAbortedError):pass
                            server_code.append("eof")
                worker=Thread(target=gone,daemon=True);worker.start()
                original=tls._PeerConnection.connect;markers=[]
                def recorded(conn):
                    try:return original(conn)
                    except tls.ColdPeerUnavailable as e:
                        markers.append(e.__cause__);raise
                try:
                    with mock.patch.object(tls._PeerConnection,"connect",recorded),\
                         mock.patch.object(native["cloud"],"exchange",wraps=native["cloud"].exchange) as exchanged:
                        poll_admitted_peer(cloud,raw.getsockname()[1],h.lanes["pc"][1],native["cloud"])
                        exchanged.assert_not_called()
                finally:worker.join(6)
                self.assertEqual(server_code,["eof"])
                self.assertEqual(len(markers),1)
                self.assertIsInstance(markers[0],ssl.SSLEOFError)
                self.assertIsNone(cloud.require_ready())
                key=str(uuid4())
                status,data=b.post("agenda",{"op_id":key,"title":"synthetic-warm-offline","date":"2026-12-27"})
                self.assertEqual((status,data.get("id")),(200,key),data)
                status,body=get("/api/state")
                self.assertEqual(status,200)
                self.assertIn(b"synthetic-warm-offline",body)
                self.assertLess(h.stores["pc"].stats(mode="normal")["received"],
                                h.stores["cloud"].stats(mode="normal")["head"])
                # Forwarding becomes available. Re-establish fresh signed
                # maintenance and transfer the actual offline-written event.
                poll_admitted_peer(cloud,ps.server_port,h.lanes["pc"][1],native["cloud"])
                self.assertTrue(advance(pc,cs.server_port,h.lanes["cloud"][1],native["pc"]))
                self.assertEqual(h.stores["pc"].stats(mode="normal")["received"],
                                 h.stores["cloud"].stats(mode="normal")["head"])
                self.assertIsNone(cloud.require_ready())
                self.assertIn(b"synthetic-warm-offline",get("/api/state")[1])

    def test_actual_same_ca_wrong_leaf_still_fatal_after_admission(self):
        h,pc,cloud=self.fixture()
        with ExitStack() as st:
            good=self.listener(st,pc,h.lanes["pc"][0])
            native=mock.Mock()
            poll_admitted_peer(cloud,good.server_port,h.lanes["pc"][1],native)
            self.assertIsNone(cloud.require_ready())
            native.exchange.reset_mock()
            # A different synthetic server leaf has the exact same CA and IP
            # SAN; genuine certificate-chain validation passes, pin must fail.
            orig=h.lanes["pc"][0];folder=Path(orig["ca"]).parent
            alt=_leaf(folder,str(h.crypto.path),"warm-wrong-leaf",404,"serverAuth","IP:127.0.0.1")
            from http.server import BaseHTTPRequestHandler
            reached=[]
            class Never(BaseHTTPRequestHandler):
                def do_POST(self):reached.append(True);self.send_error(500)
            fake=tls.make_server(Never,host="127.0.0.1",port=0,**alt,
                                 peer_sha256=certificate_id(h.lanes["pc"][1]["cert"]))
            st.callback(fake.server_close)
            t=Thread(target=fake.serve_forever,kwargs={"poll_interval":.02},daemon=True);t.start()
            st.callback(lambda:(fake.shutdown(),t.join(4)))
            with self.assertRaisesRegex(ssl.SSLCertVerificationError,"paired_peer_certificate_required"):
                poll_admitted_peer(cloud,fake.server_port,h.lanes["pc"][1],native)
            native.exchange.assert_not_called()
            self.assertEqual(reached,[])

