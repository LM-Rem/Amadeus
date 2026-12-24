"""Actual #285 committed QQ digest + #280 mTLS, no real QQ/provider."""
from copy import deepcopy
from pathlib import Path
from threading import Thread
from contextlib import closing
from unittest import TestCase
import shutil

from amadeus import web_component_qq_peer_checkpoint as peer
from amadeus import web_component_formal_qq as q
from tests import test_web_component_formal_qq285 as fixture285


class QQPeer289(TestCase):
    setUpClass=classmethod(fixture285.QQ285.setUpClass.__func__)
    setUp=fixture285.QQ285.setUp
    sign=fixture285.QQ285.sign
    fence=fixture285.QQ285.fence
    boot=fixture285.QQ285.boot
    serve_peer=fixture285.QQ285.serve_peer
    fixture=fixture285.QQ285.fixture
    mount=fixture285.QQ285.mount
    event=fixture285.QQ285.event

    def test_actual_cold_receipt_retention_rollback_replay_and_offline(self):
        self.fixture()
        x=self.t/"pc-qq-retained";y=self.t/"pc-qq-floor"
        x.mkdir(mode=0o700);y.mkdir(mode=0o700)
        db=x/"retained.db";floor=y/"floor.db"
        kwargs=dict(gate=self.pc,profile=self.profile,grant=self.grant)
        # Signed future live config is pinned even though the tests subscribe
        # only fake transport; cannot initialize a different PC floor.
        from amadeus import web_component_formal_activation as auth
        altered=deepcopy(self.payload);altered["live_config_sha256"]="a"*64;altered["pc_retention_sha256"]="b"*64
        signed=q.sign_review(self.profile,altered,self.sign_qq,confirmed_digest=auth.digest(altered))
        with self.assertRaisesRegex(ValueError,"signed_retention_paths"):
            peer.PCRetention.provision(db,floor,gate=self.pc,profile=self.profile,grant=signed)
        self.assertFalse(db.exists());self.assertFalse(floor.exists())
        peer.PCRetention.provision(db,floor,**kwargs)
        oldfloor=floor.read_bytes()
        q.provision(self.profile,self.grant,self.cl,cold_review=self.review282)
        with peer.PCRetention(db,floor,**kwargs) as retained,self.mount() as lane:
            witness=peer.PCWitness(self.pc,retained)
            cfg=self.lanes["pc"][1]
            srv=witness.listener(self.lanes["pc"][0]);worker=Thread(target=srv.serve_forever,kwargs={"poll_interval":.02},daemon=True);worker.start()
            def close():
                srv.shutdown();srv.server_close();worker.join(3)
            try:
                client=peer.CloudCheckpoint(self.cl,self.profile,self.grant,lane.checkpoint_observation)
                with self.assertRaisesRegex(ValueError,"cold_peer"):client.require_ready()
                first=client.reconcile(srv.server_port,cfg);client.require_ready()
                self.assertEqual(first,retained.report())
                lane.attach_peer(srv.server_port,cfg);lane.enable()
                self.assertEqual(self.event(lane,"qq-new289","synthetic committed new message"),"sent")
                client.require_ready();self.assertEqual(len(self.wire.messages()),1)
                envs=[];saved=client._call
                def record(envelope,port,cfg):
                    envs.append(deepcopy(envelope));return saved(envelope,port,cfg)
                client._call=record
                later=client.reconcile(srv.server_port,cfg)
                self.assertGreater(later["sequence"],first["sequence"]);self.assertEqual(later,retained.report())
                self.assertEqual(set(later),{"format","pair","epoch","approval","sequence","digest"})
                with self.assertRaisesRegex(ValueError,"peer_refused"):
                    saved(envs[-1],srv.server_port,cfg) # consumed PC nonce
                # A rolled-back cloud complete local snapshot cannot restart
                # against PC possessing newer highest retained watermark.
                rolled=peer.CloudCheckpoint(self.cl,self.profile,self.grant,lambda:first)
                with self.assertRaisesRegex(ValueError,"peer_refused"):rolled.reconcile(srv.server_port,cfg)
                with self.assertRaisesRegex(ValueError,"cold_peer"):rolled.require_ready()
                mismatch=deepcopy(later);mismatch["digest"]="0"*64
                wrong=peer.CloudCheckpoint(self.cl,self.profile,self.grant,lambda:mismatch)
                with self.assertRaisesRegex(ValueError,"peer_refused"):wrong.reconcile(srv.server_port,cfg)
                # No new cold session can start solely on valid local state.
                fresh=peer.CloudCheckpoint(self.cl,self.profile,self.grant,lane.checkpoint_observation)
                with self.assertRaisesRegex(ValueError,"cold_peer"):fresh.require_ready()
            finally:close()
            with self.assertRaises(OSError):client.reconcile(srv.server_port,cfg)
            client.require_ready()
            with self.assertRaises(OSError):fresh.reconcile(srv.server_port,cfg)
            with self.assertRaisesRegex(ValueError,"cold_peer"):fresh.require_ready()
        with peer.PCRetention(db,floor,**kwargs) as retained:
            self.assertEqual(retained.report(),later)
        # Replay one PC-local floor only. A normal existing-db reopen must deny
        # instead of creating or blessing a mismatching earlier file.
        floor.write_bytes(oldfloor)
        with self.assertRaisesRegex(ValueError,"floor_mismatch"):
            with peer.PCRetention(db,floor,**kwargs):pass
