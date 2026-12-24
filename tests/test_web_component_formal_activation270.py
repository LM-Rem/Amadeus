"""Complete owned #252 cold fixture + ephemeral Ed25519 signers; no real services."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from uuid import uuid4
from datetime import datetime
from hashlib import sha256
from shutil import copyfile
from copy import deepcopy
from threading import Thread
import base64,json,os,subprocess,zipfile
from amadeus import web_component_formal_activation as a
from amadeus.web_component_offline_migration import FORMAT,MARKER,SELECTION,Selection,convert,_verified
from amadeus.web_memory_preflight import inspect_local,TZ
from amadeus.web_memory_component_store import ComponentStore
from amadeus.web_component_external_witness import ComponentExternalWitness
from amadeus.web_component_transport import ComponentLink,PeerReceipt
from amadeus.p9_pilot import certificate_id
from amadeus.qq_channel import QQInbox
from amadeus.qq_core import QQConversation
from amadeus.qq_proactive import QQProactiveOutbox,Policy
from amadeus.qq_cloud_budget import DailyQQCloudBudget
from research.clients.web_amf2_migration145 import create_fixture
from research.clients.web_tls_fixture import _openssl_bin,make_test_pair

def uid():return str(uuid4())
def h(p):return sha256(p.read_bytes()).hexdigest()
def hx(t):return sha256(t.encode("utf8")).hexdigest()
def put(p,o):
    p.write_text(json.dumps(o,ensure_ascii=False),encoding="utf8")
    if os.name=="posix":p.chmod(0o600)
def cp(p,q):
    copyfile(p,q)
    if os.name=="posix":q.chmod(0o600)
class Formal270(TestCase):
    @classmethod
    def setUpClass(cls):
        r=cls.root=Path(cls.enterClassContext(TemporaryDirectory(prefix="s5-formal-fixture270-"))).resolve()
        cls.exe=Path(_openssl_bin()).resolve()
        cls.crypto=a.OpenSSLVerifier(cls.exe,h(cls.exe))
        keys=r/"keys";keys.mkdir(mode=0o700)
        cls.keys={};cls.public={}
        for role in ("root",*a.ROLES):
            private=keys/(role+".pem");public=keys/(role+".der")
            cls.command("genpkey","-algorithm","ED25519","-out",str(private))
            cls.command("pkey","-in",str(private),"-pubout","-outform","DER","-out",str(public))
            cls.keys[role]=private;cls.public[role]=base64.b64encode(public.read_bytes()).decode("ascii")
        f=cls.f=create_fixture(r/"owned")
        cls.addClassCleanup(f.stop)
        old_selected=uid();f.pc.state("chat",{"op_id":old_selected,"text":"synthetic formal selected270"})
        f.cloud.state("chat",{"op_id":uid(),"text":"synthetic old history only270"})
        f.cloud.state("agenda",{"op_id":uid(),"title":"synthetic agenda270","date":"2030-01-30"})
        f.settle();f.stop()
        cls.day=datetime(2030,1,1,12,tzinfo=TZ);cls.now=int(cls.day.timestamp()*1000)
        q=r/"old-qq";q.mkdir(mode=0o700);owner="fixture-owner270"
        QQInbox.initialize(q/"qq_inbox.sqlite3",owner);QQConversation.initialize(q/"qq_dialogue.sqlite3",owner_id=owner)
        QQProactiveOutbox(q/"qq_proactive.sqlite3",owner,clock=cls.day.timestamp,policy=Policy(daily_cap=16,quiet_start=None,quiet_end=None,cooldown_seconds=0))
        DailyQQCloudBudget.initialize(q/"qq_cloud_daily.sqlite3",owner,"qwen-flash","llm-fixture270",16)
        b=DailyQQCloudBudget(q/"qq_cloud_daily.sqlite3",owner,cls.day.timestamp)
        b.debit("old-used","qwen-flash","llm-fixture270.cn-beijing.maas.aliyuncs.com","/compatible-mode/v1/chat/completions")
        cls.q=q;qc=r/"cold-qq";qc.mkdir(mode=0o700)
        qfiles={}
        for kind,name in (("inbox","qq_inbox.sqlite3"),("dialogue","qq_dialogue.sqlite3"),("proactive","qq_proactive.sqlite3"),("daily_cloud","qq_cloud_daily.sqlite3")):
            cp(q/name,qc/name);qfiles[kind]={"original":h(q/name),"copy":h(qc/name)}
        cls.shadows={};cls.cold={};cls.water={};cold_approval=uid()
        for n in a.NODES:
            src=f.root/"legacy"/n;d=r/("cold-"+n);d.mkdir(mode=0o700);cls.shadows[n]=d
            files={}
            for kind,name in (("business",n+".db"),("sync",n+".db.sync.sqlite3")):
                cp(src/name,d/name);files[kind]={"original":h(src/name),"copy":h(d/name)}
            put(d/MARKER,{"format":FORMAT,"purpose":"operator-approved-cold-backup","approval":cold_approval,"node":n,
                          "identity":f.expected[n],"stopped":True,"files":{k:v["copy"] for k,v in files.items()}})
            report=inspect_local(src,n,qq_root=q if n=="cloud" else None,now=cls.day)
            p=report["pair"];w=p["watermarks"];cls.water[n]={**{k:w[k] for k in ("head","received","confirmed")},"events":p["events"]["total"],"held":p["events"]["held"],"unstable":p["events"]["unstable"]}
            qq=report.get("qq")
            if qq:
                cls.qq={"files":qfiles,"day":report["sampled_day"],"cloud_cap":qq["daily_cloud"]["cap"],"proactive_cap":16,
                   "cloud_used":qq["daily_cloud"]["used_today"],"proactive_attempted":qq["proactive"]["attempted_today"],
                   "owner_binding":hx("synthetic QQ owner binding"),"policy":hx("synthetic unchanged QQ policy"),
                   "states":{k:qq[k]["counts"] for k in a.QQ_STATES}}
            cls.cold[n]={"identity":f.expected[n],"approval":cold_approval,"watermark":cls.water[n],"files":files,"marker":h(d/MARKER),
                      "stopped":dict.fromkeys(a.STOPPED[n],True),"qq":cls.qq if n=="cloud" else None,
                      "private_copy":True,"ancillary_preserved":True}
        sel=Selection(cold_approval,(old_selected,));selection_file=r/"selection.json";put(selection_file,{"format":SELECTION,"approval":cold_approval,"readmitted_user_ops":[old_selected]})
        with _verified(cls.shadows["cloud"],cls.shadows["pc"],sel) as (_,events,dead,live,legacy,report):
            cls.eligible_count=len(legacy);cls.eligible_digest=a.digest(sorted(legacy))
        t=r/"candidate";floor=r/"floors"
        convert(cls.shadows["cloud"],cls.shadows["pc"],sel,target=t,floor=floor);cls.target=t
        m=json.loads((t/"inspection-manifest.json").read_text());pair=m["pair"];cls.pair=pair
        stores={n:ComponentStore(t/n/"native.db",floor/n/"native.floor",pair=pair,node=n) for n in a.NODES}
        cls.addClassCleanup(lambda:[s.close() for s in stores.values()])
        cert=r/"certs";cert.mkdir();c,p=make_test_pair(cert,openssl=str(cls.exe));tls={"cloud":c,"pc":p}
        links={n:ComponentLink(stores[n],PeerReceipt.initialize(r/(n+".receipt"),stores[n])) for n in a.NODES}
        # Actual pinned synthetic loopback exchange; converted databases
        # already contain exactly the same source data. No provider/outbound.
        with links["cloud"].listener(port=0,config=c) as server:
            tthread=Thread(target=server.serve_forever,kwargs={"poll_interval":.02},daemon=True);tthread.start()
            try:
                for _ in range(3):
                    z=links["pc"].sync_once(port=server.server_port,config=p)
                    assert z["settled"]
            finally:server.shutdown();tthread.join(2)
        cls.tls_pins={n:certificate_id(v["cert"]) for n,v in tls.items()};cls.ca_pin=certificate_id(c["ca"])
        witness_dir=r/"independent-fixture-witness";witness_dir.mkdir(mode=0o700)
        w=ComponentExternalWitness.initialize(witness_dir/"floor.db",tuple(stores.values()))
        cls.targets={};cls.receipts={}
        for n,s in stores.items():
            stat=s.stats(mode="normal");w.assess(s)
            cls.targets[n]={"pair":pair,"node":n,"head":stat["head"],"received":stat["received"],"revision":stat["revision"],
                       "stamp":stat["stamp"],"events":stat["events"],"manifest":m["target_manifest"],"user_count":1,
                       "user_digest":m["selected_digest"],"legacy_assistant_count":len(s.references("assistant",mode="normal")[1]),"other_count":0}
            cls.receipts[n]=links[n].receipt.get()
        payload=r/"frozen-code";payload.mkdir();(payload/"app.py").write_text("# harmless synthetic fixture code\n");(payload/"manifest.json").write_text("{}")
        cls.files={p.name:h(p) for p in payload.iterdir()}
        zip_path=r/"frozen.zip"
        with zipfile.ZipFile(zip_path,"w") as archive:
            for name in sorted(cls.files):archive.write(payload/name,arcname=name)
        epoch=uid();select_approval=uid();policy_path=r/"selection-policy.json"
        put(policy_path,{"approval":cold_approval,"decision":select_approval,"strategy":"explicit","selected":[old_selected]})
        launch={}
        for n in a.NODES:
            cfg=r/(n+"-launch-config.json");put(cfg,{"pair":pair,"epoch":epoch,"node":n,"peer_pin":cls.tls_pins["pc" if n=="cloud" else "cloud"],"inspection_only":True})
            launch[n]=h(cfg)
        cls.spec={"pair":pair,"epoch":epoch,"old_ids":f.expected,"cold_approval":cold_approval,"selection_approval":select_approval,"lineage":m["source_lineage"],"selected_count":1,"selected_digest":m["selected_digest"],
           "selection_policy_digest":h(policy_path),"selection_file_sha":h(selection_file),"inspection_manifest_sha":h(t/"inspection-manifest.json"),"target_manifest":m["target_manifest"],"artifact_sha":h(zip_path),
           "files_sha":a.digest(cls.files),"launch_config":launch,"owner_binding":cls.qq["owner_binding"],
           "qq_policy":cls.qq["policy"],"qq_floor":{k:cls.qq[k] for k in ("day","cloud_cap","proactive_cap","cloud_used","proactive_attempted")},"ca_pin":cls.ca_pin}
        role_p={n:{"authority":uid(),"domain":uid(),"key":cls.public[n],"cert_pin":cls.tls_pins.get(n)} for n in a.ROLES}
        cls.anchor=a.TrustAnchor("synthetic-only",uid(),cls.public["root"],a._pin(cls.public["root"]))
        en={"format":a.ENROLL,"purpose":"synthetic-only","root":cls.anchor.authority,"enrollment":uid(),"roles":role_p,
            "witness_outside_backup_domains":True,"witness_durable":True,"from_ms":cls.now-a.MAX_AGE,"until_ms":cls.now+a.MAX_AGE}
        cls.enrollment=cls.sign("root",en,kind="enrollment");cls.en= en;cls.eh=a.digest(cls.enrollment)
        cls.record,cls.latest,cls.verifier_nonce=cls.build()
        cls.before=cls.file_hashes()
    @classmethod
    def command(cls,*args):
        subprocess.run([str(cls.exe),*args],cwd=cls.root,check=True,timeout=15,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.PIPE,
                       creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
    @classmethod
    def sign(cls,role,payload,kind="proof"):
        msg=cls.root/"keys"/"message.bin";sig=cls.root/"keys"/"sig.bin";msg.write_bytes(a.message(kind,payload["purpose"],payload))
        cls.command("pkeyutl","-sign","-inkey",str(cls.keys[role]),"-rawin","-in",str(msg),"-out",str(sig))
        return {"payload":payload,"signature":sig.read_bytes().hex()}
    @classmethod
    def file_hashes(cls):
        return {str(p):h(p) for d in (*cls.shadows.values(),cls.q,cls.root/"cold-qq",cls.target/"cloud",cls.target/"pc") for p in d.iterdir() if p.is_file()}
    @classmethod
    def build(cls):
        s=cls.spec;at=cls.now-5000;prev=a.digest({"enrollment":cls.eh,"epoch":s["epoch"],"old_ids":s["old_ids"]})
        A={};N={}
        def proof(role,phase,body):
            nonlocal prev,at
            at+=10
            p={"format":a.FORMAT,"purpose":"synthetic-only","enrollment":cls.eh,"epoch":s["epoch"],"phase":phase,
               "signer":role,"previous":prev,"body":{"at_ms":at,**deepcopy(body)}}
            envelope=cls.sign(role,p);prev=a.digest(envelope);return envelope
        def approve(scope,detail):
            A[scope]=proof("owner","approve:"+scope,{"expires_ms":cls.now+10000,"decision":s["cold_approval"] if scope=="cold_backup" else s["selection_approval"] if scope=="select" else uid(),"scope":scope,"detail":a.digest(detail)})
        def pair(stage,bodies):
            N[stage]={n:proof(n,stage,bodies[n]) for n in a.NODES}
            return {n:deepcopy(N[stage][n]["payload"]["body"]) for n in a.NODES}
        approve("align",{"scope":"existing_pair_sync_only","old_ids":s["old_ids"],"qq_floor":s["qq_floor"]})
        aligned=pair("aligned",{n:{"identity":s["old_ids"][n],"watermark":cls.water[n]} for n in a.NODES})
        approve("freeze",{"aligned":a.digest(aligned),"scope":"stop_all_old_writers"})
        stopped=pair("stopped",{n:{"identity":s["old_ids"][n],"watermark":cls.water[n],"stopped":dict.fromkeys(a.STOPPED[n],True)} for n in a.NODES})
        approve("cold_backup",{"stopped":a.digest(stopped),"scope":"private_detached_cold_copy"})
        cold=pair("cold",cls.cold)
        approve("inspect_shadow",{"cold":a.digest(cold),"scope":"bounded_detached_body_verification"})
        inspected=pair("inspected",{n:{"cold_digest":a.digest(cold[n]),"lineage":s["lineage"],"events":cls.water[n]["events"],"eligible_count":cls.eligible_count,
                          "eligible_digest":cls.eligible_digest,"source_equivalent":True,"legacy_assistant_eligible":False} for n in a.NODES})
        approve("select",{"inspected":a.digest(inspected),"selected_count":s["selected_count"],"selected_digest":s["selected_digest"],
                          "policy":s["selection_policy_digest"],"selection_file_sha":s["selection_file_sha"],"legacy_assistant_count":0})
        approve("convert",{"pair":s["pair"],"lineage":s["lineage"],"cold_approval":s["cold_approval"],"selection_file_sha":s["selection_file_sha"],"selected_digest":s["selected_digest"],"inspection_only":True})
        converted=pair("converted",{n:{"target":cls.targets[n],"inspection_only":True,"cold_approval":s["cold_approval"],"selection_file_sha":s["selection_file_sha"],"inspection_manifest_sha":s["inspection_manifest_sha"]} for n in a.NODES})
        approve("prepare",{"spec":a.digest(s),"converted":a.digest(converted),"scope":"isolated_ready_no_external_effects"})
        flags=dict.fromkeys(("old_fence_held","new_writers_closed","new_public_closed","new_qq_closed","new_provider_closed","no_external_effects","inspection_only"),True)
        ready=pair("ready",{n:{"target":cls.targets[n],"artifact_sha":s["artifact_sha"],"files":cls.files,"launch_config":s["launch_config"][n],
                      "mtls":{"pair":s["pair"],"node":n,"peer":"pc" if n=="cloud" else "cloud","ca_pin":s["ca_pin"],"own_pin":cls.tls_pins[n],
                      "peer_pin":cls.tls_pins["pc" if n=="cloud" else "cloud"],"remote_head":cls.receipts[n][0],"peer_ack":cls.receipts[n][1],
                      "two_way_verified":True},"qq_reused":cls.qq if n=="cloud" else None,"flags":flags} for n in a.NODES})
        approve("activate",{"spec":a.digest(s),"ready":a.digest(ready),"cold":a.digest(cold),"internal_only":True,"external_channels":[],"new_spending":False,"reuse_qq_quotas":True})
        marks={n:{k:cls.targets[n][k] for k in ("head","received","revision","stamp")} for n in a.NODES}
        nonce=uid();domain=cls.en["roles"]["witness"]["domain"]
        ch=proof("witness","challenge",{"expires_ms":cls.now+1000,"nonce":nonce,"sequence":41,"pair":s["pair"],"domain":domain,
                            "target_marks":marks,"pending":False,"old_fences_confirmed":True})
        final=pair("final",{n:{"nonce":nonce,"target":cls.targets[n],"ready_digest":a.digest(ready[n]),"cold_digest":a.digest(cold[n]),
                              "stopped_digest":a.digest(stopped[n]),"flags":flags} for n in a.NODES})
        commit=proof("witness","commit",{"nonce":nonce,"sequence":42,"pair":s["pair"],"domain":domain,"final_digest":a.digest(final),
                                       "target_marks":marks,"pending":False,"committed":True})
        record={"format":a.FORMAT,"purpose":"synthetic-only","enrollment":cls.eh,"spec":s,"approvals":A,"nodes":N,"challenge":ch,"commit":commit}
        verifier=uid()
        latest=proof("witness","latest",{"record_sha":a.digest(record),"nonce":verifier,"sequence":42,"pair":s["pair"],"domain":domain,
                                        "committed":True,"blocked":False,"pending":False})
        return deepcopy(record),latest,verifier
    def verify(self,record=None,latest=None,**kw):
        args={"latest_proof":latest or self.latest,"verifier_nonce":self.verifier_nonce,"prior_witness_sequence":40,"now_ms":self.now}
        return a.verify_record(self.anchor,self.enrollment,record or self.record,self.crypto,**{**args,**kw})
    def rephase(self,record,stage,node,change):
        old=record["nodes"][stage][node]["payload"];change(old["body"]);record["nodes"][stage][node]=self.sign(node,old)
        if node=="cloud":
            p=record["nodes"][stage]["pc"]["payload"];p["previous"]=a.digest(record["nodes"][stage]["cloud"]);record["nodes"][stage]["pc"]=self.sign("pc",p)
    def test_full_signed_actual_synthetic_fixture_no_production_or_data_change(self):
        r=self.verify()
        self.assertTrue(r["cryptographic_chain_verified"]);self.assertEqual(r["owner_signed_documentary_approvals"],8)
        self.assertFalse(r["production_activation_allowed"]);self.assertIsNone(r["startup_token"])
        self.assertEqual(r["witness_sequence"],42);self.assertEqual(self.qq["cloud_used"],1);self.assertEqual(self.qq["proactive_attempted"],0)
        self.assertEqual(self.file_hashes(),self.before);self.assertTrue((self.target/"INSPECTION_ONLY").exists())
        with self.assertRaisesRegex(ValueError,"live_production_authority_unavailable"):a.require_live_production(r)
        with self.assertRaisesRegex(ValueError,"live_production_authority_unavailable"):a.require_live_production({"purpose":"formal-production","production_activation_allowed":True})
    def test_wrong_key_domain_or_legacy_synthetic_hmac_token_never_admitted(self):
        p=deepcopy(self.record);p["purpose"]="formal-production"
        with self.assertRaisesRegex(ValueError,"activation_record_domain"):self.verify(p)
        p=deepcopy(self.record);p["challenge"]={"payload":{"spec":"synthetic token"},"mac":"0"*64}
        with self.assertRaises(ValueError):self.verify(p)
        anchor=a.TrustAnchor("formal-production",self.anchor.authority,self.anchor.public_key,self.anchor.pinned_sha256)
        with self.assertRaisesRegex(ValueError,"activation_enrollment"):a.verify_record(anchor,self.enrollment,self.record,self.crypto,
                            latest_proof=self.latest,verifier_nonce=self.verifier_nonce,prior_witness_sequence=40,now_ms=self.now)
        p=deepcopy(self.record);env=p["approvals"]["activate"];p["approvals"]["activate"]=self.sign("cloud",env["payload"])
        with self.assertRaisesRegex(ValueError,"activation_bad_signature"):self.verify(p)
    def test_signed_enrollment_without_distinct_third_domain_rejected(self):
        e=deepcopy(self.en);e["roles"]["witness"]["domain"]=e["roles"]["cloud"]["domain"];en=self.sign("root",e,"enrollment")
        with self.assertRaisesRegex(ValueError,"activation_independent_third_domain"):a.verify_enrollment(self.anchor,en,self.crypto,now_ms=self.now)
        e=deepcopy(self.en);e["witness_durable"]=False;en=self.sign("root",e,"enrollment")
        with self.assertRaisesRegex(ValueError,"activation_enrollment_or_third_domain"):a.verify_enrollment(self.anchor,en,self.crypto,now_ms=self.now)
    def test_even_valid_node_signature_cannot_claim_unsettled_or_unknown_writer(self):
        p=deepcopy(self.record);self.rephase(p,"aligned","pc",lambda b:b["watermark"].update(confirmed=0))
        with self.assertRaisesRegex(ValueError,"activation_old_watermark"):self.verify(p)
        p=deepcopy(self.record);self.rephase(p,"stopped","cloud",lambda b:b["stopped"].update(all_qq_writers=False))
        with self.assertRaisesRegex(ValueError,"activation_fence_unproven"):self.verify(p)
        p=deepcopy(self.record);self.rephase(p,"cold","pc",lambda b:b["files"]["business"].update(copy="f"*64))
        with self.assertRaisesRegex(ValueError,"activation_cold_digest_mismatch"):self.verify(p)
    def test_qq_old_one_spend_cannot_be_reset_and_unknown_receipts_block(self):
        for change,code in ((lambda b:b["qq"].update(cloud_used=0),"activation_qq_floor"),
                            (lambda b:b["qq"]["states"]["inbox"].update(uncertain=1),"activation_qq_unsettled"),
                            (lambda b:b["qq"].update(day="2030-01-02"),"activation_qq_floor")):
            p=deepcopy(self.record);self.rephase(p,"cold","cloud",change)
            with self.assertRaisesRegex(ValueError,code):self.verify(p)
        p=deepcopy(self.record);self.rephase(p,"ready","cloud",lambda b:b["qq_reused"]["files"]["inbox"].update(copy="e"*64))
        with self.assertRaisesRegex(ValueError,"activation_qq_ledger_changed"):self.verify(p)
    def test_new_files_mtls_or_legacy_assistant_or_any_side_effect_refused(self):
        for stage,change,code in (("converted",lambda b:b["target"].update(legacy_assistant_count=1),"activation_target_or_provenance"),
             ("ready",lambda b:b["files"].update({"app.py":"f"*64}),"activation_code_manifest_changed"),
             ("ready",lambda b:b["mtls"].update(peer_pin="a"*64),"activation_mtls"),
             ("final",lambda b:b["flags"].update(no_external_effects=False),"activation_fence_unproven"),
             ("final",lambda b:b["target"].update(revision=99),"activation_final_recheck_changed")):
            p=deepcopy(self.record);self.rephase(p,stage,"pc",change)
            with self.assertRaisesRegex(ValueError,code):self.verify(p)
    def test_owner_scope_and_fresh_external_witness_replay_require_separate_authority(self):
        p=deepcopy(self.record);old=p["approvals"]["activate"]["payload"];old["body"]["detail"]="0"*64;p["approvals"]["activate"]=self.sign("owner",old)
        with self.assertRaisesRegex(ValueError,"activation_owner_approval_scope"):self.verify(p)
        with self.assertRaisesRegex(ValueError,"activation_witness_challenge"):self.verify(prior_witness_sequence=42)
        with self.assertRaisesRegex(ValueError,"activation_latest_witness_unproven"):self.verify(verifier_nonce=uid())
        latest=deepcopy(self.latest["payload"]);latest["body"]["pending"]=True
        with self.assertRaisesRegex(ValueError,"activation_latest_witness_unproven"):self.verify(latest=self.sign("witness",latest))
        with self.assertRaises(ValueError):self.verify(now_ms=self.now+20000)

    def test_exact_cold_and_selection_owner_ids_and_inspection_manifest_cannot_substitute(self):
        p=deepcopy(self.record);o=p["approvals"]["cold_backup"]["payload"];o["body"]["decision"]=uid();p["approvals"]["cold_backup"]=self.sign("owner",o)
        with self.assertRaisesRegex(ValueError,"activation_cold_owner_approval_binding"):self.verify(p)
        p=deepcopy(self.record);o=p["approvals"]["select"]["payload"];o["body"]["decision"]=uid();p["approvals"]["select"]=self.sign("owner",o)
        with self.assertRaisesRegex(ValueError,"activation_selection_owner_approval_binding"):self.verify(p)
        p=deepcopy(self.record);self.rephase(p,"converted","pc",lambda b:b.update(inspection_manifest_sha="a"*64))
        with self.assertRaisesRegex(ValueError,"activation_new_slot_or_conversion_binding"):self.verify(p)
