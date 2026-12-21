"""Per-install model directory settings and launch compatibility, offline."""
from contextlib import redirect_stderr
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from amadeus import windows_release as release
from amadeus.local import GEMMA


class ModelStoreSettingTest(unittest.TestCase):
    def setUp(self):
        folder=TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.base=Path(folder.name)
        self.first=self.base/"first"
        self.second=self.base/"second"
        for root in (self.first,self.second):
            release._owned_root(root,create=True)
        self.models=self.base/"registered model store"
        self.models.mkdir()
        local=patch.object(release,"fixed_material_location")
        local.start()
        self.addCleanup(local.stop)
        self.config=self.first/release.MODEL_STORE_CONFIG

    def test_owned_root_and_explicit_scope(self):
        stranger=self.base/"not-installed"
        with self.assertRaises(release.ReleaseError):
            release.model_store_setting(stranger,"set",self.models)
        self.assertFalse(stranger.exists())
        for action,extra in (("show",[]),("clear",[]),("set",[str(self.models)])):
            with redirect_stderr(io.StringIO()):
                self.assertEqual(release.main(["model-store",action,*extra]),2)

    def test_atomic_model_choice_is_separate_and_can_be_cleared(self):
        original=release.status(self.first)
        self.assertEqual(release.model_store_setting(self.first,"show"),{"model_store":None})
        self.assertFalse(self.config.exists())
        self.assertEqual(release.model_store_setting(self.first,"set",self.models),{"model_store":str(self.models)})
        self.assertEqual(release.model_store_setting(self.first,"show"),{"model_store":str(self.models)})
        self.assertEqual(json.loads(self.config.read_bytes()),{"schema":1,"model_store":str(self.models)})
        self.assertEqual(release.model_store_setting(self.second,"show"),{"model_store":None})
        self.assertEqual(release.status(self.first),original)
        self.assertFalse((self.first/"profiles").exists())
        self.assertFalse((self.first/"active.json").exists())
        with self.assertRaises(release.ReleaseError):
            release.model_store_setting(self.first,"set",self.first)
        self.assertEqual(release.model_store_setting(self.first,"show"),{"model_store":str(self.models)})
        self.assertEqual(release.model_store_setting(self.first,"clear"),{"model_store":None})
        self.assertEqual(release.model_store_setting(self.first,"clear"),{"model_store":None})

    def test_bad_state_is_not_echoed_or_accepted(self):
        sentinel="NON-PATH-PRIVATE-PAYLOAD-MUST-NOT-ECHO"
        bad=(b"!"*4097,b"{",json.dumps({"schema":True,"model_store":str(self.models)}).encode(),
             json.dumps({"schema":1,"model_store":sentinel}).encode(),
             json.dumps({"schema":1,"model_store":str(self.base/"missing")}).encode())
        for value in bad:
            self.config.write_bytes(value)
            with self.assertRaisesRegex(release.ReleaseError,"已保存模型仓不可用") as err:
                release.model_store_setting(self.first,"show")
            self.assertNotIn(sentinel,str(err.exception))
        self.assertEqual(release.model_store_setting(self.first,"clear"),{"model_store":None})
        self.assertFalse(self.config.exists())

    def test_reparse_settings_file_is_not_read_or_deleted(self):
        self.config.write_bytes(b"fixture marker for simulated reparse point")
        original=release._is_reparse
        with patch.object(release,"_is_reparse",side_effect=lambda p:p==self.config or original(p)):
            for action in ("show","clear","set"):
                with self.assertRaises(release.ReleaseError):
                    release.model_store_setting(self.first,action,self.models)
        self.assertEqual(self.config.read_bytes(),b"fixture marker for simulated reparse point")

    def test_integrity_check_precedes_capability_or_saved_state(self):
        with (patch.object(release,"status",return_value={"active":"0.1.0-preview.1"}),
              patch.object(release,"_verify_installed",side_effect=release.ReleaseError("altered")),
              patch.object(release,"_installed_supports_model_store") as capability,
              patch.object(release,"_saved_model_store") as settings):
            with self.assertRaisesRegex(release.ReleaseError,"altered"):
                release.launch(self.first,"gemma")
            capability.assert_not_called()
            settings.assert_not_called()

    def test_old_active_package_does_not_read_saved_setting(self):
        with (patch.object(release,"status",return_value={"active":"0.1.0-preview.113"}),
              patch.object(release,"_verify_installed"),
              patch.object(release,"_installed_supports_model_store",return_value=False),
              patch.object(release,"_saved_model_store") as settings,
              patch.object(release.subprocess,"run") as run):
            release.launch(self.first,"gemma")
            self.assertEqual(run.call_args.args[0][-4:],["amadeus.desktop","--local","--model",GEMMA])
            settings.assert_not_called()
            with self.assertRaisesRegex(release.ReleaseError,"当前安装版本不支持"):
                release.launch(self.first,"gemma",model_store=self.models)
            self.assertEqual(run.call_count,1)
