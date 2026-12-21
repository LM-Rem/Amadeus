"""No hardware: explicit installed-model path governance and owned-route lifecycle."""
from contextlib import redirect_stderr
import io
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock,patch

from amadeus import ollama_service as route, windows_release as release
from amadeus.local import GEMMA


class InstalledModelStoreTest(unittest.TestCase):
    def test_launch_scope_and_required_cli_root(self):
        for mode in ("check","smoke","mock","live2d-smoke","live2d-verify"):
            with self.subTest(mode=mode), self.assertRaises(release.ReleaseError):
                release.launch(None,mode,model_store=Path("fixture"))
        with patch.object(release,"launch") as launch, redirect_stderr(io.StringIO()):
            self.assertEqual(release.main(["launch","gemma","--model-store","fixture"]),2)
            launch.assert_not_called()

    def test_existing_local_directory_only(self):
        with TemporaryDirectory() as tmp, patch.object(release,"fixed_material_location") as fixed:
            root=Path(tmp)
            named=root/"selected"
            named.mkdir()
            empty=root/"missing"
            file=root/"file"
            file.touch()
            self.assertEqual(release.model_store_location(named),named)
            fixed.assert_called_once_with(named)
            for bad in (empty,file,Path("relative"),root/".."/"escape"):
                with self.subTest(path=str(bad)), self.assertRaises(release.ReleaseError):
                    release.model_store_location(bad)
            with self.assertRaises(release.ReleaseError):
                release.model_store_location(named,(root,))
            with self.assertRaises(release.ReleaseError):
                release.model_store_location(root,(named,))
            original=release._is_reparse
            with patch.object(release,"_is_reparse",side_effect=lambda p:p==named or original(p)):
                with self.assertRaises(release.ReleaseError):
                    release.model_store_location(named)

    def test_explicit_port_cannot_fall_back_to_owner_port(self):
        with TemporaryDirectory() as folder:
            instance=route.LocalOllama()
            with (patch.object(route,"target_registered",return_value=False),
                  patch.object(route,"local_port",return_value=route.PORT),
                  patch.object(instance,"_launch") as launch):
                self.assertFalse(instance.start_for(GEMMA,model_store=Path(folder)))
                launch.assert_not_called()
                self.assertEqual(instance.problem,"not_ready")
