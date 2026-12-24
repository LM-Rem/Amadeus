"""Real native Windows DPAPI/temporary Ed25519 key and existing formal runtime.
No real identity, account file, machine fingerprint output, service or network
other than isolated peer TLS. Non-Windows never substitutes a fake DPAPI.
"""
import json,os,base64,sys
from pathlib import Path
from tempfile import TemporaryDirectory
from hashlib import sha256
from uuid import uuid4
from copy import deepcopy
from unittest import TestCase,skipUnless,mock

from tools import component_pc_managed316 as m,component_owner_identity280 as ids
from amadeus import web_component_formal_activation as a,web_component_formal_dual as f,web_component_operator_services as svc
from amadeus.web_component_operator_binding import canonical
from research.clients.web_tls_fixture import _openssl_bin
from tests import test_web_component_formal_dual280 as support

def crypto():
    p=Path(_openssl_bin()).resolve();return a.OpenSSLVerifier(p,a._file_sha(p))
def scope():
    return {"node":"pc","pair":str(uuid4()),"epoch":str(uuid4()),"root_pin":"a"*64}
class Contract316(TestCase):
    def test_scope_rejects_nonpc_or_unknown_fields(self):
        self.assertEqual(m._scope(scope())["node"],"pc")
        for update in ({"node":"cloud"},{"root_pin":"none"},{"unexpected":True},{"pair":"not-uuid"}):
            with self.assertRaises(ValueError):m._scope(dict(scope(),**update))
    @skipUnless(os.name!="nt","non-Windows refusal")
    def test_no_nonwindows_managed_credentials_fallback(self):
        with mock.patch.object(m,"_identity") as old,mock.patch.object(m.paths,"preflight_new") as new,mock.patch.object(m,"_dpapi_protect") as dpapi:
            for action in (lambda:m.create_managed("/nonexistent",None),lambda:m.migrate_managed("/x","/y",None,lambda:"never"),
                           lambda:m.bind_managed_runtime(scope(),"/x","never",None,lambda:"never"),
                           lambda:m.validate_managed_runtime(scope(),"/x","never",None,{})):
                with self.assertRaisesRegex(ValueError,"windows_only"):action()
            old.assert_not_called();new.assert_not_called();dpapi.assert_not_called()
    def test_rekey_is_encrypted_and_preserves_synthetic_public(self):
        # Cross-platform verification of the actual two-stdin-line OpenSSL
        # encrypt-to-encrypt ceremony. No DPAPI bypass or real node state.
        with TemporaryDirectory(prefix="amadeus-rekey316-") as t:
            root=Path(t).resolve();old=root/"old";new=root/"new"
            c=crypto();before="temporary-old-key-316";after="random-new-synthetic-316"
            pub=ids.generate(old,"pc",c,before);old_bytes=(old/"private.pk8").read_bytes()
            new.mkdir(mode=0o700)
            cipher=m._rekey(c,old/"private.pk8",new,before,after);self.assertTrue(cipher.startswith(m.HDR))
            self.assertNotEqual(cipher,old_bytes);self.assertNotIn(before.encode(),cipher);self.assertNotIn(after.encode(),cipher)
            ids._write_new(new/"private.pk8",cipher)
            der=ids._run(c,("pkey","-in",new/"private.pk8","-passin","stdin","-pubout","-outform","DER"),folder=new,secret=after)
            self.assertEqual(base64.b64encode(der).decode(),pub["public_key"])
            with self.assertRaises(ValueError):ids._run(c,("pkey","-in",new/"private.pk8","-passin","stdin","-pubout"),folder=new,secret=before)
            self.assertEqual((old/"private.pk8").read_bytes(),old_bytes)

@skipUnless(os.name=="nt","requires native Windows CurrentUser DPAPI")
class Windows316(TestCase):
    def setUp(self):
        self.t=Path(self.enterContext(TemporaryDirectory(prefix="amadeus-test316-",dir=Path.home().resolve()))).resolve()
        self.root=self.t/"private";self.root.mkdir(mode=0o700);self.crypto=crypto()
        self.fakehome=self.root/"synthetic-account";self.fakehome.mkdir(mode=0o700)
        app=self.fakehome/"AppData";app.mkdir(mode=0o700);(app/"Local").mkdir(mode=0o700)
    def test_new_managed_exact_binding_runtime_and_no_rebind(self):
        node=self.root/"new-node";summary=m.create_managed(node,self.crypto);doc=ids.identity(node/"public.json","pc")
        self.assertEqual(summary["spki_sha256"],doc["spki_sha256"])
        self.assertEqual(set(x.name for x in node.iterdir()),{"private.pk8","public.json",m.WRAPPED})
        old_pem=(node/"private.pk8").read_bytes();wrapped=(node/m.WRAPPED).read_bytes()
        unlock=m._load_managed(node,doc["public_key"],self.crypto)
        self.assertEqual(len(unlock),64);self.assertNotIn(unlock.encode(),wrapped);self.assertNotIn(unlock.encode(),old_pem)
        with mock.patch.object(m,"_machine_pin",return_value="f"*64):
            with self.assertRaisesRegex(ValueError,"binding_mismatch"):m._load_managed(node,doc["public_key"],self.crypto)
        with self.assertRaisesRegex(ValueError,"enrollment_key_mismatch"):m._load_managed(node,"bad-key",self.crypto)
        s=scope();login="synthetic-login-password"
        with mock.patch.object(Path,"home",return_value=self.fakehome):
            fpath=self.fakehome/"AppData"/"Local"/"Amadeus-Control282"/("credentials-"+s["epoch"]+".dpapi")
            done=m.bind_managed_runtime(s,node,doc["public_key"],self.crypto,lambda:login);self.assertTrue(done["saved"])
            pack=fpath.read_bytes();self.assertNotIn(login.encode(),pack);self.assertNotIn(unlock.encode(),pack)
            kwargs=dict(device_identity=node,expected_public_key=doc["public_key"],crypto=self.crypto)
            self.assertEqual(svc.credentials(s,**kwargs),(unlock,login))
            with self.assertRaises(ValueError):svc.credentials(s) # managed marker cannot bypass trusted identity
            with mock.patch.object(m,"_machine_pin",return_value="b"*64):
                with self.assertRaisesRegex(ValueError,"binding_mismatch"):svc.credentials(s,**kwargs)
            spy=mock.Mock(return_value="not-used")
            with self.assertRaises(ValueError):m.bind_managed_runtime(s,node,doc["public_key"],self.crypto,spy)
            spy.assert_not_called();self.assertEqual(pack,fpath.read_bytes())
            # Legacy unmarked payload with managed identity does not bypass
            # the mandatory version check even if DPAPI decryption succeeds.
            s2=scope();badpath=fpath.parent/("credentials-"+s2["epoch"]+".dpapi")
            ids._write_new(badpath,m._dpapi_protect(canonical({"scope":s2,"secrets":[unlock,login]})))
            with self.assertRaisesRegex(ValueError,"credential_binding"):svc.credentials(s2,**kwargs)
            # Genuine old package remains accepted in the absence of a
            # managed marker/version; malformed extra fields remain denied.
            self.assertEqual(svc.credentials(s2),(unlock,login))
            s3=scope();p3=fpath.parent/("credentials-"+s3["epoch"]+".dpapi")
            ids._write_new(p3,m._dpapi_protect(canonical({"scope":s3,"secrets":[unlock,login],"unknown":"x"})))
            with self.assertRaisesRegex(ValueError,"credential_binding"):svc.credentials(s3)
        self.assertEqual((node/"private.pk8").read_bytes(),old_pem)
    def test_optional_migration_preserves_exact_ed25519_identity_and_original_bytes(self):
        old=self.root/"old";before="synthetic-existing-key-passphrase";doc=ids.generate(old,"pc",self.crypto,before)
        snapshot={x.name:x.read_bytes() for x in old.iterdir()}
        wrong=self.root/"wrong"
        with self.assertRaises(ValueError):m.migrate_managed(old,wrong,self.crypto,lambda:"wrong-synthetic-password")
        self.assertFalse(wrong.exists())
        new=self.root/"migrated";r=m.migrate_managed(old,new,self.crypto,lambda:before)
        self.assertTrue(r["migrated_same_identity"]);self.assertFalse(r["original_modified"])
        self.assertEqual(ids.identity(new/"public.json","pc"),doc)
        self.assertEqual((new/"public.json").read_bytes(),snapshot["public.json"])
        self.assertNotEqual((new/"private.pk8").read_bytes(),snapshot["private.pk8"])
        self.assertEqual({x.name:x.read_bytes() for x in old.iterdir()},snapshot)
        self.assertNotEqual(m._load_managed(new,doc["public_key"],self.crypto),before)
    def test_existing_formal_runtime_uses_managed_signer(self):
        # New test role before registration; enrollment signs its actual public
        # key and all real test stores/peer identities are temporary.
        node=self.root/"registered-managed";m.create_managed(node,self.crypto);doc=ids.identity(node/"public.json","pc")
        support.FormalDual280.setUpClass();self.addCleanup(support.FormalDual280.doClassCleanups)
        h=support.FormalDual280();h.ids=dict(h.ids,pc=doc);h.setUp();self.addCleanup(h.doCleanups)
        sc={"node":"pc","pair":h.pair,"epoch":h.epoch,"root_pin":h.ids["root"]["spki_sha256"]}
        self.assertEqual(h.en["payload"]["roles"]["pc"]["key"],doc["public_key"])
        with mock.patch.object(Path,"home",return_value=self.fakehome):
            m.bind_managed_runtime(sc,node,doc["public_key"],self.crypto,lambda:"synthetic-daily-password")
            unlock,_=svc.credentials(sc,device_identity=node,expected_public_key=doc["public_key"],crypto=self.crypto)
        pc=h.stores["pc"];w=h.witness["pc"];files=h.files["pc"];cfg=h.g["config_sha256"]["pc"];ev=h.g["evidence_sha256"]["pc"]
        ledger=f.FormalPeerLedger.provision(files["peer"],files["peerfloor"],profile=h.profile,node="pc",store=pc,witness=w,
                        config_sha256=cfg,evidence_sha256=ev,fence_check=lambda:h.fence("pc"))
        signer=ids.EncryptedIdentitySigner(node,"pc",doc["public_key"],self.crypto,lambda:unlock)
        gate=f.FormalDualGate(pc,w,ledger,h.profile,node_config_sha256=cfg,prepared_evidence_sha256=ev,signer=signer,fence_check=lambda:h.fence("pc"))
        self.addCleanup(gate.close);other=h.boot("cloud");srv=h.serve("cloud")
        gate.reconcile(srv.server_port,h.lanes["cloud"][1]);gate.require_ready();other.require_ready()

