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
            def cache(code,v,n,state,client="a"*32):
                key=f"{n:032x}"
                result=wire(code,"pocket_cache",v,key,dict(state=state,client=client))[0]
                for _ in range(100):
                    if result!="pending":
                        return result
                    sleep(.02)
                    result=wire(code,"pocket_result",ident=key)[0]
                self.fail("Missing cache receipt")
            def history(code,v,n,rows,client="a"*32):
                key=f"{n:032x}"
                result=wire(code,"pocket_history",v,key,dict(client=client,rows=rows))[0]
                for _ in range(100):
                    if result!="pending":
                        return result
                    sleep(.02)
                    result=wire(code,"pocket_result",ident=key)[0]
                self.fail("Missing history receipt")
            def summary():
                session.request("center",("system","",None))
                while True:
                    kind,data=session.events.get(timeout=6)
                    self.assertNotIn(kind,("error","fatal"))
                    if kind=="center":
                        status=data.cache_status + data.history_status
                    if kind=="ready":
                        return status
            def put(code,key,obj,version=0):
                op = "pocket_add" if version else "pocket_put"
                self.assertEqual(wire(code,op,version,ident=key,obj=obj)[0],"pending")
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
                from amadeus import pocket_import
                pair=[pocket_import.key(base["at"],base["question"]),pocket_import.key(*base.values())]
                self.assertEqual(wire(code,"pocket_add",version,"0"*32,base)[0],"denied")
                self.assertEqual(cache(code,version,50,"enroll"),"recorded")
                self.assertEqual(history(code,version,51,[pair]),"history_N")
                self.assertEqual(wire(code,"pocket_add",version,"0"*32,dict(base,answer="不同"))[0],"denied")
                self.assertEqual(put(code,"0"*32,base,version),"new")
                self.assertEqual(wire(code,"pocket_add",version,"0"*32,base)[0],"new")
                self.assertEqual(put(code,"1"*32,base),"duplicate")
                self.assertEqual(put(code,"2"*32,dict(base,answer="改动")),"conflict")
                plan=json.loads(body)["agenda"][0]
                edit={"key":plan["key"],"revision":plan["revision"],"original":plan["due"],
                      "due":(date.fromisoformat(plan["due"])+timedelta(days=2)).isoformat(),"source":plan["source"]}
                edit["reason"]="考官出差"
                ident="5"*32
                probe=dict(revision=plan["revision"], source=plan["source"],
                           binding=plan["binding"], operation=ident)
                def inspect_draft(code, number, request=probe):
                    key=f"{number:032x}"
                    self.assertEqual(wire(code,"pocket_check",ident=key,obj=request)[0],"pending")
                    for _ in range(100):
                        outcome=wire(code,"pocket_result",ident=key)[0]
                        if outcome!="pending":
                            return outcome
                        sleep(.02)
                    self.fail("No read-only receipt")
                self.assertEqual(wire(code,"pocket_check",ident=ident,obj=edit)[0],"invalid")
                self.assertEqual(wire(code,"pocket_check",ident=ident,obj=dict(probe,reason="考官出差"))[0],"invalid")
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
                self.assertEqual(wire(code,"pocket_plan",ident=ident,obj=dict(edit,reason="场地冲突"))[0],"conflict")
                projected=json.loads(wire(code,"pocket_view")[2])["agenda"][0]
                self.assertEqual(set(projected),{"key","revision","due","source","binding"})
                code=link.authorize_pocket()
                self.assertEqual(wire(code,"pocket_result",ident=ident)[0],"unknown")
                self.assertEqual(inspect_draft(code,12),"confirmed")
                candidate = dict(probe,candidate=projected["binding"])
                self.assertEqual(inspect_draft(code,14,candidate),"confirmed")
                other = dict(candidate,operation="e"*32)
                self.assertEqual(inspect_draft(code,15,other),"successor")
                self.assertEqual(inspect_draft(code,16,dict(other,candidate=plan["binding"])),"changed")
                self.assertEqual(json.loads(wire(code,"pocket_view")[2])["agenda"],[projected])
                old=wire(code,"pocket_view")[1]
                self.assertEqual(cache(code,old,20,"empty"),"denied")
                self.assertEqual(cache(code,old,21,"enroll"),"recorded")
                self.assertEqual(cache(code,old,22,"held"),"recorded")
                self.assertIn("仍有草稿 1",summary())
                self.assertEqual(cache(code,old,23,"enroll","b"*32),"denied")
                self.assertEqual(cache(code,old,24,"other"),"invalid")
                action("forget","面试")
                self.assertEqual(cache(code,old,25,"empty"),"stale")
                self.assertIn("待核对 1",summary())
                self.assertEqual(inspect_draft(code,13),"retired")
                new,ver,body=wire(code,"pocket_view",version)
                self.assertEqual((new,json.loads(body)),("pocket_state",{"agenda":[]}))
                self.assertGreater(ver,version)
                code=link.authorize_pocket()
                self.assertEqual(cache(code,ver,26,"enroll","b"*32),"recorded")
                self.assertEqual(cache(code,ver,27,"empty","b"*32),"recorded")
                self.assertIn("待核对 1",summary())
                code=link.authorize_pocket()
                self.assertEqual(cache(code,ver,28,"enroll"),"recorded")
                self.assertEqual(cache(code,ver,29,"unreadable"),"recorded")
                self.assertIn("无法读取 1",summary())
                self.assertEqual(cache(code,ver,30,"empty"),"recorded")
                self.assertIn("上次报告为空 2",summary())
                action("private")
                self.assertEqual(cache(code,ver,31,"held"),"denied")
                action("send","这条不可以离开内存")
                self.assertEqual(wire(code,"pocket_view"),("denied",0,""))
                action("private")
                code2=link.authorize_pocket()
                self.assertNotEqual(code,code2)
                self.assertEqual(put(code2,"3"*32,base),"duplicate")
                v=wire(code2,"pocket_view")[1]
                self.assertEqual(history(code2,v,40,[pair]),"denied")
                self.assertEqual(cache(code2,v,41,"enroll"),"recorded")
                self.assertEqual(history(code2,v,42,[pair],"b"*32),"denied")
                self.assertEqual(history(code2,v,43,[pair]*31),"invalid")
                self.assertEqual(history(code2,v,44,[[pair[0],"x"*64]]),"invalid")
                self.assertEqual(history(code2,v,45,[pair,[pair[0],"0"*64],["b"*64]*2]),"history_DCN")
                self.assertIn("上次未命中 1",summary())
                session.request("pocket_remove",3)
                while True:
                    event,value=session.events.get(timeout=6)
                    if event=="confirm_erase":
                        plan=value
                    if event=="ready":
                        break
                action("erase",plan)
                self.assertIn("待复查 1",summary())
                self.assertEqual(history(code2,v,46,[]),"stale")
                self.assertEqual(wire(code2,"pocket_add",v,"f"*32,base)[0],"stale")
                current=wire(code2,"pocket_view")[1]
                self.assertEqual(history(code2,current,47,[pair]),"history_R")
                self.assertIn("仍有撤回项 1",summary())
                self.assertEqual(put(code2,"4"*32,base),"removed")
                self.assertEqual(history(code2,current,48,[]),"history_")
                self.assertIn("上次未命中 1",summary())
                link.stop_pocket()
                self.assertEqual(wire(code2,"pocket_put",ident="4"*32,obj=base)[0],"denied")
            finally:
                session.request("exit")
                session.worker.join(6)
                bridge.close()
                speaker.close()
            with cli_store(path) as store:
                from amadeus.phone_memory import cache_summary
                self.assertIn("上次报告为空 1",cache_summary(store.db,"mock"))
                self.assertIn("已登记 0",cache_summary(store.db,"ollama"))
                self.assertFalse(store.recent("pocket"))
                self.assertEqual(store.db.execute("SELECT removed,digest FROM pocket_receipts").fetchall(),[(1,"")])
                self.assertFalse(store.timeline.find("mock","这条不可以离开内存"))
                self.assertFalse(store.timeline.find("mock","手机做纸飞机"))
                self.assertGreater(store.archive.verify(),0)

