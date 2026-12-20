"""Only throwaway synthetic fixtures: never use a real review directory or model."""
import base64
import hashlib
import json
import shutil
import subprocess
import tempfile
import unittest
from html.parser import HTMLParser
from pathlib import Path
from random import Random

from research.personality import benchmark as b, benchmark_ballot as kit


class Page(HTMLParser):
    def __init__(self):
        super().__init__();self.groups=[];self.script="";self.in_js=False
    def handle_starttag(self,t,attrs):
        a=dict(attrs)
        if t=="fieldset":self.groups.append([])
        if "data-col" in a:self.groups[-1].append(a["data-col"])
        if t=="script":self.in_js=True
    def handle_endtag(self,t):
        if t=="script":self.in_js=False
    def handle_data(self,s):
        if self.in_js:self.script+=s


class OfflineBallot(unittest.TestCase):
    def setUp(self):
        b.BASE.mkdir(parents=True,exist_ok=True)
        tmp=tempfile.TemporaryDirectory(dir=b.BASE);self.addCleanup(tmp.cleanup)
        self.folder=Path(tmp.name)/"case"

    def make(self,demo=True,empty=False):
        b.template(self.folder,True)
        p=self.folder/"source.json";src=b.read(p)
        if not demo:src["origin"]="provided-on-synthetic-context"  # fixture of operator's input format
        if empty:
            for c in src["cases"]:c["answers"]=[None,None]
        p.write_text(b.js(src),"utf-8")
        b.prepare(self.folder,Random(86))
        return b.read(self.folder/"sealed/key.json")

    def fill(self,key):
        rows=b.blank_votes(key["token"])
        r=rows[0];r["偏好"]="相当"
        for side in "AB":
            for metric in b.METRICS:r[side+metric]="4"
            r[side+"风险"]="无"
        return {"format":"amadeus-blind-v1","rows":[b.FIELDS]+[list(row.values()) for row in rows]}

    def returned(self,v):
        (self.folder/"returned.json").write_text(b.js(v),"utf-8")

    def test_anonymous_page_and_offline_script(self):
        k=self.make();path=kit.export(self.folder);html=path.read_text("utf-8")
        page=Page();page.feed(html)
        self.assertEqual(page.groups,[b.FIELDS[2:]]*8)
        for value in (*k["labels"],"模拟一","模拟二","key.json","source.json","fetch(","localStorage"):
            self.assertNotIn(value,html)
        self.assertIn(base64.b64encode(hashlib.sha256(page.script.encode()).digest()).decode(),html)
        with self.assertRaises(FileExistsError):kit.export(self.folder)

    @unittest.skipUnless(shutil.which("node"), "optional local JavaScript runtime absent")
    def test_exported_javascript_to_import(self):
        k=self.make();page=Page();page.feed(kit.export(self.folder).read_text("utf-8"))
        target=self.fill(k)
        # Execute the exact shipped browser serializer with inert DOM/Blob shims, no network.
        code="""let callback, output;
global.document={body:{dataset:{token:token,fields:rows[0].join('|')}},
 querySelector:s=>s=='#save'?{addEventListener:(s,f)=>callback=f}:{},
 querySelectorAll:()=>rows.slice(1).map((r,i)=>({dataset:{q:String(i+1)},
 querySelectorAll:()=>r.slice(2).map(value=>({value}))})),
 createElement:()=>({click:()=>{}})};
global.Blob=class {constructor(xs){output=xs.join('')}};
global.URL={createObjectURL:()=>'',revokeObjectURL:()=>{}};
global.setTimeout=()=>{};"""
        js="const rows="+json.dumps(target["rows"])+";const token="+json.dumps(k["token"])+";"+code+page.script+";callback();process.stdout.write(output);"
        data=subprocess.run(["node","-"],input=js.encode(),capture_output=True,check=True).stdout
        self.assertEqual(json.loads(data),target)
        (self.folder/"returned.json").write_bytes(data)
        result=b.read(kit.receive(self.folder));self.assertEqual(result["已核对行数"],1)
        self.assertNotIn("偏好计数",result)

    def test_return_once_without_overwriting_master_ballot(self):
        k=self.make(demo=False);base=self.folder/"review/ballot.csv";before=base.read_bytes()
        self.returned(self.fill(k))
        report=b.read(kit.receive(self.folder))
        self.assertEqual(report["偏好计数"]["相当"],1);self.assertEqual(report["偏好计数"]["未评"],7)
        self.assertEqual(before,base.read_bytes())
        with self.assertRaises(FileExistsError):kit.receive(self.folder)

    def test_refuse_wrong_round_blank_or_changed_page(self):
        k=self.make();r=self.fill(k);r["rows"][1][0]="wrong";self.returned(r)
        with self.assertRaisesRegex(ValueError,"错轮次"):kit.receive(self.folder)
        r=self.fill(k);r["rows"][1][2:]=[""]*(len(b.FIELDS)-2);self.returned(r)
        with self.assertRaisesRegex(ValueError,"尚未填写"):kit.receive(self.folder)
        self.returned(self.fill(k));(self.folder/"review/review.html").write_text("changed","utf-8")
        with self.assertRaisesRegex(ValueError,"已更改"):kit.receive(self.folder)
        self.assertFalse((self.folder/"ballot-receipt.json").exists())

    def test_zero_samples_no_export_or_receipt(self):
        self.make(demo=False,empty=True)
        with self.assertRaisesRegex(ValueError,"没有可评"):kit.export(self.folder)
        with self.assertRaisesRegex(ValueError,"没有可评"):kit.receive(self.folder)
        self.assertFalse((self.folder/"ballot-receipt.json").exists())
