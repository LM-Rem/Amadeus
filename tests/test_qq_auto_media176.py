"""Explicit automatic QQ media gates, no real model/network."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase,mock
from amadeus import qq_channel_service as service, qq_runtime, qq_media
from tests.test_qq_media168 import png,wavebytes,FIXTURE

class AutoMedia176(TestCase):
 def setUp(self):
    self.tmp=Path(self.enterContext(TemporaryDirectory())).resolve()
    self.root=self.tmp/"qq-stickers";self.root.mkdir();(self.root/"smile.png").write_bytes(png())
    self.catalog=qq_media.StickerCatalog(self.root,{"smile":"smile.png"})
    self.speech=mock.Mock();self.speech.synthesize.return_value=wavebytes(b"\0\0"*240,24000)
    self.server=SimpleNamespace(current76=SimpleNamespace(speech=self.speech));self.conversation=mock.Mock();self.conversation.is_visible.return_value=True
    self.reply={"ja":"こんにちは。","zh":"你好。","op_id":"synthetic","face":"smile","qq":{"voice":True,"sticker_id":"smile"}}
 def composer(self,**kw):return service.MediaComposer(self.server,self.conversation,stickers=self.catalog,silk_encoder=lambda pcm,rate:FIXTURE,**kw)
 def kinds(self,items):return [x.kind for x in items]
 def test_default_and_manual_voice(self):
    c=self.composer(allow_voice=True)
    self.assertEqual(c(self.reply),());self.speech.synthesize.assert_not_called()
    self.assertEqual(self.kinds(c(self.reply,True)),["voice"])
 def test_auto_requires_separate_voice_permission_and_rechecks(self):
    c=self.composer(auto_media=True,allow_voice=False)
    self.assertEqual(self.kinds(c(self.reply)),["image"]);self.speech.synthesize.assert_not_called()
    self.assertEqual(c(self.reply),())
    self.conversation.is_visible.return_value=False
    self.assertEqual(self.composer(auto_media=True,allow_voice=True)(self.reply),())
 def test_auto_media_is_bounded_and_manual_override(self):
    c=self.composer(auto_media=True,allow_voice=True)
    self.assertEqual(self.kinds(c(self.reply)),["voice","image"])
    for _ in range(3):self.assertEqual(c(self.reply),())
    self.assertEqual(self.kinds(c(self.reply)),["voice"])
    self.assertEqual(self.kinds(c(self.reply,True)),["voice"])
    self.assertTrue(all(x.kwargs=={"pc_only":True} for x in self.speech.synthesize.call_args_list))
 def test_invalid_action_cannot_fallback_to_face_mapping_in_auto_mode(self):
    c=self.composer(auto_media=True,allow_voice=True,face_to_sticker={"smile":"smile"})
    for q in ({"voice":True,"sticker_id":"../smile","target":"other"},{"voice":1,"sticker_id":"smile"},{"voice":False,"sticker_id":"unknown"},None):
        self.assertEqual(c(dict(self.reply,qq=q)),())
    self.speech.synthesize.assert_not_called()
 def test_backward_config_default_off_strict_type(self):
    p=self.tmp/"qq-config.json"
    cfg={"version":1,"owner_openid":"fixture-owner","app_id":"fixture-app","enabled":True,"allow_voice":True,"allow_proactive":False,"sticker_map":{}}
    p.write_text(json.dumps(cfg));p.chmod(0o600)
    self.assertIs(qq_runtime.read_config(p)["auto_media"],False)
    cfg["auto_media"]=1;p.write_text(json.dumps(cfg))
    with self.assertRaises(ValueError):qq_runtime.read_config(p)
