import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from amadeus.local import GEMMA, Ollama, Refused
from amadeus import ollama_service as s


class ModelRouteTest(unittest.TestCase):
    def test_reuse_existing_exact_or_flag_existing_wrong_without_config(self):
        with patch.object(s,"target_registered",return_value=True), patch.object(s,"configured_models") as config:
            host=s.LocalOllama()
            self.assertTrue(host.start_for(GEMMA))
            self.assertEqual(host.port,s.PORT)
            host.close()
            config.assert_not_called()
        with patch.object(s,"target_registered",return_value=False), patch.object(s,"configured_models",return_value=None), patch.object(s,"available",return_value=True), patch.object(s,"subprocess") as process:
            host=s.LocalOllama()
            self.assertFalse(host.start_for(GEMMA))
            self.assertEqual(host.problem,"missing_tag")
            host.close()
            process.Popen.assert_not_called()

    def test_wrong_service_kept_and_new_service_bounded(self):
        proc=Mock()
        proc.poll.return_value=None
        with TemporaryDirectory() as temp, patch.object(s,"configured_models",return_value=Path(temp)), patch.object(s,"available",return_value=True), patch.object(s,"local_port",return_value=29125), patch.object(s,"target_registered",side_effect=lambda model,port: port==29125), patch.object(s.shutil,"which",return_value="ollama"), patch.object(s.subprocess,"Popen",return_value=proc) as run:
            host=s.LocalOllama()
            self.assertTrue(host.start_for(GEMMA))
            self.assertEqual(host.port,29125)
            env=run.call_args.kwargs["env"]
            self.assertEqual(env["OLLAMA_HOST"],"127.0.0.1:29125")
            self.assertEqual(env["OLLAMA_MODELS"],temp)
            self.assertEqual((env["OLLAMA_NO_CLOUD"],env["OLLAMA_NOPRUNE"]),("1","1"))
            host.close()
            proc.terminate.assert_called_once()

    def test_fails_on_owned_service_with_no_tag_and_cleans_only_that_service(self):
        proc=Mock()
        proc.poll.return_value=None
        with patch.object(s,"configured_models",return_value=Path("test-model")), patch.object(s,"available",return_value=True), patch.object(s,"local_port",return_value=29125), patch.object(s,"target_registered",return_value=False), patch.object(s.shutil,"which",return_value="ollama"), patch.object(s.subprocess,"Popen",return_value=proc):
            host=s.LocalOllama()
            self.assertFalse(host.start_for(GEMMA))
            self.assertEqual(host.port,s.PORT)
            self.assertEqual(host.problem,"missing_tag")
            proc.terminate.assert_called_once()

    def test_local_config_is_bounded_and_only_has_store_path(self):
        with TemporaryDirectory() as temp, patch.dict(s.os.environ,{"OLLAMA_MODELS":""}):
            path=Path(temp)
            conf=path/"ollama.local.json"
            self.assertIsNone(s.configured_models(conf))
            conf.write_text(json.dumps({"models":temp}),encoding="utf8")
            self.assertEqual(s.configured_models(conf),path.resolve())
            for data in ({"models":"//machine/share"},{"models":"."},{"models":"https://a"}, {"models":None}, {"models":temp,"port":123}):
                with self.subTest(data=data):
                    conf.write_text(json.dumps(data),encoding="utf8")
                    with self.assertRaises(ValueError):
                        s.configured_models(conf)
            conf.write_bytes(b"a"*4097)
            with self.assertRaises(ValueError):
                s.configured_models(conf)

    def test_provider_and_readiness_can_use_same_port_without_host_input(self):
        from amadeus import local_readiness as readiness
        for known in (0, 65536, "29125", True):
            with self.assertRaises(Refused):
                Ollama(GEMMA,port=known)
        provider=Ollama(GEMMA,port=29125)
        with patch("amadeus.local.http.client.HTTPConnection",side_effect=ConnectionRefusedError) as conn:
            with self.assertRaises(ConnectionRefusedError):
                provider.stream(b'{"messages":[{"role":"user","content":"test"}]}', lambda value:None)
            conn.assert_called_once_with("127.0.0.1",29125,timeout=120)
        with patch("amadeus.local_readiness.http.client.HTTPConnection",side_effect=ConnectionRefusedError) as conn:
            self.assertFalse(s.target_registered(GEMMA,29125))
            conn.assert_called_once_with("127.0.0.1",29125,timeout=readiness.TIMEOUT)

