from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

from amadeus import avatar


class PrepareAvatarTest(TestCase):
    def test_prepare_only_checks_browser_and_uses_trusted_portable_files(self):
        browser=Path("fixture-browser.exe")
        files={"index.html":b"trusted fixture"}
        with patch.object(avatar,"find_browser",return_value=browser), \
             patch.object(avatar,"load_files",side_effect=AssertionError("must not reopen mutable assets")), \
             patch.object(avatar,"AvatarHost",side_effect=AssertionError("must not bind a host")), \
             patch.object(avatar,"Popen",side_effect=AssertionError("must not launch a browser")):
            self.assertEqual(avatar.prepare_avatar(files),(browser,files))
            self.assertIs(avatar.prepare_avatar(files)[1],files)

    def test_missing_browser_is_not_a_launcher_or_io_fallback(self):
        with patch.object(avatar,"find_browser",side_effect=FileNotFoundError("missing fixture browser")), \
             patch.object(avatar,"load_files") as load, patch.object(avatar,"AvatarHost") as host, \
             patch.object(avatar,"Popen") as run:
            with self.assertRaises(FileNotFoundError):
                avatar.prepare_avatar()
            load.assert_not_called()
            host.assert_not_called()
            run.assert_not_called()
