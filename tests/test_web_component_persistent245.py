"""#245 actual independent persistent subprocess hosts; mechanical fixtures only."""
from contextlib import contextmanager,closing
from http.client import HTTPSConnection
import json
import os
from pathlib import Path
from queue import Queue,Empty
from shutil import copyfile
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Thread
from types import SimpleNamespace
from unittest import TestCase
from uuid import uuid4

from amadeus.web_component_external_witness import ComponentExternalWitness
from amadeus.web_memory_component_store import ComponentStore
from amadeus.web_memory_component_index import ComponentMemoryIndex
from amadeus.web_component_persistent_host import NodeSpec,FORMAT,MARKER,WitnessBoundStore
from research.clients.web_tls_fixture import make_test_pair
from research.clients.web_amf2_runtime213 import Browser

PW="synthetic-245-only-password"

def uid():return str(uuid4())

def private(p):
    if os.name=="posix":p.chmod(0o600)


class HostTests(TestCase):
    @classmethod
    def setUpClass(cls):
        p=Path(cls.enterClassContext(TemporaryDirectory(prefix="amadeus-host245-tls-")))
        cfg,_=make_test_pair(p);cls.ca,cls.cert,cls.key=cfg["ca"],cfg["cert"],cfg["key"]
        private(cls.key)

    def setUp(self):
        self.root=Path(self.enterContext(TemporaryDirectory(prefix="amadeus-host245-"))).resolve()
        self.pair=uid()
        self.state=self.root/"pc-state";self.floor_dir=self.root/"pc-floor";self.third=self.root/"independent"
        self.bstate=self.root/"cloud-state";self.bfloor_dir=self.root/"cloud-floor"
        for p in (self.state,self.floor_dir,self.third,self.bstate,self.bfloor_dir):p.mkdir(mode=0o700)
        (self.state/"admin").mkdir(mode=0o700)
        self.data=self.state/"native.db";self.floor=self.floor_dir/"native.floor";self.witness=self.third/"paired.witness"
        self.index=self.state/"search.db"
        self.bdata=self.bstate/"native.db";self.bfloor=self.bfloor_dir/"native.floor"
        a=ComponentStore.initialize(self.data,self.floor,pair=self.pair,node="pc")
        b=ComponentStore.initialize(self.bdata,self.bfloor,pair=self.pair,node="cloud")
        try:
            self.seed,self.seed_answer=a.append_turn(uid(),"已有合成记忆：银纹探针。","はい。｜明白了。",
                                                     context=a.freeze([],mode="normal"),mode="normal")
            index=ComponentMemoryIndex.initialize(self.index,a);index.close()
            ComponentExternalWitness.initialize(self.witness,[a,b])
        finally:a.close();b.close()
        self.marker=self.state/MARKER
        self.marker.write_text(json.dumps({"format":FORMAT,"pair":self.pair,"node":"pc","purpose":"synthetic-fixture"}),encoding="utf8")
        for p in (self.data,self.floor,self.index,self.bdata,self.bfloor,self.witness,self.marker):private(p)
        self.spec=NodeSpec(self.state,self.floor,self.witness,self.cert,self.key,self.pair,"pc")

    def start(self):
        spec=self.spec
        proc=subprocess.Popen([sys.executable,"-B","-X","utf8","-m","research.clients.web_component_persistent245",
             "--fixture-only","--state",str(spec.state),"--floor",str(spec.floor),"--witness",str(spec.witness),
             "--cert",str(spec.cert),"--key",str(spec.key),"--pair",spec.pair,"--node",spec.node],
             stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,encoding="utf8",
             cwd=str(Path(__file__).resolve().parents[1]))
        self.addCleanup(self.stop,proc)
        proc.stdin.write(PW+"\n");proc.stdin.flush()
        q=Queue()
        reader=Thread(target=lambda:q.put(proc.stdout.readline()),daemon=True);reader.start()
        try:line=q.get(timeout=20)
        except Empty:
            self.stop(proc);self.fail("fixture child startup timed out")
        if not line:
            _,err=proc.communicate(timeout=5);self.fail("fixture startup ended: "+err[-300:])
        ready=json.loads(line)
        if ready["ready"]:
            origin=ready["origin"];server=SimpleNamespace(origin=origin,server_port=int(origin.rsplit(":",1)[1]))
            return proc,ready,Browser(server,self.ca)
        proc.wait(timeout=8)
        return proc,ready,None

    @staticmethod
    def stop(proc):
        if proc.poll() is None:
            try:
                proc.stdin.write("STOP\n");proc.stdin.flush();proc.wait(timeout=8)
            except (BrokenPipeError,subprocess.TimeoutExpired):
                proc.terminate();proc.wait(timeout=5)
        for pipe in (proc.stdin,proc.stdout,proc.stderr):
            if pipe and not pipe.closed:pipe.close()

    def login(self,b):
        self.assertEqual(b.post("login",{"device_name":"synthetic-245","password":PW})[0],200)

    def post(self,b,path,data,status=200):
        code,body=b.post(path,data);self.assertEqual(code,status,body);return body

    def get(self,b,path):
        with closing(HTTPSConnection("127.0.0.1",b.server.server_port,context=b.ssl,timeout=5)) as c:
            c.request("GET",path,headers=b.headers)
            r=c.getresponse();raw=r.read()
            return r.status,json.loads(raw) if r.getheader("Content-Type","").startswith("application/json") else raw

    def store(self):
        w=ComponentExternalWitness(self.witness,self.pair)
        return WitnessBoundStore(self.data,self.floor,pair=self.pair,node="pc",witness=w)

    def peer(self):
        return ComponentStore(self.bdata,self.bfloor,pair=self.pair,node="cloud")

    def test_two_real_processes_existing_state_admin_delete_and_restart(self):
        p1,r1,b=self.start();self.assertTrue(r1["ready"]);self.login(b)
        self.assertIn("银纹探针",str(self.get(b,"/api/state")[1]))
        self.assertEqual(self.get(b,"/admin")[0],200)
        agenda=uid()
        self.post(b,"agenda",{"op_id":agenda,"date":"2027-01-05","title":"重启合成日程"})
        new=uid()
        turn=self.post(b,"current76/new",{"op_id":new,"text":"重启前保留合成消息","confirm_current_text":True})["turn"]
        self.assertEqual(self.post(b,"current76/show",{"turn":turn})["status"],"done")
        self.post(b,"admin/unlock",{"password":PW})
        rev=self.get(b,"/api/state")[1]["revision"]
        self.post(b,"admin/memory/turn/delete",{"revision":rev,"origin":"pc","op_id":self.seed.operation,
                                               "withdraw_op":uid(),"confirm":"delete"})
        # Verify a different process cannot start the same writer.
        blocked,why,_=self.start();self.assertFalse(why["ready"])
        self.assertEqual(why["code"],"component_host_in_use");self.stop(blocked)
        self.stop(p1)
        p2,r2,c=self.start();self.assertTrue(r2["ready"]);self.assertNotEqual(r1["pid"],r2["pid"])
        self.login(c);state=self.get(c,"/api/state")[1]
        self.assertIn("重启前保留合成消息",str(state))
        self.assertNotIn("银纹探针",str(state))
        self.assertEqual(state["agenda"][0]["id"],agenda)
        # Previous process receipt is RAM scoped and cannot be resurrected.
        self.assertNotEqual(c.post("current76/show",{"turn":turn})[0],200)
        self.stop(p2)
        with closing(sqlite3.connect(self.witness)) as w:
            self.assertIn(("pc","user",self.seed.operation),w.execute("SELECT node,kind,op FROM dead").fetchall())
            self.assertEqual(w.execute("SELECT count(*) FROM intent").fetchone()[0],0)

    def test_older_business_and_local_floor_refused_by_independent_witness(self):
        old_data=self.root/"old-main";old_floor=self.root/"old-floor"
        copyfile(self.data,old_data);copyfile(self.floor,old_floor)
        p,r,b=self.start();self.assertTrue(r["ready"]);self.login(b);self.post(b,"admin/unlock",{"password":PW})
        self.post(b,"admin/memory/turn/delete",{"revision":self.get(b,"/api/state")[1]["revision"],
                    "origin":"pc","op_id":self.seed.operation,"withdraw_op":uid(),"confirm":"delete"})
        self.stop(p)
        copyfile(old_data,self.data);copyfile(old_floor,self.floor)
        p,r,_=self.start();self.assertFalse(r["ready"])
        self.assertEqual(r["code"],"external_witness_rollback");self.stop(p)

    def test_inspection_missing_witness_or_ready_marker_no_auto_recreate(self):
        before={p:p.read_bytes() for p in (self.data,self.floor,self.index)}
        inspect=self.state/"INSPECTION_ONLY";inspect.write_text("synthetic inspection")
        p,r,_=self.start();self.assertEqual(r["code"],"component_inspection_only");self.stop(p);inspect.unlink()
        saved=self.third/"witness-hidden";self.witness.rename(saved)
        p,r,_=self.start();self.assertEqual(r["code"],"component_file_missing");self.stop(p);saved.rename(self.witness)
        saved_marker=self.state/"marker-hidden";self.marker.rename(saved_marker)
        p,r,_=self.start();self.assertEqual(r["code"],"component_file_missing");self.stop(p);saved_marker.rename(self.marker)
        for path,original in before.items():self.assertEqual(path.read_bytes(),original)
        self.assertFalse((self.state/"component-host.lock").exists())

    def test_old_schema_refused_unchanged(self):
        saved=self.root/"native-saved";self.data.rename(saved)
        with closing(sqlite3.connect(self.data)) as db,db:
            db.execute("PRAGMA application_id=0x414D4632");db.execute("PRAGMA user_version=4")
            db.execute("CREATE TABLE unrelated(v)")
        private(self.data);old=self.data.read_bytes()
        proc,res,_=self.start();self.assertEqual(res["code"],"component_schema_refused");self.stop(proc)
        self.assertEqual(self.data.read_bytes(),old)

    def test_sync_null_and_withdraw_intents_advance_or_block(self):
        # Complete an authenticated remote typed-erasure subset before its
        # explicit withdrawal event reaches this node.
        peer=self.peer();s=self.store()
        try:
            u,a=peer.append_turn(uid(),"来自另一节点的合成证据","はい。｜明白。",context=peer.freeze([],mode="normal"),mode="normal")
            s.ingest(peer.export(mode="normal"),authenticated_peer="cloud",mode="normal")
            peer.withdraw(uid(),"turn",u.operation,mode="normal")
            erased=peer.export(mode="normal")
            s.ingest(erased[:2],authenticated_peer="cloud",mode="normal")
            self.assertFalse(s.ingress_pending.exists())
            self.assertEqual(s.status(u,mode="normal"),"invalid")
            s.ingest(erased[2:],authenticated_peer="cloud",mode="normal")
            self.assertFalse(s.ingress_pending.exists())
            # Fixture simulates a crash precisely after durable remote intent
            # but before native mutation, no actual user data or power operation.
            peer.withdraw(uid(),"turn",self.seed.operation,mode="normal")
            s._ingress_intent(peer.export(s.stats(mode="normal")["received"],mode="normal"))
            self.assertTrue(s.ingress_pending.exists())
            with self.assertRaisesRegex(ValueError,"external_ingress_pending"):
                s.read(self.seed,mode="normal")
        finally:s.close();peer.close()
        proc,r,_=self.start();self.assertEqual(r["code"],"external_ingress_pending");self.stop(proc)

    def test_unfinished_local_intent_blocks_before_listening(self):
        s=self.store()
        try:s.external_witness.reserve_withdrawal(s,uid(),"turn",self.seed.operation)
        finally:s.close()
        p,r,_=self.start();self.assertEqual(r["code"],"external_withdrawal_pending");self.stop(p)

    def test_online_missing_witness_blocks_data_and_nested_withdrawals(self):
        p,r,b=self.start();self.assertTrue(r["ready"]);self.login(b)
        self.post(b,"admin/unlock",{"password":PW})
        extra=uid()
        self.post(b,"agenda",{"op_id":extra,"date":"2027-01-10","title":"将要撤回的试验"})
        self.post(b,"delete",{"id":extra,"op_id":uid()})
        turn=self.post(b,"current76/new",{"op_id":uid(),"text":"我一直喜欢拼图。","confirm_current_text":True})
        pending=self.post(b,"admin/memory/proposals",{"action":"list","state":"pending"})
        self.assertTrue(pending)
        self.post(b,"admin/memory/proposals",{"action":"review","item_id":pending[0]["id"],"decision":"approve"})
        approved=self.post(b,"admin/memory/proposals",{"action":"list","state":"approved"})
        self.assertTrue(approved)
        grant_op=approved[0]["id"].split("|")[1]
        self.post(b,"admin/memory/proposals",{"action":"revoke","item_id":approved[0]["id"]})
        self.assertFalse(self.post(b,"admin/memory/proposals",{"action":"list","state":"approved"}))
        saved=self.third/"temporarily-missing";self.witness.rename(saved)
        try:
            self.assertEqual(self.get(b,"/api/state")[0],409)
            self.post(b,"agenda",{"op_id":uid(),"date":"2027-01-15","title":"不可写入的试验"},409)
        finally:saved.rename(self.witness)
        self.assertEqual(self.get(b,"/api/state")[0],200)
        self.assertFalse(self.get(b,"/api/state")[1]["agenda"])
        self.stop(p)
        with closing(sqlite3.connect(self.witness)) as w:
            dead=w.execute("SELECT node,kind,op FROM dead").fetchall()
            self.assertIn(("pc","agenda_subject",extra),dead)
            self.assertIn(("pc","claim",grant_op),dead)
            self.assertEqual(w.execute("SELECT count(*) FROM intent").fetchone()[0],0)
