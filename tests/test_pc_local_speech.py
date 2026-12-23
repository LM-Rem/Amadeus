"""PC browser HTTPS + actual local model wire + synthetic Japanese voice; no real models/devices."""
from concurrent.futures import ThreadPoolExecutor
import ssl
from threading import Event
import unittest
from unittest.mock import patch
from uuid import uuid4

from amadeus import web_live_replication as r, web_pc_bridge, web_voice
from research.clients.web_host_smoke import Client
from tests import test_pc_offline_dialogue as original
from tests import test_web_live_replication as replica
from tests.test_web_transport import _serve


class Speech(unittest.TestCase):
    setUpClass=classmethod(replica.PairedLive.setUpClass.__func__)
    setUp=replica.PairedLive.setUp
    client=replica.PairedLive.client
    ask=original.Dialogue.ask
    result=original.Dialogue.result
    def open(self,voices=("F1","kurisu"),**kw):
        return r.open_pc(self.pc,self.pp,self.cert,self.key,ollama_models=(original.MODEL,),tts_voices=voices,**kw)

    def turn(self,p,mode="ordinary",txt="sample-132"):
        if mode=="private":p.api("pc-dialogue/mode",{"mode":"private"})
        req,_=self.ask(p,txt,mode)
        value=self.result(p,req);self.assertEqual(value["status"],"done")
        return req,value

    def speak(self,p,req,i,voice="F1",**extra):
        return p.call("/api/pc-dialogue/speak",{**req,"index":i,"voice":voice,**extra})

    def test_default_off_no_local_executor_or_wav_and_stage_auth(self):
        with patch.object(web_pc_bridge,"LocalPCExecutor",side_effect=AssertionError("must not probe models")),self.open(()) as s,_serve(s):
            u=Client(s.server_port,self.ctx)
            self.assertEqual(u.call("/pc-stage-frame")[0],401)
            self.assertEqual(u.call("/asr134.js")[0],404)
            p=self.client(s,self.pp)
            self.assertEqual(p.api("session")["pc_voices"],[])
            st,body,_=p.call("/pc-stage-frame");self.assertEqual(st,200);self.assertNotIn(b"__SCRIPT__",body)
            self.assertEqual(self.speak(p,{"op_id":str(uuid4()),"mode":"ordinary"},0)[0],404)
        for options in ({"voices":("F9",)},{"voices":("F1","F1")},{"voices":("F1",),"resource_root":"relative"}):
            with self.subTest(opts=options), self.assertRaises(ValueError), self.open(**options):pass

    def test_only_current_japanese_in_order_audio_checked_and_no_cloud(self):
        calls=[]
        def adapter(eng,voice,ja,cancel):
            calls.append((voice,ja,cancel.is_set()))
            return web_voice._wav(24000,b"\x00\x00"*500)
        with original.fake() as (model,_,__), patch.object(web_pc_bridge.LocalPCExecutor,"run_tts",adapter),self.open() as s,_serve(s):
            model.model_reply={"ja":"こんにちは。わかったよ。","zh":"你好。我明白了。","face":"shy","motion":"random2"}
            p=self.client(s,self.pp);other=self.client(s,self.pp)
            self.assertEqual(p.api("session")["pc_voices"],["F1","kurisu"])
            req,show=self.turn(p)
            self.assertEqual((show["face"],show["motion"],len(show["parts"])),("shy","random2",2))
            self.assertEqual(self.speak(other,req,0)[0],404)
            self.assertEqual(self.speak(p,req,1)[0],409)
            self.assertEqual(self.speak(p,req,0,ja="arbitrary text")[0],400)
            self.assertEqual(self.speak(p,req,False)[0],409)
            self.assertEqual(self.speak(p,req,0,"unknown")[0],400)
            self.assertEqual(calls,[])
            result=self.speak(p,req,0);self.assertEqual(result[0],200);web_voice._checked_wav(result[1])
            self.assertEqual(self.speak(p,req,0)[0],409)
            self.assertEqual(self.speak(p,req,1,"kurisu")[0],409)
            self.assertEqual(self.speak(p,req,1)[0],200)
            self.assertEqual(calls,[("F1","こんにちは。",False),("F1","わかったよ。",False)])
            self.assertEqual(self.speak(p,req,2)[0],409)
            req2,_=self.turn(p,txt="next current")
            self.assertEqual(self.speak(p,req,0)[0],404)
            stop=p.api("pc-dialogue/stop",req2);self.assertTrue(stop["voice_stopped"])
            self.assertEqual(self.speak(p,req2,0)[0],409)
            self.assertEqual(len(p.api("state")["messages"]),4)

    def test_withdraw_concurrent_synthesis_cannot_deliver_or_repeat(self):
        entered,release=Event(),Event()
        def delayed(eng,voice,ja,cancel):
            entered.set();release.wait(3);return web_voice._wav(16000,b"\0\0"*400)
        with original.fake(), patch.object(web_pc_bridge.LocalPCExecutor,"run_tts",delayed),self.open() as s,_serve(s):
            a=self.client(s,self.pp);admin=self.client(s,self.pp)
            aid=admin.api("agenda",replica.op(title="approved source 132",date="2037-03-05"))["agenda"][0]["id"]
            req,_=self.turn(a)
            with ThreadPoolExecutor(max_workers=1) as pool:
                response=pool.submit(self.speak,a,req,0)
                try:
                    self.assertTrue(entered.wait(2))
                    admin.api("delete",replica.op(id=aid))
                finally:release.set()
                code,body,_=response.result(4);self.assertEqual(code,409);self.assertNotIsInstance(body,bytes)
            self.assertEqual(a.call("/api/pc-dialogue/show",req)[0],409)
            self.assertEqual(self.speak(a,req,0)[0],409)

    def test_private_audio_inflight_cancel_logout_or_mode_change_never_returns_bytes(self):
        for what in ("stop","logout","mode"):
            with self.subTest(action=what), original.fake(), self.open() as s,_serve(s):
                p=self.client(s,self.pp);observer=self.client(s,self.pp)
                req,_=self.turn(p,"private",txt="PC_PRIVATE_TTS_132")
                entered,release=Event(),Event()
                def stubborn(voice,ja,cancel):
                    entered.set();release.wait(3);return web_voice._wav(16000,b"\0\0"*500)
                with patch.object(s.media,"run_tts",stubborn),ThreadPoolExecutor(max_workers=1) as pool:
                    pending=pool.submit(self.speak,p,req,0)
                    try:
                        self.assertTrue(entered.wait(2))
                        if what=="stop":p.api("pc-dialogue/stop",req)
                        elif what=="logout":p.api("logout",{})
                        else:p.api("pc-dialogue/mode",{"mode":"ordinary"})
                    finally:release.set()
                    code,body,_=pending.result(4);self.assertEqual(code,401 if what=="logout" else 409)
                    self.assertNotIsInstance(body,bytes)
                self.assertEqual(observer.api("state")["messages"],[])
        for f in self.pc.iterdir():
            if f.is_file():self.assertNotIn(b"PC_PRIVATE_TTS_132",f.read_bytes())

    def test_real_executor_uses_only_explicit_lazy_engine_and_external_f1_root(self):
        # Do not instantiate or read actual model assets: only the lowest-level weight loader is replaced.
        for voice in ("F1","kurisu"):
            with self.subTest(voice=voice), original.fake(),patch("amadeus.speech.JapaneseVoice") as f1,patch("amadeus.kurisu_tts.LocalKurisu") as kurisu:
                chosen,other=(f1,kurisu) if voice=="F1" else (kurisu,f1)
                eng=chosen.return_value;eng.rate=24000;eng.generate.return_value=[0.,.25,-.25]*32
                options={"resource_root":self.root} if voice=="F1" else {}
                with self.open((voice,),**options) as s,_serve(s):
                    p=self.client(s,self.pp);req,_=self.turn(p,"private")
                    chosen.assert_not_called();other.assert_not_called()
                    code,wav,_=self.speak(p,req,0,voice)
                    self.assertEqual(code,200);web_voice._checked_wav(wav)
                    self.assertEqual(len(wav),44+96*2)
                    if voice=="F1":
                        f1.assert_called_once_with(style="F1",model_dir=self.root/"models"/"supertonic-3")
                        eng.generate.assert_called_once_with("こんにちは。")
                    else:
                        kurisu.assert_called_once_with("kurisu")
                        self.assertEqual(eng.generate.call_args.args[0],"こんにちは。")
                    other.assert_not_called()
                eng.close.assert_called_once()

    def test_bad_wav_or_missing_model_not_retried(self):
        for val in (b"not-a-wav",FileNotFoundError("synthetic missing runtime")):
            with self.subTest(value=type(val)),original.fake(),self.open() as s,_serve(s):
                p=self.client(s,self.pp);req,_=self.turn(p,"private")
                with patch.object(s.media,"run_tts",**({"return_value":val} if isinstance(val,bytes) else {"side_effect":val})) as voice:
                    self.assertEqual(self.speak(p,req,0)[0],503)
                    self.assertEqual(self.speak(p,req,0)[0],409)
                    self.assertEqual(voice.call_count,1)

