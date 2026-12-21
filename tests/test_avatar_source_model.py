"""Synthetic source role isolation. No real models, browser, voice, or user data."""
from contextlib import closing
from hashlib import sha256
import http.client
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from urllib.parse import quote

from amadeus import avatar


class SourceAvatarSelection(TestCase):
    def setUp(self):
        tmp = self.enterContext(TemporaryDirectory(prefix="amadeus-role-fixture-"))
        self.root = Path(tmp)
        view = self.root / "clients" / "live2d"
        view.mkdir(parents=True)
        for name in ("index.html", "viewer.js", "viewer.css", "runtime-config.js"):
            (view / name).write_bytes(b"fixture app\n")
        self.source_view = view / "source-viewer.js"
        self.source_view.write_bytes(b"fixture source viewer\n")
        self.root_assets = self.root / "assets" / "live2d"
        self.old_manifest = self.assets("kurisu", (avatar.MAJOR,))
        self.runtime = self.assets("runtime", ("pixi.min.js",))
        self.new_manifest = self.assets(avatar.AI_POET_DIRECTORY,
                                       (avatar.AI_POET_ENTRY, "红莉栖.2048/texture_00.png", "neutral.motion3.json"))
        self.enterContext(patch.multiple(avatar, AI_POET=self.new_manifest,
                                         RUNTIME=self.runtime, KURISU=self.old_manifest))
        self.legacy_url = "kurisu/" + avatar.MAJOR
        self.new_url = quote(f"kurisu-new/{avatar.AI_POET_ENTRY}")

    def assets(self, section, names):
        items = {}
        for name in names:
            path = self.root_assets / section / name
            path.parent.mkdir(parents=True, exist_ok=True)
            raw = (section + "|" + name).encode()
            path.write_bytes(raw)
            items[name] = sha256(raw).hexdigest()
        return items

    def selection(self, files):
        value = files["runtime-config.js"].decode("ascii")
        tail = value.split("Object.freeze(", 1)[1].split(");\n", 1)[0]
        return json.loads(tail)

    def test_auto_serves_only_exact_encoded_paths_for_both_pinned_models(self):
        new_dir = self.root_assets / avatar.AI_POET_DIRECTORY
        (new_dir / "not-allowed.json").write_bytes(b"unknown contents")
        files = avatar.load_files(self.root, model="auto")
        self.assertEqual(self.selection(files)["model"], self.new_url)
        self.assertEqual(self.selection(files)["fallback"], self.legacy_url)
        self.assertEqual(files["viewer.js"], b"fixture source viewer\n")
        self.assertNotIn("source-viewer.js", files)
        self.assertIsNone(files.notice)
        self.assertNotIn(f"{avatar.AI_POET_DIRECTORY}/not-allowed.json", files)
        host = avatar.AvatarHost(files)
        self.addCleanup(host.close)
        with closing(http.client.HTTPConnection("127.0.0.1", host.server.server_port, timeout=3)) as connection:
            def get(name):
                connection.request("GET", f"/{host.token}/{name}")
                response = connection.getresponse()
                return response.status, response.read()
            self.assertEqual(get(self.new_url), (200, (new_dir / avatar.AI_POET_ENTRY).read_bytes()))
            texture = quote(f"{avatar.AI_POET_DIRECTORY}/红莉栖.2048/texture_00.png")
            self.assertEqual(get(texture)[0], 200)
            self.assertEqual(get(self.new_url.replace("%", "%25"))[0], 404)
            self.assertEqual(get(f"{avatar.AI_POET_DIRECTORY}/not-allowed.json")[0], 404)

    def test_missing_or_modified_new_asset_is_atomic_and_explained(self):
        texture = self.root_assets / avatar.AI_POET_DIRECTORY / "红莉栖.2048/texture_00.png"
        for change in (texture.unlink, lambda: texture.write_bytes(b"not the pinned bytes")):
            change()
            files = avatar.load_files(self.root, model="auto")
            self.assertEqual(files.notice, avatar.LEGACY_FALLBACK)
            self.assertEqual(self.selection(files)["model"], self.legacy_url)
            self.assertEqual(self.selection(files)["notice"], files.notice)
            self.assertFalse(any(key.startswith(avatar.AI_POET_DIRECTORY + "/") for key in files))

    def test_both_models_invalid_raises_instead_of_exposing_partial_files(self):
        (self.root_assets / "kurisu" / avatar.MAJOR).unlink()
        # The primary is usable without access to the optional legacy renderer.
        files = avatar.load_files(self.root, model="auto")
        self.assertEqual(self.selection(files)["model"], self.new_url)
        self.assertIsNone(self.selection(files)["fallback"])
        (self.root_assets / avatar.AI_POET_DIRECTORY / avatar.AI_POET_ENTRY).unlink()
        with self.assertRaises(FileNotFoundError):
            avatar.load_files(self.root, model="auto")

    def test_explicit_legacy_and_original_path_never_peek_at_new_model(self):
        read = avatar._verified_source_asset
        with patch.object(avatar, "_verified_source_asset", wraps=read) as pinned:
            legacy = avatar.load_files(self.root, model="legacy")
            self.assertEqual(self.selection(legacy)["model"], self.legacy_url)
            self.assertIsNone(legacy.notice)
            self.assertFalse(any(avatar.AI_POET_DIRECTORY in str(args.args[0]) for args in pinned.call_args_list))
            pinned.reset_mock()
            original = avatar.load_files(self.root)
            pinned.assert_not_called()
            self.assertNotIn(b"amadeusAvatar", original["runtime-config.js"])
            self.assertEqual(original["viewer.js"], b"fixture app\n")
            self.source_view.unlink()
            absent = avatar.load_files(self.root, model="auto")
            self.assertEqual(absent["viewer.js"], original["viewer.js"])
            self.assertEqual(absent.notice, avatar.SOURCE_VIEWER_FALLBACK)
            self.assertFalse(any(avatar.AI_POET_DIRECTORY in key for key in absent))
        with self.assertRaises(ValueError):
            avatar.load_files(self.root, model="some/other/directory")

    def test_portable_verified_files_cannot_choose_a_source_role(self):
        with patch.object(avatar, "find_browser") as browser, patch.object(avatar, "load_files") as load:
            with self.assertRaises(ValueError):
                avatar.prepare_avatar({"index.html": b"portable"}, model="auto")
            browser.assert_not_called()
            load.assert_not_called()
