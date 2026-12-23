"""Verify a real second login can invalidate the exact show guard protecting prefetched daily audio."""
from datetime import datetime, timezone
from pathlib import Path
import ssl
import tempfile
import time
import unittest
from uuid import uuid4

from amadeus.web_live_preview import open_preview
from research.clients.web_host_smoke import Client, make_certificate
from tests.test_web_lan import _OPENSSL
from tests.test_web_transport import _serve


@unittest.skipUnless(_OPENSSL, "OpenSSL needed for ephemeral HTTPS fixture")
class WebSpeech126Scope(unittest.TestCase):
    def test_prefetched_speech_cannot_be_promoted_after_real_revocation(self):
        with tempfile.TemporaryDirectory(prefix="amadeus-speech126-scope-") as tmp:
            base=Path(tmp)
            cert,key=make_certificate(_OPENSSL,base)
            password="fixture-speech126-password-local"
            with open_preview(base/"state",password,cert,key,port=0,avatar_pack=base/"absent",
                              proactive_now_fn=lambda:datetime.now(timezone.utc)) as (server,_), _serve(server):
                ctx=ssl.create_default_context(cafile=str(cert))
                a,b=Client(server.server_port,ctx),Client(server.server_port,ctx)
                a.login(password,"合成播放端");b.login(password,"合成设备管理端")
                t=a.api("current76/new",{"op_id":str(uuid4()),"text":"合成连续语音126撤权","confirm_current_text":True})["turn"]
                deadline=time.monotonic()+8
                while time.monotonic()<deadline:
                    state=a.api("current76/show",{"turn":t})
                    if state["status"]=="done": break
                    self.assertIn(state["status"],("queued","running"))
                    time.sleep(.03)
                self.assertEqual("done",state["status"])
                self.assertEqual(3,len(state["parts"]))
                for index in (0,1):
                    wav=a.api("current76/speak",{"turn":t,"index":index,"consent":"send-reviewed-japanese-segment-once"})
                    self.assertEqual(b"RIFF",wav[:4])
                self.assertEqual([True,True,False],[x["used"] for x in a.api("current76/show",{"turn":t})["parts"]])
                b.api("revoke",{"id":a.device})
                self.assertEqual(401,a.call("/api/current76/show",{"turn":t})[0])
                self.assertEqual(401,a.call("/api/current76/speak",{"turn":t,"index":2,"consent":"send-reviewed-japanese-segment-once"})[0])
