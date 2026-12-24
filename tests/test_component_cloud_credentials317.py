"""Own synthetic keys and an isolated WSL systemd host key only; no ECS or real host secret."""
import json,os,subprocess,sys,tempfile,unittest
from pathlib import Path
from hashlib import sha256
from uuid import uuid4
from unittest.mock import patch
from amadeus import web_component_systemd_credential317 as m
from amadeus import web_component_formal_activation as a
from amadeus.web_component_operator_binding import canonical
from tools import component_cloud_credentials317 as tool,component_owner_identity280 as ids
from tests import test_web_component_formal_dual280 as support

def uid():return str(uuid4())
class Runtime317(unittest.TestCase):
    def setUp(self):
        self.scope={"node":"cloud","pair":uid(),"epoch":uid(),"root_pin":"a"*64}
        self.binding={"format":m.MARKER_FORMAT,"node":"cloud","public_key_sha256":"b"*64,"identity_sha256":"c"*64}
        self.data=canonical(m.payload(self.scope,self.binding,"d"*64,"synthetic-daily-login"))
    def test_strict_scope_private_role_and_no_duplicate_fields(self):
        self.assertEqual(m.parse(self.data,self.scope,self.binding),("d"*64,"synthetic-daily-login"))
        for diff in (dict(self.scope,epoch=uid()),dict(self.scope,root_pin="f"*64),dict(self.scope,node="pc")):
            with self.assertRaises(ValueError):m.parse(self.data,diff,self.binding)
        with self.assertRaises(ValueError):m.parse(self.data,self.scope,dict(self.binding,public_key_sha256="f"*64))
        with self.assertRaises(ValueError):m.parse(self.data.rstrip()[:-1]+b',"format":"another"}',self.scope,self.binding)
        with self.assertRaises(ValueError):m.payload(self.scope,self.binding,"ordinary-old-passphrase","synthetic-login")
    def test_managed_shared_hook_and_secret_only_stdin(self):
        from amadeus import web_component_operator_services as svc
        from types import SimpleNamespace
        cipher=object.__new__(tool.SystemdCipher);cipher.path=tool.CREDS
        sentinel=b"synthetic-sensitive-stdin-only"
        with patch.object(tool.subprocess,"run",return_value=SimpleNamespace(returncode=0,stdout=b"ciphertext")) as run,patch.dict(os.environ,{"SSH_CONNECTION":"synthetic-ssh-session"}):
            cipher._run(["--name="+m.NAME,"--with-key=host","encrypt","-","-"],sentinel)
            args,kw=run.call_args;self.assertEqual(kw["input"],sentinel);self.assertNotIn(sentinel.decode(),str(args))
            self.assertNotIn(sentinel.decode(),str(kw["env"]));self.assertNotIn("SSH_CONNECTION",kw["env"]);self.assertNotIn("SYSTEMD_CREDENTIAL_SECRET",kw["env"])
        if os.name!="posix":return
        with patch.object(m,"marker",return_value=self.binding),patch.object(m,"load",return_value=("d"*64,"synthetic-daily-login")) as load:
            self.assertEqual(svc.credentials(self.scope,device_identity=Path("/synthetic/unused"),expected_public_key="fixture-key"),
                             ("d"*64,"synthetic-daily-login"));load.assert_called_once_with(self.scope,self.binding)
        with tempfile.TemporaryDirectory() as td:
            fake=Path(td);(fake/m.NAME).write_text("synthetic")
            with patch.object(m,"marker",return_value=None),patch.object(m,"BASE",fake):
                with self.assertRaisesRegex(ValueError,"marker_required"):
                    svc.credentials(self.scope,device_identity=Path("/synthetic/unused"),expected_public_key="fixture-key")
        with patch.object(tool,"_real_linux_host",return_value=True),patch.object(os,"geteuid",return_value=0),patch.dict(os.environ,{"SSH_CONNECTION":"strict-known-host-fixture"}):
            with patch.object(sys.stdin,"isatty",return_value=True),patch.object(sys.stderr,"isatty",return_value=True):
                tool._local_admin(interactive=True)
            with patch.object(sys.stdin,"isatty",return_value=False):
                with self.assertRaisesRegex(ValueError,"console_required"):tool._local_admin(interactive=True)
        with patch.object(tool,"_real_linux_host",return_value=False),patch.object(os,"geteuid",return_value=0):
            with self.assertRaisesRegex(ValueError,"actual_linux_host"):tool._local_admin()

    def test_acl_group_permission_not_accepted(self):
        if os.name!="posix":self.skipTest("POSIX ACL only")
        import struct
        from types import SimpleNamespace
        with tempfile.TemporaryDirectory() as td:
            p=Path(td)/"public-fixture";p.write_text("public");p.chmod(0o440)
            # Synthetic extended ACL with unrelated effective group access.
            bad=struct.pack("<I",2)+b"".join(struct.pack("<HHI",*x) for x in
                ((1,4,0xffffffff),(2,4,12345),(4,4,0xffffffff),(16,4,0xffffffff),(32,0,0xffffffff)))
            with patch.object(os,"getxattr",return_value=bad):
                with self.assertRaisesRegex(ValueError,"untrusted_credential_acl"):m._private_credential_path(p)

    def test_legacy_conflict_and_readonly_gate(self):
        if os.name=="nt":self.skipTest("POSIX readonly mount check")
        with tempfile.TemporaryDirectory() as td:
            base=Path(td).resolve();(base/m.NAME).write_bytes(self.data);(base/m.NAME).chmod(0o400)
            with self.assertRaisesRegex(ValueError,"not_readonly"):m._read_mounted(base,self.scope,self.binding)
            from types import SimpleNamespace
            base.chmod(0o500)
            with patch.object(os,"statvfs",return_value=SimpleNamespace(f_flag=os.ST_RDONLY)):
                self.assertEqual(m._read_mounted(base,self.scope,self.binding)[1],"synthetic-daily-login")
                base.chmod(0o700);(base/"node-passphrase").write_text("fixture");(base/"node-passphrase").chmod(0o400);base.chmod(0o500)
                with self.assertRaisesRegex(ValueError,"legacy_credential_conflict"):m._read_mounted(base,self.scope,self.binding)
            # Test mount above belongs to fixture only; production entry refuses
            # arbitrary CREDENTIALS_DIRECTORY even under a genuine caller.
            with patch.object(os,"geteuid",return_value=1000),patch.dict(os.environ,{"CREDENTIALS_DIRECTORY":td}):
                with self.assertRaisesRegex(ValueError,"systemd_directory"):m.load(self.scope,self.binding)
            base.chmod(0o700)

@unittest.skipUnless(sys.platform.startswith("linux") and getattr(os,"geteuid",lambda:1)()==0 and tool.CREDS.exists(),
                     "actual isolated systemd host-key test needs Linux root fixture")
class OwnedLinux317(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        support.FormalDual280.setUpClass();cls.addClassCleanup(support.FormalDual280.doClassCleanups)
    def setUp(self):
        self.h=support.FormalDual280();self.h.setUp();self.addCleanup(self.h.doCleanups)
        self.t=self.h.t;import pwd,grp
        self.service=(pwd.getpwnam("nobody").pw_uid,grp.getgrnam("nogroup").gr_gid)
        self.ids=self.t/"new-identities";self.ids.mkdir(mode=0o710);os.chown(self.ids,0,self.service[1]);self.ids.chmod(0o710)
        self.ciphers=self.t/"sealed-new";self.ciphers.mkdir(mode=0o700)
        self.keydir=self.t/"synthetic-systemd-host";self.keydir.mkdir(mode=0o700)
        self.crypto=self.h.crypto
    def cipher(self,key="host-a"):
        own=self.keydir/key
        class Harness(tool.SystemdCipher):
            """Actual systemd-creds command, with synthetic host-key location only.
            Production SystemdCipher never accepts this environment override.
            """
            def _run(self,argv,input):
                p=subprocess.run([str(self.path),*argv],input=input,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,
                    env={"PATH":"/usr/bin:/bin","LANG":"C","LC_ALL":"C","SYSTEMD_CREDENTIAL_SECRET":str(own)},cwd="/",timeout=30)
                tool.need(p.returncode==0 and 0<len(p.stdout)<=tool._MAX,"managed_cloud_systemd_creds_refused")
                return p.stdout
        return Harness()
    def test_owned_rewrap_exact_enrollment_host_key_and_review_fragment(self):
        h=self.h;root_pin=h.anchor.pinned_sha256;old=h.base/"cloud";old_key=(old/"private.pk8").read_bytes()
        old_public=(old/"public.json").read_bytes();cipher=self.cipher();identity=self.ids/"candidate";pending=self.ciphers/"pending.cred";active=self.ciphers/"active.cred"
        prepared=tool.prepare_node(identity=identity,pending=pending,service=self.service,crypto=self.crypto,cipher=cipher,
                    old=old,old_pin=h.ids["cloud"]["spki_sha256"],old_secret=lambda:h.secret)
        self.assertEqual(prepared["public"],h.ids["cloud"])
        self.assertEqual((old/"private.pk8").read_bytes(),old_key);self.assertEqual((old/"public.json").read_bytes(),old_public)
        self.assertNotEqual((identity/"private.pk8").read_bytes(),old_key)
        self.assertEqual(identity.stat().st_uid,self.service[0]);self.assertEqual(identity.stat().st_mode&0o777,0o500)
        self.assertEqual((identity/"private.pk8").stat().st_mode&0o777,0o400)
        self.assertEqual(pending.stat().st_uid,0);self.assertEqual(pending.stat().st_mode&0o777,0o600)
        self.assertTrue((self.keydir/"host-a").is_file())
        plan,check=tool.plan_bind(h.profile,root_pin,identity,pending,active)
        calls=[]
        with self.assertRaisesRegex(ValueError,"exact_bind_review"):
            tool.bind_credential(h.profile,root_pin,identity,pending,active,confirm="f"*64,cipher=cipher,crypto=self.crypto,
                                 login_secret=lambda:calls.append(True))
        self.assertEqual(calls,[]);self.assertFalse(active.exists())
        with self.assertRaisesRegex(ValueError,"root_pin"):
            tool.plan_bind(h.profile,"f"*64,identity,pending,active)
        out=tool.bind_credential(h.profile,root_pin,identity,pending,active,confirm=check,cipher=cipher,crypto=self.crypto,
                                 login_secret=lambda:"synthetic-existing-daily-password")
        payload=cipher.decrypt(m.NAME,active.read_bytes());node,login=m.parse(payload,plan["scope"],plan["identity"])
        self.assertEqual(login,"synthetic-existing-daily-password");self.assertEqual(len(node),64);self.assertNotEqual(node,login)
        self.assertNotEqual(node,h.secret);self.assertNotIn(node.encode(),pending.read_bytes());self.assertNotIn(login.encode(),active.read_bytes())
        self.assertTrue(pending.exists());tool._check_key(identity,self.crypto,node,prepared["public"])
        # Cannot decrypt on a different synthetic machine-key selector or wrong credential name.
        with self.assertRaises(ValueError):self.cipher("other-host").decrypt(m.NAME,active.read_bytes())
        with self.assertRaises(ValueError):cipher.decrypt(m.PENDING_NAME,active.read_bytes())
        fragment=tool.dropin_text(active,out["cipher_sha256"],self.service)
        self.assertIn("LoadCredentialEncrypted=amadeus-node-317:",fragment);self.assertNotIn(node,fragment);self.assertNotIn(login,fragment)
        self.assertNotIn("ExecStart=",fragment);self.assertNotIn("User=",fragment);self.assertNotIn("Group=",fragment)
        with self.assertRaises(ValueError):tool.dropin_text(active,"f"*64,self.service)
        with self.assertRaises(ValueError):tool.prepare_node(identity=identity,pending=pending,service=self.service,crypto=self.crypto,cipher=cipher)
    def test_fresh_pending_no_login_or_profile_required_then_wrong_enrollment_rejected(self):
        identity=self.ids/"fresh";pending=self.ciphers/"fresh.cred";active=self.ciphers/"final.cred";cipher=self.cipher()
        prepared=tool.prepare_node(identity=identity,pending=pending,service=self.service,crypto=self.crypto,cipher=cipher)
        public=prepared["public"];binding=m.marker(identity,public["public_key"])
        self.assertIsNotNone(binding)
        self.assertNotIn("secret",prepared);secret=tool.pending_secret(pending,cipher,binding);self.assertEqual(len(secret),64)
        tool._check_key(identity,self.crypto,secret,public)
        with self.assertRaisesRegex(ValueError,"not_enrolled_identity"):
            tool.plan_bind(self.h.profile,self.h.anchor.pinned_sha256,identity,pending,active)
        self.assertFalse(active.exists())
    def test_actual_transient_systemd_credential_mount_shape(self):
        # Not the real service or actual credential. PID1 gets one intentionally
        # public synthetic fixture body via LoadCredential solely to test the
        # read-only mount/UID interface. Host-key encryption tested separately
        # with isolated key above; never create/inspect PID1's real host secret.
        data=self.ciphers/"public-fixture-not-secret";scope={"node":"cloud","pair":uid(),"epoch":uid(),"root_pin":"a"*64}
        binding={"format":m.MARKER_FORMAT,"node":"cloud","public_key_sha256":"b"*64,"identity_sha256":"c"*64}
        data.write_bytes(canonical(m.payload(scope,binding,"d"*64,"synthetic-public-test")));data.chmod(0o600)
        repository=Path(__file__).resolve().parents[1]
        code=("import json,os,sys;from pathlib import Path;sys.path.insert(0,sys.argv[1]);"
              "from amadeus import web_component_systemd_credential317 as m;"
              "v=m._read_mounted(Path(os.environ['CREDENTIALS_DIRECTORY']),json.loads(sys.argv[2]),json.loads(sys.argv[3]));"
              "assert os.geteuid()!=0 and v==('d'*64,'synthetic-public-test');print('fixture_mount_readonly_ok')")
        p=subprocess.run(["/usr/bin/systemd-run","--unit=amadeus-317-fixture-"+uuid4().hex,"--wait","--pipe","--collect","--quiet",
                          "--property=User=nobody","--property=Group=nogroup","--property=LoadCredential="+m.NAME+":"+str(data),
                          "/usr/bin/python3","-I","-S","-B","-c",code,str(repository),json.dumps(scope),json.dumps(binding)],
                         capture_output=True,timeout=25,env={"PATH":"/usr/bin:/bin","LANG":"C"})
        self.assertEqual(p.returncode,0,p.stderr.decode("utf8","replace")[:2500])
        self.assertIn(b"fixture_mount_readonly_ok",p.stdout)
