from datetime import date, timedelta
import json
import os
from pathlib import Path
import socket
from struct import pack
from tempfile import TemporaryDirectory
from time import sleep
import unittest

from amadeus.core import cli_store
from amadeus.phone import Bridge, Link
from amadeus.playback import Speaker
from amadeus.providers import Mock
from amadeus.session import Session


@unittest.skipUnless(os.name=="nt","Windows current-user backup")
class PocketConnectionTest(unittest.TestCase):
    def test_scoped_credentials_and_incremental_updates_and_revocation(self):
        with TemporaryDirectory() as tmp:
            path=Path(tmp)/"main.db"
            session=Session(path,Mock(0))
            def ready():
                while True:
                    kind,data=session.events.get(timeout=6)
                    self.assertNotIn(kind,("error","fatal"))
                    if kind=="ready":
                        return
            ready()
            speaker=Speaker(lambda *_:None)
            link=Link(session,speaker)
            bridge=Bridge(link,0)
            session.link=link
            session.request("link")

            def action(name,arg=None):
                session.request(name,arg)
                ready()

            def wire(code,op,version=0,ident="",obj=None):
                text = json.dumps(obj,ensure_ascii=False) if obj is not None else ""
                raw=f"{code}\t{op}\t{version}\t{ident}\t{text}".encode()
                with socket.create_connection(bridge.server_address,3) as conn, conn.makefile("rb") as fp:
                    conn.sendall(pack(">I",len(raw))+raw)
                    response,ver,data=fp.read(int.from_bytes(fp.read(4),"big")).decode().split("\t",2)
                    self.assertEqual(fp.read(4),bytes(4))
                return response,int(ver),data

            base={"at":1797648000000,"question":"手机做纸飞机","answer":"折好了。"}
            def put(code,key,obj):
                self.assertEqual(wire(code,"pocket_put",ident=key,obj=obj)[0],"pending")
                for _ in range(100):
                    state=wire(code,"pocket_result",ident=key)[0]
                    if state!="pending":
                        return state
                    sleep(.02)
                self.fail("No real commit receipt")
            try:
                action("send","明天有面试")
                action("send","不在同步范围内的普通正文")
                self.assertIsNone(link.authorize_pocket())
                self.assertEqual(wire(link.code,"pocket_view")[0],"denied")
                action("maintenance","BACKUP")
                code=link.authorize_pocket()
                self.assertTrue(code and code!=link.code)
                self.assertEqual(wire(code,"sync")[0],"denied")
                self.assertEqual(wire(code,"agenda")[0],"denied")
                self.assertEqual(wire(code,"take_next")[0],"denied")
                state,version,body=wire(code,"pocket_view")
                self.assertEqual(state,"pocket_state")
                self.assertEqual([x["key"] for x in json.loads(body)["agenda"]],["面试"])
                self.assertNotIn("不在同步范围内",body)
                self.assertEqual(wire(code,"pocket_view",version),("same",version,""))
                self.assertEqual(put(code,"0"*32,base),"new")
                self.assertEqual(wire(code,"pocket_put",ident="0"*32,obj=base)[0],"new")
                self.assertEqual(put(code,"1"*32,base),"duplicate")
                self.assertEqual(put(code,"2"*32,dict(base,answer="改动")),"conflict")
                plan=json.loads(body)["agenda"][0]
                edit={"key":plan["key"],"revision":plan["revision"],"original":plan["due"],
                      "due":(date.fromisoformat(plan["due"])+timedelta(days=2)).isoformat(),"source":plan["source"]}
                ident="5"*32
                probe=dict(revision=plan["revision"], source=plan["source"],
                           binding=plan["binding"], operation=ident)
                def inspect_draft(code, number):
                    key=f"{number:032x}"
                    self.assertEqual(wire(code,"pocket_check",ident=key,obj=probe)[0],"pending")
                    for _ in range(100):
                        outcome=wire(code,"pocket_result",ident=key)[0]
                        if outcome!="pending":
                            return outcome
                        sleep(.02)
                    self.fail("No read-only receipt")
                self.assertEqual(wire(code,"pocket_check",ident=ident,obj=edit)[0],"invalid")
                self.assertEqual(inspect_draft(code,11),"current")
                self.assertEqual(wire(code,"pocket_plan",ident=ident,obj=edit)[0],"pending")
                for _ in range(100):
                    if wire(code,"pocket_result",ident=ident)[0]=="applied":
                        if json.loads(wire(code,"pocket_view")[2])["agenda"][0]["due"]==edit["due"]:
                            break
                    sleep(.02)
                else:
                    self.fail("No projected date change after actual ledger commit")
                self.assertEqual(wire(code,"pocket_plan",ident=ident,obj=edit)[0],"applied")
                code=link.authorize_pocket()
                self.assertEqual(wire(code,"pocket_result",ident=ident)[0],"unknown")
                self.assertEqual(inspect_draft(code,12),"confirmed")
                action("forget","面试")
                self.assertEqual(inspect_draft(code,13),"retired")
                new,ver,body=wire(code,"pocket_view",version)
                self.assertEqual((new,json.loads(body)),("pocket_state",{"agenda":[]}))
                self.assertGreater(ver,version)
                action("private")
                action("send","这条不可以离开内存")
                self.assertEqual(wire(code,"pocket_view"),("denied",0,""))
                action("private")
                code2=link.authorize_pocket()
                self.assertNotEqual(code,code2)
                self.assertEqual(put(code2,"3"*32,base),"duplicate")
                link.stop_pocket()
                self.assertEqual(wire(code2,"pocket_put",ident="4"*32,obj=base)[0],"denied")
            finally:
                session.request("exit")
                session.worker.join(6)
                bridge.close()
                speaker.close()
            with cli_store(path) as store:
                self.assertEqual(len(store.recent("pocket")),1)
                self.assertEqual(store.recent("pocket")[0][0],base["question"])
                self.assertFalse(store.timeline.find("mock","这条不可以离开内存"))
                self.assertFalse(store.timeline.find("mock","手机做纸飞机"))
                plan=store.timeline.preview("pocket",3)
                from amadeus import pocket_import
                pocket_import.erase(store,plan)
                self.assertGreater(store.archive.verify(),0)

