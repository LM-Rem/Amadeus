"""Operational path retirement evidence on disposable original-shaped stores only."""
from contextlib import closing
from hashlib import sha256
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from uuid import uuid4
from amadeus import web_component_legacy_fence283 as fence
from amadeus.web_live_replication import _pc_pair


class LegacyRetirement283(unittest.TestCase):
    def setUp(self):
        self.root=Path(self.enterContext(tempfile.TemporaryDirectory(prefix="amadeus-283-"))).resolve()
        self.pair,self.epoch,self.decision=[str(uuid4()) for _ in range(3)]

    def example(self,node):
        layout=dict(format=fence.FMT,profile="synthetic",node=node,pair=self.pair,epoch=self.epoch,
                    decision=self.decision,fixture_root=str(self.root),slots={},
                    units=sorted(fence.UNITS) if node=="cloud" else [])
        self.retired={}
        for slot in (("business","qq") if node=="cloud" else ("business",)):
            old=self.root/("old-"+slot);old.mkdir()
            for k,name in fence._names(node,slot).items():
                with closing(sqlite3.connect(old/name)) as con,con:
                    con.execute("create table fixture(v text)")
                    con.execute("insert into fixture values(?)",("fixture-283-"+k,))
            new=self.root/("retired-"+slot)
            layout["slots"][slot]=dict(old=str(old),retired=str(new))
        self.before=fence.observe_before(layout)
        for slot,row in layout["slots"].items():
            old,new=Path(row["old"]),Path(row["retired"]);old.rename(new)
            old.write_bytes(fence.marker_bytes(node,self.pair,self.epoch,self.decision,slot))
            self.retired.update({k:new/n for k,n in fence._names(node,slot).items()})
            layout["slots"][slot]=dict(old=str(old),retired=str(new))
        if node=="cloud":
            masks=self.root/"masks";masks.mkdir()
            for unit in layout["units"]:(masks/unit).symlink_to("/dev/null")
        return layout

    def capture(self,layout):
        data=fence._json(fence.observe_layout(layout,before=self.before))
        out=self.root/"retirement.json";out.write_bytes(data)
        arg=dict(node=layout["node"],pair=self.pair,epoch=self.epoch,expected_sha256=sha256(data).hexdigest())
        return out,arg

    def test_pc_old_entry_refuses_round_trip_and_retired_db_unread_in_hot_check(self):
        layout=self.example("pc");p,arg=self.capture(layout)
        with self.assertRaises(ValueError):fence.LegacyPathFence.from_manifest(p,**arg)
        guard=fence.LegacyPathFence.from_manifest(p,**arg,profile="synthetic")
        self.assertEqual(guard.retired_files(),self.retired)
        before={k:sha256(v.read_bytes()).digest() for k,v in self.retired.items()}
        old=Path(layout["slots"]["business"]["old"])
        with self.assertRaises((ValueError,OSError)):
            with _pc_pair(old):self.fail("old PC writer opened retired slot")
        with self.assertRaises(sqlite3.OperationalError),closing(sqlite3.connect(old/"pc.db")):
            self.fail("old SQLite path writable")
        opened=[]; real=Path.open
        def track(path,*args,**kwargs):
            opened.append(path);return real(path,*args,**kwargs)
        with patch.object(Path,"open",track):self.assertFalse(guard.check()["formal_start_allowed"])
        self.assertEqual(opened,[old]);self.assertFalse(guard.check_cold()["existing_handles_verified"])
        self.assertEqual(before,{k:sha256(v.read_bytes()).digest() for k,v in self.retired.items()})

    def test_partial_retirement_stale_decision_sidecars_and_replaced_file_refuse(self):
        layout=self.example("pc");p,arg=self.capture(layout)
        g=fence.LegacyPathFence.from_manifest(p,profile="synthetic",**arg)
        old=Path(layout["slots"]["business"]["old"])
        marker=old.read_bytes();old.write_bytes(fence.marker_bytes("pc",self.pair,self.epoch,str(uuid4()),"business"))
        with self.assertRaises(ValueError):g.check()
        old.write_bytes(marker);g.check()
        side=Path(str(self.retired["sync"])+"-wal");side.write_bytes(b"synthetic")
        with self.assertRaises(ValueError):g.check()
        side.unlink();db=self.retired["business"];db.rename(db.with_suffix(".previous"))
        db.write_bytes(db.with_suffix(".previous").read_bytes())
        with self.assertRaisesRegex(ValueError,"pre_retirement_identity_or_generation_changed"):g.check()

    @unittest.skipUnless(os.name=="posix","systemd mask shape is Linux only")
    def test_cloud_path_and_permanent_unit_masks_retirement_preserves_four_qq_files(self):
        layout=self.example("cloud");p,arg=self.capture(layout)
        g=fence.LegacyPathFence.from_manifest(p,profile="synthetic",**arg)
        self.assertEqual(set(g.retired_files()),{"business","sync",*fence.QQ})
        old=Path(layout["slots"]["qq"]["old"]);raw={k:v.read_bytes() for k,v in self.retired.items()}
        with self.assertRaises(sqlite3.OperationalError),closing(sqlite3.connect(old/"qq_inbox.sqlite3")):
            self.fail("old QQ path became a new empty ledger")
        with patch("subprocess.run",side_effect=AssertionError("never query actual units in fixture")):
            self.assertFalse(g.check_cold()["cloud_units_sampled"])
        unit=self.root/"masks"/"amadeus-daily79.service"
        unit.unlink();unit.write_text("not a persistent mask")
        with self.assertRaisesRegex(ValueError,"persistent_mask"):g.check()
        self.assertEqual(raw,{k:v.read_bytes() for k,v in self.retired.items()})

    def test_inactive_is_not_masked_or_proof_of_no_open_handles(self):
        u="amadeus-daily79.service"
        s="Id="+u+"\nLoadState=masked\nActiveState=inactive\nSubState=dead\nMainPID=0\nControlPID=0\n"
        fence.stopped_unit(u,s)
        for odd in (s.replace("masked","loaded"),s.replace("MainPID=0","MainPID=212"),s.replace("ControlPID=0\n",""),
                    s.replace("ActiveState=inactive","ActiveState=failed"),s.replace(u,"other.service")):
            with self.assertRaises(ValueError):fence.stopped_unit(u,odd)

    def test_cli_emits_only_digest_and_refuses_overwriting_capture(self):
        layout=self.example("pc")
        src=self.root/"layout.json";src.write_bytes(fence._json(layout))
        prev=self.root/"before.json";prev.write_bytes(fence._json(self.before))
        dst=self.root/"capture.json"
        args=[sys.executable,"-B","-X","utf8","-m","amadeus.web_component_legacy_fence283","--layout",str(src),
              "--write-new-manifest",str(dst),"--previous-observation",str(prev),"--acknowledge-retired-metadata-only"]
        r=subprocess.run(args,capture_output=True,text=True,timeout=10);self.assertEqual(r.returncode,0,r.stderr)
        out=json.loads(r.stdout);self.assertEqual(out,{"manifest_sha256":sha256(dst.read_bytes()).hexdigest(),
            "captured_only":True,"owner_authorized":False,"service_started":False})
        before=dst.read_bytes()
        self.assertNotEqual(subprocess.run(args,capture_output=True,timeout=10).returncode,0)
        self.assertEqual(dst.read_bytes(),before)

    @unittest.skipUnless(os.name=="posix" and hasattr(os,"geteuid") and os.geteuid()==0,"real nonroot UID boundary requires disposable root fixture")
    def test_linux_nonroot_original_service_can_hold_sqlite_but_not_replace_blocker(self):
        # Only our temp roots are modified. This does not install accounts,
        # query systemd or change actual services/ACLs. nobody is an existing
        # unprivileged fixture principal, not the formal service user.
        import pwd
        account=pwd.getpwnam("nobody");uid,gid=account.pw_uid,account.pw_gid
        self.assertNotEqual(uid,0);self.assertNotEqual(gid,0)
        self.root.chmod(0o755)
        protected=self.root/"administrator-retired";protected.mkdir(mode=0o710);os.chown(protected,0,gid);protected.chmod(0o710)
        cold=self.root/"cold";cold.mkdir(mode=0o700);os.chown(cold,uid,gid)
        layout=dict(format=fence.FMT,profile="synthetic",node="cloud",pair=self.pair,epoch=self.epoch,
                    decision=self.decision,fixture_root=str(self.root),slots={},units=sorted(fence.UNITS),
                    service_identity={"uid":uid,"gid":gid})
        paths={};shadow={}
        for slot in ("business","qq"):
            old=self.root/("old-"+slot);old.mkdir(mode=0o700);os.chown(old,uid,gid)
            layout["slots"][slot]={"old":str(old),"retired":str(protected/slot)}
            for k,name in fence._names("cloud",slot).items():
                p=old/name
                with closing(sqlite3.connect(p)) as con,con:con.execute("CREATE TABLE synthetic(v INTEGER)");con.execute("INSERT INTO synthetic VALUES (42)")
                p.chmod(0o600);os.chown(p,uid,gid)
                c=cold/name;c.write_bytes(p.read_bytes());c.chmod(0o600);os.chown(c,uid,gid)
                paths[k]=str(protected/slot/name);shadow[k]=str(c)
        before=fence.observe_before(layout)
        for slot,row in layout["slots"].items():
            old,new=Path(row["old"]),Path(row["retired"]);old.rename(new)
            old.write_bytes(fence.marker_bytes("cloud",self.pair,self.epoch,self.decision,slot));old.chmod(0o640);os.chown(old,0,gid)
        masks=self.root/"masks";masks.mkdir(mode=0o755)
        for name in layout["units"]:(masks/name).symlink_to("/dev/null")
        raw=fence._json(fence.observe_layout(layout,before=before));manifest=self.root/"manifest.json";manifest.write_bytes(raw);manifest.chmod(0o640);os.chown(manifest,0,gid)
        expected=sha256(raw).hexdigest();kw=dict(profile="synthetic",node="cloud",pair=self.pair,epoch=self.epoch,expected_sha256=expected)
        guard=fence.LegacyPathFence.from_manifest(manifest,**kw)
        with self.assertRaisesRegex(ValueError,"runtime_identity"):guard.require_service_identity()
        # Mode regression permits neither replacement nor an unreadable root-only store.
        protected.chmod(0o770)
        try:
            with self.assertRaisesRegex(ValueError,"root_permissions|parent_permissions"):guard.check()
        finally:protected.chmod(0o710)
        cfg={"node":"cloud","legacy":{k:paths[k] for k in ("business","sync")},"qq":{"files":{k:paths[k] for k in fence.QQ},"cold":{k:shadow[k] for k in fence.QQ}}}
        cfg["legacy"].update({"cold_"+k:shadow[k] for k in ("business","sync")})
        hashes={("qq/" if k in fence.QQ else "cloud/")+k:sha256(Path(v).read_bytes()).hexdigest() for k,v in paths.items()}
        data=self.root/"runner.json";data.write_text(json.dumps({"manifest":str(manifest),"kwargs":kw,"cfg":cfg,"hashes":hashes,
            "blocker":layout["slots"]["business"]["old"],"protected":str(protected)}),encoding="ascii");data.chmod(0o640);os.chown(data,0,gid)
        code="""from pathlib import Path
from contextlib import closing
import json, sqlite3,sys
from amadeus.web_component_legacy_fence283 import LegacyPathFence
from amadeus.web_component_operator_binding import HeldLegacy
x=json.loads(Path(sys.argv[1]).read_text());g=LegacyPathFence.from_manifest(Path(x['manifest']),**x['kwargs']);g.require_service_identity()
for p in (Path(x['blocker']),Path(x['protected'])/'denied'):
    try:p.write_bytes(b'synthetic denied')
    except PermissionError:pass
    else:raise AssertionError('nonroot changed admin path')
with HeldLegacy(x['cfg'],x['hashes'],g.retired_files()) as occupied:
    occupied.check();g.require_service_identity()
    for p in g.retired_files().values():
        with closing(sqlite3.connect(p,timeout=0,isolation_level=None)) as db:
            try:db.execute('BEGIN IMMEDIATE')
            except sqlite3.OperationalError:pass
            else:raise AssertionError('old writer accepted')
print(json.dumps({'nonrootFence':True,'sixLocks':True,'blockedNamespace':True}))
"""
        result=subprocess.run(["/usr/sbin/runuser","-u",account.pw_name,"--",sys.executable,"-B","-X","utf8","-c",code,str(data)],
                              text=True,capture_output=True,timeout=45)
        self.assertEqual(result.returncode,0,result.stderr);self.assertEqual(json.loads(result.stdout),{"nonrootFence":True,"sixLocks":True,"blockedNamespace":True})
        guard.check();self.assertEqual(hashes,{("qq/" if k in fence.QQ else "cloud/")+k:sha256(Path(v).read_bytes()).hexdigest() for k,v in paths.items()})

