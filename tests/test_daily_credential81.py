"""Guard matrix for the exact reviewed, extracted runtime: no network, secrets, installed services or account."""
import errno
import importlib.util
import os
from pathlib import Path
import stat
import struct
import sys
import tempfile
from types import SimpleNamespace
from unittest import TestCase,skipUnless
from unittest.mock import patch
from io import BytesIO
import zipfile
from tools import build_daily_credential81 as slot,build_web_host_candidate as base,daily_bundle79 as rt


def packed(entries,version=2):
    return struct.pack("<I",version)+b"".join(struct.pack("<HHI",*x) for x in entries)


@skipUnless(slot.SOURCE.is_file(),"requires verified independent ECS79 kit")
class Gate(TestCase):
    @classmethod
    def setUpClass(cls):
        tmp=tempfile.TemporaryDirectory();cls.addClassCleanup(tmp.cleanup)
        d=Path(tmp.name);payload=slot.package()
        p=d/"runtime.zip";p.write_bytes(payload)
        rt.check(p,expected=base._sha(payload),extract=d/"app")
        spec=importlib.util.spec_from_file_location("amadeus._exact81_test",d/"app"/slot.GATE)
        cls.g=importlib.util.module_from_spec(spec);spec.loader.exec_module(cls.g)

    def test_only_code_slot_gate_changed_and_old_ops_contract_works(self):
        with zipfile.ZipFile(slot.SOURCE) as k,zipfile.ZipFile(BytesIO(k.read(rt.BUNDLE))) as old,zipfile.ZipFile(BytesIO(slot.package())) as new:
            self.assertEqual(old.namelist(),new.namelist())
            self.assertEqual({p for p in old.namelist() if old.read(p)!=new.read(p)},{rt.MANIFEST,slot.GATE})
            self.assertEqual(base._sha(old.read(slot.GATE)),slot.ORIGINAL_GATE)

    def test_exact_access_matrix_default_acl_and_errors_fail_closed(self):
        U=0xffffffff
        for perm,dir_ in ((5,True),(4,False)):
            good=[(1,perm,U),(2,perm,999),(4,0,U),(16,perm,U),(32,0,U)]
            def access(blob,missing=errno.ENODATA,hasdefault=False):
                def get(fd,attr,**kw):
                    self.assertIsInstance(fd,int)
                    if attr=="system.posix_acl_access":return blob
                    if hasdefault:return b"unexpected"
                    raise OSError(missing,"test acl not available")
                return get
            with patch.object(os,"geteuid",return_value=999,create=True):
                with patch.object(os,"getxattr",side_effect=access(packed(good)),create=True):
                    self.assertTrue(self.g._exact_acl81(42,perm,directory=dir_))
                for bad in ([(1,perm,U),(4,perm,U),(32,0,U)],good[:1]+[(2,perm,1000)]+good[2:],
                            good[:2]+[(4,perm,U)]+good[3:],good[:-1]+[(32,perm,U)],
                            good[:3]+[(16,7,U)]+good[4:],good[:2]+[(8,4,1234)]+good[2:],
                            [*good,good[1]],good[::-1]):
                    with self.subTest(perm=perm,bad=bad),patch.object(os,"getxattr",side_effect=access(packed(bad)),create=True):
                        self.assertFalse(self.g._exact_acl81(42,perm,directory=dir_))
                for blob in (b"",packed(good,3),packed(good)+b"x"):
                    with patch.object(os,"getxattr",side_effect=access(blob),create=True):
                        self.assertFalse(self.g._exact_acl81(42,perm,directory=dir_))
                for err in (errno.EACCES,errno.ENOTSUP,errno.ENODATA):
                    with patch.object(os,"getxattr",side_effect=OSError(err,"test"),create=True):
                        self.assertFalse(self.g._exact_acl81(42,perm,directory=dir_))
                if dir_:
                    for get in (access(packed(good),hasdefault=True),access(packed(good),errno.EACCES)):
                        with patch.object(os,"getxattr",side_effect=get,create=True):
                            self.assertFalse(self.g._exact_acl81(42,5,directory=True))

    @skipUnless(sys.platform=="linux" and getattr(os,"geteuid",lambda:0)()!=0,"nonroot Linux")
    def test_wrong_location_state_links_and_ordinary_group_never_admitted(self):
        with tempfile.TemporaryDirectory() as td:
            path=Path(td);self.assertEqual(self.g.protected_dir(path),path)
            path.chmod(0o550)
            with self.assertRaises(ValueError):self.g.protected_dir(path)
            with self.assertRaises(ValueError):self.g.protected_dir(path,state=True)
            path.chmod(0o700);a=path/"password";a.write_text("synthetic password");a.chmod(0o440)
            with self.assertRaises(ValueError):self.g.file_info(a,credential=True)
            a.chmod(0o400);b=path/"link";b.symlink_to(a)
            with self.assertRaises(ValueError):self.g.file_info(b,credential=True)
            h=path/"other";os.link(a,h)
            with self.assertRaises(ValueError):self.g.file_info(a,credential=True)
            h.unlink();self.assertEqual(self.g.file_info(a,credential=True).st_nlink,1)

    @skipUnless(sys.platform=="linux","Linux fd fields")
    def test_root_identity_read_only_mount_and_same_fd_link_count(self):
        from contextlib import ExitStack
        root=self.g._CREDENTIAL81;file=root/"cert.pem"
        def s(mode,uid=0,gid=0,nlink=1,ino=7):
            return SimpleNamespace(st_mode=mode,st_uid=uid,st_gid=gid,st_nlink=nlink,st_ino=ino,st_dev=9)
        real=s(stat.S_IFDIR|0o550);regular=s(stat.S_IFREG|0o440)
        with ExitStack() as stack:
            mock=lambda obj,name,**kw:stack.enter_context(patch.object(obj,name,**kw))
            resolve=mock(type(root),"resolve",return_value=root)
            mount=mock(type(root),"is_mount",return_value=True)
            v=mock(os,"statvfs",return_value=SimpleNamespace(f_flag=os.ST_RDONLY))
            sm=mock(type(root),"lstat",autospec=True,side_effect=lambda p:real if p==root else s(stat.S_IFDIR|0o755))
            mock(os,"open",return_value=27);mock(os,"close");fs=mock(os,"fstat",return_value=real)
            mock(os,"fstatvfs",return_value=SimpleNamespace(f_flag=os.ST_RDONLY))
            mock(self.g,"_exact_acl81",return_value=True)
            self.assertTrue(self.g._systemd_dir81(root));self.assertFalse(self.g._systemd_dir81(root/"other"))
            mount.return_value=False;self.assertFalse(self.g._systemd_dir81(root));mount.return_value=True
            v.return_value=SimpleNamespace(f_flag=0);self.assertFalse(self.g._systemd_dir81(root));v.return_value=SimpleNamespace(f_flag=os.ST_RDONLY)
            resolve.return_value=root/"elsewhere";self.assertFalse(self.g._systemd_dir81(root));resolve.return_value=root
            for wrong in (s(stat.S_IFDIR|0o550,uid=1),s(stat.S_IFDIR|0o550,gid=10),s(stat.S_IFDIR|0o2550),s(stat.S_IFLNK|0o550)):
                fs.return_value=wrong;self.assertFalse(self.g._systemd_dir81(root))
            mock(self.g,"_systemd_dir81",return_value=True);fs.return_value=regular
            self.assertTrue(self.g._systemd_file81(file,regular,opened=31))
            self.assertFalse(self.g._systemd_file81(root/"extra",regular,opened=31))
            for wrong in (s(stat.S_IFREG|0o440,uid=1),s(stat.S_IFREG|0o440,gid=1),s(stat.S_IFREG|0o440,nlink=2),
                          s(stat.S_IFREG|0o440,ino=11),s(stat.S_IFREG|0o444),s(stat.S_IFLNK|0o440),s(stat.S_IFREG|0o2440)):
                fs.return_value=wrong;self.assertFalse(self.g._systemd_file81(file,regular,opened=31))

    @skipUnless(sys.platform=="linux" and getattr(os,"geteuid",lambda:0)()!=0,"Linux owner modes")
    def test_policy_verifies_all_meta_never_reads_secret_during_mock_check(self):
        with tempfile.TemporaryDirectory() as td:
            path=Path(td)
            for name in self.g.BASE:
                p=path/name;p.write_bytes(b"not a decoded secret or certificate");p.chmod(0o400)
            with patch.object(self.g,"credential",side_effect=AssertionError("secret read")):
                self.assertIsNone(self.g.policy(path))
                (path/"key.pem").chmod(0o440)
                with self.assertRaises(ValueError):self.g.policy(path)
