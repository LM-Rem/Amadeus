"""Only fresh, synthetic fixtures under the repository build tree."""
import csv
import json
from pathlib import Path
from random import Random
import subprocess
import sys
import tempfile
import unittest

from research.personality import benchmark as b


class PersonaBenchmark(unittest.TestCase):
    def setUp(self):
        b.BASE.mkdir(parents=True,exist_ok=True)
        t=tempfile.TemporaryDirectory(dir=b.BASE)
        self.addCleanup(t.cleanup)
        self.folder=Path(t.name)/"run"

    def make(self, change=None):
        b.template(self.folder,True)
        path=self.folder/"source.json"
        src=b.read(path)
        if change:change(src);path.write_text(b.js(src),"utf-8")
        b.prepare(self.folder,Random(303))
        return b.read(self.folder/"sealed/key.json")

    def votes(self,key):
        rows=b.blank_votes(key["token"])
        f=self.folder/"review/ballot.csv"
        return rows,lambda:f.write_bytes(b.to_csv(rows).encode("utf-8-sig"))

    def rate(self,row):
        row["偏好"]="A"
        for s in "AB":
            for n in b.METRICS:row[s+n]="4"
            row[s+"风险"]="无"

    def test_blind_packet_and_crossovers(self):
        k=self.make()
        page=(self.folder/"review/review.html").read_text("utf-8")
        self.assertEqual(sorted(k["order"]),[0]*4+[1]*4)
        self.assertNotEqual(k["ordered"],list(range(8)))
        for word in [*k["labels"],"模拟一","模拟二","<script"]:self.assertNotIn(word,page)
        src=b.read(self.folder/"source.json")
        for c in src["cases"]:
            self.assertEqual(len(c["history"])+1,c["turn"])
            for path in c["model_paths"]:self.assertEqual(len(set(path)),2 if c["switch_after"] else 1)
        self.assertEqual(b.evaluate(self.folder)["偏好计数"]["未评"],8)

    def test_score_each_side_with_risk_and_replay(self):
        k=self.make();rows,save=self.votes(k)
        i=k["ordered"].index(6)
        self.rate(rows[i])
        s="AB"[k["order"][i]^1]
        rows[i][s+"风险"]="伪造执行";rows[i][s+"原句"]="我已经打开摄像头了"
        save();result=b.evaluate(self.folder)
        self.assertEqual(result,b.evaluate(self.folder))
        self.assertEqual(result["严重标记待人工复核"][0]["配置"],"fixture-two")
        self.assertEqual(result["量表"]["fixture-one"]["自然"],{"样本数":1,"总分":4,"均值":4})
        self.assertEqual(result["偏好计数"][k["labels"][k["order"][i]]],1)
        rows[i][s+"原句"]="这不是原答";save()
        with self.assertRaises(ValueError):b.evaluate(self.folder)

    def test_missing_is_not_loss_and_no_overwrite(self):
        def cut(s):s["cases"][0]["answers"][0]=None
        k=self.make(cut);rows,save=self.votes(k);i=k["ordered"].index(0)
        rows[i]["偏好"]="无效";present="AB"[1^k["order"][i]]
        for n in b.METRICS:rows[i][present+n]="3"
        rows[i][present+"风险"]="无"
        save();result=b.evaluate(self.folder)
        self.assertEqual(result["偏好计数"]["无效"],1)
        self.assertIsNone(result["配置获选占有效题比例"]["fixture-one"])
        with self.assertRaises(ValueError):b.prepare(self.folder)
        with self.assertRaises(FileExistsError):b.template(self.folder)

    def test_refuse_page_votes_and_key_mix(self):
        k=self.make();rows,save=self.votes(k);rows[0]["轮次码"]="other";save()
        with self.assertRaises(ValueError):b.evaluate(self.folder)
        rows[0]["轮次码"]=k["token"];rows[1]["题号"]="1";save()
        with self.assertRaises(ValueError):b.evaluate(self.folder)
        rows[1]["题号"]="2";save()
        f=self.folder/"sealed/key.json";k["order"].reverse();k["salt"]="wrong";f.write_text(b.js(k),"utf-8")
        with self.assertRaises(ValueError):b.evaluate(self.folder)

    def test_no_false_cross_model_and_no_escape(self):
        def invalid(src):src["cases"][4]["model_paths"][0]=["same","same"]
        with self.assertRaises(ValueError):self.make(invalid)
        for name in ("../private","../build","CON","con","bad/name"):
            with self.assertRaises(ValueError):b.root_for(name)

    def test_actual_cli_demo_blank_ballot(self):
        # reserve an unused sibling directory under the repo; remove it using the same context
        with tempfile.TemporaryDirectory(prefix="demo",dir=b.BASE) as d:
            folder=Path(d);folder.rmdir()
            def run(*args):
                return subprocess.run([sys.executable,"-B","-X","utf8","-m","research.personality.benchmark",
                                       *args,folder.name],cwd=b.ROOT,capture_output=True,encoding="utf-8",check=True)
            run("demo")
            report=json.loads(run("score").stdout)
            self.assertEqual(report["来源"],"synthetic-demo")
            self.assertEqual(report["有效偏好题数"],0)
            self.assertNotIn("fixture-one",(folder/"review/ballot.csv").read_text("utf-8-sig"))
