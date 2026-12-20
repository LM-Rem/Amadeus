from subprocess import CalledProcessError
from unittest import TestCase
from unittest.mock import Mock, patch

from research.clients.pocket_connected_smoke import read_screen


class PocketScreenRead(TestCase):
    @patch("research.clients.pocket_connected_smoke.time.sleep")
    def test_fresh_dump_required_before_read(self, sleep):
        device = Mock(side_effect=[CalledProcessError(1, "dump"), "ok",
                                   '<hierarchy><node text="fresh"/></hierarchy>'])
        self.assertEqual(read_screen(device), [{"text": "fresh"}])
        self.assertEqual([c.args[1] for c in device.call_args_list],
                         ["uiautomator", "uiautomator", "cat"])
        sleep.assert_called_once()

    @patch("research.clients.pocket_connected_smoke.time.sleep")
    def test_no_stale_read_or_unbounded_retry(self, sleep):
        for code, attempts in [(1, 3), (2, 1)]:
            device = Mock(side_effect=CalledProcessError(code, "dump"))
            with self.assertRaises(CalledProcessError):
                read_screen(device)
            self.assertEqual(device.call_count, attempts)
            self.assertTrue(all(c.args[1] == "uiautomator" for c in device.call_args_list))
