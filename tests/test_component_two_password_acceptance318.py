"""#318 security boundary for two-passphrase operation. Disposable real stores,
keys and TLS only; no user file, OS service, API or production control root.
"""
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from uuid import uuid4
import hashlib,json,os,shutil

from amadeus import web_component_formal_dual as f, web_component_formal_activation as a
from tools import component_owner_identity280 as ids
from tests import test_web_component_formal_dual280 as base


def filehash(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()


class Lifecycle318(TestCase):
    # Use actual #280 enrolled signed profile, SQLite, witnesses, and mTLS.
    setUpClass=classmethod(base.FormalDual280.setUpClass.__func__)
    setUp=base.FormalDual280.setUp
    sign=base.FormalDual280.sign
    fence=base.FormalDual280.fence
    boot=base.FormalDual280.boot
    serve=base.FormalDual280.serve

    def test_new_control_public_key_requires_new_independent_root_confirmation(self):
        # Prior created but unenrolled material can be preserved while preparing
        # a candidate. Its prior verified pin does NOT authorize the new root.
        original=self.base/"root"/"public.json"
        old=filehash(original)
        fresh=self.t/"other-root"
        i=ids.generate(fresh,"root",self.crypto,"synthetic-recovery-"+str(uuid4()))
        self.assertNotEqual(i["spki_sha256"],self.ids["root"]["spki_sha256"])
        with self.assertRaisesRegex(ValueError,"pin_mismatch"):
            ids.installed_anchor(fresh/"public.json",self.ids["root"]["spki_sha256"])
        self.assertEqual(ids.installed_anchor(fresh/"public.json",i["spki_sha256"]).pinned_sha256,i["spki_sha256"])
        self.assertEqual(filehash(original),old)
        # A pin for the new independently approved root cannot validate the old
        # enrollment either; silently swapping roles/roots is not a migration.
        anchor=ids.installed_anchor(fresh/"public.json",i["spki_sha256"])
        with self.assertRaises(ValueError):f.FormalDualProfile(anchor,self.en,self.grant,self.crypto).validate()

    def test_same_identity_recovery_can_restart_without_reprovision_or_erasing_withdrawals(self):
        pc=self.boot("pc");cloud=self.boot("cloud");srv=self.serve("cloud")
        cfg=self.lanes["cloud"][1];pc.reconcile(srv.server_port,cfg)
        self.assertIsNone(pc.require_ready());self.assertIsNone(cloud.require_ready())
        with pc.admitted():pc.store.withdraw(str(uuid4()),"turn",self.op,mode="normal")
        # A real native withdrawal advances local and peer high-water evidence.
        cloud.store.ingest(pc.store.export(cloud.store.stats(mode="normal")["received"],mode="normal"),authenticated_peer="pc",mode="normal")
        pc.reconcile(srv.server_port,cfg);self.assertIsNone(pc.require_ready())
        original={n:self.ledgers[n].report() for n in ("pc","cloud")}
        dead={g.node:g.local()["dead"] for g in (pc,cloud)}
        self.assertTrue(dead["pc"]);self.assertEqual(dead["pc"],dead["cloud"])
        for g in (pc,cloud):g.close()
        # Simulate ordinary same-key credential recovery by reopening exactly
        # the existing files and unchanged enrollment/boot grant (no provision).
        pc2=self.boot("pc");cloud2=self.boot("cloud")
        for g in (pc2,cloud2):
            with self.assertRaisesRegex(ValueError,"cold_peer"):g.require_ready()
        for n in original:self.assertEqual(self.ledgers[n].report(),original[n])
        pc2.reconcile(self.serve("cloud").server_port,cfg)
        self.assertIsNone(pc2.require_ready());self.assertIsNone(cloud2.require_ready())
        for g in (pc2,cloud2):
            self.assertEqual(g.local()["dead"],dead[g.node])
            with g.store._tx() as (db,_):self.assertTrue(db.execute("SELECT 1 FROM dead WHERE op=?",(self.op,)).fetchone())

    def test_new_grant_or_new_node_identity_cannot_reopen_current_peer_ledger(self):
        pc=self.boot("pc");cloud=self.boot("cloud");srv=self.serve("cloud");cfg=self.lanes["cloud"][1]
        pc.reconcile(srv.server_port,cfg)
        with pc.admitted():pc.store.withdraw(str(uuid4()),"turn",self.op,mode="normal")
        cloud.store.ingest(pc.store.export(cloud.store.stats(mode="normal")["received"],mode="normal"),authenticated_peer="pc",mode="normal")
        pc.reconcile(srv.server_port,cfg)
        original={n:{k:filehash(self.files[n][k]) for k in ("data","floor","witness","peer","peerfloor")} for n in ("pc","cloud")}
        for g in (pc,cloud):g.close()
        old_binding=self.profile.validate()[2]
        # Even an otherwise valid freshly signed duration change changes the
        # cryptographic binding; mutating only the grant is NOT a renewal tool.
        changed=deepcopy(self.g);changed["approval"]=str(uuid4());changed["until_ms"]+=60000
        renewal=f.FormalDualProfile(self.anchor,self.en,self.sign("boot-grant",changed),self.crypto)
        self.assertNotEqual(renewal.validate()[2],old_binding)
        # Likewise a lost host's independent replacement signing key cannot be
        # silently enrolled over the previous ledger, even when an owner signs.
        other=self.t/"replacement-pc";replacement=ids.generate(other,"pc",self.crypto,"synthetic-node-"+str(uuid4()))
        e=deepcopy(self.e);e["roles"]["pc"]={"domain":replacement["domain"],"authority":replacement["authority"],"key":replacement["public_key"]}
        en=self.sign("enrollment",e);g=deepcopy(self.g);g["enrollment"]=a.digest(en);g["approval"]=str(uuid4())
        signed=ids.sign_proposal("boot-grant",g,self.base/"owner",self.crypto,lambda:self.secret,ids.preview("boot-grant",g)["confirm_sha256"],
             trusted_root=self.base/"root"/"public.json",root_pin=self.anchor.pinned_sha256,enrollment=en)
        replaced=f.FormalDualProfile(self.anchor,en,signed,self.crypto);self.assertNotEqual(replaced.validate()[2],old_binding)
        for profile in (renewal,replaced):
            for n in ("pc","cloud"):
                p=self.files[n]
                with self.assertRaises(ValueError):f.FormalPeerLedger.open(p["peer"],p["peerfloor"],profile=profile,node=n)
                with self.assertRaises(ValueError):
                    f.FormalPeerLedger.provision(p["peer"],p["peerfloor"],profile=profile,node=n,store=self.stores[n],witness=self.witness[n],
                        config_sha256=g["config_sha256"][n],evidence_sha256=g["evidence_sha256"][n],fence_check=lambda:None)
        self.assertEqual(original,{n:{k:filehash(self.files[n][k]) for k in original[n]} for n in original})
        for n in original:self.assertEqual(f.FormalPeerLedger.open(self.files[n]["peer"],self.files[n]["peerfloor"],profile=self.profile,node=n).binding,old_binding)

class Combined318(TestCase):
    """Actual new #315 control and #304 certs with #316 and #317 runtime shape.

    Windows performs native real CurrentUser DPAPI for a disposable PC identity.
    Linux tests #317 encrypted-host assembly separately (no actual host key use).
    All browser sockets and signed dual metadata are temporary loopback only.
    """
    setUpClass=classmethod(base.FormalDual280.setUpClass.__func__)
    setUp=base.FormalDual280.setUp
    sign=base.FormalDual280.sign
    fence=base.FormalDual280.fence
    boot=base.FormalDual280.boot
    serve=base.FormalDual280.serve

    def test_both_passwords_control_backup_two_browser_logins_and_dual_admission(self):
        from contextlib import ExitStack
        from types import SimpleNamespace as NS
        from unittest import mock
        from secrets import token_urlsafe,token_hex
        from tools import component_personal_recovery315 as recovery,component_tls_workflow304 as tls
        from tools import component_pc_managed316 as pcman
        from amadeus import web_component_systemd_credential317 as cloudman
        from amadeus.web_component_operator_entry import internal_browser,Unavailable
        from amadeus.web_memory_component_index import ComponentMemoryIndex
        from amadeus.p9_pilot import certificate_id
        from research.clients.web_amf2_runtime213 import Browser
        root=Path(self.enterContext(TemporaryDirectory(prefix="amadeus318-combined-",dir=Path.home().resolve() if os.name=="nt" else None))).resolve()
        recovery_pw=token_urlsafe(40);login_pw=token_urlsafe(36)
        old={r:{x:filehash(self.base/r/x) for x in ("private.pk8","public.json")} for r in ids.ROLES}
        req={n:tls.create_requests(n,root/("old-tls-"+n),root/(n+"-requests.json"),self.crypto,lambda v:v,lambda _:None) for n in ("pc","cloud")}
        old_csr={n:filehash(req[n]["csr_bundle"]) for n in req}
        old_tls_files={p:filehash(p) for n in req for p in (root/("old-tls-"+n)).rglob("*") if p.is_file()}
        asks=[];reviews=[];announced=[]
        def ask():asks.append("recovery");return recovery_pw
        def confirm(v):reviews.append(v);return v
        control=root/"control";out=root/"issued.json"
        created=recovery.new_with_tls(control,out,req["pc"]["csr_bundle"],req["pc"]["sha256"],req["cloud"]["csr_bundle"],req["cloud"]["sha256"],365,self.crypto,confirm,ask,announced.append)
        pin=created["root_pin"];self.assertEqual(asks,["recovery"]);self.assertEqual(len(reviews),2)
        self.assertNotEqual(pin,self.anchor.pinned_sha256)
        self.assertEqual(old_csr,{n:filehash(req[n]["csr_bundle"]) for n in req})
        self.assertEqual(old_tls_files,{p:filehash(p) for p in old_tls_files},"new signing must reuse original CSR and keys")
        self.assertEqual(old,{r:{x:filehash(self.base/r/x) for x in old[r]} for r in old})
        # Exactly one temporary offline recovery backup, allowlisted control
        # encrypted keys and public receipts only. Never copy a node private key.
        backup=root/"offline-backup";backup.mkdir(mode=0o700)
        control_names=[Path(recovery.MARK),*(Path(r)/x for r in recovery.ROLES for x in ("private.pk8","public.json")),
                       *(Path("tls-ca")/lane/x for lane in tls.LANES for x in ("ca-private.pk8","ca.pem"))]
        for name in control_names:
            dst=backup/name
            sub=backup
            for part in name.parent.parts:
                sub=sub/part;sub.mkdir(mode=0o700,exist_ok=True)
            ids._write_new(dst,(control/name).read_bytes())
            if name.suffix==".pk8":self.assertTrue(dst.read_bytes().startswith(b"-----BEGIN ENCRYPTED PRIVATE KEY-----"))
        self.assertEqual({p.relative_to(backup) for p in backup.rglob("*") if p.is_file()},set(control_names))
        asks.clear();recovered=recovery.verify_recovery(backup,pin,self.crypto,ask,backup/"tls-ca")
        self.assertEqual(asks,["recovery"]);self.assertEqual(len(recovered["ca"]),5)
        self.assertEqual(len({v["spki_sha256"] for v in recovered["ca"].values()}),5)
        self.assertEqual(recovered["owner_pin"],created["owner_pin"])
        with self.assertRaises(ValueError):recovery.verify_recovery(backup,pin,self.crypto,lambda:token_urlsafe(40),backup/"tls-ca")
        # Managed node keys are independent of recovery, and each runtime sees
        # the same day-use login without importing offline control material.
        nd={n:root/("new-"+n) for n in ("pc","cloud")};secrets={};pub={};scope={n:{"node":n,"pair":self.pair,"epoch":self.epoch,"root_pin":pin} for n in nd}
        if os.name=="nt":
            from amadeus.web_pc_bridge import _dpapi_unprotect
            pcman.create_managed(nd["pc"],self.crypto);pub["pc"]=ids.identity(nd["pc"]/"public.json","pc")
            self.assertEqual(set(p.name for p in nd["pc"].iterdir()),{"private.pk8","public.json",pcman.WRAPPED})
        else:
            # No claim of DPAPI support on Linux; its cross-platform partner
            # signs with a fresh disposable fixture key for actual mTLS.
            secrets["pc"]=token_urlsafe(48);pub["pc"]=ids.generate(nd["pc"],"pc",self.crypto,secrets["pc"])
        # In the root-only WSL fixture, actual systemd-creds is restricted to
        # its own disposable synthetic host-key selector; no real host secret.
        native_cloud=os.name=="posix" and os.geteuid()==0 and Path("/usr/bin/systemd-creds").is_file()
        if native_cloud:
            import pwd,grp
            from tools import component_cloud_credentials317 as cloudtool
            from tests.test_component_cloud_credentials317 import OwnedLinux317
            service=(pwd.getpwnam("nobody").pw_uid,grp.getgrnam("nogroup").gr_gid)
            target=root/"cloud-identities";target.mkdir(mode=0o710);os.chown(target,0,service[1]);target.chmod(0o710)
            sealed=root/"cloud-cipher";sealed.mkdir(mode=0o700)
            keydir=root/"synthetic-systemd-host";keydir.mkdir(mode=0o700)
            harness=NS(keydir=keydir);cloud_cipher=OwnedLinux317.cipher(harness)
            nd["cloud"]=target/"new-cloud";pending=sealed/"pending.cred";active=sealed/"active.cred"
            made=cloudtool.prepare_node(identity=nd["cloud"],pending=pending,service=service,crypto=self.crypto,cipher=cloud_cipher)
            pub["cloud"]=made["public"]
            self.assertNotIn("secret",made);self.assertTrue((keydir/"host-a").is_file())
            cb=cloudman.marker(nd["cloud"],pub["cloud"]["public_key"])
        else:
            # No claim of a systemd host binding on Windows/unprivileged
            # Linux. Real cipher/UID/mount is checked in a separate root fixture.
            secrets["cloud"]=token_hex(32);pub["cloud"]=ids.generate(nd["cloud"],"cloud",self.crypto,secrets["cloud"])
            cb=cloudman.public_binding(pub["cloud"])
        # Transfer only public certificates from unchanged pre-existing CSRs.
        configs={};meta={};self.lanes={}
        for n in nd:
            conf=root/(n+".config.json")
            tls.install_public(root/("old-tls-"+n),n,req[n]["csr_bundle"],req[n]["sha256"],out,created["tls"]["sha256"],conf,self.crypto,confirm,announced.append)
            configs[n]=tls.decode_json(conf.read_bytes())
            self.assertEqual(old_csr[n],filehash(req[n]["csr_bundle"]))
        for n in nd:
            peer="cloud" if n=="pc" else "pc";lane=configs[n]["setup"]["server_lane"]
            self.lanes[n]=(lane,configs[peer]["setup"]["client_lane"])
            m={"node":n,"pair":self.pair,"epoch":self.epoch,"initial":self.local[n],
               "server_lane":{"ca_pin":certificate_id(lane["ca"]),"server_pin":certificate_id(lane["cert"]),"client_pin":lane["peer_sha256"]},
               "config_sha256":self.g["config_sha256"][n],"evidence_sha256":self.g["evidence_sha256"][n]}
            meta[n]=root/(n+"-meta.json");base.put(meta[n],m)
        ev=root/"evidence";ev.mkdir(mode=0o700);asks.clear();reviews.clear()
        # Two separate explicit confirmations, ONE secret input.
        signed=recovery.sign_pair(control,pin,nd["pc"]/"public.json",nd["cloud"]/"public.json",meta["pc"],meta["cloud"],self.g["from_ms"],self.g["until_ms"],ev,self.crypto,confirm,ask,announced.append)
        self.assertEqual(asks,["recovery"]);self.assertEqual(len(set(reviews)),2)
        approved=f.FormalDualProfile(ids.installed_anchor(control/"root"/"public.json",pin),ids._read(signed["enrollment"]),ids._read(signed["boot_grant"]),self.crypto)
        ep,g,_=approved.validate();self.assertEqual(g["channels"],[]);self.assertFalse(g["migration"])
        self.assertEqual(len({pin,recovered["owner_pin"],pub["pc"]["spki_sha256"],pub["cloud"]["spki_sha256"]}),4)
        if os.name=="nt":
            dest=root/"managed-runtime";calls=[]
            # Only credential output path is substituted: native CurrentUser
            # DPAPI, actual MachineGuid binding and key proof still execute.
            with mock.patch.object(pcman,"_credentials_folder",return_value=dest):
                def login():calls.append("login");return login_pw
                pcman.bind_managed_runtime(scope["pc"],nd["pc"],ep["roles"]["pc"]["key"],self.crypto,login)
                self.assertEqual(calls,["login"])
                blob=(dest/("credentials-"+self.epoch+".dpapi")).read_bytes()
                val=json.loads(_dpapi_unprotect(blob));self.assertNotIn(recovery_pw.encode(),blob);self.assertNotIn(login_pw.encode(),blob)
                secrets["pc"],password=pcman.validate_managed_runtime(scope["pc"],nd["pc"],ep["roles"]["pc"]["key"],self.crypto,val)
                self.assertEqual(password,login_pw)
                with mock.patch.object(pcman,"_machine_pin",return_value="f"*64),self.assertRaises(ValueError):
                    pcman.validate_managed_runtime(scope["pc"],nd["pc"],ep["roles"]["pc"]["key"],self.crypto,val)
        if native_cloud:
            plan,check=cloudtool.plan_bind(approved,pin,nd["cloud"],pending,active)
            calls=[]
            def cloud_login():calls.append("login");return login_pw
            with self.assertRaisesRegex(ValueError,"exact_bind_review"):
                cloudtool.bind_credential(approved,pin,nd["cloud"],pending,active,confirm="f"*64,cipher=cloud_cipher,crypto=self.crypto,login_secret=cloud_login)
            self.assertEqual(calls,[]);self.assertFalse(active.exists())
            bound=cloudtool.bind_credential(approved,pin,nd["cloud"],pending,active,confirm=check,cipher=cloud_cipher,crypto=self.crypto,login_secret=cloud_login)
            self.assertEqual(calls,["login"]);self.assertTrue(bound["pending_retained"])
            encrypted=active.read_bytes();raw=cloud_cipher.decrypt(cloudman.NAME,encrypted)
            secrets["cloud"],cloud_password=cloudman.parse(raw,scope["cloud"],cb);self.assertEqual(cloud_password,login_pw)
            self.assertNotIn(login_pw.encode(),encrypted);self.assertNotIn(secrets["cloud"].encode(),encrypted)
            with self.assertRaises(ValueError):OwnedLinux317.cipher(harness,"other-fixture-host").decrypt(cloudman.NAME,encrypted)
        else:
            cp=cloudman.payload(scope["cloud"],cb,secrets["cloud"],login_pw)
            raw=json.dumps(cp,separators=(",",":"),ensure_ascii=True).encode("ascii")
        self.assertNotIn(recovery_pw.encode(),raw)
        self.assertEqual(cloudman.parse(raw,scope["cloud"],cb),(secrets["cloud"],login_pw))
        with self.assertRaises(ValueError):cloudman.parse(raw,{**scope["cloud"],"epoch":str(uuid4())},cb)
        self.assertEqual(len({secrets["pc"],secrets["cloud"],login_pw,recovery_pw}),4)
        # Actually cancel after enrollment: no implicit boot permission, no
        # regenerated root, retain signed earlier approval for explicit resume.
        denied=root/"partial-review";denied.mkdir(mode=0o700);reviews.clear();asks.clear()
        def cancel_second(v):reviews.append(v);return v if len(reviews)==1 else "decline"
        with self.assertRaisesRegex(ValueError,"exact_review"):
            recovery.sign_pair(control,pin,nd["pc"]/"public.json",nd["cloud"]/"public.json",meta["pc"],meta["cloud"],self.g["from_ms"],self.g["until_ms"],denied,self.crypto,cancel_second,ask,announced.append)
        self.assertEqual(asks,["recovery"]);self.assertTrue((denied/"enrollment-signed.json").is_file());self.assertFalse((denied/"boot-grant-signed.json").exists())
        self.assertNotIn(recovery_pw,str(announced));self.assertNotIn(login_pw,str(announced));self.assertNotIn(secrets["pc"],str(announced));self.assertNotIn(secrets["cloud"],str(announced))
        for n in nd:
            p=self.files[n];store=self.stores[n];w=self.witness[n]
            ledger=f.FormalPeerLedger.provision(p["peer"],p["peerfloor"],profile=approved,node=n,store=store,witness=w,
                  config_sha256=g["config_sha256"][n],evidence_sha256=g["evidence_sha256"][n],fence_check=lambda:None)
            signer=ids.EncryptedIdentitySigner(nd[n],n,ep["roles"][n]["key"],self.crypto,lambda n=n:secrets[n])
            gate=f.FormalDualGate(store,w,ledger,approved,node_config_sha256=g["config_sha256"][n],prepared_evidence_sha256=g["evidence_sha256"][n],signer=signer,fence_check=lambda:None)
            self.gates[n]=gate;self.addCleanup(gate.close)
            with self.assertRaisesRegex(ValueError,"cold_peer"):gate.require_ready()
        srv=self.serve("cloud");self.gates["pc"].reconcile(srv.server_port,self.lanes["cloud"][1])
        for n in nd:self.assertIsNone(self.gates[n].require_ready())
        # Browser processes have the exact SAME login password, separate
        # authenticated sessions, and reject the recovery password.
        with ExitStack() as st:
            for n in nd:
                d=root/(n+"-index");d.mkdir(mode=0o700);idx=ComponentMemoryIndex.initialize(d/"index.db",self.stores[n]);st.callback(idx.close)
                spec=configs[n]["target"];cfg=NS(port=0,cert=spec["browser_cert"],key=spec["browser_key"])
                host=st.enter_context(internal_browser(cfg,login_pw,self.stores[n],idx,self.witness[n],self.gates[n],Unavailable(),allow_text=False))
                b=Browser(host,configs[n]["browser_ca"])
                self.assertNotEqual(b.post("login",{"password":recovery_pw,"device_name":"fixture318"})[0],200)
                self.assertEqual(b.post("login",{"password":login_pw,"device_name":"fixture318"})[0],200)
                self.assertEqual(b.post("logout",{})[0],200)
