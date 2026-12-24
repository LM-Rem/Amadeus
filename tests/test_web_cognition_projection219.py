"""#219 real isolated component ledgers and #214 sidecar; no external models."""
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4
import json
import unittest

from amadeus.web_memory_component_store import ComponentStore
from amadeus.web_cognition_projection import ComponentCognition, CognitionProjection, extract_candidates
from amadeus.web_lifetime_cognition import LifetimeCognition
from amadeus.web_chat_withdrawal import init_candidate

def uid():return str(uuid4())

class ComponentCognitionTests(unittest.TestCase):
    def setUp(self):
        self.root=Path(self.enterContext(TemporaryDirectory())).resolve()
        pair=uid()
        a=self.a=ComponentStore.initialize(self.root/"a.sqlite",self.root/"a.floor",pair=pair,node="cloud")
        b=self.b=ComponentStore.initialize(self.root/"b.sqlite",self.root/"b.floor",pair=pair,node="pc")
        self.addCleanup(a.close);self.addCleanup(b.close)
        self.front=ComponentCognition(a);self.remote=ComponentCognition(b)
        self.gate={"allowed":True}
    def commit(self,text,answer="そう。｜明白。",*,store=None,parents=()):
        s=self.a if store is None else store
        return s.append_turn(uid(),text,answer,context=s.freeze(parents,mode="normal"),mode="normal")
    def observe(self,refs,*,service=None,**kwargs):
        return (self.front if service is None else service).after_commit(*refs,stream="qq",allowed=True,**kwargs)
    def sync(self):
        for p,q in ((self.a,self.b),(self.b,self.a)):
            start=q.stats(mode="normal")["received"]
            while True:
                page=p.export(start,mode="normal")
                if not page:break
                q.ingest(page,authenticated_peer=p.node,mode="normal")
                start+=len(page)
    def project(self,r,service=None):
        return (self.front if service is None else service).project_approved(r,allowed=True)
    def approve(self,prop):
        return self.front.review(prop,decision="approve",allowed=True)

    def test_rules_parse_without_model_or_fabrication(self):
        self.assertEqual(extract_candidates("我一直喜欢拼图。","そう。｜我答应整理试音清单。")["user"].category,"preference")
        for bad in ("这次我喜欢拼图。","如果我一直喜欢拼图。","我不一定喜欢拼图。","我的API Key是秘密。","我喜欢引用‘我爱拼图’。","我们一起模拟了虚构场景。","我猜我的名字是林。"):
            self.assertNotIn("user",extract_candidates(bad,"そう。｜明白。"))
        for bad in ("我会考虑整理题库。","你说：我答应准备。","如果我来负责。","我不会保证完成。","我会不会整理。"):
            self.assertNotIn("assistant",extract_candidates("合成输入","はい。｜"+bad))
        q="我一直喜欢拼图。"
        for doc in ('{"user":{"category":"preference","quote":"我一直喜欢拼图。","approved":true}}','{"user":{}, "user":{}}',
                    '{"user":{"category":"assistant_commitment","quote":"我一直喜欢拼图。"}}','[]'):
            with self.assertRaisesRegex(ValueError,"invalid_cognition_extract"):
                extract_candidates(q,"はい。｜明白。",doc)
        self.assertEqual(extract_candidates(q,"はい。｜明白。",json.dumps({"user":{"category":"fact","quote":"我叫小林"}})),{})

    def test_pending_owner_approved_local_rule_idempotence_duplicate(self):
        refs=self.commit("我一直喜欢拼图。","はい。｜我认为选择需要证据。")
        p,q=self.observe(refs)
        self.assertEqual([p["state"],q["state"]],["pending","pending"])
        with self.assertRaises(ValueError):self.project(p["proposal"])
        self.assertNotIn("拼图",self.a.read(p["proposal"],mode="normal"))
        g=self.approve(p["proposal"]);h=self.approve(q["proposal"])
        row=self.project(g)
        self.assertEqual((row["quote"],row["role"],row["origin_channel"]),("我一直喜欢拼图。","user","qq"))
        self.assertEqual(row["dependencies"],(refs[0],g))
        self.assertEqual(self.project(h)["role"],"assistant")
        self.assertEqual(self.project(h)["expression"],"assistant_generated")
        repeated=self.observe(refs)
        self.assertTrue(all(x["state"]=="duplicate" for x in repeated))
        new=self.observe(self.commit("我平时喜欢拼图。","はい。｜我认为选择需要证据。"),auto_enabled=True)
        self.assertEqual({x["state"] for x in new},{"duplicate"})
        picked=self.observe(self.commit("我一直喜欢园艺。"),auto_enabled=True)[0]
        self.assertEqual(picked["state"],"approved")
        self.assertEqual(self.project(picked["grant"])["quote"],"我一直喜欢园艺。")
        unseen=self.observe(self.commit("我一直喜欢天文物理。"),auto_enabled=True)[0]
        self.assertEqual(unseen["state"],"pending")
        with self.assertRaises(ValueError):self.front.review(unseen["proposal"],decision="approve",allowed=False)

    def test_owner_negative_correction_and_conflicting_fact(self):
        old=self.observe(self.commit("我长期喜欢拼图。"),auto_enabled=True)[0]["grant"]
        corr=self.observe(self.commit("我不再喜欢拼图。"),auto_enabled=True)[0]
        self.assertEqual(corr["state"],"review_conflict")
        self.assertEqual(self.project(old)["quote"],"我长期喜欢拼图。")
        with self.assertRaises(ValueError):self.approve(corr["proposal"])
        self.front.apply_correction(corr["proposal"],old,allowed=True)
        with self.assertRaises(ValueError):self.project(old)
        old2=self.approve(self.observe(self.commit("我的记录本是蓝色。"))[0]["proposal"])
        p=self.observe(self.commit("我的记录本是绿色。"))[0]
        self.assertEqual(p["state"],"review_conflict")
        with self.assertRaisesRegex(ValueError,"conflicting_grant"):self.approve(p["proposal"])
        self.front.revoke_grant(old2,allowed=True)
        g=self.approve(p["proposal"]);self.assertEqual(self.project(g)["quote"],"我的记录本是绿色。")

    def test_delivered_not_heard_generated_not_executed_and_proof_revocation(self):
        q="我答应整理试音清单。"
        refs=self.commit("请整理一份合成清单。","はい。｜"+q);grant=self.approve(self.observe(refs)[0]["proposal"])
        v=self.project(grant);self.assertEqual((v["expression"],v["delivery"],v["execution"]),("assistant_generated","unproven","unproven"))
        self.front.record_delivery(refs[1],receipt="delivered",allowed=True)
        self.assertEqual(self.project(grant)["delivery"],"delivered")
        self.front.record_delivery(refs[1],receipt="playback_completed",allowed=True)
        self.assertEqual(self.project(grant)["delivery"],"playback_completed")
        self.assertEqual(self.project(grant)["execution"],"unproven")
        fake=self.commit("我确认这个提议。")[0]
        with self.assertRaises(ValueError):self.front.confirm_completed(grant,fake,allowed=True)
        actual=self.commit("我确认已完成："+q)[0]
        receipt=self.front.confirm_completed(grant,actual,allowed=True)
        self.assertEqual(self.project(grant)["execution"],"owner_confirmed_completed")
        self.assertIn(receipt,self.project(grant)["status_dependencies"])
        self.a.withdraw(uid(),"turn",actual.operation,mode="normal")
        self.assertEqual(self.project(grant)["execution"],"unproven")
        self.assertNotIn(receipt,self.project(grant)["status_dependencies"])
        self.a.withdraw(uid(),"assistant",refs[1].operation,mode="normal")
        with self.assertRaises(ValueError):self.project(grant)
        self.assertEqual(self.a.read(refs[0],mode="normal"),"请整理一份合成清单。")

    def test_cross_node_grant_revokes_derived_answer_old_replay_and_restart(self):
        refs=self.commit("我的合成校准板是白色。");p=self.observe(refs)[0]["proposal"];g=self.approve(p)
        self.sync()
        projected=self.project(g,self.remote)
        self.assertEqual(projected["quote"],"我的合成校准板是白色。")
        remote=self.commit("检查校准板","はい。｜是白色的。",store=self.b,parents=projected["dependencies"])
        self.sync()
        old=self.a.export(0,mode="normal")
        self.front.revoke_grant(g,allowed=True);self.sync()
        self.assertEqual(self.b.status(remote[1],mode="normal"),"invalid")
        self.assertEqual(self.b.read(refs[0],mode="normal"),"我的合成校准板是白色。")
        with self.assertRaises(ValueError):self.project(g,self.remote)
        self.b.ingest(old,authenticated_peer="cloud",mode="normal")
        self.b.rebuild(mode="normal")
        self.assertEqual(self.b.status(remote[1],mode="normal"),"invalid")
        self.assertEqual(self.b.status(g,mode="normal"),"invalid")
        with self.assertRaises(ValueError):self.approve(p)
        self.b.close()
        other=ComponentStore(self.b.path,self.b.floor,pair=self.b.pair,node="pc")
        self.addCleanup(other.close)
        self.assertEqual(other.status(g,mode="normal"),"invalid")

    def test_two_independent_reviewed_conflict_and_duplicate_canonical_projection(self):
        # Each isolated owner session can choose a different asserted value.
        left=self.approve(self.observe(self.commit("我的记录本是蓝色。"))[0]["proposal"])
        right_p=self.observe(self.commit("我的记录本是绿色。",store=self.b),service=self.remote)[0]["proposal"]
        right=self.remote.review(right_p,decision="approve",allowed=True)
        same_a=self.observe(self.commit("我长期喜欢拼图。"),auto_enabled=True)[0]["grant"]
        same_b=self.observe(self.commit("我一直喜欢拼图。",store=self.b),service=self.remote,auto_enabled=True)[0]["grant"]
        self.sync()
        for facade in (self.front,self.remote):
            for disputed in (left,right):
                with self.assertRaisesRegex(ValueError,"conflicting_grant"):self.project(disputed,facade)
            self.assertEqual(facade.approved_refs(allowed=True),(min(same_a,same_b),))
        self.remote.revoke_grant(right,allowed=True);self.sync()
        self.assertIn(left,self.front.approved_refs(allowed=True))
        self.assertNotIn(right,self.remote.approved_refs(allowed=True))

    def test_private_unknown_channel_stale_commit_and_forged_metadata(self):
        refs=self.commit("我一直喜欢天文观测。")
        with self.assertRaisesRegex(ValueError,"disabled"):self.front.after_commit(*refs,stream="web",allowed=True,private=True)
        empty=self.commit("合成内容。")
        with self.assertRaisesRegex(ValueError,"not_current"):self.observe(refs)
        # Invalid grant with arbitrary body/parents cannot become approved through a trusted reader.
        false=self.a.append_derived("claim",uid(),'{"schema":"amadeus-cognition1","stage":"grant","proposal":'+json.dumps(refs[0].wire())+',"method":"owner"}',
                      context=self.a.freeze([refs[0]],mode="normal"),mode="normal")
        with self.assertRaises(ValueError):self.project(false)

class OldLifetimeProjectionTests(unittest.TestCase):
    def test_verified_roles_legacy_and_direct_candidate_review(self):
        root=Path(self.enterContext(TemporaryDirectory())).resolve()
        pair=init_candidate(root/"a","cloud");self.addCleanup(pair.stop)
        side=root/"side";side.mkdir(0o700)
        life=LifetimeCognition.initialize(side/"cognition.sqlite",pair)
        p=CognitionProjection(life)
        q="我一直喜欢拼图。"
        op=uid();turn=pair.prepare(q,max_turns=0,max_agenda=0)
        life.capture_commit(op,"qq",lambda:pair.finish(turn,op,"はい。｜我答应整理清单。"),allowed=True)
        res=p.after_commit(op,stream="qq",allowed=True,auto_enabled=True)
        self.assertEqual({x["state"] for x in res},{"approved","pending"})
        self.assertEqual(p.after_commit(op,stream="qq",allowed=True,auto_enabled=True),({"role":"user","state":"duplicate"},{"role":"assistant","state":"duplicate"}))
        self.assertEqual(life.list("pending",allowed=True)[0]["role"],"assistant")
        with self.assertRaisesRegex(ValueError,"channel_not_proven"):p.after_commit(op,stream="web",allowed=True)
