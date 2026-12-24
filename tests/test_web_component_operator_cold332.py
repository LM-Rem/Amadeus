"""Cold-start wait for absent forwarded peer, without waiting on trust refusals."""
from contextlib import closing
import socket
import ssl
from threading import Thread
from unittest import TestCase,mock

from amadeus import web_private_tls as tls
from amadeus.web_component_operator_services import await_fresh_peer
from tests import test_web_component_formal_dual280 as support


class Cold332(TestCase):
    def connection(self):
        raw=mock.Mock()
        conn=tls._PeerConnection(19444,ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT),"a"*64,1)
        conn._context=mock.Mock()
        return conn,raw

    def test_connect_and_handshake_transport_errors_only_marked_in_scope(self):
        for stage,kind in (
            ("tcp",ConnectionRefusedError),("tcp",ConnectionResetError),
            ("tcp",ConnectionAbortedError),("tcp",TimeoutError),
            ("tls",ConnectionResetError),("tls",ConnectionAbortedError),
            ("tls",TimeoutError),("tls",ssl.SSLEOFError),
        ):
            with self.subTest(stage=stage,kind=kind):
                conn,raw=self.connection()
                e=kind("synthetic transport not ready")
                (raw.connect if stage=="tcp" else conn._context.wrap_socket).side_effect=e
                with mock.patch.object(tls.socket,"socket",return_value=raw):
                    with tls.cold_peer_connect_wait(),self.assertRaises(tls.ColdPeerUnavailable) as caught:
                        conn.connect()
                    self.assertIs(caught.exception.__cause__,e)
                    raw.close.assert_called_once()
                    with self.assertRaises(kind) as ordinary:
                        conn.connect()
                    self.assertIs(ordinary.exception,e)
                self.assertIsNone(conn.sock)

    def test_tls_cert_and_alert_are_not_marked(self):
        for e in (ssl.SSLCertVerificationError("synthetic_bad_ca"),
                  ssl.SSLError("synthetic_tls_alert"),OSError("synthetic_local_io")):
            with self.subTest(kind=type(e)):
                conn,raw=self.connection()
                conn._context.wrap_socket.side_effect=e
                with mock.patch.object(tls.socket,"socket",return_value=raw),tls.cold_peer_connect_wait():
                    with self.assertRaises(type(e)) as caught:conn.connect()
                self.assertIs(caught.exception,e)
                raw.close.assert_called_once()
                self.assertIsNone(conn.sock)

    def test_real_pin_check_is_not_marked(self):
        conn,raw=self.connection()
        secured=conn._context.wrap_socket.return_value
        secured.getpeercert.side_effect=lambda binary_form=False:(
            b"synthetic wrong pinned DER" if binary_form else {"subjectAltName":(("IP Address","127.0.0.1"),)})
        with mock.patch.object(tls.socket,"socket",return_value=raw),tls.cold_peer_connect_wait():
            with self.assertRaisesRegex(ssl.SSLCertVerificationError,"paired_peer_certificate_required"):
                conn.connect()
        secured.close.assert_called_once()
        self.assertIsNone(conn.sock)

    def test_wait_retry_no_unauthenticated_native_exchange_and_stop(self):
        gate,native,stop=mock.Mock(),mock.Mock(),mock.Mock()
        stop.is_set.return_value=False
        stop.wait.return_value=True
        gate.reconcile.side_effect=tls.ColdPeerUnavailable("cold_peer_transport_unavailable")
        self.assertFalse(await_fresh_peer(gate,19444,{},native,stop))
        native.exchange.assert_not_called()
        gate.require_ready.assert_not_called()
        stop.wait.assert_called_once_with(1)
        stop.is_set.return_value=True
        gate.reconcile.reset_mock()
        self.assertFalse(await_fresh_peer(gate,19444,{},native,stop))
        gate.reconcile.assert_not_called()

    def test_fatal_or_post_handshake_errors_do_not_wait_even_when_cold(self):
        for stage,e in (
            ("signed",ValueError("enrolled_dual_peer_binding")),
            ("signed",ValueError("activation_bad_signature")),
            ("signed",ValueError("enrolled_dual_tls_pin_binding")),
            ("signed",ssl.SSLCertVerificationError("synthetic_bad_ca")),
            ("signed",ssl.SSLError("synthetic_tls_alert")),
            ("signed",ConnectionResetError("synthetic HTTP connection reset after handshake")),
            ("native",ssl.SSLEOFError("synthetic post-handshake HTTP EOF")),
            ("native",ConnectionAbortedError("synthetic post-handshake HTTP abort")),
        ):
            with self.subTest(stage=stage,error=e):
                gate,native,stop=mock.Mock(),mock.Mock(),mock.Mock()
                stop.is_set.return_value=False
                (gate.reconcile if stage=="signed" else native.exchange).side_effect=e
                with self.assertRaises(type(e)) as caught:
                    await_fresh_peer(gate,19444,{},native,stop)
                self.assertIs(caught.exception,e)
                stop.wait.assert_not_called()
                gate.require_ready.assert_not_called()

    def test_stop_after_success_prevents_browser_start(self):
        gate,native,stop=mock.Mock(),mock.Mock(),mock.Mock()
        stop.is_set.side_effect=[False,True]
        self.assertFalse(await_fresh_peer(gate,19444,{},native,stop))
        gate.require_ready.assert_called_once()
        stop.wait.assert_not_called()


class WireCold332(TestCase):
    @classmethod
    def setUpClass(cls):
        support.FormalDual280.setUpClass()
        cls.addClassCleanup(support.FormalDual280.doClassCleanups)

    def pair(self):
        h=support.FormalDual280()
        h.setUp()
        self.addCleanup(h.doCleanups)
        return h,h.boot("pc"),h.boot("cloud")

    def test_premature_tcp_accept_then_actual_signed_loopback(self):
        h,pc,cloud=self.pair()
        good=h.serve("cloud")
        native,stop=mock.Mock(),mock.Mock()
        stop.is_set.return_value=False
        # Model a listener accepting forwarded TCP before the peer is ready.
        # Consume only the synthetic ClientHello, then close without a TLS reply.
        with closing(socket.socket(socket.AF_INET,socket.SOCK_STREAM)) as raw:
            raw.settimeout(5)
            raw.bind(("127.0.0.1",0));raw.listen(1)
            closed=[]
            def no_peer():
                with closing(raw.accept()[0]) as early:
                    early.settimeout(5);early.recv(4096)
                closed.append(True)
            t=Thread(target=no_peer,daemon=True);t.start()
            original=pc.reconcile
            ports=[raw.getsockname()[1],good.server_port]
            def waiting(_port,lane):
                return original(ports.pop(0),lane)
            def wait(seconds):
                self.assertEqual(seconds,1)
                self.assertFalse(pc.status()["peer_mutually_verified"])
                self.assertFalse(cloud.status()["peer_mutually_verified"])
                native.exchange.assert_not_called()
                with self.assertRaisesRegex(ValueError,"cold_peer"):
                    pc.require_ready()
                return False
            stop.wait.side_effect=wait
            try:
                with mock.patch.object(pc,"reconcile",side_effect=waiting):
                    self.assertTrue(await_fresh_peer(pc,good.server_port,h.lanes["cloud"][1],native,stop))
            finally:t.join(6)
            self.assertEqual(closed,[True])
        self.assertEqual(ports,[])
        stop.wait.assert_called_once_with(1)
        native.exchange.assert_called_once()
        self.assertIsNone(pc.require_ready())
        self.assertIsNone(cloud.require_ready())

    def test_actual_wrong_server_ca_remains_fatal(self):
        h,pc,_cloud=self.pair()
        wrong=h.serve("pc")
        native,stop=mock.Mock(),mock.Mock()
        stop.is_set.return_value=False
        with self.assertRaises(ssl.SSLError):
            await_fresh_peer(pc,wrong.server_port,h.lanes["cloud"][1],native,stop)
        stop.wait.assert_not_called()
        native.exchange.assert_not_called()
        self.assertFalse(pc.status()["peer_mutually_verified"])

    def test_actual_signed_response_rejection_remains_fatal(self):
        h,pc,_cloud=self.pair()
        good=h.serve("cloud")
        native,stop=mock.Mock(),mock.Mock()
        stop.is_set.return_value=False
        original=pc._call
        def rejected(*args):
            response=dict(original(*args))
            response["signature"]="00"*64
            return response
        with mock.patch.object(pc,"_call",side_effect=rejected):
            with self.assertRaisesRegex(ValueError,"activation_bad_signature"):
                await_fresh_peer(pc,good.server_port,h.lanes["cloud"][1],native,stop)
        stop.wait.assert_not_called()
        native.exchange.assert_not_called()
        self.assertFalse(pc.status()["peer_mutually_verified"])

