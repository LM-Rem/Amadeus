"""#148 Independent PC HTTPS, actual AMF1/paired mTLS; synthetic state only."""
from datetime import datetime, timedelta, timezone
from uuid import uuid4
import unittest

from amadeus import web_live_replication as pc, web_live_preview as preview
from research.clients.web_host_smoke import Client, waiting
from tests import test_web_live_replication as base
from tests.test_web_transport import _serve

TZ=timezone(timedelta(hours=8))

def req(c,action,status=200,**kw):
    return c.api("pc-followup",dict(action=action,mode="normal",**kw),status=status)

class PCWork(unittest.TestCase):
    setUpClass=classmethod(base.PairedLive.setUpClass.__func__)
    setUp=base.PairedLive.setUp
    client=base.PairedLive.client
    link=base.PairedLive.cloud_link
    def start(self,**opts):
        server=self.enterContext(pc.open_pc(self.pc,self.pp,self.cert,self.key,**opts))
        self.now=datetime.now(TZ).replace(hour=11,minute=35,second=20,microsecond=0)
        server.followup._now=lambda:self.now
        server.replica.store._clock=lambda:int(self.now.timestamp()*1000)-1000;server.replica.store._anchor=None
        self.enterContext(_serve(server))
        return server
    def put(self,c,ident=None,title="Synthetic agenda",date=None):
        new=base.op(title=title,date=date or self.now.date().isoformat(),**({"id":ident} if ident else {}))
        c.api("agenda",new)
        return new["op_id"]

    def test_default_manual_and_distinct_owners_and_sidecar_identity(self):
        # Neither a generic cloud file nor another replica's marks may be automatically opened.
        (self.pc/"live_proactive117.json").write_text("not a readable preference")
        (self.pc/("pc-followup148-"+str(uuid4())+".json")).write_text("not a readable preference")
        s=self.start();p=self.client(s,self.pp)
        anon=Client(s.server_port,self.ctx);req(anon,"next",401)
        self.assertEqual(req(p,"status"),{"enabled":False,"reason":"off","card":None,"entries":[]})
        self.assertEqual(req(p,"next")["reason"],"off");req(p,"paused",409)
        token=p.csrf;p.csrf="bad";req(p,"enable",403);p.csrf=token
        orig=p.origin;p.origin="https://other.invalid";req(p,"enable",403);p.origin=orig
        a=self.put(p);self.assertEqual(req(p,"diary")["entries"][0]["id"],a)
        self.assertFalse(s.followup._path.exists())
        req(p,"enable");self.assertTrue(req(p,"status")["enabled"])
        card=req(p,"next")["card"];self.assertEqual(card["id"],a)
        q=self.client(s,self.pp);req(q,"enable");self.assertEqual(req(q,"next")["reason"],"daily_limit")
        self.assertEqual(req(q,"pause",409,card=card["token"])["error"],"stale_card")
        req(p,"dismiss",card=card["token"])
        stored=s.followup._path.read_text()
        self.assertIn(card["op_id"],stored);self.assertNotIn(card["title"],stored);self.assertNotIn(card["token"],stored)
        p.api("logout",{});req(p,"diary",401);self.assertFalse(req(self.client(s,self.pp),"status")["enabled"])

    def test_pc_pause_reschedule_validated_resume_night_and_delete(self):
        s=self.start();p=self.client(s,self.pp);a=self.put(p);req(p,"enable")
        card=req(p,"next")["card"];req(p,"pause",card=card["token"])
        revised=self.put(p,a,"Changed tomorrow",(self.now.date()+timedelta(days=1)).isoformat())
        row=req(p,"paused")["entries"][0]
        self.assertEqual((row["op_id"],row["current_date"],row["original_date"]),(revised,(self.now.date()+timedelta(days=1)).isoformat(),self.now.date().isoformat()))
        req(p,"resume",409,id=a,op_id=a);req(p,"resume",id=a,op_id=revised)
        self.now+=timedelta(days=1);self.assertEqual(req(p,"next")["card"]["op_id"],revised)
        self.now=self.now.replace(hour=23);self.assertEqual(req(p,"next")["reason"],"quiet")
        p.api("delete",base.op(id=a));self.assertFalse(req(p,"diary")["entries"]);self.assertFalse(req(p,"paused")["entries"])

    def test_no_ordinary_reads_in_private_and_no_implicit_reenable(self):
        s=self.start(ollama_models=("synthetic:unused",));p=self.client(s,self.pp);a=self.put(p)
        req(p,"enable");card=req(p,"next")["card"]
        p.api("pc-dialogue/mode",{"mode":"private"})
        for action in ("enable","diary","paused","next"):
            self.assertEqual(req(p,action,409)["error"],"private_mode")
        self.assertEqual(p.api("pc-followup",{"mode":"private","action":"diary"},409)["error"],"private_mode")
        p.api("pc-dialogue/mode",{"mode":"ordinary"})
        self.assertFalse(req(p,"status")["enabled"])
        req(p,"enable");self.assertIsNone(req(p,"next")["card"]);req(p,"pause",409,card=card["token"])
        self.assertEqual(req(p,"diary")["entries"][0]["id"],a)

    def test_synced_ordinary_edit_and_tombstone_invalidate_old_card(self):
        opts=dict(avatar_pack=self.root/"missing",synthetic_asr=False)
        with preview.open_preview(self.root/"cloud",self.cp,self.cert,self.key,**opts) as (cloud,_),_serve(cloud):
            c=self.client(cloud,self.cp)
            with self.link(cloud.replica) as port:
                # Stop this PC before leaving its cloud listener: don't leak a worker.
                with pc.open_pc(self.pc,self.pp,self.cert,self.key,peer_port=port,tls=self.pc_tls) as s,_serve(s):
                    self.now=datetime.now(TZ).replace(hour=12);s.followup._now=lambda:self.now
                    cloud.replica.store._clock=lambda:int(self.now.timestamp()*1000)-1000;cloud.replica.store._anchor=None
                    p=self.client(s,self.pp);a=self.put(c)
                    def sync():
                        s.replica.wake.set()
                        return req(p,"diary")["entries"]
                    waiting(lambda:any(x["id"]==a for x in sync()),"cloud source absent on PC")
                    req(p,"enable");card=req(p,"next")["card"]
                    revision=self.put(c,a,"Changed in cloud")
                    waiting(lambda:any(x["op_id"]==revision for x in sync()),"cloud change absent on PC")
                    self.assertEqual(req(p,"dismiss",409,card=card["token"])["error"],"stale_card")
                    self.assertIsNone(req(p,"next")["card"])
                    c.api("delete",base.op(id=a));waiting(lambda:not sync(),"withdrawal absent on PC")
                    self.assertEqual(req(p,"diary")["entries"],[])

if __name__=="__main__": unittest.main()
