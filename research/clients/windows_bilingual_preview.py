"""Isolated .120 bilingual text correction, using only the frozen .119 member set."""
from argparse import ArgumentParser
import ast
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from research.clients.windows_picture_preview import (
    OUTER as PRIOR, PIN as PRIOR_PIN, BUNDLE as PRIOR_BUNDLE, MANAGER as PRIOR_MANAGER,
    VERSION as PRIOR_VERSION, GUIDE as PRIOR_GUIDE,
)
from research.clients.windows_source_delivery import ROOT, assert_members, checksum
from research.clients.windows_preview_roundtrip import run
from research.clients.windows_privacy_preview import FIXTURE
from tools import build_windows_preview as preview
from tools.build_windows_daily_candidate import publish, put

VERSION = "0.1.0-preview.120"
BUNDLE = f"Amadeus-{VERSION}.zip"
MANAGER = f"Amadeus-Manager-{VERSION}.pyz"
OUTER = ROOT/"build/windows-bilingual-preview"/f"Amadeus-Windows-Bilingual-{VERSION}.zip"
PIN = "5998e734ddcb50207987433571fde253870d74c23efcc3ce065dcd11a72c52e8"
LOCKED_BASE = {
    PRIOR_BUNDLE: "9a61419bfa11fd913549e9fd5c0835c3291944bb7193af3fc086ef55e5dd0461",
    PRIOR_MANAGER: "09e784a119e483c661b36634fd8766fdbf140bca279bb82ee61aa037ebeefc1a",
}
SOURCE = {
    "amadeus/local.py": "96a4905840f5234349a8f0efb2c5717abbcb3d4e646449314db2944ca74d5dc2",
    "amadeus/session.py": "dc1afdd13d8652dca8bcc7a502eb2ad3a105b00ba873df0d33fb0ada25d574b4",
    "amadeus/desktop.py": "71705029ae1b710ce1261eaf9e127ae00df2d192686505ba746e4c4eb4aaf659",
}
REVIEWED = {
    "amadeus/local.py": SOURCE["amadeus/local.py"],
    "amadeus/session.py": "aa3743b65ab624d362be032634f3b9d82138eceb7dda75076273dce08e2e9815",
    "amadeus/desktop.py": "e4ffb302a961059178d146bd7e80cd9d532c1c8a32524df51490023d9d43fe4c",
}
TESTS = {
    "tests/test_local_bilingual_layout.py": "1e4409661b5ae5c6b019e2a049a3e8051a8f7742d299034c3f66d3436f633e40",
    "tests/test_local_bilingual_window.py": "a0efc67bff28d58487d5953d07852f2aeb0a606d2f4159b06daa981ece2cbc16",
}
GUIDE = (PRIOR_GUIDE.replace("本机图片试用 .119","本机双语回复试用 .120")
         .replace("不替换 .118 或日常默认","不替换 .119 或日常默认")
         .replace(PRIOR_VERSION,VERSION).replace("AmadeusTrial119","AmadeusTrial120")
         .replace("把 .119 的参数","把 .120 的参数")) + """
## 本机双语回复

符合要求的 2–3 行配对日文和中文可以合成一条答复。若内容不合格，窗口会清楚提示未开始朗读；还没编辑过且输入框空白时，原问题会放回。你可以改写并明确点发送，没有后台重发；如果已有新草稿，则保留它。

这是针对普通本机键盘对话的独立预览，尚无该版本的真人试播结果。选择试用时不要覆盖常用安装或导入日常会话。
"""

MULTILINE = """
from tests.test_local_bilingual_window import LocalBilingualWindowTest, QUESTION

class InstalledMultiline(LocalBilingualWindowTest):
    def test_folded_reply_commits_one_bilingual_group(self):
        ja=("お湯を少し冷ましてね。","お茶を一分待とう。")
        zh=("先让水稍微凉一点。","泡茶等一分钟。")
        self.window.voiced.set(False)
        self.responses.put(({"ja":"\\r\\n".join(ja),"zh":"\\n".join(zh)},False))
        self.send()
        self.wait(lambda:not self.window.busy)
        self.assertEqual(len(self.requests),1)
        self.assertEqual(len([kind for kind,_ in self.events if kind=="line"]),1)
        self.assertEqual(self.rows(),[(QUESTION,"".join(ja)+"｜"+"".join(zh),"done")])
        self.assertFalse(self.window.entry.get())
        self.submit.assert_not_called()
        self.voice.assert_not_called()
        self.output.assert_not_called()
        self.microphone.assert_not_called()
"""


def digest(raw):
    return sha256(raw).hexdigest()


def locked_file(name,pin):
    raw=preview._read_member(ROOT/name)
    if digest(raw)!=pin:
        raise ValueError("reviewed input changed: "+name)
    return raw


def frozen():
    if checksum(PRIOR)!=PRIOR_PIN:
        raise ValueError("frozen .119 outer differs")
    with ZipFile(PRIOR) as archive:
        old,manager=archive.read(PRIOR_BUNDLE),archive.read(PRIOR_MANAGER)
    if {PRIOR_BUNDLE:digest(old),PRIOR_MANAGER:digest(manager)}!=LOCKED_BASE:
        raise ValueError("frozen .119 inner/manager differs")
    with ZipFile(BytesIO(old)) as archive:
        manifest=json.loads(archive.read("manifest.json"))
        paths={row["path"] for row in manifest["files"]}
        if (manifest["version"]!=PRIOR_VERSION or len(paths)!=len(manifest["files"]) or len(paths)!=98
                or len(archive.namelist())!=99 or set(archive.namelist())!=paths|{"manifest.json"}):
            raise ValueError("frozen .119 manifest inventory differs")
        baseline={row["path"]:archive.read(row["path"]) for row in manifest["files"]}
        if any(len(baseline[row["path"]])!=row["size"] or digest(baseline[row["path"]])!=row["sha256"]
               for row in manifest["files"]):
            raise ValueError("frozen .119 member differs")
    return old,manager,baseline


def normalized(raw):
    return raw.decode("utf-8-sig").replace("\r\n","\n")


def as_old_eol(text,old):
    return ("\r\n" if b"\r\n" in old else "\n").join(text.split("\n")).encode("utf8")


def replace_one(text,old,new):
    if text.count(old)!=1:
        raise ValueError("ambiguous or missing reviewed replacement anchor")
    return text.replace(old,new)


def start_once(text,anchor):
    if text.count(anchor)!=1:
        raise ValueError("ambiguous or missing reviewed range anchor")
    return text.index(anchor)


def block(text,first,last):
    a=start_once(text,first)
    b=text.index(last,a+len(first))
    return text[a:b]


def event_case(text,anchor):
    a=start_once(text,anchor)
    tail=text[a+len(anchor):]
    end=re.search(r"^        (?:elif |else:|def )",tail,re.M)
    if end is None:
        raise ValueError("missing reviewed Tk event boundary")
    return text[a:a+len(anchor)+end.start()]


def project_changes(baseline):
    source={name:locked_file(name,pin) for name,pin in SOURCE.items()}
    session="amadeus/session.py"
    old,now=(normalized(d[session]) for d in (baseline,source))
    s=replace_one(old,"from .providers import Mock\n",
                  "from .providers import Mock\nfrom .local import BilingualReplyRejected, Ollama\n")
    rejected="            except BilingualReplyRejected as exc:\n"
    existing="            except Refused as exc:\n"
    s=replace_one(s,existing,block(now,rejected,existing)+existing)
    desk="amadeus/desktop.py"
    old,now=(normalized(d[desk]) for d in (baseline,source))
    greeting=block(now,"LOCAL_WAIT = ","VOICE_WAIT = ")
    desktop=replace_one(old,block(old,"LOCAL_WAIT = ","VOICE_WAIT = "),greeting)
    desktop=replace_one(desktop,"            self.pending_local_draft = text\n",
                        "            self.pending_local_draft = text, self.compose_revision\n")
    desktop=replace_one(desktop,event_case(old,'        elif kind == "error":\n'),
                        event_case(now,'        elif kind in ("error", "local_bilingual_rejected"):\n'))
    changes={"amadeus/local.py":source["amadeus/local.py"],session:as_old_eol(s,baseline[session]),
             desk:as_old_eol(desktop,baseline[desk])}
    if {n:digest(raw) for n,raw in changes.items()}!=REVIEWED:
        raise ValueError("mixed-source destination differs from reviewed projection")
    for name,raw in changes.items():
        ast.parse(normalized(raw),filename=name)
    return changes


def stage_product(stage,baseline):
    members={**baseline,**project_changes(baseline)}
    for name,raw in sorted(members.items()):
        put(stage/name,raw)
    for option in ([],["--manager"]):
        subprocess.run([sys.executable,"-I","-B","-X","utf8",
                        str(stage/"tools/build_windows_preview.py"),"--version",VERSION,*option],
                       cwd=stage,check=True,timeout=90)
    return stage/"build/windows-preview"


def review(bundle,baseline):
    assert_members(bundle,set(baseline),VERSION)
    with ZipFile(bundle) as archive:
        delta={n:digest(archive.read(n)) for n in baseline if archive.read(n)!=baseline[n]}
    if delta!=REVIEWED:
        raise ValueError("non-reviewed product members differ")


def verify(artifact,review_dir,older,older_manager,baseline):
    if PIN and checksum(artifact)!=PIN:
        raise ValueError("outer checksum differs from frozen .120")
    with ZipFile(artifact) as archive:
        names={BUNDLE,MANAGER,"README.md"}
        if set(archive.namelist())!=names|{"SHA256SUMS.json"} or len(archive.namelist())!=4:
            raise ValueError("unexpected outer inventory")
        sums=json.loads(archive.read("SHA256SUMS.json"))
        if set(sums)!=names:
            raise ValueError("unexpected outer checksums")
        for name,expected in sums.items():
            raw=archive.read(name)
            if digest(raw)!=expected or (name==MANAGER and raw!=older_manager):
                raise ValueError("outer payload or locked manager changed")
            put(review_dir/name,raw)
    put(review_dir/PRIOR_BUNDLE,older)
    review(review_dir/BUNDLE,baseline)
    print(json.dumps({"outer_sha256":checksum(artifact),"members":len(baseline),"delta":REVIEWED,"sums":sums}),flush=True)

    def installed_check(execute,installed,env,case):
        harness=case/"fixture"
        put(harness/"tests/__init__.py",b"")
        for path,pin in TESTS.items():
            put(harness/path,locked_file(path,pin))
        ast.parse(MULTILINE,filename="synthetic multiline harness")
        put(harness/"tests/test_installed_multiline.py",MULTILINE.encode("utf8"))
        checks={}
        for module,expected in (
            ("test_local_bilingual_layout",6),("test_local_bilingual_window",4),
            ("test_installed_multiline.InstalledMultiline.test_folded_reply_commits_one_bilingual_group",1),
        ):
            cmd=[sys.executable,"-I","-B","-X","utf8","-c",FIXTURE,str(harness),f"tests.{module}"]
            actual=json.loads(execute(cmd,installed,env).splitlines()[-1])["checks"]
            if actual!=expected:
                raise ValueError("incorrect installed test count")
            checks[module.split(".")[0]]=actual
        return {"installed_checks":checks,"folded_reply_committed_one_group":True,"real_devices_or_network":False}

    evidence=run(review_dir/MANAGER,review_dir/PRIOR_BUNDLE,review_dir/BUNDLE,
                 private_probe=True,installed_check=installed_check)
    print(json.dumps(evidence),flush=True)


def main():
    p=ArgumentParser(description=__doc__)
    p.add_argument("--replay",action="store_true")
    args=p.parse_args()
    old,manager,baseline=frozen()
    if not args.replay and OUTER.exists():
        raise SystemExit("preview already exists; use --replay")
    with TemporaryDirectory(dir=ROOT/"build",prefix=".windows-bilingual120-") as temp:
        stage=Path(temp)
        if args.replay:
            if not PIN:
                raise ValueError("preview pin is not frozen")
            verify(OUTER,stage/"review",old,manager,baseline)
            return
        dist=stage_product(stage,baseline)
        review(dist/BUNDLE,baseline)
        payload={n:preview._read_member(dist/n) for n in (BUNDLE,MANAGER)}
        payload["README.md"]=GUIDE.encode("utf8")
        payload["SHA256SUMS.json"]=(json.dumps({n:digest(b) for n,b in sorted(payload.items())},
                                              indent=2)+"\n").encode("utf8")
        candidate=stage/OUTER.name
        with ZipFile(candidate,"x") as archive:
            for name,raw in sorted(payload.items()):
                preview._zip_entry(archive,name,raw)
        verify(candidate,stage/"review",old,manager,baseline)
        preview._walk(OUTER.parent.parent,True)
        OUTER.parent.mkdir(exist_ok=True)
        publish([(candidate,OUTER)])
        print(OUTER.relative_to(ROOT))


if __name__=="__main__":
    main()
