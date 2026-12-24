"""#274 actual local HTTP cancellation and native persistent daily fixtures."""
from contextlib import closing
from http.client import HTTPSConnection
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event,Thread
from unittest import TestCase
from uuid import uuid4
import json,time

from amadeus.web_component_semantic_idle import SemanticMaintenanceConfig
from amadeus.web_component_multilingual_semantic import SemanticConfig
from amadeus.web_component_idle_summary import IdleSummaryHost
from amadeus.web_component_daily import MODEL as DAILY_MODEL
from amadeus.web_component_persistent_host import persistent_host
from amadeus.web_memory_component_store import ComponentStore
from tests import test_web_component_persistent_qq249 as fx

MODEL="synthetic-embedding274:local";DIGEST="9"*64;DIM=8

def uid():return str(uuid4())


class Wire:
    def __init__(self):
        self.posts=[];self.meta=[];self.digest=DIGEST;self.pause=False;self.change=False
        self.entered=Event();self.release=Event();self.returned=Event()
        parent=self
        class Handler(BaseHTTPRequestHandler):
            def log_message(self,*_):pass
            def reply(self,obj):
                raw=json.dumps(obj,ensure_ascii=False).encode("utf8")
                try:
                    self.send_response(200);self.send_header("Content-Length",str(len(raw)))
                    self.end_headers();self.wfile.write(raw)
                except ConnectionError:pass
            def do_GET(self):
                parent.meta.append(self.path)
                row={"model":MODEL,"name":MODEL,"digest":parent.digest,"size":2**24,"size_vram":0,"details":{"format":"gguf"}}
                if self.path in ("/api/tags","/api/ps"):return self.reply({"models":[row]})
                raise AssertionError(self.path)
            def do_POST(self):
                q=json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                if self.path=="/api/show":
                    return self.reply({"capabilities":["embedding"],"details":{"format":"gguf"},
                         "model_info":{"test.embedding_length":DIM}})
                if self.path!="/api/embed":raise AssertionError(self.path)
                parent.posts.append(q);parent.entered.set()
                if parent.pause:parent.release.wait(10)
                if parent.change:parent.digest="8"*64
                self.reply({"model":MODEL,"embeddings":[[1,0,0,0,0,0,0,0] for _ in q["input"]]})
                parent.returned.set()
        self.server=ThreadingHTTPServer(("127.0.0.1",0),Handler)
        self.worker=Thread(target=self.server.serve_forever,kwargs={"poll_interval":.02},daemon=True);self.worker.start()
    def stop(self):
        self.release.set();self.server.shutdown();self.server.server_close();self.worker.join(3)
    def config(self,**kw):
        return SemanticConfig(MODEL,DIGEST,DIM,enabled=True,port=self.server.server_port,fixture=True,**kw)


class DailyMaintenance(TestCase):
    setUpClass=classmethod(fx.PersistentQQTests.setUpClass.__func__)
    web=fx.PersistentQQTests.web
    def setUp(self):
        fx.PersistentQQTests.setUp(self)
        self.embed=Wire();self.addCleanup(self.embed.stop)
        self.maint=SemanticMaintenanceConfig((DAILY_MODEL,),batch=8,batches_per_idle=2)
    def host(self,*,active=True):
        return persistent_host(self.spec,fx.PW,allow_start=True,synthetic_fixture=True,
            semantic_config=self.embed.config(),semantic_maintenance=self.maint if active else None)
    def turn(self,s,words):
        db=s.daily.store
        return db.append_turn(uid(),words,"はい。｜假回复。",context=db.freeze((),mode="normal"),mode="normal")
    def ask(self,b,txt="你好"):
        code,obj=b.post("current76/new",{"op_id":uid(),"text":txt,"confirm_current_text":True})
        self.assertEqual(code,200);return obj
    def wait(self,cond,timeout=12):
        deadline=time.monotonic()+timeout
        while time.monotonic()<deadline:
            if cond():return
            time.sleep(.03)
        self.fail("idle semantic condition did not complete")
    def status(self,s,b):
        with closing(HTTPSConnection("127.0.0.1",s.server_port,context=b.ssl,timeout=5)) as c:
            c.request("GET","/api/live/status",headers=b.headers);r=c.getresponse()
            self.assertEqual(r.status,200);return json.loads(r.read())
    def index_keys(self,s):
        overlay=s.daily.semantic_overlay
        with overlay._lock:return {r[0] for r in overlay._db.execute("SELECT ref FROM vec")}

    def test_default_disabled_only_explicit_maintenance_indexes(self):
        with self.host(active=False) as s:
            b=self.web(s);self.turn(s,"合成过往事件")
            self.ask(b)
            time.sleep(1.3)
            self.assertFalse(self.embed.posts)
            status=self.status(s,b)["semantic_coverage"]
            self.assertEqual(status["indexed"],0)
            self.assertFalse(status["maintenance"]["enabled"])
        # Wrong model cannot silently activate the feature for a selected route.
        self.maint=SemanticMaintenanceConfig(("other-synthetic",))
        with self.assertRaisesRegex(ValueError,"explicit_cpu_semantic_maintenance_required"):
            with self.host():pass
        self.assertFalse(self.embed.posts)

    def test_actual_daily_batches_restart_resume_and_instant_native_withdraw(self):
        with self.host() as s:
            for i in range(19):self.turn(s,"合成的用户普通来源 "+str(i))
            b=self.web(s)
            self.ask(b)
            self.wait(lambda:s.daily.semantic_maintenance.status()["state"]=="paused_batch_budget")
            st=s.daily.semantic_overlay.stats()
            self.assertEqual(st["vectors"],16);self.assertEqual(len(self.embed.posts),2)
            self.assertTrue(all(len(p["input"])<=8 and p["options"]=={"num_gpu":0,"num_ctx":1024} and
              p["truncate"] is False for p in self.embed.posts))
            self.assertFalse(any("假回复" in row for p in self.embed.posts for row in p["input"]))
            count=len(self.embed.posts);keys=self.index_keys(s)
        with self.host() as s:
            self.assertEqual(self.index_keys(s),keys);self.assertEqual(len(self.embed.posts),count)
            # Startup itself must not issue any historical embedding calls.
            b=self.web(s);self.ask(b)
            self.wait(lambda:s.daily.semantic_maintenance.status()["state"]=="complete")
            st=s.daily.semantic_overlay.stats()
            self.assertEqual(st["vectors"],21);self.assertEqual(len(self.embed.posts),count+1)
            status=self.status(s,b)["semantic_coverage"]
            self.assertTrue(status["complete_for_configured_roles"])
            self.assertEqual(status["maintenance"]["state"],"complete")
            store=s.daily.store
            user=next(r for r in store.references("user",mode="normal")[1] if r.key in keys)
            before=len(self.embed.posts)
            store.withdraw(uid(),"turn",user.operation,mode="normal")
            self.assertNotIn(user.key,self.index_keys(s))
            self.assertEqual(len(self.embed.posts),before)
            self.assertEqual(s.daily.semantic_overlay.stats()["vectors"],20)

    def test_preempt_live_wire_without_holding_guard_preserves_cursor(self):
        self.embed.pause=True
        with self.host() as s:
            for i in range(3):self.turn(s,"合成旧记录 "+str(i))
            b=self.web(s);self.ask(b)
            self.assertTrue(self.embed.entered.wait(8))
            started=time.monotonic()
            # Fake backend deliberately holds first response for 10s;
            # foreground must return without release and without old vec commit.
            self.ask(b,"新的普通文字现在回复")
            elapsed=time.monotonic()-started
            self.assertLess(elapsed,4.0)
            self.assertFalse(self.embed.release.is_set())
            self.assertEqual(s.daily.semantic_overlay.stats()["vectors"],0)
            self.assertEqual(s.daily.semantic_overlay.stats()["cursor"],0)
            self.embed.pause=False;self.embed.release.set()
            self.wait(lambda:s.daily.semantic_maintenance.status()["state"]=="complete")
            self.assertEqual(s.daily.semantic_overlay.stats()["vectors"],5)
            self.assertGreaterEqual(len(self.embed.posts),2)

    def test_private_cancellation_clears_disk_and_no_late_commit(self):
        self.embed.pause=True
        with self.host() as s:
            self.turn(s,"只有普通记录可索引")
            b=self.web(s);self.ask(b)
            self.assertTrue(self.embed.entered.wait(8))
            started=time.monotonic()
            self.assertEqual(b.post("live/private/mode",{"enabled":True})[0],200)
            self.assertLess(time.monotonic()-started,4)
            self.embed.release.set();self.embed.pause=False
            self.wait(lambda:not s.daily.idle_summary.status()["running"])
            self.assertEqual(s.daily.semantic_overlay.stats()["vectors"],0)
            self.assertNotIn("semantic_coverage",self.status(s,b))
            count=len(self.embed.posts)
            code,_=b.post("live/private/new",{"op_id":uid(),"text":"私密样例不能嵌入","confirm_current_text":True})
            self.assertEqual(code,200)
            time.sleep(.25);self.assertEqual(len(self.embed.posts),count)

    def test_peer_withdraw_and_agenda_replacement_clear_while_server_live(self):
        with self.host() as s:
            store=s.daily.store;user,_=self.turn(s,"远程撤回合成源")
            subject=uid();old=store.append_agenda(subject,uid(),"原合成日期",mode="normal")
            b=self.web(s);self.ask(b)
            self.wait(lambda:s.daily.semantic_maintenance.status()["state"]=="complete")
            self.assertIn(old.key,self.index_keys(s));self.assertIn(user.key,self.index_keys(s))
            count=len(self.embed.posts)
            fresh=store.append_agenda(subject,uid(),"改期合成日期",mode="normal")
            self.assertNotIn(old.key,self.index_keys(s))
            self.assertNotIn(fresh.key,self.index_keys(s))
            self.assertEqual(len(self.embed.posts),count)
            peer=ComponentStore(self.root/"peer",self.root/"peer.floor",pair=self.pair,node="pc")
            try:
                after=peer.stats(mode="normal")["received"]
                while batch:=store.export(after,mode="normal"):
                    peer.ingest(batch,authenticated_peer="cloud",mode="normal");after+=len(batch)
                peer.withdraw(uid(),"turn",user.operation,mode="normal")
                after=store.stats(mode="normal")["received"]
                while batch:=peer.export(after,mode="normal"):
                    store.ingest(batch,authenticated_peer="pc",mode="normal");after+=len(batch)
            finally:peer.close()
            self.assertNotIn(user.key,self.index_keys(s))
            self.assertEqual(len(self.embed.posts),count)

    def test_withdraw_during_inflight_embedding_immediately_invalidates(self):
        self.embed.pause=True
        with self.host() as s:
            source,_=self.turn(s,"等待嵌入时立即撤回的普通源")
            b=self.web(s);self.ask(b)
            self.assertTrue(self.embed.entered.wait(8))
            started=time.monotonic()
            s.daily.store.withdraw(uid(),"turn",source.operation,mode="normal")
            self.assertLess(time.monotonic()-started,4.0)
            self.assertFalse(self.embed.release.is_set())
            self.assertNotIn(source.key,self.index_keys(s))
            self.wait(lambda:not s.daily.idle_summary.status()["running"])
            self.embed.release.set();self.embed.pause=False
            self.assertEqual(s.daily.semantic_overlay.stats()["vectors"],0)
            self.assertEqual(s.daily.semantic_overlay.stats()["cursor"],0)
            self.assertFalse(any(r==source for r in s.daily.store.references("user",mode="normal")[1]))
            self.ask(b)
            self.wait(lambda:s.daily.semantic_maintenance.status()["state"]=="complete")
            self.assertNotIn(source.key,self.index_keys(s))

    def test_weight_change_no_vector_or_cursor_commit(self):
        self.embed.change=True
        with self.host() as s:
            self.turn(s,"合成权重切换原话")
            b=self.web(s);self.ask(b)
            self.wait(lambda:s.daily.semantic_maintenance.status()["state"]=="paused_weights_changed")
            self.assertEqual(s.daily.semantic_overlay.stats()["vectors"],0)
            self.assertEqual(s.daily.semantic_overlay.stats()["cursor"],0)
            count=len(self.embed.posts)
            time.sleep(.3);self.assertEqual(len(self.embed.posts),count)
            self.embed.change=False;self.embed.digest=DIGEST
            self.ask(b)
            self.wait(lambda:s.daily.semantic_maintenance.status()["state"]=="complete")
            self.assertEqual(s.daily.semantic_overlay.stats()["vectors"],3)

    def test_qq_independent_close_cancels_its_idle_anchor_without_stopping_web(self):
        from amadeus.qq_transport import QQTransport
        from amadeus.web_component_persistent_qq import SyntheticPersistentQQ
        self.embed.pause=True
        with self.host() as s:
            self.turn(s,"QQ空闲维护的合成原话")
            gateway=fx.GatewayFixture(self.owner)
            transport=QQTransport(owner_openid=self.owner,app_id="synthetic-app274",
                secret_source=lambda:"synthetic-secret",request=self.wire.request,clock=self.clock,
                live=False,allow_proactive=False)
            qq=SyntheticPersistentQQ(s,self.qq,self.owner,transport=transport,connect=gateway.connect,
                pc_online=lambda:True,clock=self.clock,enabled=True,proactive=False)
            try:
                stop=gateway.prepare("qq274","你好")
                qq.run_gateway(stop);self.assertEqual(qq.process_once(),"sent")
                self.assertTrue(self.embed.entered.wait(8))
                started=time.monotonic();qq.close()
                self.wait(lambda:not s.daily.idle_summary.status()["running"],timeout=4)
                self.assertLess(time.monotonic()-started,4.0)
                self.assertFalse(self.embed.release.is_set())
                self.assertEqual(s.daily.semantic_overlay.stats()["vectors"],0)
                self.embed.release.set();self.embed.pause=False
                b=self.web(s);self.ask(b)
                self.wait(lambda:s.daily.semantic_maintenance.status()["state"]=="complete")
                self.assertGreater(s.daily.semantic_overlay.stats()["vectors"],0)
            finally:qq.close()

    def test_stop_joins_owned_idle_client_without_late_commit(self):
        self.embed.pause=True
        started=None
        with self.host() as s:
            self.turn(s,"正在构建时正常停止")
            b=self.web(s);self.ask(b)
            self.assertTrue(self.embed.entered.wait(8))
            started=time.monotonic()
        self.assertLess(time.monotonic()-started,4.0)
        self.assertFalse(self.embed.release.is_set())
        self.embed.release.set();self.embed.pause=False
        before=len(self.embed.posts)
        with self.host() as s:
            self.assertEqual(s.daily.semantic_overlay.stats()["vectors"],0)
            self.assertEqual(s.daily.semantic_overlay.stats()["cursor"],0)
            self.assertEqual(len(self.embed.posts),before)


class SameLane(TestCase):
    def test_summary_first_maintenance_same_job_and_preemption(self):
        d=Path(self.enterContext(TemporaryDirectory())).resolve()
        s=ComponentStore.initialize(d/"a",d/"f",pair=uid(),node="cloud");self.addCleanup(s.close)
        host=IdleSummaryHost(s,idle_grace=.03);self.addCleanup(host.close)
        _,a=s.append_turn(uid(),"合成问候","はい。｜合成。",context=s.freeze((),mode="normal"),mode="normal")
        order=[];started=Event();done=Event();cancel=Event()
        def summary(job):order.append("summary");return "saved"
        def semantic(job):
            order.append("semantic");started.set()
            while not job.is_set():time.sleep(.01)
            order.append("cancelled");done.set();return "cancelled"
        with host.foreground(cancel):
            self.assertEqual(host.offer(a,summary,cancel),"queued")
            self.assertEqual(host.offer_maintenance(a,semantic,cancel),"queued")
            self.assertEqual(host.offer_maintenance(a,semantic,cancel),"already_queued")
            self.assertEqual(order,[])
        self.assertTrue(started.wait(2))
        with host.foreground(Event()):
            self.assertTrue(done.is_set());self.assertEqual(order,["summary","semantic","cancelled"])
