"""AMF1 live API → independent PC, real HTTPS and separate pinned node mTLS; temp fixtures only."""
from pathlib import Path
import ssl
import tempfile
import unittest
from uuid import uuid4

from amadeus import web_live_replication as r, web_live_preview as preview, web_provider_service as gate
from amadeus import web_transport as wire
from research.clients.web_host_smoke import Client, make_certificate, waiting
from research.clients.web_tls_fixture import make_test_pair, _openssl_bin
from tests.test_web_transport import _serve


def op(**kw):
    return {"op_id":str(uuid4()), **kw}


class PCState(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve() / "pc"
        r.init_pc(self.root)

    def test_init_never_opens_existing_and_lease_no_duplicate_owner(self):
        with self.assertRaises(FileExistsError):
            r.init_pc(self.root)
        with r._pc_pair(self.root) as p:
            self.assertEqual(p.node, "pc")
            with self.assertRaisesRegex(ValueError, "pc_replica_in_use"), r._pc_pair(self.root):
                pass
        with r._pc_pair(self.root) as p:
            self.assertEqual(p.store.head(), 0)

    def test_missing_ledger_and_empty_database_not_recreated(self):
        (self.root / r._JOURNAL).unlink()
        with self.assertRaises(FileNotFoundError), r._pc_pair(self.root): pass
        self.assertFalse((self.root / r._JOURNAL).exists())
        (self.root / r._JOURNAL).touch(mode=0o600)
        with self.assertRaises(ValueError), r._pc_pair(self.root): pass
        self.assertEqual((self.root / r._JOURNAL).stat().st_size, 0)

    def test_stale_data_refused_with_newer_watermark(self):
        db_path=self.root/r._PC
        old=db_path.read_bytes()
        with r._pc_pair(self.root) as p:
            p.state("agenda",op(title="synthetic",date="2035-02-01"))
        db_path.write_bytes(old)
        with self.assertRaisesRegex(wire.TransportError, "snapshot_rollback"), r._pc_pair(self.root): pass

    def test_inspection_only_refused(self):
        (self.root/"INSPECTION_ONLY").touch()
        with self.assertRaises(ValueError), r._pc_pair(self.root): pass


class PairedLive(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try: exe=_openssl_bin()
        except FileNotFoundError as e: raise unittest.SkipTest(str(e)) from None
        temp=tempfile.TemporaryDirectory(prefix="amadeus116-certs-")
        cls.addClassCleanup(temp.cleanup)
        root=Path(temp.name).resolve()
        cls.cert,cls.key=make_certificate(exe,root)
        node=root/"node"; node.mkdir()
        cls.cloud_tls,cls.pc_tls=make_test_pair(node,exe)
        cls.ctx=ssl.create_default_context(cafile=str(cls.cert))

    def setUp(self):
        self.root=Path(self.enterContext(tempfile.TemporaryDirectory(prefix="amadeus116-data-"))).resolve()
        self.pc=self.root/"pc"; r.init_pc(self.pc)
        self.cp="synthetic-cloud-pass-for-test-116"
        self.pp="synthetic-pc-pass-for-test-116"

    def cloud_link(self,pair):
        return r.mount_cloud(pair,port=0,tls=self.cloud_tls,browser_cert=self.cert,browser_key=self.key)

    def client(self,server,password):
        c=Client(server.server_port,self.ctx)
        c.login(password,"Fixture Browser")
        return c

    def test_separate_identity_and_no_second_listener(self):
        pair=gate._Pair(self.root/"cloud.db","cloud")
        self.addCleanup(pair.stop)
        with self.assertRaisesRegex(ValueError,"separate_browser"), r.mount_cloud(pair,port=0,tls=self.cloud_tls,
                        browser_cert=self.cloud_tls["cert"],browser_key=self.cloud_tls["key"]): pass
        with self.cloud_link(pair):
            with self.assertRaisesRegex(ValueError,"already_active"), self.cloud_link(pair): pass
        with r._pc_pair(self.pc) as pc:
            with self.assertRaisesRegex(ValueError,"active_daily"), self.cloud_link(pc): pass

    def test_offline_editor_api_scope_and_restore(self):
        with r.open_pc(self.pc,self.pp,self.cert,self.key) as server, _serve(server):
            unauth=Client(server.server_port,self.ctx)
            self.assertEqual(unauth.call("/api/state")[0],401)
            self.assertEqual(unauth.call("/api/replica/status")[0],401)
            self.assertIn("电脑副本",unauth.call("/")[1].decode())
            self.assertIn(b"crypto.randomUUID",unauth.call("/app.js")[1])
            self.assertEqual(unauth.call("/style.css")[0],200)
            c=self.client(server,self.pp)
            self.assertFalse(c.api("session")["replica_link"])
            hdr=c.api("replica/status")
            self.assertEqual(set(hdr),{"revision","sync"})
            self.assertEqual(hdr["revision"],0)
            self.assertEqual(c.call("/_private/replica/exchange",{})[0],404)
            self.assertEqual(c.call("/_sync/exchange",{})[0],404)
            self.assertEqual(c.call("/api/sync",{"action":"now"})[0],404)
            self.assertEqual(c.call("/api/chat",op(text="not a PC model"))[0],404)
            saved=c.api("agenda",op(title="standalone",date="2034-05-06"))
            self.assertEqual(c.api("replica/status")["revision"],saved["revision"])
            self.assertNotIn("standalone",str(c.api("replica/status")))
        with r.open_pc(self.pc,self.pp,self.cert,self.key) as server, _serve(server):
            self.assertEqual(self.client(server,self.pp).api("state")["agenda"][0]["title"],"standalone")

    def test_daily_browser_bidirectional_offline_conflict_delete_private_and_restart(self):
        opts=dict(avatar_pack=self.root/"no-avatar", synthetic_asr=False)
        with preview.open_preview(self.root/"cloud",self.cp,self.cert,self.key,**opts) as (s,_), _serve(s):
            c=self.client(s,self.cp)
            a=c.api("agenda",op(title="synthetic joint",date="2034-05-01"))["agenda"][0]["id"]
            b=c.api("agenda",op(title="synthetic to revoke",date="2034-05-03"))["agenda"]
            b=next(v["id"] for v in b if v["id"]!=a)
            for group,txt in (("current76","ordinary probe"),("live/private","private-only sentinel")):
                tok=c.api(group+"/new",op(text=txt,confirm_current_text=True))["turn"]
                waiting(lambda:c.api(group+"/show",{"turn":tok})["status"]=="done",group)
            self.assertEqual(c.call("/_private/replica/exchange",{})[0],404)
            with self.cloud_link(s.replica) as port:
                cfg=dict(peer_port=port,tls=self.pc_tls)
                with r.open_pc(self.pc,self.pp,self.cert,self.key,**cfg) as ps, _serve(ps):
                    p=self.client(ps,self.pp)
                    waiting(lambda:len(p.api("state")["agenda"])==2,"initial download")
                    msgs=p.api("state")["messages"]
                    self.assertIn("ordinary probe",str(msgs))
                    self.assertNotIn("private-only sentinel",str(msgs))
                    self.assertEqual(len(msgs),2)
                    p.api("sync",{"action":"pause"})
                # A restarted PC can use the same business data with zero node configuration.
                with r.open_pc(self.pc,self.pp,self.cert,self.key) as ps, _serve(ps):
                    p=self.client(ps,self.pp)
                    p.api("agenda",op(id=a,title="pc offline",date="2034-05-08"))
                    c.api("agenda",op(id=a,title="cloud later",date="2034-05-10"))
                    c.api("delete",op(id=b))
                    p.api("agenda",op(id=b,title="late offline update",date="2034-05-15"))
                    payload=op(title="survive",date="2034-06-01")
                    p.api("agenda",payload); p.api("agenda",payload)
                with r.open_pc(self.pc,self.pp,self.cert,self.key,**cfg) as ps, _serve(ps):
                    p=self.client(ps,self.pp)
                    self.assertEqual(p.api("state")["sync"]["status"],"paused")
                    p.api("sync",{"action":"resume"})
                    waiting(lambda:p.api("state")["sync"]["status"]=="synced","reconciled")
                    for client in (p,c):
                        st=client.api("state")
                        self.assertCountEqual([v["title"] for v in st["agenda"]],["cloud later","survive"])
                        self.assertEqual(len(st["messages"]),2)
                        self.assertEqual([v["date"] for v in client.api("history",{"id":a})["history"]],
                                         ["2034-05-01","2034-05-08","2034-05-10"])
                        self.assertEqual(client.api("history",{"id":b})["history"],[])
                    self.assertIn("cloud later",str(c.api("live/memory/query",{"query":"cloud later"})))
                    for pair in (ps.replica,s.replica):
                        self.assertNotIn("late offline update",str(pair.store.export(0)))
                        self.assertNotIn("private-only sentinel",str(pair.store.export(0)))
        # Cold restart on both ends, no network required for reading the reconciled date or tombstone.
        with r._pc_pair(self.pc) as pc, preview.open_preview(self.root/"cloud",self.cp,self.cert,self.key,**opts) as (s,_):
            self.assertEqual(s.replica.state()["agenda"],pc.state()["agenda"])
            self.assertEqual(s.replica.history(b),[])
            self.assertEqual(pc.history(b),[])

