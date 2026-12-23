"""TLS kit is local, one-shot, and never touches a trust store or listens."""
from pathlib import Path
import os
import ssl
import tempfile
import unittest

from amadeus.web_pc_tls_setup import prepare
from amadeus.web_live_preview import _find_openssl


def handshake(directory, host):
    sctx=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    sctx.load_cert_chain(directory/"server.pem",directory/"server.key")
    cctx=ssl.create_default_context(cafile=str(directory/"server-ca.pem"))
    ci,co,si,so=[ssl.MemoryBIO() for _ in range(4)]
    server=sctx.wrap_bio(si,so,server_side=True)
    client=cctx.wrap_bio(ci,co,server_hostname=host)
    complete=set()
    for _ in range(25):
        for end,other,bio in ((client,si,co),(server,ci,so)):
            if end not in complete:
                try:end.do_handshake();complete.add(end)
                except ssl.SSLWantReadError:pass
            chunk=bio.read()
            if chunk:other.write(chunk)
        if len(complete)==2:return client.getpeercert()
    raise AssertionError("in-memory handshake incomplete")


class PCBrowserTLS(unittest.TestCase):
    def setUp(self):
        try:self.openssl=_find_openssl()
        except RuntimeError:self.skipTest("OpenSSL unavailable")
        self.root=Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()

    def test_explicit_local_cert_only_and_exact_san(self):
        target=self.root/"new";result=prepare(target,address="192.168.254.27",days=7,openssl=self.openssl)
        self.assertFalse(result["trustInstalled"]);self.assertEqual(len(result["caSha256"]),64)
        self.assertSetEqual({p.name for p in target.iterdir()},{"server-ca.pem","server.pem","server.key"})
        self.assertIn(("IP Address","192.168.254.27"),handshake(target,"192.168.254.27")["subjectAltName"])
        handshake(target,"127.0.0.1")
        with self.assertRaises(ssl.SSLCertVerificationError):handshake(target,"192.168.254.28")
        if os.name=="posix":self.assertEqual((target/"server.key").stat().st_mode&0o077,0)
        before=(target/"server-ca.pem").read_bytes()
        with self.assertRaises(FileExistsError):prepare(target,openssl=self.openssl)
        self.assertEqual(before,(target/"server-ca.pem").read_bytes())

    def test_refuses_public_wildcard_malformed_and_non_new_path(self):
        for i,address in enumerate(("0.0.0.0","8.8.8.8","localhost","::1","127.0.0.2","192.168.1.999","192.168.001.1")):
            p=self.root/f"invalid-{i}"
            with self.subTest(address=address),self.assertRaises(ValueError):prepare(p,address=address,openssl=self.openssl)
            self.assertFalse(p.exists())
        for days in (0,366,True):
            p=self.root/"invalid-days"
            with self.assertRaises(ValueError):prepare(p,days=days,openssl=self.openssl)
            self.assertFalse(p.exists())
        with self.assertRaises(ValueError):prepare(Path("relative"),openssl=self.openssl)
