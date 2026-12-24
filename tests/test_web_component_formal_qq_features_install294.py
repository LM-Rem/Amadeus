"""Actual fixed-root feature grant adapter; no installed real account."""
from pathlib import Path
from datetime import datetime,timezone
from contextlib import closing
from hashlib import sha256
from threading import RLock
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch
from uuid import uuid4
import os,socket,struct,zlib

from amadeus import web_component_formal_qq_features294_install as installer
from amadeus import web_component_formal_qq_features as f
from amadeus import web_component_formal_qq as q,web_component_formal_activation as a
from amadeus import web_component_operator_qq290 as op
from amadeus import web_component_formal_web_routes as r
from amadeus import qq_pinned_egress as e
from amadeus.web_component_speech import ComponentVoiceHub
from amadeus.web_component_bridge_model import ComponentBridgeModel
from amadeus.web_component_evidence_reply import ComponentEvidenceReply
from amadeus.qq_media import StickerCatalog,_chunk
from tests import test_web_component_formal_qq285 as b
from tests.test_web_component_persistent_qq249 import SILK
from tools import component_control_boot282 as boot,component_routes_grant286 as route_signer


class Installed294(TestCase):
    setUpClass=classmethod(b.QQ285.setUpClass.__func__)
    setUp=b.QQ285.setUp
    sign=b.QQ285.sign
    fence=b.QQ285.fence
    boot=b.QQ285.boot
    serve_peer=b.QQ285.serve_peer
    fixture=b.QQ285.fixture

    def test_actual_fixed_installed_feature_and_independent_cloud_revoke(self):
        self.fixture()
        def folder(n):
            p=self.t/n;p.mkdir(mode=0o700);return p
        def put(p,o):
            p.write_bytes(boot.canonical(o));os.chmod(p,0o600);return sha256(p.read_bytes()).hexdigest()
        roots={n:folder("ctrl294-"+n) for n in ("pc","cloud")};creds=folder("creds294")
        put(creds/"qq-config.json",dict(version=1,owner_openid=b.OWNER,app_id=b.APP,enabled=True,allow_voice=True,
            allow_proactive=True,sticker_map={},auto_media=True,proactive_extended=True,proactive_memory=True,cloud_daily=True))
        (creds/"qq-app-secret").write_bytes(b"synthetic-only-credential");os.chmod(creds/"qq-app-secret",0o600)
        # Root and reviewed catalog are synthetic and bounded; no role assets.
        state=folder("catalog294");catroot=state/"qq-stickers";catroot.mkdir(mode=0o700)
        cat=StickerCatalog(catroot,{"fixture":"sample.png"})
        png=b"\x89PNG\r\n\x1a\n"+_chunk(b"IHDR",struct.pack(">IIBBBBB",1,1,8,6,0,0,0))+_chunk(b"IDAT",zlib.compress(b"\0\x11\x22\x33\xff"))+_chunk(b"IEND",b"")
        (catroot/"sample.png").write_bytes(png);put(state/"stickers.json",{"fixture":"sample.png"})
        with socket.socket() as sock:sock.bind(("127.0.0.1",0));port=sock.getsockname()[1]
        retained=folder("ret294")/"r.db";floor=folder("retfloor294")/"r.db"
        lane={k:str(v) for k,v in self.lanes["pc"][1].items()};serverlane={k:str(v) for k,v in self.lanes["pc"][0].items()}
        live=dict(credentials_dir=str(creds),network_pins={},peer_port=port,peer_lane=lane)
        self.payload.update(route="pc-bridge",live_config_sha256=a.digest(live),pc_retention_sha256=a.digest(dict(path=str(retained),floor=str(floor))))
        grant=q.sign_enrolled_owner(self.profile,self.payload,self.base/"owner",lambda:self.secret,confirmed_digest=a.digest(self.payload))
        token="synthetic-worker-294-"+uuid4().hex
        pp=dict(format=r.FMT,boot_binding=self.cl.binding,pair=self.pair,epoch=self.epoch,owner=self.e["roles"]["owner"]["authority"],
                scope=r.PC,route=dict(token_sha256=r.hash_bytes(token.encode()),worker="a"*32,weights="b"*64,model=b.MODEL,voice="F1"),
                from_ms=self.g["from_ms"],until_ms=self.g["until_ms"])
        webgrant=route_signer.sign(self.profile,pp,self.base/"owner",r.review(pp),lambda:self.secret)
        for n,root in roots.items():
            m=dict(format=op.FMT,node=n,qq_grant_sha256=put(root/"qq-owner-grant-290.json",grant),live_spec_sha256=None,pc_grant_sha256=None,pc_retention=None)
            if n=="pc":m["pc_retention"]=dict(path=str(retained),floor=str(floor),lane=serverlane,port=port)
            else:
                m["live_spec_sha256"]=put(root/"qq-live-spec-290.json",live);m["pc_grant_sha256"]=put(root/"web-pc-grant-286.json",webgrant)
            put(root/"qq-mount-290.json",m)
        _,binding=q.validated(self.profile,grant)
        common=dict(format=f.FORMAT,qq_grant=binding,from_ms=self.g["from_ms"],until_ms=self.g["until_ms"])
        feature=dict(common,scope=f.FEATURES,approval=str(uuid4()),voice="F1",stickers=f.catalog_manifest(cat),auto_media=True,proactive=True,followup=True)
        feature=f.sign_enrolled_owner(self.profile,grant,feature,self.base/"owner",lambda:self.secret,confirmed_digest=a.digest(feature))
        budget=self.c.b.status()
        cloud=dict(common,scope=f.CLOUD,approval=str(uuid4()),model=budget["model"],host=budget["host"],path=budget["path"],fallback=False,
                  credential_file=str(creds/"nonexistent-unread-synthetic-key"),credential_sha256="0"*64)
        cloud=f.sign_grant(self.profile,grant,cloud,self.sign_qq,confirmed_digest=a.digest(cloud))
        croot=roots["cloud"];manifest=dict(format=installer.FORMAT,feature_grant_sha256=put(croot/"qq-feature-grant-294.json",feature),
                                   cloud_grant_sha256=put(croot/"qq-cloud-grant-294.json",cloud))
        put(croot/"qq-features-294.json",manifest)
        with patch.object(boot,"admin_owned"):
            with patch.object(boot,"ROOT",roots["pc"]):pc=op.InstalledQQ(self.pc,self.profile,other_ports=())
            pc.provision(self.review282)
            with patch.object(boot,"ROOT",croot):
                ci=op.InstalledQQ(self.cl,self.profile,other_ports=());ci.provision(self.review282)
                hub=ComponentVoiceHub();model=ComponentBridgeModel(hub,b.MODEL)
                ft=installer.InstalledQQFeatures(ci,hub)
                self.assertEqual(ft.voice(),"F1");self.assertTrue(ft.cloud_granted());self.assertFalse((creds/"nonexistent-unread-synthetic-key").exists())
                server=SimpleNamespace(gate=RLock(),sessions={},daily=SimpleNamespace(store=self.cl.store,sessions={},
                    run=ComponentEvidenceReply(self.cl.store,model,enabled=True)))
                # The actual installed mount + mTLS/owner proof is used; the
                # network factory is replaced only with existing fake Tencent.
                with pc.pc_listener(),patch.object(e,"make_pinned_transport",return_value=(self.wire.request,self.gateway.connect)),patch.object(f,"installed_silk_encoder",return_value=lambda *_:SILK):
                    with q.mount(server,self.cl,self.profile,grant,still_granted=ci.granted,cold_review=self.review282,live=True,live_spec=live) as formal:
                        attached=ft.attach(formal,pc_online=lambda:None)
                        self.assertTrue(formal.transport.allow_proactive);self.assertIs(attached.voice._hub,hub)
                        self.assertFalse(formal._enabled);self.assertFalse(self.wire.calls)
                        self.assertIs(attached.cloud.budget,formal.budget)
                        cloudfile=croot/"qq-cloud-grant-294.json";cloudfile.unlink()
                        self.assertFalse(ft.cloud_granted());self.assertTrue(ft.granted());self.assertEqual(ft.voice(),"F1")
                        self.assertFalse(attached.cloud_allowed())
                        (croot/"qq-feature-grant-294.json").unlink()
                        self.assertFalse(ft.granted());self.assertIsNone(ft.voice())
                self.assertFalse(self.wire.calls)
