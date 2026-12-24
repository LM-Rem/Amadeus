"""Actual PC HTTPS UI APIs, real Ollama wire over isolated HTTP, mTLS replication. No real models/data."""
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from threading import Event,Thread
import unittest
from unittest.mock import patch
from uuid import uuid4

from amadeus import web_compute as c, web_live_preview as preview, web_live_replication as r
from research.clients.web_host_smoke import Client, waiting
from tests import test_web_live_replication as old
from tests.test_web_transport import _serve

MODEL = "synthetic-local:1"
EMBED = "synthetic-embedding:1"
REMOTE = "synthetic-remote:1"
UNLOADED = "synthetic-cold:1"


@contextmanager
def fake(*,weights=False):
    entered, release = Event(), Event()
    class Model(BaseHTTPRequestHandler):
        def log_message(self,*args): pass
        def send_obj(self,obj):
            b=json.dumps(obj).encode()
            self.send_response(200); self.send_header("Content-Length",str(len(b)));self.end_headers()
            try: self.wfile.write(b)
            except (ConnectionError,OSError): pass
        def do_GET(self):
            if self.path not in ("/api/ps","/api/tags"): self.send_error(404); return
            rows=[{"name":m,"digest":m+"-digest"} for m in (MODEL,EMBED,REMOTE,UNLOADED)
                  if self.path!="/api/ps" or m!=UNLOADED and self.server.online]
            if weights:
                for row in rows:
                    row.update(digest=getattr(self.server,"digest","a"*64),details={"format":"gguf"},size=2000000)
            self.send_obj({"models":rows})
        def do_POST(self):
            data=json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            if self.path=="/api/show":
                name=data.get("model",data.get("name"))
                self.send_obj({"capabilities":["embedding" if name==EMBED else "completion"],
                               **({"model_info":{"general.architecture":"fixture"}} if weights else {}),
                               **({"remote_model":"cloud_fixture"} if name==REMOTE else {})})
            elif self.path=="/api/chat":
                self.server.calls.append(data)
                entered.set()
                if self.server.hold: release.wait(5)
                self.send_obj({"model":data["model"],"done":True, "message":{"role":"assistant","content":
                    json.dumps(getattr(self.server,"model_reply",{"ja":"こんにちは。", "zh":"你好。","face":"shy","motion":"none"}))}})
            else: self.send_error(404)
    with ThreadingHTTPServer(("127.0.0.1",0),Model) as server:
        server.calls=[]; server.hold=False;server.online=True
        t=Thread(target=server.serve_forever,kwargs={"poll_interval":.02},daemon=True);t.start()
        try:
            with patch.object(c,"_OLLAMA_PORT",server.server_port):
                yield server,entered,release
        finally: release.set();server.shutdown();t.join()


class Dialogue(unittest.TestCase):
    setUpClass=classmethod(old.PairedLive.setUpClass.__func__)
    setUp=old.PairedLive.setUp
    client=old.PairedLive.client
    cloud_link=old.PairedLive.cloud_link

    def open(self,**kw):
        return r.open_pc(self.pc,self.pp,self.cert,self.key,ollama_models=(MODEL,EMBED,REMOTE,UNLOADED),**kw)

    def ask(self,p,txt,mode="ordinary",model=MODEL):
        payload={"op_id":str(uuid4()),"mode":mode,"model":model,"text":txt}
        self.assertEqual(p.api("pc-dialogue/start",payload)["status"],"running")
        return {k:v for k,v in payload.items() if k in ("op_id","mode")},payload

    def result(self,p,req):
        def status():
            value=p.api("pc-dialogue/show",req)
            return value if value["status"]!="running" else None
        return waiting(status, "local turn did not complete")

    def test_filtered_resident_catalog_real_ollama_wire_offline_and_replay(self):
        with fake() as (oll,_,__), self.open() as ps, _serve(ps):
            u=Client(ps.server_port,self.ctx)
            self.assertEqual(u.call("/api/pc-dialogue/models")[0],401)
            p=self.client(ps,self.pp)
            self.assertTrue(p.api("session")["pc_dialogue"])
            self.assertEqual(p.api("pc-dialogue/models")["models"],[MODEL])
            self.assertEqual(p.call("/api/chat",{"text":"never fabricate"})[0],404)
            req,body=self.ask(p,"ordinary local only")
            got=self.result(p,req)
            self.assertEqual((got["status"],got["mode"],got["face"],got["motion"]),("done","ordinary","shy","none"))
            self.assertEqual(got["parts"],[{"ja":"こんにちは。","zh":"你好。"}])
            self.assertEqual(len(p.api("state")["messages"]),2)
            self.assertIn("こんにちは",str(p.api("state")["messages"]))
            self.assertEqual(oll.calls[0]["messages"][-1],{"role":"user","content":body["text"]})
            oll.online=False
            self.assertEqual(p.api("pc-dialogue/start",body)["status"],"done")
            self.assertEqual(p.api("pc-dialogue/models")["models"],[])
            req,_=self.ask(p,"no fallback")
            self.assertEqual(self.result(p,req)["error"],"model_offline")
            self.assertEqual(len(oll.calls),1)
        with self.open() as ps, _serve(ps):
            p=self.client(ps,self.pp)
            self.assertEqual(p.api("pc-dialogue/start",body)["status"],"done")
            self.assertEqual(len(p.api("state")["messages"]),2)

    def test_private_no_store_inputs_or_peer_and_return_to_normal(self):
        sentinel="PRIVATE-125-not-to-disk"
        with fake() as (oll,_,__), self.open() as ps, _serve(ps):
            p=self.client(ps,self.pp)
            p.api("agenda",old.op(title="ORDINARY-SOURCE-125",date="2037-02-03"))
            p.api("pc-dialogue/mode",{"mode":"private"})
            self.assertEqual(p.call("/api/state")[0],409)
            req,_=self.ask(p,sentinel,"private")
            res=self.result(p,req);self.assertEqual(res["status"],"done");self.assertIn("你好",res["answer"])
            s=str(oll.calls[-1]["messages"]);self.assertNotIn("ORDINARY-SOURCE-125",s)
            self.assertEqual(len(oll.calls[-1]["messages"]),2)
            req,_=self.ask(p,"ephemeral continuation","private");self.result(p,req)
            self.assertIn(sentinel,str(oll.calls[-1]["messages"]))
            p.api("pc-dialogue/mode",{"mode":"ordinary"})
            self.assertEqual(p.api("state")["messages"],[])
            req,_=self.ask(p,"ordinary continuation");self.assertEqual(self.result(p,req)["status"],"done")
            self.assertNotIn(sentinel,str(oll.calls[-1]["messages"]))
            self.assertIn("ORDINARY-SOURCE-125",str(oll.calls[-1]["messages"]))
        for f in self.pc.iterdir():
            if f.is_file(): self.assertNotIn(sentinel.encode(),f.read_bytes())
        opts=dict(avatar_pack=self.root/"missing",synthetic_asr=False)
        with preview.open_preview(self.root/"cloud",self.cp,self.cert,self.key,**opts) as (s,_),_serve(s):
            cl=self.client(s,self.cp)
            with self.cloud_link(s.replica) as port, self.open(peer_port=port,tls=self.pc_tls) as ps,_serve(ps):
                waiting(lambda:len(cl.api("state")["messages"])==2,"PC normal chat not received")
                self.assertNotIn(sentinel,str(s.replica.store.export(0)))
                self.assertIn("ordinary continuation",str(cl.api("state")["messages"]))

    def test_changed_source_during_model_call_refuses_both_turns(self):
        with fake() as (oll,entered,release), self.open() as ps, _serve(ps):
            p=self.client(ps,self.pp)
            a=p.api("agenda",old.op(title="temp date source",date="2037-02-03"))["agenda"][0]
            oll.hold=True
            req,_=self.ask(p,"what is the date"); self.assertTrue(entered.wait(4))
            p.api("agenda",old.op(id=a["id"],title=a["title"],date="2037-02-05"));release.set()
            self.assertEqual(self.result(p,req)["error"],"stale_input_sources")
            self.assertEqual(p.api("state")["messages"],[])

    def test_fast_escape_missing_csrf_mode_mismatch_and_private_idle_cleanup(self):
        with fake() as (oll,_,__), self.open() as ps, _serve(ps):
            p=self.client(ps,self.pp)
            body={"mode":"ordinary","op_id":str(uuid4()),"model":MODEL,"text":"never delivered"}
            req={k:body[k] for k in ("mode","op_id")}
            self.assertEqual(p.api("pc-dialogue/stop",req)["status"],"cancelled")
            self.assertEqual(p.call("/api/pc-dialogue/start",body)[0],409)
            csrf,p.csrf=p.csrf,""
            self.assertEqual(p.call("/api/pc-dialogue/mode",{"mode":"private"})[0],403)
            p.csrf=csrf
            p.api("pc-dialogue/mode",{"mode":"private"})
            body["op_id"]=str(uuid4())
            self.assertEqual(p.call("/api/pc-dialogue/start",body)[0],409)
            self.assertFalse(oll.calls)
            req,_=self.ask(p,"expires private","private")
            self.assertEqual(self.result(p,req)["status"],"done")
            with ps.gate: ps.dialogue.rooms[p.device].touched-=181.
            self.assertEqual(p.call("/api/pc-dialogue/show",req)[0],404)
            self.assertEqual(p.api("session")["pc_mode"],"private")
            self.assertEqual(p.call("/api/state")[0],409)
            req,_=self.ask(p,"new private","private")
            self.assertEqual(self.result(p,req)["status"],"done")
            self.assertNotIn("expires private",str(oll.calls[-1]))

    def test_cancel_logout_mode_switch_and_owner_do_not_commit(self):
        for event in ("stop","logout","switch"):
            with self.subTest(event=event), fake() as (oll,entered,release), self.open() as ps, _serve(ps):
                p=self.client(ps,self.pp);other=self.client(ps,self.pp);oll.hold=True
                req,_=self.ask(p,"must not save "+event);self.assertTrue(entered.wait(4))
                self.assertEqual(other.call("/api/pc-dialogue/show",req)[0],404)
                if event=="stop": self.assertEqual(p.api("pc-dialogue/stop",req)["status"],"cancelled")
                elif event=="logout": p.api("logout",{})
                else: p.api("pc-dialogue/mode",{"mode":"private"})
                release.set();waiting(lambda:not ps.dialogue.slot.locked(),"cancelled worker not released")
                self.assertEqual(other.api("state")["messages"],[])

