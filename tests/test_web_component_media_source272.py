"""Synthetic 8x6 JPEG from #246, actual CMS AES-GCM and private mTLS metadata."""
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import RLock,Thread,Event
from contextlib import closing
from unittest import TestCase
from unittest.mock import patch
from uuid import uuid4
import os
import sqlite3
import ssl

from amadeus.web_component_media_source import (
    ImageSourceStore,ImageSourceController,ImageSourceLink,ImageAccess,FixtureImageModel,
    FixtureCMS,initialize_witness,CONSENT,PROTOCOL,ROUTE)
from amadeus.web_memory_component_store import ComponentStore
from amadeus.web_live_preview import _make_ca_and_leaf,_find_openssl
from amadeus import web_private_tls as tls,web_transport as wire
from research.clients.web_tls_fixture import make_test_pair
from tests.test_web_component_perception246 import JPEG


def uid():return str(uuid4())


class MediaSource272(TestCase):
    @classmethod
    def setUpClass(cls):
        root=Path(cls.enterClassContext(TemporaryDirectory())).resolve()
        cls.openssl=_find_openssl()
        cls.ciphers={}
        for node in ("cloud","pc"):
            d=root/node;d.mkdir(mode=0o700)
            _,cert,key=_make_ca_and_leaf(d)
            if os.name=="posix":
                cert.chmod(0o600);key.chmod(0o600)
            cls.ciphers[node]=FixtureCMS(cls.openssl,cert,key,synthetic_fixture=True)
        d=root/"mtls";d.mkdir(mode=0o700)
        cls.cloud_cfg,cls.pc_cfg=make_test_pair(d)

    def setUp(self):
        self.root=Path(self.enterContext(TemporaryDirectory())).resolve()
        for name in ("cloud","pc","witness"):
            (self.root/name).mkdir(mode=0o700)
        self.pair=uid()
        self.witness=initialize_witness(self.root/"witness"/"floor.sqlite",self.pair,synthetic_fixture=True)
        def make(node):
            return ImageSourceStore.initialize(self.root/node/"media.sqlite",self.witness,self.ciphers[node],
                       pair=self.pair,node=node,synthetic_fixture=True)
        self.cloud,self.pc=make("cloud"),make("pc")
        self.owner="fixture-owner";self.epoch=1;self.approved=None;self.gate=RLock()
        self.c=self.controller(self.cloud);self.p=self.controller(self.pc)
        self.clink=ImageSourceLink(self.cloud);self.plink=ImageSourceLink(self.pc)
        self.s=self.clink.listener(port=0,config=self.cloud_cfg)
        self.t=Thread(target=self.s.serve_forever,kwargs={"poll_interval":.02},daemon=True);self.t.start()
        self.addCleanup(self.stop)

    def stop(self):
        self.s.shutdown();self.t.join(2);self.s.server_close()

    def controller(self,store,**kw):
        opts=dict(owner=self.owner,model=FixtureImageModel(),enabled=True,synthetic_fixture=True)
        opts.update(kw)
        return ImageSourceController(store,**opts)

    def access(self,channel="web",**kw):
        opts=dict(owner=self.owner,session="synthetic-session",channel=channel,guard=lambda:self.gate,
                  permission_stamp=lambda owner:self.epoch if owner==self.owner else None,
                  confirmed=lambda review:review is self.approved)
        opts.update(kw)
        return ImageAccess(**opts)

    def prepare(self,controller=None,channel="web",**kw):
        opts=dict(operation=uid(),image=JPEG,prompt="合成图片当前问题",consent=CONSENT);opts.update(kw)
        return (controller or self.c).prepare(self.access(channel),**opts)

    def execute(self,review,controller=None,channel="web",**kw):
        self.approved=review
        return (controller or self.c).execute(self.access(channel),review,**kw)

    def record(self,controller=None,channel="web",**kw):
        return self.execute(self.prepare(controller,channel,**kw),controller,channel)

    def sync(self):
        # Verify both peer watermarks converge; no claim first local ACK is two-sided.
        for _ in range(3):
            self.plink.sync_once(port=self.s.server_port,config=self.pc_cfg)

    def reopen(self,node):
        return ImageSourceStore(self.root/node/"media.sqlite",self.witness,self.ciphers[node],
                           pair=self.pair,node=node,synthetic_fixture=True)

    def test_actual_encrypted_original_same_turn_source_and_no_plain_s5_history(self):
        # The normal s5 DB is deliberately a separate untouched store, same logical pair.
        native=ComponentStore.initialize(self.root/"native.db",self.root/"native.floor",pair=self.pair,node="cloud")
        self.addCleanup(native.close)
        calls=[]
        def result(model,raw,prompt,cancel):
            calls.append((raw,prompt));return "合成画像ですね。｜这是合成图片。"
        with patch.object(FixtureImageModel,"generate",autospec=True,side_effect=result):
            ref=self.record()
        self.assertEqual(calls,[(JPEG,"合成图片当前问题")])
        view=self.c.view(self.access(),ref)
        self.assertEqual((view.image,view.user_text,view.assistant_text),(JPEG,"合成图片当前问题","合成画像ですね。｜这是合成图片。"))
        self.assertEqual((ref.width,ref.height),(8,6))
        self.assertEqual(view.summary["role"],"user")
        self.assertEqual(view.summary["assistantRole"],"assistant_generated")
        self.assertEqual(view.summary["channel"],"web")
        self.assertGreater(view.summary["recordedMs"],0)
        self.assertNotIn("これは",str(view.summary))
        with closing(sqlite3.connect(self.cloud.path)) as db:
            cipher=db.execute("SELECT cipher FROM vault").fetchone()[0]
        self.assertNotIn(JPEG,cipher)
        self.assertNotIn(view.user_text.encode(),cipher)
        self.assertNotIn(view.assistant_text.encode(),self.cloud.path.read_bytes())
        self.assertNotIn(JPEG,self.cloud.path.read_bytes())
        self.assertEqual(native.references("user",mode="normal")[1],())
        self.assertEqual(native.references("assistant",mode="normal")[1],())
        self.assertEqual(native.references("claim",mode="normal")[1],())
        self.assertEqual(self.reopen("cloud").read_local(ref),view)

    def test_bidirectional_metadata_only_and_withdrawal_no_old_replay(self):
        a=self.record()
        b=self.record(self.p,"pc")
        old=self.cloud.offer(0)
        self.assertNotIn("合成图片当前问题",str(old))
        self.assertNotIn("合成画像",str(old))
        self.sync()
        for st in (self.cloud,self.pc):
            meta=st.metadata()
            self.assertEqual(len(meta),2)
            for m in meta:
                self.assertEqual(m["localMedia"],m["ref"].origin==st.node)
                if m["ref"].origin!=st.node:self.assertEqual(m["proof"],"peer_metadata_only")
        with self.assertRaisesRegex(ValueError,"local_only"):self.p.view(self.access("pc"),a)
        with self.assertRaisesRegex(ValueError,"local_only"):self.c.view(self.access(),b)
        self.p.withdraw(self.access("pc"),uid(),a)
        self.c.withdraw(self.access(),uid(),b)
        self.sync()
        for st,ref in ((self.cloud,a),(self.pc,b)):
            with self.assertRaisesRegex(ValueError,"withdrawn_or_unknown"):st.read_local(ref)
            with closing(sqlite3.connect(st.path)) as db:self.assertEqual(db.execute("SELECT count(*) FROM vault").fetchone()[0],0)
            self.assertTrue(all(m["deleted"] for m in st.metadata()))
        # Replay identical early source event with current envelope: must not undelete.
        now=self.cloud.offer(0)
        self.pc.accept({**now,"events":old["events"]},authenticated_peer="cloud")
        self.assertTrue(all(m["deleted"] for m in self.pc.metadata()))
        self.assertTrue(all(m["deleted"] for m in self.reopen("cloud").metadata()))
        self.assertTrue(all(m["deleted"] for m in self.reopen("pc").metadata()))

    def test_old_vault_restore_refused_by_independent_witness(self):
        ref=self.record()
        previous=self.cloud.path.read_bytes()
        self.sync()
        self.p.withdraw(self.access("pc"),uid(),ref)
        # Remote witness already knows a change; conservatively refuse old
        # image and answer before receiving that withdrawal over mTLS.
        self.assertTrue(self.cloud.metadata()[0]["peerChangesPending"])
        self.assertFalse(self.cloud.metadata()[0]["localMedia"])
        with self.assertRaisesRegex(ValueError,"peer_changes_pending"):self.cloud.read_local(ref)
        self.sync()
        self.assertTrue(self.cloud.metadata()[0]["deleted"])
        # Deliberately roll back business file only (same inode), never witness.
        self.cloud.path.write_bytes(previous)
        with self.assertRaisesRegex(ValueError,"witness_rollback"):self.cloud.read_local(ref)
        with self.assertRaisesRegex(ValueError,"witness_rollback"):self.reopen("cloud")

    def test_private_without_consent_disabled_wrong_session_no_durable_source(self):
        for access in (self.access(mode="private"),self.access(owner="wrong"),self.access(route="cloud"),self.access(channel="qq")):
            with self.assertRaisesRegex(ValueError,"ordinary_local_only"):
                self.c.prepare(access,operation=uid(),image=JPEG,prompt="不应保存",consent=CONSENT)
        with self.assertRaisesRegex(ValueError,"retention_required"):self.prepare(consent="no")
        with self.assertRaisesRegex(ValueError,"not_authorized"):self.prepare(self.controller(self.cloud,enabled=False))
        r=self.prepare()
        self.approved=r
        with self.assertRaisesRegex(ValueError,"review_required"):self.c.execute(self.access(session="changed"),r)
        self.assertEqual(self.cloud.metadata(),())

    def test_review_exact_bytes_expiry_revoke_and_model_failure(self):
        now=[100.0];self.c=self.controller(self.cloud,clock=lambda:now[0])
        r=self.prepare()
        with self.assertRaisesRegex(ValueError,"review_required"):self.execute(replace(r,exact_prompt="改过的问题"))
        r=self.prepare();now[0]+=31
        with self.assertRaisesRegex(ValueError,"review_required"):self.execute(r)
        r=self.prepare();self.epoch+=1
        with self.assertRaisesRegex(ValueError,"review_required"):self.execute(r)
        r=self.prepare()
        def revoke(model,img,prompt,cancel):
            self.c.invalidate()
            self.assertTrue(cancel.is_set())
            return "はい。｜迟到。"
        with patch.object(FixtureImageModel,"generate",autospec=True,side_effect=revoke):
            with self.assertRaisesRegex(ValueError,"not_authorized"):self.execute(r)
        r=self.prepare()
        with patch.object(FixtureImageModel,"generate",return_value="不合格"):
            with self.assertRaises(ValueError):self.execute(r)
        self.assertEqual(self.cloud.metadata(),())

    def test_same_op_replay_and_review_revision_after_remote_change(self):
        ref=self.record()
        with self.assertRaisesRegex(ValueError,"operation_used"):self.prepare(operation=ref.operation)
        r=self.prepare()
        self.record(self.p,"pc")
        self.sync()
        with self.assertRaisesRegex(ValueError,"review_required"):self.execute(r)
        self.assertEqual(len(self.cloud.metadata()),2)

    def test_witness_missing_no_download_or_rebuild(self):
        ref=self.record()
        witness=self.witness
        before=witness.read_bytes()
        # Only the disposable fixture witness path is temporarily absent.
        hidden=witness.with_name("withheld.sqlite")
        witness.rename(hidden)
        try:
            with self.assertRaises(ValueError):self.cloud.read_local(ref)
            with self.assertRaises((ValueError,OSError)):self.reopen("cloud")
            self.assertFalse(witness.exists())
        finally:
            hidden.rename(witness)
        self.assertEqual(witness.read_bytes(),before)
        self.assertEqual(self.reopen("cloud").read_local(ref).image,JPEG)

    def test_changed_ciphertext_or_replaced_key_no_read(self):
        ref=self.record()
        with closing(sqlite3.connect(self.cloud.path)) as db,db:
            db.execute("UPDATE vault SET cipher=?",(b"bad",))
        with self.assertRaisesRegex(ValueError,"witness_rollback"):self.cloud.read_local(ref)
        with self.assertRaisesRegex(ValueError,"witness_rollback"):
            ImageSourceStore(self.cloud.path,self.witness,self.ciphers["pc"],pair=self.pair,node="cloud",synthetic_fixture=True)

    def test_fixture_only_schema_and_wrong_tls_pin(self):
        with self.assertRaisesRegex(ValueError,"fixture_only"):
            self.controller(self.cloud,synthetic_fixture=False)
        with self.assertRaisesRegex(ValueError,"fixture_only"):
            ImageSourceStore(self.cloud.path,self.witness,self.ciphers["cloud"],pair=self.pair,node="cloud")
        self.record()
        wrong=dict(self.pc_cfg);wrong["peer_sha256"]="ab"*32
        with self.assertRaises((ssl.SSLError,OSError)):self.plink.sync_once(port=self.s.server_port,config=wrong)
        self.assertEqual(self.pc.metadata(),())
        self.sync()
        self.assertEqual(len(self.pc.metadata()),1)

    def test_peer_denies_wrong_pair_extra_media_payload_and_unknown_withdraw(self):
        self.record()
        self.record(self.p,"pc")  # genuine peer head 1; forged same-head metadata must fail
        obj=self.pc.offer(0)
        def post(body,path=ROUTE,headers=None):
            with tls.connect(host="127.0.0.1",port=self.s.server_port,**self.pc_cfg) as conn:
                conn.request("POST",path,body=wire.dumps(body),headers={"Content-Type":"application/json",**(headers or {})})
                with conn.getresponse() as res:return res.status,res.read()
        self.assertEqual(post(obj,"/_private/amf2/components-v1/exchange")[0],404)
        self.assertEqual(post(obj,headers={"Origin":"https://127.0.0.1"})[0],403)
        self.assertEqual(post({**obj,"pair":uid()})[0],409)
        self.assertEqual(post({**obj,"image":"base64shouldneverarrive"})[0],409)
        ref=self.cloud.metadata()[0]["ref"]
        from dataclasses import asdict
        fake=replace(ref,operation=uid())
        evt={"origin":"pc","seq":1,"id":uid(),"kind":"withdraw","ref":asdict(fake)}
        self.assertEqual(post({**obj,"head":1,"events":[evt]})[0],409)
        original=obj["events"][0]
        changed={**original,"ref":{**original["ref"],"width":7}}
        self.assertEqual(post({**obj,"events":[changed]})[0],409)
        self.assertEqual(post(obj)[0],200)
        self.assertTrue(all(not meta["deleted"] for meta in self.cloud.metadata()))
