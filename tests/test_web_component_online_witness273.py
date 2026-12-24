"""Third-domain protocol fixture retained independently of user-selected two-domain profile."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from threading import Thread
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4
from copy import deepcopy
from shutil import copyfile
import os,subprocess
from amadeus import web_component_online_witness as w,web_component_formal_activation as a
from amadeus.web_memory_component_store import ComponentStore
from amadeus.p9_pilot import certificate_id
from research.clients.web_tls_fixture import make_test_pair
from tests import test_web_component_formal_activation270 as f

def uid():return str(uuid4())
def cp(a,b):
    copyfile(a,b)
    if os.name=="posix":b.chmod(0o600)
class Third273(TestCase):
    @classmethod
    def setUpClass(cls):
        # Reuse complete synthetic cold pair and Ed25519 chain; no real endpoint.
        F=cls.F=f.Formal270;F.setUpClass();cls.addClassCleanup(F.doClassCleanups)
        cls.certs=Path(cls.enterClassContext(TemporaryDirectory(prefix="third273-certs-"))).resolve();cls.lane={}
        for n in a.NODES:
            d=cls.certs/n;d.mkdir();cls.lane[n]=make_test_pair(d,openssl=str(F.exe))
    def setUp(self):
        self.root=Path(self.enterContext(TemporaryDirectory(prefix="third273-"))).resolve();(self.root/w.MARKER).write_bytes(b"isolated synthetic witness only\n")
        F=self.F;self.now=F.now;self.cfg={};lanes={}
        for n,pair in self.lane.items():
            d=self.root/n;d.mkdir()
            copied={}
            for cfg in pair:
                for k in ("cert","ca","key"):
                    p=cfg[k]
                    if p not in copied:copied[p]=d/p.name;cp(p,copied[p])
            self.cfg[n]=tuple({k:copied[v] if k in ("cert","ca","key") else v for k,v in cfg.items()} for cfg in pair)
            server,client=self.cfg[n];lanes[n]={"ca_pin":certificate_id(server["ca"]),"server_pin":certificate_id(server["cert"]),"client_pin":certificate_id(client["cert"])}
        marks={n:{k:F.targets[n][k] for k in ("head","received","revision","stamp")} for n in a.NODES}
        body={"format":w.FORMAT,"purpose":"synthetic-only","enrollment":F.eh,"pair":F.pair,"epoch":F.spec["epoch"],
              "approval":uid(),"marks":marks,"initial_targets":[],"lanes":lanes,"owner_explicit":True}
        bootstrap={"payload":body,"signature":self.signer("owner")(w._message("bootstrap",body))}
        self.boot=w.Bootstrap(F.anchor,F.enrollment,bootstrap,F.crypto,self.now)
        ld=self.root/"ledger";fd=self.root/"independent-floor";ld.mkdir(mode=0o700);fd.mkdir(mode=0o700)
        self.ledger=w.WitnessLedger.initialize_fixture(ld/"w.db",fd/"w.db",bootstrap=self.boot,signer=self.signer("witness"),synthetic_root=self.root,clock=lambda:self.now)
        self.servers={};self.clients={}
        for n in a.NODES:
            server=w.fixture_listener(self.ledger,node=n,config=self.cfg[n][0]);t=Thread(target=server.serve_forever,kwargs={"poll_interval":.02},daemon=True);t.start()
            self.servers[n]=(server,t)
            self.clients[n]=w.WitnessClient(self.boot,node=n,config=self.cfg[n][1],port=server.server_port,signer=self.signer(n),synthetic_root=self.root,clock=lambda:self.now)
        self.addCleanup(self.stop)
        self.prep=deepcopy({k:v for k,v in F.record.items() if k not in ("challenge","commit")});del self.prep["nodes"]["final"]
    def stop(self):
        for s,t in self.servers.values():s.shutdown();t.join(2);s.server_close()
        self.servers.clear()
    def signer(self,role):
        def sign(raw):
            with TemporaryDirectory(dir=self.root) as d:
                d=Path(d);msg=d/"msg";sig=d/"sig";msg.write_bytes(raw)
                subprocess.run([str(self.F.exe),"pkeyutl","-sign","-inkey",str(self.F.keys[role]),"-rawin","-in",str(msg),"-out",str(sig)],
                    cwd=d,timeout=10,check=True,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,
                    creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
                return sig.read_bytes().hex()
        return sign
    def call(self,node,action,body,minimum=0,request=None):
        cl=self.clients[node];return cl.call(cl.request(action,body,request_id=request),minimum_sequence=minimum)
    def commit(self):
        r=self.call("pc","f3_reserve",{"preparation":self.prep});challenge=r["result"]["challenge"]
        second=self.call("cloud","f3_reserve",{"preparation":self.prep});self.assertTrue(second["result"]["idempotent"]);self.assertEqual(second["result"]["challenge"],challenge)
        nonce=challenge["payload"]["body"]["nonce"];previous=a.digest(challenge);final={}
        for n in a.NODES:
            p=deepcopy(self.F.record["nodes"]["final"][n]["payload"]);p["previous"]=previous;p["body"]["at_ms"]=self.now;p["body"]["nonce"]=nonce
            env={"payload":p,"signature":self.signer(n)(a.message("proof","synthetic-only",p))}
            final[n]=env;previous=a.digest(env)
        out=self.call("cloud","f3_commit",{"preparation":self.prep,"final":final,"verifier_nonce":uid()})
        self.assertEqual(out["state"]["phase"],"committed")
        complete={**self.prep,"nodes":{**self.prep["nodes"],"final":final},"challenge":challenge,"commit":out["result"]["commit"]}
        self.assertEqual(a.digest(complete),out["result"]["record_sha"])
        return out["result"]["record_sha"],out["state"]["sequence"],challenge
    def consume(self,n,sha,seq):
        return self.call(n,"f3_consume",{"record_sha":sha,"commit_sequence":seq,"mark":self.boot.envelope["payload"]["marks"][n]})
    def test_atomic_f3_once_concurrent_mtls_withdrawal_and_old_floor(self):
        sha,seq,_=self.commit();self.assertEqual(seq,2)
        def attempt(i):
            try:return self.consume("pc",sha,seq)["result"]["fixture_admission_consumed"]
            except ValueError as e:self.assertEqual(str(e),"witness_f3_already_consumed");return False
        with ThreadPoolExecutor(max_workers=2) as pool:res=list(pool.map(attempt,range(2)))
        self.assertEqual(sorted(res),[False,True]);out=self.consume("cloud",sha,seq)
        self.assertTrue(out["result"]["both_consumed"]);self.assertFalse(out["production_allowed"]);self.assertIsNone(out["state"]["startup_token"])
        with self.assertRaisesRegex(ValueError,"witness_f3_already_consumed"):self.consume("pc",sha,seq)
        # Local real synthetic native write after both fixture claims, only a
        # digest proves the withdrawal to the online witness, never the body.
        states={}
        for n in a.NODES:
            d=self.root/(n+"-native");d.mkdir(mode=0o700);p=d/"native.db";floor=d/"floor.db"
            cp(self.F.target/n/"native.db",p);cp(self.F.root/"floors"/n/"native.floor",floor)
            s=ComponentStore(p,floor,pair=self.F.pair,node=n);self.addCleanup(s.close);states[n]=s
        s=states["pc"];op=s.references("user",mode="normal")[1][0].operation;ev=uid()
        targets=sorted(w.target_digest(self.F.pair,self.F.spec["epoch"],kind,op) for kind in ("user","assistant"))
        event=w.event_digest(self.F.pair,self.F.spec["epoch"],ev)
        st=self.call("pc","status",{})["state"];r=self.call("pc","withdraw_reserve",{"event":event,"targets":targets,"mark":st["marks"]["pc"],"ack":st["ack"]})
        self.assertTrue(r["state"]["pending"])
        cst=self.call("cloud","status",{})["state"]
        with self.assertRaisesRegex(ValueError,"witness_read_unproven"):
            self.call("cloud","attest",{"mark":cst["marks"]["cloud"],"ack":cst["ack"]})
        s.withdraw(ev,"turn",op,mode="normal");mark={k:s.stats(mode="normal")[k] for k in ("head","received","revision","stamp")}
        r=self.call("pc","withdraw_complete",{"event":event,"targets":targets,"mark":mark});self.assertTrue(r["state"]["read_ok"])
        old=self.call("cloud","status",{})["state"];self.assertFalse(old["read_ok"])
        with self.assertRaisesRegex(ValueError,"witness_node_rollback"):
            self.call("pc","observe",{"mark":st["marks"]["pc"],"ack":st["ack"]})
        # Prove remote native erasure then acknowledge exactly the witnessed
        # cumulative digest. The witness never sees the native events.
        t=states["cloud"];t.ingest(s.export(t.stats(mode="normal")["received"],mode="normal"),authenticated_peer="pc",mode="normal")
        batch=self.call("cloud","revocations",{"after":0,"limit":64})["result"]["revocations"]
        self.assertEqual([x[1] for x in batch],targets)
        ack={"index":batch[-1][0],"chain":batch[-1][2]};cm={k:t.stats(mode="normal")[k] for k in ("head","received","revision","stamp")}
        self.assertTrue(self.call("cloud","observe",{"mark":cm,"ack":ack})["state"]["read_ok"])
        self.assertTrue(self.call("cloud","attest",{"mark":cm,"ack":ack})["result"]["fixture_read_attested"])
        with self.assertRaisesRegex(ValueError,"witness_real_third_domain_unavailable"):w.require_real_third_domain()
    def test_witness_main_only_rollback_and_offline_no_reuse(self):
        archive=self.root/"old.db";cp(self.ledger.path,archive)
        r=self.call("pc","f3_reserve",{"preparation":self.prep});self.assertEqual(r["state"]["sequence"],1)
        cp(archive,self.ledger.path)
        with self.assertRaisesRegex(ValueError,"witness_floor_mismatch"):self.call("pc","status",{},minimum=1)
        self.stop()
        with self.assertRaises(OSError):self.call("pc","status",{},minimum=1)
