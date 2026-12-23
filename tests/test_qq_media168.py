"""Offline QQ media: all pixels, PCM and mock codec output are synthetic."""
import io
import os
from pathlib import Path
import struct
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import wave
import zlib

from amadeus import qq_media as qq


HEAD = b"\x02#!SILK_V3"
# Test framing only, not a claim that these mock packets decode to speech.
FIXTURE = HEAD + b"\x04\x00abcd"
REPLY = {"ja":"わかったよ。", "zh":"知道了。","face":"smile","motion":"smile1"}
def chosen(voice=True, sid="smile"):
    return qq.plan_reply(dict(REPLY, qq={"voice":voice,"sticker_id":sid}),
                         allow_voice=True,sticker_ids=("smile",))


def chunk(kind,data):
    return struct.pack(">I",len(data))+kind+data+struct.pack(">I",zlib.crc32(kind+data))


def png(*, width=1, height=1, data=b"\0\xff\xaa\x01", add=b"", more=b""):
    header = struct.pack(">IIBBBBB",width,height,8,2,0,0,0)
    return (b"\x89PNG\r\n\x1a\n"+chunk(b"IHDR",header)+add
            +chunk(b"IDAT",zlib.compress(data)+more)+chunk(b"IEND",b""))


def wavebytes(pcm,rate):
    buf=io.BytesIO()
    with wave.open(buf,"wb") as w:
        w.setparams((1,2,rate,0,"NONE","not compressed"))
        w.writeframes(pcm)
    return buf.getvalue()


class MediaTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)/"qq-stickers"
        self.root.mkdir()
        self.leaf=self.root/"owned.png"
        self.catalog=qq.StickerCatalog(self.root,{"smile":"owned.png"})

    def test_default_text_existing_face_or_motion_cannot_send(self):
        for reply in [REPLY, dict(REPLY,expression="smile",motion="hello"),dict(REPLY,qq={}),
                      dict(REPLY,voice=True,sticker_id="smile")]:
            p=qq.plan_reply(reply,allow_voice=True,sticker_ids=self.catalog.ids)
            self.assertEqual((p.text,p.voice_text,p.sticker_id),("知道了。",None,None))
            self.assertEqual(qq.build_media(p,silk_encoder=self.fail,stickers=self.catalog).items,())

    def test_q_fields_need_separate_permissions(self):
        reply=dict(REPLY,qq={"voice":True,"sticker_id":"smile"})
        self.assertEqual(qq.plan_reply(reply),qq.ReplyPlan("知道了。"))
        self.assertEqual(qq.plan_reply(reply,allow_voice=1,sticker_ids=("smile",)),
                         qq.ReplyPlan("知道了。",None,"smile"))
        self.assertEqual(qq.plan_reply(reply,allow_voice=True,sticker_ids=("unrelated",)),
                         qq.ReplyPlan("知道了。","わかったよ。"))

    def test_invalid_action_is_text_only(self):
        for action in [[], True, {"voice":1}, {"voice":"true"}, {"voice":True,"target":"elsewhere"},
                       {"sticker_id":"../owned.png"},{"sticker_id":"https://example.invalid/x"},
                       {"sticker_id":"file.png"},{"sticker_id":[]}, {"voice":True,"sticker_id":3}]:
            self.assertIsNone(qq.plan_reply(dict(REPLY,qq=action),allow_voice=True).voice_text)
            self.assertIsNone(qq.plan_reply(dict(REPLY,qq=action),allow_voice=True).sticker_id)

    def test_existing_segment_list_normalized(self):
        p=qq.plan_reply(dict(REPLY,ja=["わかった","よ。"],zh=["知道","了。"],qq={"voice":True}),allow_voice=True)
        self.assertEqual((p.text,p.voice_text),("知道了。","わかったよ。"))
        for v in ("",["a",None],{"private":"no"},"\x00hello","x"*2001,["y"]*33):
            with self.assertRaisesRegex(ValueError,"qq_invalid_reply"):
                qq.plan_reply(dict(REPLY,zh=v))

    def test_entire_fixture_no_io_except_allowlisted_file(self):
        from amadeus.web_voice import MockVoiceBackend
        p=chosen()
        self.leaf.write_bytes(png(add=chunk(b"tEXt",b"secret\0synthetic-private-tag")))
        wav=MockVoiceBackend(delay=0).synthesize(p.voice_text,threading.Event())
        calls=[]
        def codec(data,rate):
            calls.append((len(data),rate))
            self.assertNotEqual(data[:4],b"RIFF")
            return FIXTURE
        result=qq.build_media(p,wav=wav,silk_encoder=codec,stickers=self.catalog)
        self.assertEqual(result.notices,())
        self.assertEqual(calls,[(len(wav)-44,16000)])
        self.assertEqual([(i.kind,i.file_type,i.filename,i.mime) for i in result.items],
                         [("voice",3,"voice.silk","audio/silk"),("image",1,"sticker.png","image/png")])
        self.assertEqual(result.items[0].data,FIXTURE)
        self.assertEqual(result.items[1].data,png())
        self.assertNotIn(b"synthetic-private-tag",result.items[1].data)
        self.assertNotIn(str(self.root),repr(result))
        self.assertNotIn("わかった",repr(p))

    def test_raw_pcm_is_passed_byte_exact_once(self):
        calls=[]
        def encode(data,rate):
            calls.append((data,rate))
            return FIXTURE
        pcm=b"\x01\x00"*480
        r=qq.build_media(chosen(sid=None),pcm=pcm,rate=24000,silk_encoder=encode)
        self.assertEqual(calls,[(pcm,24000)])
        self.assertEqual(r.items[0].data,FIXTURE)

    def test_no_encoder_or_tts_preserves_text_and_independent_image(self):
        self.leaf.write_bytes(png())
        p=chosen()
        r=qq.build_media(p,wav=b"not-read",stickers=self.catalog)
        self.assertEqual((p.text,r.notices,[i.kind for i in r.items]),
                         ("知道了。",("qq_voice_codec_unavailable",),["image"]))
        self.assertEqual(qq.build_media(chosen(sid=None),silk_encoder=self.fail).notices,("qq_voice_unavailable",))

    def test_bad_wav_or_samples_never_reach_encoder(self):
        valid=wavebytes(b"\0\0"*5,24000)
        for kwargs in ({"pcm":b"\0", "rate":24000},{"pcm":b"", "rate":24000},
                       {"pcm":b"\0\0","rate":10000},{"pcm":b"\0"*480002,"rate":8000},
                       {"wav":valid[:-2]},{"wav":valid+b"tail"},{"wav":valid,"pcm":b"also"},
                       {"wav":valid[:22]+b"\x02\0"+valid[24:]},{"wav":b"RIFF"}):
            calls=[]
            r=qq.build_media(chosen(sid=None),silk_encoder=lambda *a:calls.append(a),**kwargs)
            self.assertEqual((r.items,r.notices,calls),((),("qq_voice_unavailable",),[]))

    def test_reject_mislabeled_or_truncated_codec(self):
        for data in (None,b"RIFF0000WAVE",HEAD,HEAD+b"\0\0",HEAD+b"\x03\x00x",FIXTURE+b"x",
                     HEAD+b"x"*(qq.MAX_MEDIA+1)):
            with self.subTest(sample_type=type(data)):
                r=qq.build_media(chosen(sid=None),pcm=b"\0\0",rate=24000,silk_encoder=lambda *_:data)
                self.assertEqual(r.notices,("qq_voice_unavailable",))
                self.assertFalse(r.items)

    def test_stale_before_and_after_encoding_discards_media(self):
        calls=[]
        r=qq.build_media(chosen(),pcm=b"\0\0",rate=24000,silk_encoder=lambda *args:calls.append(1),
                         stickers=self.catalog,is_current=lambda:False)
        self.assertEqual((calls,r.items,r.notices),([],(),("qq_stale",)))
        values=iter((True,False))
        r=qq.build_media(chosen(),pcm=b"\0\0",rate=24000,silk_encoder=lambda *_:FIXTURE,
                         stickers=self.catalog,is_current=lambda:next(values))
        self.assertEqual((r.items,r.notices),((),("qq_stale",)))

    def test_sticker_manifest_names_no_paths_or_archives(self):
        for file in ("../secret.png",r"..\secret.png","https://invalid/test.jpg","a.png:x",
                     "role.av86","NUL.png","x.png.jpg","CON.jpg","a.gif","white space.png"):
            with self.subTest(file=file),self.assertRaisesRegex(ValueError,"qq_sticker_unavailable"):
                qq.StickerCatalog(self.root,{"smile":file})
        for root in (self.root.parent,self.root/".."/"qq-stickers",Path("qq-stickers"),
                     self.root.parent/"live2d"/"qq-stickers"):
            with self.assertRaises(ValueError):
                qq.StickerCatalog(root,{"smile":"owned.png"})
        with self.assertRaises(ValueError):
            self.catalog.get("not-configured")

    def test_sticker_bounds_type_crc_and_metadata(self):
        for bad in (b"\xff\xd8\xff\xd9",png()+b"trailing",png(width=8192),png(data=b"too long"),
                    png(data=b"\x07abc"),png()[:-1],png(more=zlib.compress(b"extra")),
                    png(add=chunk(b"acTL",b"")),b"A"*(qq.MAX_MEDIA+1)):
            self.leaf.write_bytes(bad)
            r=qq.build_media(chosen(False),stickers=self.catalog)
            self.assertEqual((r.items,r.notices),((),("qq_sticker_unavailable",)))

    def test_no_links_or_character_source(self):
        outsider=self.root.parent/"unapproved.png"
        outsider.write_bytes(png())
        try:
            os.link(outsider,self.leaf)
        except OSError:
            self.skipTest("filesystem cannot create hardlinks")
        self.assertEqual(qq.build_media(chosen(False),stickers=self.catalog).items,())

    @unittest.skipIf(os.name == "nt","Windows reparse-point privileges not assumed")
    def test_posix_parent_symlink_blocked(self):
        (self.root.parent/"real").mkdir()
        (self.root.parent/"alias").symlink_to(self.root.parent/"real",target_is_directory=True)
        actual=self.root.parent/"real"/"qq-stickers"
        actual.mkdir()
        (actual/"a.png").write_bytes(png())
        cat=qq.StickerCatalog(self.root.parent/"alias"/"qq-stickers",{"smile":"a.png"})
        self.assertEqual(qq.build_media(chosen(False),stickers=cat).notices,("qq_sticker_unavailable",))

    def test_optional_jpeg_rebuilt_no_original_metadata(self):
        try:
            from PIL import Image
        except ImportError:
            self.skipTest("existing optional Pillow unavailable")
        buf=io.BytesIO()
        Image.new("RGB",(2,3),"blue").save(buf,format="JPEG",comment=b"synthetic-owner")
        (self.root/"one.jpg").write_bytes(buf.getvalue())
        item=qq.StickerCatalog(self.root,{"face":"one.jpg"}).get("face")
        self.assertEqual(item.filename,"sticker.png")
        self.assertNotIn(b"synthetic-owner",item.data)
        im=Image.open(io.BytesIO(item.data))
        self.assertEqual((im.format,im.size),("PNG",(2,3)))

    def test_native_wrapper_resamples_44100_and_pads_only_tail(self):
        seen=[]
        def encode(src,dst,rate,bits,*,tencent):
            seen.append((src.read(),rate,bits,tencent))
            dst.write(FIXTURE)
        with patch.dict("sys.modules",{"pysilk":SimpleNamespace(encode=encode)}):
            wrapper=qq.installed_silk_encoder()
            for rate in (24000,44100):
                inp=struct.pack("<h",1234)*(rate//100)
                self.assertEqual(wrapper(inp,rate),FIXTURE)
        for (out,rate,bits,tencent),expected in zip(seen,(24000,48000)):
            self.assertEqual((rate,bits,tencent),(expected,24000,True))
            # 10 ms of constant input, followed by 10 ms of silence padding.
            self.assertEqual(out,struct.pack("<h",1234)*(expected//100)+bytes(2*(expected//100)))

    def test_optional_codec_local_only(self):
        with patch.dict("sys.modules",{"pysilk":None}):
            self.assertIsNone(qq.installed_silk_encoder())
        codec=qq.installed_silk_encoder()
        if codec is None:
            self.skipTest("silk-python not installed; no actual native codec in this environment")
        r=qq.build_media(chosen(sid=None),pcm=b"\x0a\0"*4800,rate=24000,silk_encoder=codec)
        self.assertEqual(r.notices,())
        self.assertTrue(r.items[0].data.startswith(HEAD))

if __name__=="__main__":
    unittest.main()