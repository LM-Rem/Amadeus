"""Two independent persistent child processes + real pinned loopback TLS.
All directories, certificates, plans and data are synthetic and isolated.
"""
from contextlib import closing
from dataclasses import replace
from http.client import HTTPSConnection
from pathlib import Path
from queue import Empty,Queue
from tempfile import TemporaryDirectory
from threading import Thread
from types import SimpleNamespace
from unittest import TestCase
from uuid import uuid4
from shutil import copyfile
import json,os,sqlite3,subprocess,sys,time

from amadeus.web_component_external_witness import ComponentExternalWitness
from amadeus.web_component_persistent_host import NodeSpec,FORMAT,MARKER
from amadeus.web_component_synced_host import SyncSpec,FixtureApproval,prepare_fixture,synced_fixture_host
from amadeus.web_component_transport import PeerReceipt
from amadeus.web_memory_component_store import ComponentStore
from amadeus.web_memory_component_index import ComponentMemoryIndex
from amadeus.p9_pilot import certificate_id
from research.clients.web_tls_fixture import make_test_pair
from research.clients.web_amf2_runtime213 import Browser

PW="fixture-sync-host-260-only"
def uid():return str(uuid4())

def private(p):
    if os.name=="posix":p.chmod(0o600)


class SyncHost(TestCase):
    @classmethod
    def setUpClass(cls):
        root=Path(cls.enterClassContext(TemporaryDirectory(prefix="amadeus-260-tls-"))).resolve()
        browser=root/"browser";peer=root/"peer";browser.mkdir();peer.mkdir()
        cls.browser_cfg,_=make_test_pair(browser);cloud,pc=make_test_pair(peer)
        cls.tls={"cloud":cloud,"pc":pc}
        for cfg in (cls.browser_cfg,cloud,pc):private(cfg["key"])

    def setUp(self):
        self.root=Path(self.enterContext(TemporaryDirectory(prefix="amadeus-260-test-"))).resolve()
        self.pair=uid();self.nodes={};self.receipts={}
        w=self.root/"witness";w.mkdir(mode=0o700);self.witness=w/"external.db"
        stores=[]
        try:
            for role in ("cloud","pc"):
                state,floor,receipt=[self.root/(role+"-"+part) for part in ("state","floor","receipt")]
                for d in (state,floor,receipt):d.mkdir(mode=0o700)
                (state/"admin").mkdir(mode=0o700)
                floor=floor/"native.floor";receipt=receipt/"peer.db"
                s=ComponentStore.initialize(state/"native.db",floor,pair=self.pair,node=role);stores.append(s)
                idx=ComponentMemoryIndex.initialize(state/"search.db",s);idx.close();PeerReceipt.initialize(receipt,s)
                marker=state/MARKER;marker.write_text(json.dumps({"format":FORMAT,"pair":self.pair,"node":role,"purpose":"synthetic-fixture"}),encoding="utf8")
                for f in (state/"native.db",state/"search.db",floor,receipt,marker):private(f)
                self.nodes[role]=NodeSpec(state,floor,self.witness,self.browser_cfg["cert"],self.browser_cfg["key"],self.pair,role)
                self.receipts[role]=receipt
            ComponentExternalWitness.initialize(self.witness,stores);private(self.witness)
        finally:
            for s in stores:s.close()
    def spec(self,role,port=0,*,poll=None,pin=None):
        cfg=self.tls[role]
        return SyncSpec(self.pair,role,"pc" if role=="cloud" else "cloud",self.receipts[role],cfg["ca"],cfg["cert"],cfg["key"],
                        certificate_id(cfg["cert"]),pin or cfg["peer_sha256"],port,poll_seconds=poll)
    def line(self,proc,timeout=25):
        q=Queue();t=Thread(target=lambda:q.put(proc.stdout.readline()),daemon=True);t.start()
        try:line=q.get(timeout=timeout)
        except Empty:self.stop(proc);self.fail("child did not send fixture receipt")
        if not line:self.fail("child exited without fixture receipt")
        return json.loads(line)
    def start(self,role,port=0,*,poll=None,pin=None,expected=None):
        node=self.nodes[role];sync=self.spec(role,port,poll=poll,pin=pin)
        digest=expected or prepare_fixture(node,sync,synthetic_fixture=True).digest
        args=[sys.executable,"-B","-X","utf8","-m","research.clients.web_component_synced260","--fixture-only",
              "--state",str(node.state),"--floor",str(node.floor),"--witness",str(node.witness),
              "--browser-cert",str(node.cert),"--browser-key",str(node.key),"--pair",node.pair,
              "--node",node.node,"--peer",sync.peer,"--receipt",str(sync.receipt),"--ca",str(sync.ca),
              "--sync-cert",str(sync.cert),"--sync-key",str(sync.key),"--own-pin",sync.local_sha256,
              "--peer-pin",sync.peer_sha256,"--plan-digest",digest,"--sync-port",str(port)]
        if poll is not None:args+=["--poll-seconds",str(poll)]
        proc=subprocess.Popen(args,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,encoding="utf8",
            cwd=str(Path(__file__).resolve().parents[1]))
        self.addCleanup(self.stop,proc);proc.stdin.write(PW+"\n");proc.stdin.flush()
        ready=self.line(proc)
        if not ready["ready"]:
            proc.wait(timeout=8);return proc,ready,None
        server=SimpleNamespace(origin=ready["origin"],server_port=int(ready["origin"].rsplit(":",1)[1]))
        b=Browser(server,self.browser_cfg["ca"])
        self.assertEqual(b.post("login",{"password":PW,"device_name":"synthetic-"+role})[0],200)
        return proc,ready,b
    @staticmethod
    def stop(proc):
        if proc.poll() is None:
            try:proc.stdin.write("STOP\n");proc.stdin.flush();proc.wait(timeout=10)
            except (BrokenPipeError,subprocess.TimeoutExpired):
                proc.terminate();proc.wait(timeout=5)
        for handle in (proc.stdin,proc.stdout,proc.stderr):
            if handle and not handle.closed:handle.close()
    def command(self,proc,command):
        proc.stdin.write(command+"\n");proc.stdin.flush();return self.line(proc)
    def status(self,proc):
        x=self.command(proc,"STATUS");self.assertTrue(x["ok"],x);return x["status"]
    def sync(self,proc):
        x=self.command(proc,"SYNC");self.assertTrue(x["ok"],x);self.assertTrue(x["status"]["settled"],x)
        return x["status"]
    def state(self,b):
        with closing(HTTPSConnection("127.0.0.1",b.server.server_port,context=b.ssl,timeout=5)) as c:
            c.request("GET","/api/state",headers=b.headers);r=c.getresponse();out=json.loads(r.read())
            return r.status,out
    def post(self,b,path,data):
        code,out=b.post(path,data);self.assertEqual(code,200,out);return out
    def chat(self,b,text,private=False):
        return self.post(b,"live/private/new" if private else "current76/new",{"op_id":uid(),"text":text,"confirm_current_text":True})["turn"]

    def test_two_processes_same_store_offline_local_edits_restart_receipts_and_withdrawal(self):
        cloud,c,bc=self.start("cloud")
        self.assertTrue(c["ready"],c)
        pc,p,bp=self.start("pc",c["syncPort"])
        self.assertTrue(p["ready"],p);self.assertNotEqual(c["pid"],p["pid"])
        agenda=uid();self.post(bp,"agenda",{"op_id":agenda,"title":"跨端合成观星","date":"2027-10-01"})
        self.chat(bp,"电脑普通原话")
        self.post(bp,"live/private/mode",{"enabled":True});self.chat(bp,"私密不应复制",private=True)
        self.post(bp,"live/private/mode",{"enabled":False})
        first=self.sync(pc)
        state=self.state(bc)[1];self.assertIn("电脑普通原话",str(state));self.assertNotIn("私密不应复制",str(state))
        self.assertEqual(state["agenda"][0]["date"],"2027-10-01")
        self.assertTrue(self.command(pc,"PAUSE")["status"]["paused"])
        self.post(bc,"agenda",{"id":agenda,"op_id":uid(),"title":"跨端合成观星","date":"2027-10-03"})
        recalled=self.chat(bc,"回忆：跨端合成观星")
        self.assertIn("2027-10-03",str(self.post(bc,"current76/show",{"turn":recalled})))
        self.chat(bp,"暂停期间的电脑记录")
        self.assertEqual(self.state(bp)[1]["agenda"][0]["date"],"2027-10-01")
        self.assertFalse(self.command(pc,"SYNC")["ok"])
        self.command(pc,"RESUME")
        once=self.command(pc,"ONCE");self.assertTrue(once["ok"],once)
        self.assertTrue(once["status"]["local_watermarks_equal"])
        self.assertFalse(once["status"]["settled"])
        self.assertFalse(self.status(cloud)["settled"])
        second=self.sync(pc);self.assertTrue(self.status(cloud)["settled"])
        self.assertGreater(second["peer_ack"],first["peer_ack"])
        self.assertEqual(self.state(bp)[1]["agenda"][0]["date"],"2027-10-03")
        self.assertIn("暂停期间的电脑记录",str(self.state(bc)[1]))
        # Actual loopback endpoint goes away: the same PC ordinary store remains usable.
        old_port=c["syncPort"];self.stop(cloud)
        offline=self.command(pc,"SYNC");self.assertEqual(offline["code"],"sync_offline")
        self.chat(bp,"真实断开后本机保存")
        self.assertIn("真实断开后本机保存",str(self.state(bp)[1]))
        saved=self.status(pc);self.assertFalse(saved["settled"])
        cloud2,c2,bc2=self.start("cloud")
        self.assertTrue(c2["ready"],c2)
        # New explicit loopback port approval on restart; no implicit peer re-targeting.
        self.stop(pc);pc2,p2,bp2=self.start("pc",c2["syncPort"])
        self.assertTrue(p2["ready"],p2)
        self.assertGreaterEqual(p2["status"]["head"],saved["head"])
        self.assertEqual(p2["status"]["peer_ack"],saved["peer_ack"])
        self.assertEqual(bp2.post("current76/show",{"turn":recalled})[0],404)
        last=self.sync(pc2);self.assertIn("真实断开后本机保存",str(self.state(bc2)[1]))
        self.assertGreaterEqual(last["peer_ack"],second["peer_ack"])
        self.post(bc2,"delete",{"id":agenda,"op_id":uid()});after=self.sync(pc2)
        for browser in (bp2,bc2):
            data=self.state(browser)[1]
            self.assertEqual(data["agenda"],[])
            self.assertIn("回忆：跨端合成观星",str(data))
            self.assertNotIn("2027-10-03",str(data))
            self.assertNotIn("私密不应复制",str(data))
        self.assertTrue(self.status(cloud2)["settled"])
        # Both stores and their independent receipt files actually reopen again.
        self.stop(pc2);self.stop(cloud2)
        cloud3,c3,bc3=self.start("cloud");pc3,p3,bp3=self.start("pc",c3["syncPort"])
        self.assertEqual(p3["status"]["peer_ack"],after["peer_ack"])
        self.assertTrue(self.sync(pc3)["settled"])
        self.assertEqual(self.state(bp3)[1]["agenda"],[]);self.assertEqual(self.state(bc3)[1]["agenda"],[])

    def test_wrong_pin_blocks_retry_without_sending_and_local_state_still_usable(self):
        cloud,c,bc=self.start("cloud")
        pc,p,bp=self.start("pc",c["syncPort"],pin="f"*64)
        self.chat(bp,"错误指纹不得送入其他节点")
        self.assertEqual(self.command(pc,"SYNC")["code"],"sync_tls_denied")
        self.assertEqual(self.command(pc,"SYNC")["code"],"sync_operator_recheck_required")
        self.assertEqual(self.status(pc)["state"],"blocked")
        self.command(pc,"PAUSE")
        self.assertEqual(self.command(pc,"RESUME")["code"],"sync_operator_recheck_required")
        self.assertEqual(self.status(pc)["state"],"blocked")
        self.assertNotIn("错误指纹不得送入其他节点",str(self.state(bc)[1]))
        self.assertIn("错误指纹不得送入其他节点",str(self.state(bp)[1]))

    def test_plan_is_readonly_and_stale_or_real_permission_rejected(self):
        node=self.nodes["pc"];sync=self.spec("pc",44444)
        paths=(node.state/"native.db",node.floor,self.witness,self.receipts["pc"])
        before=[x.read_bytes() for x in paths]
        plan=prepare_fixture(node,sync,synthetic_fixture=True)
        self.assertEqual(before,[x.read_bytes() for x in paths]);self.assertFalse(plan.report()["production_allowed"])
        with self.assertRaisesRegex(ValueError,"synthetic_sync_only"):prepare_fixture(node,sync)
        with self.assertRaises(ValueError):prepare_fixture(node,replace(sync,peer="pc"),synthetic_fixture=True)
        with self.assertRaises(ValueError):prepare_fixture(node,replace(sync,host="0.0.0.0"),synthetic_fixture=True)
        with self.assertRaises(ValueError):
            with synced_fixture_host(node,sync,PW,plan=plan,approval=FixtureApproval(plan.digest),synthetic_fixture=False):pass
        # Move ordinary revision after snapshot. The witness has not advanced yet;
        # a stale plan cannot become a new startup permission.
        local=ComponentStore(node.state/"native.db",node.floor,pair=self.pair,node="pc")
        try:local.append_agenda(uid(),uid(),json.dumps({"title":"合成变化","date":"2027-02-01"}),mode="normal")
        finally:local.close()
        with self.assertRaisesRegex(ValueError,"sync_start_plan_stale"):
            with synced_fixture_host(node,sync,PW,plan=plan,approval=FixtureApproval(plan.digest),synthetic_fixture=True):pass

    def test_missing_live_receipt_refuses_daily_and_old_local_backup_below_ack_rejected(self):
        # Copy the initial native files (only our synthetic paths).
        node=self.nodes["pc"];old=self.root/"old";old.mkdir()
        copyfile(node.state/"native.db",old/"native.db");copyfile(node.floor,old/"native.floor")
        cloud,c,bc=self.start("cloud");pc,p,bp=self.start("pc",c["syncPort"])
        self.chat(bp,"已有远端确认");after=self.sync(pc);self.assertGreater(after["peer_ack"],0)
        # Missing/replaced receipt on a running host is not merely a connectivity outage.
        saved=self.root/"saved-receipt";self.receipts["pc"].rename(saved)
        try:
            self.assertEqual(self.state(bp)[0],409)
            self.assertEqual(bp.post("current76/new",{"op_id":uid(),"text":"回执丢失不能写","confirm_current_text":True})[0],409)
        finally:saved.rename(self.receipts["pc"])
        self.stop(pc)
        copyfile(old/"native.db",node.state/"native.db");copyfile(old/"native.floor",node.floor)
        with self.assertRaisesRegex(ValueError,"sync_receipt_local_rollback|sync_external_witness_rollback"):
            prepare_fixture(node,self.spec("pc",c["syncPort"]),synthetic_fixture=True)

    def test_explicit_automatic_poll_only_when_enabled(self):
        cloud,c,bc=self.start("cloud");pc,p,bp=self.start("pc",c["syncPort"],poll=.5)
        self.assertTrue(p["ready"],p)
        self.chat(bp,"定时同步合成原话")
        for _ in range(60):
            if "定时同步合成原话" in str(self.state(bc)[1]):break
            time.sleep(.15)
        else:self.fail("trusted poll not synchronized")
        self.command(pc,"PAUSE")
        self.chat(bp,"人工暂停保留本地")
        time.sleep(.7);self.assertNotIn("人工暂停保留本地",str(self.state(bc)[1]))
        self.command(pc,"RESUME")
        for _ in range(60):
            if "人工暂停保留本地" in str(self.state(bc)[1]):break
            time.sleep(.15)
        else:self.fail("trusted poll did not resume")
