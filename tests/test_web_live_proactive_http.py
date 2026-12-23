"""Exercise #117 through the authenticated public-facing daily HTTP handler on loopback."""
from datetime import datetime, timedelta, timezone
from pathlib import Path
import ssl
import tempfile
import unittest
from uuid import uuid4

from amadeus.web_live_preview import open_preview
from research.clients.web_host_smoke import Client, make_certificate
from tests.test_web_lan import _OPENSSL
from tests.test_web_transport import _serve


@unittest.skipUnless(_OPENSSL, "OpenSSL fixture certificate tool required")
class TestProactiveHttp(unittest.TestCase):
    def test_live_http_route_two_sessions_pause_source_and_withdrawal(self):
        with tempfile.TemporaryDirectory(prefix="amadeus-p8-http-") as name:
            base=Path(name)
            cert,key=make_certificate(_OPENSSL,base)
            now=datetime.now(timezone(timedelta(hours=8))).replace(hour=12)
            now_box=[now]
            password="fixture-proactive-password117"
            with open_preview(base/"state",password,cert,key,avatar_pack=base/"absent",
                              proactive_now_fn=lambda:now_box[0]) as (srv, _), _serve(srv):
                trust=ssl.create_default_context(cafile=str(cert))
                first,second=[Client(srv.server_port,trust) for _ in range(2)]
                path="/api/live/proactive"
                def act(c, action, mode="normal", **fields):
                    return c.call(path,dict(action=action,mode=mode,**fields))[:2]
                self.assertEqual(401,act(first,"diary")[0])
                first.login(password,"合成电脑")
                second.login(password,"合成手机")
                prior=first.csrf
                first.csrf=""
                self.assertEqual(403,act(first,"enable")[0])
                first.csrf=prior
                self.assertEqual("off",act(first,"next")[1]["reason"])
                aid=str(uuid4())
                due=(now.date()+timedelta(days=1)).isoformat()
                first.api("agenda",{"op_id":aid,"title":"HTTP 合成会议","date":due})
                self.assertTrue(act(first,"enable")[1]["enabled"])
                self.assertTrue(act(second,"enable")[1]["enabled"])
                status,result=act(first,"next")
                self.assertEqual(200,status)
                card=result["card"]
                self.assertEqual((aid,aid),(card["id"],card["op_id"]))
                self.assertEqual("daily_limit",act(second,"next")[1]["reason"])
                self.assertEqual(409,act(second,"pause",card=card["token"])[0])
                self.assertEqual("paused",act(first,"pause",card=card["token"])[1]["reason"])
                updated=str(uuid4())
                second.api("agenda",{"op_id":updated,"id":aid,"title":"HTTP 已改期",
                                     "date":(now.date()+timedelta(days=2)).isoformat()})
                self.assertEqual(updated,act(second,"paused")[1]["entries"][0]["op_id"])
                self.assertEqual(409,act(second,"resume",id=aid,op_id=aid)[0])
                self.assertEqual("off",act(first,"disable")[1]["reason"])
                private=act(second,"diary",mode="private")[1]
                self.assertFalse(private["enabled"])
                self.assertEqual([],private["entries"])
                self.assertEqual("off",act(second,"next")[1]["reason"])
                self.assertTrue(act(second,"enable")[1]["enabled"])
                self.assertEqual("resumed",act(second,"resume",id=aid,op_id=updated)[1]["reason"])
                now_box[0]=now+timedelta(days=1)
                card2=act(second,"next")[1]["card"]
                self.assertEqual(updated,card2["op_id"])
                first.api("delete",{"op_id":str(uuid4()),"id":aid})
                self.assertIsNone(act(second,"next")[1]["card"])
                self.assertEqual(409,act(second,"dismiss",card=card2["token"])[0])
                first.api("revoke",{"id":second.device})
                self.assertEqual(401,act(second,"diary")[0])
