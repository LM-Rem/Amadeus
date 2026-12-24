"""Single-recovery-phrase control, independent keys, exact scopes, isolated fixtures."""
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase,mock
import os,json,base64
from uuid import uuid4
from tools import component_personal_recovery315 as w
from tools import component_owner_identity280 as ids
from tools import component_tls_workflow304 as tls
from tests import test_web_component_formal_dual280 as h
from amadeus import web_component_formal_dual as d,web_component_formal_activation as a
from amadeus import web_component_formal_web_routes as routes

class Recovery315(TestCase):
    setUpClass=classmethod(h.FormalDual280.setUpClass.__func__)
    sign=h.FormalDual280.sign;fence=h.FormalDual280.fence;boot=h.FormalDual280.boot;serve=h.FormalDual280.serve
    def setUp(self):
        home=Path.home().resolve() if os.name=="nt" else None
        self.path=Path(self.enterContext(TemporaryDirectory(prefix="amadeus315-private-",dir=home))).resolve()
        self.control=self.path/"recovery";self.evidence=self.path/"evidence";self.evidence.mkdir(mode=0o700)
        self.events=[];self.prompts=[];self.reviews=[];self.recovery="synthetic-recovery-"+str(uuid4())
        # Prior candidates are not inspected or altered by this workflow.
        self.old=self.path/"old-candidate";self.old.mkdir(mode=0o700);(self.old/"opaque").write_bytes(b"synthetic-retained")
    def ask(self):self.prompts.append(1);return self.recovery
    def confirm(self,x):self.reviews.append(x);return x
    def new(self):
        r=w.new_control(self.control,self.crypto,self.confirm,self.ask,self.events.append)
        self.assertEqual(len(self.prompts),1);self.prompts.clear();self.pin=r["root_pin"];return r
    def sources(self):
        h.FormalDual280.setUp(self)
        self.meta={}
        for n in ("pc","cloud"):
            p=self.evidence/(n+"-metadata.json")
            h.put(p,{"node":n,"pair":self.pair,"epoch":self.epoch,"initial":self.local[n],"server_lane":self.lane_doc[n],
                      "config_sha256":self.g["config_sha256"][n],"evidence_sha256":self.g["evidence_sha256"][n]})
            self.meta[n]=p
        self.args=(self.control,self.pin,self.base/"pc"/"public.json",self.base/"cloud"/"public.json",
                   self.meta["pc"],self.meta["cloud"],self.g["from_ms"],self.g["until_ms"],self.evidence,self.crypto)
    def test_new_control_distinct_keys_only_one_phrase_and_refusal(self):
        r=self.new();self.assertNotEqual(r["root_pin"],r["owner_pin"])
        self.assertFalse((self.control/"pc").exists());self.assertFalse((self.control/"cloud").exists())
        for role in ("root","owner"):
            raw=(self.control/role/"private.pk8").read_bytes()
            self.assertTrue(raw.startswith(b"-----BEGIN "+b"ENCRYPTED PRIVATE KEY"+b"-----"))
        self.assertNotIn(self.recovery,str(self.events));self.assertNotIn("PRIVATE KEY",str(self.events))
        self.assertEqual((self.old/"opaque").read_bytes(),b"synthetic-retained")
        self.assertTrue(w.verify_recovery(self.control,self.pin,self.crypto,self.ask)["verified"]);self.assertEqual(len(self.prompts),1)
        with self.assertRaises(ValueError):w.verify_recovery(self.control,self.pin,self.crypto,lambda:"wrong-synthetic-passphrase")
        with self.assertRaises(ValueError):w.open_control(self.control,"f"*64,self.crypto,self.recovery)
        with self.assertRaises(ValueError):w.new_control(self.control,self.crypto,lambda _:self.fail("confirmed"),lambda:self.fail("password"),self.events.append)
    def test_combined_existing_csr_five_independent_ca_one_recovery_prompt(self):
        req={}
        for n in ("pc","cloud"):
            req[n]=tls.create_requests(n,self.path/("tls-"+n),self.path/(n+"-requests.json"),self.crypto,
                                         lambda s:s,lambda _:None)
        issued=self.path/"issued.json"
        r=w.new_with_tls(self.control,issued,req["pc"]["csr_bundle"],req["pc"]["sha256"],
                         req["cloud"]["csr_bundle"],req["cloud"]["sha256"],365,self.crypto,self.confirm,self.ask,self.events.append)
        self.assertEqual(len(self.prompts),1);self.assertEqual(len(self.reviews),2)
        self.assertEqual(self.reviews[0],"CREATE RECOVERY");self.assertEqual(len(self.reviews[1]),64)
        self.assertNotIn(self.recovery,str(self.events));self.assertNotIn(b"PRIVATE KEY",issued.read_bytes())
        doc=tls.decode_json(issued.read_bytes());self.assertEqual(doc["days"],365)
        self.assertEqual(len(doc["lanes"]),5)
        self.assertEqual(sum(len(x["certs"]) for x in doc["lanes"].values()),8)
        self.prompts.clear();v=w.verify_recovery(self.control,r["root_pin"],self.crypto,self.ask,self.control/"tls-ca")
        self.assertEqual(len(self.prompts),1);self.assertEqual(len({v["ca"][x]["spki_sha256"] for x in v["ca"]}),5)
        for lane in tls.LANES:
            self.assertTrue((self.control/"tls-ca"/lane/"ca-private.pk8").read_bytes().startswith(b"-----BEGIN "+b"ENCRYPTED PRIVATE KEY"+b"-----"))
        self.assertEqual((self.old/"opaque").read_bytes(),b"synthetic-retained")
    def test_sign_pair_and_batch_individually_confirmed_one_phrase_per_session(self):
        self.new();self.sources();self.reviews.clear()
        result=w.sign_pair(*self.args,self.confirm,self.ask,self.events.append)
        self.assertEqual(len(self.prompts),1);self.assertEqual(len(self.reviews),2);self.assertNotEqual(*self.reviews)
        self.assertEqual(result["channels"],[]);self.assertFalse(result["migration"])
        en=ids._read(result["enrollment"]);boot=ids._read(result["boot_grant"])
        profile=d.FormalDualProfile(ids.installed_anchor(self.control/"root"/"public.json",self.pin),en,boot,self.crypto)
        e,g,b=profile.validate()
        proposals=[]
        pc=dict(format=routes.FMT,boot_binding=b,pair=e["pair"],epoch=e["epoch"],owner=e["roles"]["owner"]["authority"],
                scope=routes.PC,route={"model":"fixture-local-315","voice":None,"worker":"a"*32,"weights":"b"*64,"token_sha256":"c"*64},
                from_ms=g["from_ms"],until_ms=g["until_ms"])
        cloud=dict(pc,scope=routes.CLOUD,route={"model":"qwen-flash","host":"ws-synthetic.cn-beijing.maas.aliyuncs.com","budget":str(uuid4()),
                "path_sha256":"d"*64,"credential_sha256":"e"*64,"daily":1,"monthly":2,"review":"each-current-turn"})
        for name,p in (("pc-route",pc),("cloud-route",cloud)):
            prop=self.evidence/(name+".draft.json");out=self.evidence/(name+".signed.json");h.put(prop,p)
            proposals.append({"kind":"web-route","proposal":str(prop),"proposal_sha256":tls.sha(prop.read_bytes()),"out_new":str(out),"qq_owner_grant":None})
        manifest=self.evidence/"batch.json";h.put(manifest,{"format":w.BATCH,"requests":proposals})
        arguments=(self.control,self.pin,result["enrollment"],result["boot_grant"],manifest,tls.sha(manifest.read_bytes()),self.crypto)
        self.prompts.clear();self.reviews.clear();self.events.clear()
        def refuse_second(dig):
            self.reviews.append(dig);return dig if len(self.reviews)==1 else "no"
        with self.assertRaisesRegex(ValueError,"exact_review"):w.batch_sign(*arguments,refuse_second,self.ask,self.events.append)
        self.assertEqual(len(self.prompts),1);self.assertTrue(Path(proposals[0]["out_new"]).exists());self.assertFalse(Path(proposals[1]["out_new"]).exists())
        self.assertEqual([x["paid_scope"] for x in self.events if "paid_scope" in x],[False,True])
        # Do not re-sign the already signed scope: a later separate one-item
        # batch can review only the previously declined proposal.
        retry=self.evidence/"retry.json";h.put(retry,{"format":w.BATCH,"requests":[proposals[1]]});args2=(*arguments[:4],retry,tls.sha(retry.read_bytes()),self.crypto)
        self.prompts.clear();r=w.batch_sign(*args2,self.confirm,self.ask,self.events.append);self.assertEqual(len(self.prompts),1)
        self.assertEqual(len(r["signed"]),1);self.assertEqual(r["provider_calls"],0)
        for row,proposal in zip(proposals,(pc,cloud)):
            signed=ids._read(row["out_new"]);self.assertEqual(signed["payload"],proposal)
            self.crypto.verify(e["roles"]["owner"]["key"],routes.raw(proposal),signed["signature"])
        self.assertNotIn(self.recovery,str(self.events))
    def test_resume_boot_preserves_signed_enrollment_and_exact_existing_draft(self):
        self.new();self.sources();self.reviews.clear()
        def grant_later(digest):self.reviews.append(digest);return digest if len(self.reviews)==1 else ""
        with self.assertRaisesRegex(ValueError,"exact_review"):w.sign_pair(*self.args,grant_later,self.ask,self.events.append)
        self.assertEqual(len(self.prompts),1)
        en=self.evidence/"enrollment-signed.json";before=en.read_bytes()
        draft=self.evidence/"boot-grant-draft.json";before_draft=draft.read_bytes();out=self.evidence/"boot-grant-signed.json"
        self.assertFalse(out.exists());self.prompts.clear()
        res=w.resume_boot(self.control,self.pin,en,self.meta["pc"],self.meta["cloud"],self.g["from_ms"],self.g["until_ms"],
                          self.evidence,self.crypto,self.confirm,self.ask,self.events.append)
        self.assertEqual(len(self.prompts),1);self.assertEqual(en.read_bytes(),before);self.assertEqual(draft.read_bytes(),before_draft)
        d.FormalDualProfile(ids.installed_anchor(self.control/"root"/"public.json",self.pin),ids._read(en),ids._read(res["boot_grant"]),self.crypto).validate()
