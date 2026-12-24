"""Independent operator-journey rehearsals. All stores and subprocesses are temporary fixtures."""
import json
from pathlib import Path
import unittest

from tests import test_web_component_operator_host277 as f


class CrashWindow283(unittest.TestCase):
    """Drive the existing HTTPS + actual CLI child rather than editing store state."""

    def setUp(self):
        self.h = f.Operator277()
        self.addCleanup(self.h.doCleanups)
        self.h.setUp()
        self.before = {k: f.sha(v) for k, v in self.h.qq_files.items()}
        self.h.freeze("cloud")
        self.h.freeze("pc")
        self.cloud, cloud_info, self.bc = self.h.start("cloud")
        self.h.set_port(cloud_info["syncPort"])
        self.pc, pc_info, self.bp = self.h.start("pc")
        self.assertTrue(pc_info["ready"])
        self.assertEqual(self.h.get(self.bp, "/api/state")[0], 503)
        self.assertTrue(self.h.cmd(self.pc, "SYNC")["browserOpen"])
        self.h.login(self.bc)
        self.h.login(self.bp)

    def reboot_pc(self):
        # Kill only the temporary child started by this test (not a name/PID scan).
        self.pc.kill()
        self.pc.wait(timeout=10)
        self.pc, info, self.bp = self.h.start("pc")
        self.assertTrue(info["ready"], info)
        self.assertEqual(self.h.get(self.bp, "/api/state")[0], 503)
        self.assertTrue(self.h.cmd(self.pc, "SYNC")["browserOpen"])
        self.h.login(self.bp)

    def agenda(self, browser):
        code, body = self.h.get(browser, "/api/state")
        self.assertEqual(code, 200)
        return json.loads(body)["agenda"]

    def old_unchanged(self):
        for role in ("pc", "cloud"):
            self.assertTrue(Path(self.h.configs[role]["legacy"]["freeze"]).is_file())
            with self.assertRaisesRegex(ValueError, "legacy_fenced"):
                with f.legacy_fixture_writer(self.h.config(role)):
                    self.fail("old writer became usable")
        self.assertEqual({k: f.sha(v) for k, v in self.h.qq_files.items()}, self.before)
        self.assertEqual(f.DailyQQCloudBudget(self.h.qq_files["daily_cloud"], f.OWNER).status()["used"], 1)

    def test_acknowledged_agenda_survives_crash_before_peer_sync_and_retry_is_idempotent(self):
        op = f.uid()
        entry = dict(op_id=op, title="合成灰色文件夹", date="2030-05-09")
        self.assertEqual(self.bp.post("agenda", entry)[0], 200)
        self.assertEqual(self.agenda(self.bc), [])
        self.reboot_pc()
        self.assertEqual(self.bp.post("agenda", entry)[0], 200)
        self.assertTrue(self.h.cmd(self.pc, "SYNC")["ok"])
        for browser in (self.bp, self.bc):
            matched = [x for x in self.agenda(browser) if x["id"] == op]
            self.assertEqual(len(matched), 1)
            self.assertEqual([x["op_id"] for x in matched[0]["timeline"]], [op])
        self.old_unchanged()

    def test_acknowledged_withdrawal_survives_crash_before_peer_sync_without_old_replay(self):
        op = f.uid()
        self.assertEqual(self.bc.post("agenda", dict(op_id=op, title="合成纸桥", date="2030-05-09"))[0], 200)
        self.assertTrue(self.h.cmd(self.pc, "SYNC")["ok"])
        self.assertEqual([x["id"] for x in self.agenda(self.bp)], [op])
        self.assertEqual(self.bp.post("delete", dict(id=op, op_id=f.uid()))[0], 200)
        self.assertEqual(self.agenda(self.bp), [])
        self.reboot_pc()
        for _ in range(2):
            self.assertTrue(self.h.cmd(self.pc, "SYNC")["ok"])
            for browser in (self.bp, self.bc):
                self.assertEqual(self.agenda(browser), [])
        self.old_unchanged()