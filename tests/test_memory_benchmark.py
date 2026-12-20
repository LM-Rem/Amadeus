import os
import unittest
from dataclasses import replace

from research.memory.benchmark_cases import GROUPS, Gold, make_cases
from research.memory.benchmark import Observation, observe, rate, run, score


class MemoryBenchmarkTests(unittest.TestCase):
    def test_bank_and_holdout_separation(self):
        bank = make_cases()
        self.assertEqual(len(bank),len({c.id for c in bank}))
        self.assertEqual(len(bank),1000)
        for group in GROUPS:
            cases=[c for c in bank if c.group==group]
            self.assertEqual(len(cases),200)
            self.assertEqual(sum(c.language=="ja" for c in cases),100)
            self.assertEqual(len({c.variant for c in cases}),4)
        dev=make_cases(split="dev")
        self.assertTrue({c.script.key for c in bank}.isdisjoint(c.script.key for c in dev))
        self.assertLess(max(c.script.day for c in dev),min(c.script.day for c in bank))
        self.assertEqual(bank,make_cases())
        self.assertNotEqual(bank,make_cases(seed=97))

    def test_order_answer_and_evidence_independently(self):
        gold=Gold("dates",("2031-12-30","2032-01-03"),("a","b"),("x",),(),False)
        wrong="2032-01-03→2031-12-30｜2032-01-03→2031-12-30"
        o=Observation(wrong,("a","b"),("b","a"),"dialogue")
        ev=score(gold,o)
        self.assertFalse(ev["answer_correct"])
        self.assertTrue(ev["source_exact"])
        ok="2031-12-30→2032-01-03｜2031-12-30→2032-01-03"
        ev=score(gold,replace(o,answer=ok,sources=("a","x"),ranked=tuple("12345ab")))
        self.assertTrue(ev["answer_correct"])
        self.assertFalse(ev["source_exact"])
        self.assertTrue(ev["forbidden"])
        self.assertEqual(ev["recall_hits"],1)  # b is seventh, not a hit
        self.assertFalse(score(gold,replace(o,answer=ok.split("｜")[0]+"｜2031-12-30"))["answer_correct"])

    def test_negative_not_all_nondates_are_refusals(self):
        g=Gold("abstain",(),(),(),("青馆",),False)
        ob=Observation("確認できない。｜没有可核实的日程记录。",(),(),"dialogue")
        self.assertEqual(score(g,ob)["form"],"abstained")
        self.assertEqual(score(g,replace(ob,answer="うん。｜是的。"))["form"],"ungraded")
        self.assertEqual(score(g,replace(ob,answer="そうだ。｜你说是在青馆完成的。"))["form"],"unsupported_claim")
        self.assertEqual(score(g,replace(ob,answer="双语分句格式错误",route="refused"))["form"],"ungraded")

    def test_wilson_and_small_denominators(self):
        self.assertIsNone(rate(0,0)["ci95"])
        low,high=rate(0,200)["ci95"]
        self.assertEqual(low,0)
        self.assertGreater(high,.01)

    def test_production_answer_changes_with_source_not_the_gold(self):
        case=next(c for c in make_cases(per_group=4) if c.variant=="companion")
        before=observe(case.script)
        self.assertTrue(score(case.gold,before)["answer_correct"])
        newsteps=tuple((o[0],o[1],o[2].replace(case.gold.answer[0],"千月")) for o in case.script.steps)
        after=observe(replace(case.script,steps=newsteps))
        self.assertIn("千月",after.answer)
        self.assertFalse(score(case.gold,after)["answer_correct"])

    @unittest.skipUnless(os.name=="nt","mobile receipt fixture uses real Windows synthetic backup")
    def test_all_templates_and_reproducible_diagnostics(self):
        a=run(per_group=8,include_cases=True)
        b=run(per_group=8)
        self.assertEqual(a["rows_sha256"],b["rows_sha256"])
        self.assertEqual(len(a["cases"]),40)
        self.assertEqual(a["m1"]["important_evidence_recall_at_6"]["n"],8)
        self.assertEqual(a["groups"]["cross_interrupt"]["answer"]["k"],8)
        for c in a["cases"]:
            if c["variant"]=="mobile-duplicate":
                self.assertEqual(c["output"]["sources"],("mobile",))
            elif c["variant"] in ("private","muted","forgotten","private-note"):
                self.assertFalse(c["score"]["forbidden"])
                self.assertEqual(c["output"]["sources"],())


if __name__=="__main__":
    unittest.main()

