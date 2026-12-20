from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from uuid import uuid4

from amadeus.p9_ledger import DB_NAME
from amadeus.p9_pilot_state import init_state, open_state, backup_state, verify_backup, rebuild_state, WorkspaceError


class PilotStateTest(unittest.TestCase):
    def setUp(self):
        folder=TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.base=Path(folder.name)
        self.root=self.base/"authority"
        self.archive=self.base/"snapshot"

    def event(self, book, rev, sequence, op):
        body={"epoch":book.epoch,"event_id":str(uuid4()),"client_seq":sequence,"subject":"sample-project",
              "expected_revision":rev,"op":op}
        if op=="put":
            body["payload"]={"day_offset":2,"phase":"planned"}
        return book.submit("desktop-fixture",body)

    def test_cross_process_writer_backup_and_rebuild(self):
        init_state(self.root)
        with open_state(self.root) as book:
            self.event(book,0,1,"put")
            script="""from pathlib import Path
import sys
from amadeus.p9_pilot_state import open_state,WorkspaceError
try:
    with open_state(Path(sys.argv[1])):
        raise AssertionError("writer was acquired")
except WorkspaceError:
    pass"""
            p=subprocess.run([sys.executable,"-B","-c",script,str(self.root)],capture_output=True,timeout=5)
            self.assertEqual(p.returncode,0)
            with self.assertRaises(WorkspaceError):
                backup_state(self.root,self.archive)
        report=backup_state(self.root,self.archive)
        self.assertEqual(report["events"],1)
        self.assertEqual(verify_backup(self.root,self.archive),report)
        recovered=self.base/"recovered"
        self.assertTrue(rebuild_state(self.root,self.archive,recovered)["inspection_only"])
        with self.assertRaises(WorkspaceError):
            with open_state(recovered):
                self.fail("recovery copy must never serve")
        with open_state(self.root) as book:
            self.event(book,1,2,"revoke")
        with self.assertRaises(WorkspaceError):
            rebuild_state(self.root,self.archive,self.base/"stale-recovery")
        self.assertFalse((self.base/"stale-recovery").exists())
        current=self.base/"latest"
        self.assertEqual(backup_state(self.root,current)["retired"],1)
        self.assertEqual(rebuild_state(self.root,current,self.base/"after-revoke")["retired"],1)

    def test_disallow_unknown_files_links_and_unavailable_authority(self):
        init_state(self.root)
        backup_state(self.root,self.archive)
        extra=self.archive/"other.sqlite3"
        extra.touch()
        with self.assertRaises(WorkspaceError):
            verify_backup(self.root,self.archive)
        extra.unlink()
        there=self.archive/DB_NAME
        there.rename(self.base/"moved")
        try:
            there.symlink_to(self.base/"moved")
        except OSError:
            pass
        else:
            with self.assertRaises(WorkspaceError):
                verify_backup(self.root,self.archive)
            there.unlink()
        (self.base/"moved").rename(there)
        with self.assertRaises(WorkspaceError):
            rebuild_state(self.base/"missing",self.archive,self.base/"would-recover")
        self.assertFalse((self.base/"would-recover").exists())

