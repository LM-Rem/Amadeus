"""Synthetic loopback acceptance: temporary OpenSSL-issued certificates, no system trust."""
from contextlib import closing, contextmanager
from hashlib import sha256
from http.client import HTTPSConnection
from http.server import BaseHTTPRequestHandler
import os
from pathlib import Path
import shutil
import ssl
import subprocess
import tempfile
from threading import Thread
import unittest
from unittest.mock import patch

from amadeus import web_private_tls as tls
from research.clients.web_tls_fixture import _issue, _leaf, _openssl_bin, _pin, make_test_pair

HOST = "127.0.0.1"


@contextmanager
def _serving(config):
    calls = []
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            calls.append(self.path)
            self.send_response(204)
            self.send_header("Content-Length", "0")
            self.end_headers()

        def log_message(self, *_):
            pass

    with tls.make_server(Handler, host=HOST, port=0, **config) as server:
        thread = Thread(target=server.serve_forever, kwargs={"poll_interval": .02}, daemon=True)
        thread.start()
        try:
            yield server.server_port, calls
        finally:
            server.shutdown()
            thread.join(2)
            if thread.is_alive():
                raise AssertionError("listener did not stop")


def _get(port, cfg):
    with tls.connect(host=HOST, port=port, **cfg) as conn:
        conn.request("GET", "/fixture")
        with conn.getresponse() as response:
            response.read()
            return response.status


class ConfigurationTests(unittest.TestCase):
    def test_no_default_or_plaintext_endpoint(self):
        with self.assertRaises(TypeError):
            tls.make_server(BaseHTTPRequestHandler)
        with self.assertRaises(TypeError):
            tls.connect()
        with patch.object(tls.socket, "socket", side_effect=AssertionError("unexpected socket")):
            for host, port in [("localhost", 1234), ("0.0.0.0", 1234), (HOST, True), (HOST, -1),
                               (HOST, 65536), ("192.0.2.1", 1234)]:
                with self.subTest(host=host, port=port), self.assertRaises(ValueError):
                    tls.make_server(BaseHTTPRequestHandler, host=host, port=port, ca=None, cert=None,
                                    key=None, peer_sha256=None)
            for host, port, timeout in [(HOST, 0, 3), (HOST, 8765, None), (HOST, 8765, float("inf")),
                                         (HOST, 8765, 0), ("localhost", 8765, 3)]:
                with self.subTest(host=host, port=port), self.assertRaises(ValueError):
                    tls.connect(host=host, port=port, timeout=timeout, ca=None, cert=None, key=None,
                                peer_sha256=None)


class TransportTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            cls.exe = _openssl_bin()
        except FileNotFoundError as exc:
            raise unittest.SkipTest(str(exc))
        temp = tempfile.TemporaryDirectory(prefix="amadeus-web-private-tls-")
        cls.addClassCleanup(temp.cleanup)
        cls.folder = Path(temp.name)
        cls.server, cls.client = make_test_pair(cls.folder, cls.exe)
        cls.other = _leaf(cls.folder, cls.exe, "other", 103, "clientAuth")
        cls.wrong_name = _leaf(cls.folder, cls.exe, "different-san", 104, "serverAuth", "DNS:localhost")
        new = cls.folder/"independent"
        new.mkdir()
        _, cls.independent = make_test_pair(new, cls.exe)

    def test_authorized_pair_and_http_reconnect(self):
        with _serving(self.server) as (port, calls):
            with tls.connect(host=HOST, port=port, **self.client) as conn:
                for _ in range(2):  # HTTP/1.0 closes; HTTPSConnection must reauthenticate.
                    conn.request("GET", "/fixture")
                    with conn.getresponse() as response:
                        self.assertEqual(response.status, 204)
                        self.assertEqual(response.read(), b"")
            self.assertEqual(calls, ["/fixture"] * 2)

    def test_missing_or_same_identity_refused_before_bind(self):
        with patch.object(tls.socket, "socket", side_effect=AssertionError("unexpected socket")):
            for field in ("ca", "cert", "key", "peer_sha256"):
                with self.subTest(field=field), self.assertRaises(ValueError):
                    tls.make_server(BaseHTTPRequestHandler, host=HOST, port=0,
                                    **{**self.server, field: None})
            with self.assertRaises(ValueError):
                tls.make_server(BaseHTTPRequestHandler, host=HOST, port=0,
                                **{**self.server, "peer_sha256": _pin(self.server["cert"])})

    def test_ca_file_cannot_be_leaf_and_mismatched_key_prevents_bind(self):
        with patch.object(tls.socket, "socket", side_effect=AssertionError("unexpected socket")):
            for change in ({"ca": self.other["cert"]}, {"key": self.other["key"]}):
                with self.subTest(change=tuple(change)), self.assertRaises((OSError, ValueError)):
                    tls.make_server(BaseHTTPRequestHandler, host=HOST, port=0, **{**self.server, **change})

    def test_client_without_certificate_never_reaches_handler(self):
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        ctx.load_verify_locations(cafile=str(self.client["ca"]))
        with _serving(self.server) as (port, calls):
            with closing(HTTPSConnection(HOST, port, timeout=3.0, context=ctx)) as client:
                with self.assertRaises(OSError):
                    client.request("GET", "/fixture")
                    client.getresponse()
            self.assertEqual(calls, [])

    def test_other_server_identity_or_ca_refused_before_http(self):
        with _serving(self.server) as (port, calls):
            for change in ({"peer_sha256": _pin(self.other["cert"])},
                           {"ca": self.independent["ca"]}):
                with self.subTest(change=tuple(change)), self.assertRaises(ssl.SSLError):
                    _get(port, {**self.client, **change})
            self.assertEqual(calls, [])

    def test_client_requires_matching_ip_san_even_with_matching_pin(self):
        server = {**self.server, **self.wrong_name}
        with _serving(server) as (port, calls):
            with self.assertRaises(ssl.SSLError):
                _get(port, {**self.client, "peer_sha256": _pin(server["cert"])})
            self.assertEqual(calls, [])

    def test_other_client_issued_by_same_ca_and_untrusted_client_denied(self):
        with _serving(self.server) as (port, calls):
            for other in (self.other, self.independent):
                cfg = {**self.client, "cert": other["cert"], "key": other["key"]}
                with self.subTest(leaf=other["cert"].stem), self.assertRaises(OSError):
                    _get(port, cfg)
            self.assertEqual(calls, [])
            self.assertEqual(_get(port, self.client), 204)
            self.assertEqual(calls, ["/fixture"])
