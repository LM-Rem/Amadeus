"""Full QQ automatic reply path over real local store, fake model and wire."""
from unittest import TestCase
from tests import test_qq_channel165 as fixture
from tests.test_qq_media168 import png,FIXTURE
from amadeus.qq_media import StickerCatalog

class Daily181(TestCase):
    setUp=fixture.Channel165.setUp
    open=fixture.Channel165.open
    inbound=fixture.Channel165.inbound
    posts=fixture.Channel165.posts
    def catalog(self):
        root=self.temp/"qq-stickers";root.mkdir();(root/"smile.png").write_bytes(png());return StickerCatalog(root,{"smile":"smile.png"})
    def test_one_generation_and_automatic_media_two_receipts(self):
        calls=[]
        class Local:
            def run_llm_qq(self,model,messages,cancel,*,qq_options,image_b64=None):
                calls.append(qq_options)
                return "こんにちは。｜你好。","smile","none",{"voice":True,"sticker_id":"smile"}
        self.server.live_text._local_pc_executor=Local()
        statuses=[];c=self.open(auto_media=True,allow_voice=True,stickers=self.catalog(),silk_encoder=lambda pcm,rate:FIXTURE,media_observer=statuses.append)
        self.assertEqual(c.on_message(self.inbound(c,text="你好")),"accepted")
        self.assertEqual(c.process_once(),"sent")
        self.assertEqual(calls,[{"allow_voice":True,"sticker_ids":["smile"]}])
        posts=self.posts();self.assertEqual([p[1]["msg_type"] for p in posts if p[0].endswith("/messages")],[0,7,7]);self.assertEqual([p[1]["file_type"] for p in posts if p[0].endswith("/files")],[3,1])
        self.assertEqual([p[1]["content"] for p in posts if p[0].endswith("/messages")][1:],[" "," "])
        self.assertIn("voice_sent",statuses);self.assertIn("image_sent",statuses)
        self.assertNotIn("sticker_id",repr(self.pair.state()["messages"]));self.forbidden.assert_not_called()
    def test_old_pc_executor_text_only_even_with_auto_permission(self):
        c=self.open(auto_media=True,allow_voice=True,stickers=self.catalog(),silk_encoder=lambda pcm,rate:FIXTURE)
        self.assertEqual(c.on_message(self.inbound(c)),"accepted");self.assertEqual(c.process_once(),"sent")
        self.assertEqual(len(self.posts()),1);self.speech.synthesize.assert_not_called();self.assertEqual(len(self.local.calls),1)
