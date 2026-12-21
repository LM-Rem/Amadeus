"""Build one reviewed and independently installed .119 Windows picture preview."""
from argparse import ArgumentParser
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from research.clients.windows_source_delivery import ROOT, assert_members, checksum, snapshot
from research.clients.windows_preview_roundtrip import run
from research.clients.windows_input_preview import (
    OUTER as PRIOR, PIN as PRIOR_PIN, BUNDLE as PRIOR_BUNDLE, MANAGER as PRIOR_MANAGER, VERSION as PRIOR_VERSION,
    GUIDE as PRIOR_GUIDE, GUARD, MANAGER_PROBE, RUNTIME_PROBE,
)
from tools import build_windows_preview as preview
from tools.build_windows_daily_candidate import publish, put

VERSION = "0.1.0-preview.119"
BUNDLE = f"Amadeus-{VERSION}.zip"
MANAGER = f"Amadeus-Manager-{VERSION}.pyz"
OUTER = ROOT/"build/windows-picture-preview"/f"Amadeus-Windows-Pictures-{VERSION}.zip"
PIN = "d808d9dfc1185251279f5d584d3b78e8fc1f2543f6c129ca9d3ea21879c9c678"
REVIEWED = {
    "amadeus/document_input.py": "6ecfa321313d8432303bd6b620d3ac84244270612eb58f99204ec7405a13f232",
    "amadeus/pictures.py": "5ec347cbd7675ea2c1948cc9fe925d1da54600cfe76cce881ae024f05e87ca32",
    "doc/P1使用手册.md": "f2614c3fca40dfe5ece9ea570cbb2be359b364a379332a179d7d9b0ff23671e7",
}
GUIDE = (PRIOR_GUIDE.replace("本机输入试用 .118","本机图片试用 .119")
         .replace("不替换 .117 或日常默认","不替换 .118 或日常默认")
         .replace(PRIOR_VERSION,VERSION).replace("AmadeusTrial118","AmadeusTrial119")
         .replace("把 .118 的参数","把 .119 的参数")) + """
## 本机图片

打开 Gemma 窗口，点击「选图片」并选择本机固定磁盘上的 PNG 或 JPEG（JPEG 需要本机 Pillow）。先预览，需要时裁剪，然后明确点发送。网络／映射／可移动来源、链接及云占位不读取；失败后输入框的文字仍在。发送选区时只使用你确认的裁剪像素，本机历史能核对该轮图片副本。没有自动看屏幕，也不打包图片、模型或已有档案。
"""

JOURNEY = GUARD + """
from base64 import b64decode
from pathlib import Path
from unittest.mock import patch
import io, json, tkinter as tk, unittest
from PIL import Image

sys.path[:0]=[str(Path.cwd()),sys.argv[1]]
from amadeus import desktop, document_input, pictures
from tests.test_picture_crop import PictureCropTest, MARK, QUESTION
for module in (desktop,document_input,pictures):
    assert Path(module.__file__).resolve().parent.parent==Path.cwd()

class PictureJourney(PictureCropTest):
    def test_installed_flow(self):
        self.assertEqual(float(self.root.attributes("-alpha")),0)
        with patch.object(desktop.filedialog,"askopenfilename",return_value=r"\\\\fixture.invalid\\share\\fixture.png"), \
             patch.object(desktop.messagebox,"showerror") as error:
            self.win.picture_btn.invoke()
        self.assertEqual(error.call_args.args[0],"图片未发送")
        self.assertIsNone(self.win.picture_dialog)
        self.assertEqual(self.win.entry.get(),QUESTION)
        self.assertFalse(self.requests)
        self.assertEqual(self.contents(),([],[]))

        # Original product Tk harness: actual fixed-disk PNG, rendered preview,
        # in-window selection, original changed after the selection, explicit save.
        self.test_crop_only_transmits_and_persists_the_exact_scaled_png_rectangle()
        self.assertEqual(len(self.requests),1)

        self.file=self.file.with_suffix(".JPG")
        jpeg=Image.new("RGB",(100,60),(220,14,18))
        jpeg.paste((20,40,233),(50,0,100,60))
        exif=jpeg.getexif()
        exif[274]=6
        exif[270]=MARK.decode()
        jpeg.save(self.file,format="JPEG",subsampling=0,quality=96,exif=exif)
        original=self.file.read_bytes()
        jpeg_question="只看当前确认的合成图片的蓝区。"
        self.assertFalse(self.win.entry.get())
        self.win.entry.insert(0,jpeg_question)
        view=self.open()
        self.assertEqual(float(view.attributes("-alpha")),0)
        self.assertEqual(self.displayed(view)["text"],"60 × 100")
        crop=self.start_crop(view,(11,55),(49,85))
        self.assertEqual(float(crop.attributes("-alpha")),0)
        self.button(crop,"应用选区").invoke()
        self.assertEqual(self.displayed(view)["text"],"38 × 30")
        self.assertEqual(len(self.requests),1)
        self.assertEqual(self.file.read_bytes(),original)
        self.button(view,"发送选区并保存问答").invoke()
        self.until(lambda:not self.win.busy)
        self.assertEqual(len(self.requests),2)
        sent=[]
        for call,want_size,want_text in zip(self.requests,((320,200),(38,30)),(QUESTION,jpeg_question),strict=True):
            user=call["messages"][-1]
            self.assertEqual(user["content"],want_text)
            raw,=user["images"]
            data=b64decode(raw,validate=True)
            self.assertEqual(pictures.dimensions(data),want_size)
            self.assertNotIn(MARK,data)
            self.assertNotIn(self.file.name,json.dumps(call))
            sent.append(raw)
        pix=tk.PhotoImage(master=self.root,data=b64decode(sent[-1]),format="png")
        r,g,b=pix.get(18,14)
        self.assertTrue(r<30 and g<50 and b>220)
        thumbs,questions=self.contents()
        self.assertEqual(thumbs,[(raw,) for raw in sent])
        self.assertEqual(questions,[("【图片】"+QUESTION,),("【图片】"+jpeg_question,)])

        with patch.object(desktop.simpledialog,"askstring",return_value="合成图片"):
            self.win.find()
        self.until(lambda:not self.win.busy)
        history,=[w for w in self.root.winfo_children()
                  if isinstance(w,tk.Toplevel) and w.title().startswith("历史原文")]
        self.assertEqual(float(history.attributes("-alpha")),0)
        log,=[w for w in history.winfo_children() if isinstance(w,tk.Text)]
        text=log.get("1.0","end")
        self.assertEqual(text.count("查看图片副本"),2)
        self.assertTrue(all(x in text for x in (QUESTION,jpeg_question)))
        history.destroy()
        self.win.start("view_picture",2)
        self.until(lambda:not self.win.busy)
        viewer,=[w for w in self.root.winfo_children()
                 if isinstance(w,tk.Toplevel) and any(isinstance(x,tk.Label) and x["image"]
                                                       for x in w.winfo_children())]
        self.assertEqual(float(viewer.attributes("-alpha")),0)
        opened,=[w for w in viewer.winfo_children() if isinstance(w,tk.Label) and w["image"]]
        self.assertEqual((opened.image.width(),opened.image.height()),(38,30))
        viewer.destroy()
        self.assertEqual(len(self.requests),2)

suite=unittest.TestSuite([PictureJourney("test_installed_flow")])
status=unittest.TextTestRunner(verbosity=2).run(suite)
if not status.wasSuccessful() or status.skipped:
    raise SystemExit(1)
print(json.dumps({"same_window":True,"rejected_selection_kept_text":True,
                  "confirmed_png_and_jpeg":2,"history_links_and_opened_crop":True,
                  "synthetic_requests":2,"visible_windows":False}))
"""


def frozen():
    if checksum(PRIOR)!=PRIOR_PIN:
        raise ValueError("frozen .118 differs")
    with ZipFile(PRIOR) as archive:
        older,manager=archive.read(PRIOR_BUNDLE),archive.read(PRIOR_MANAGER)
    with ZipFile(BytesIO(older)) as z:
        baseline={row["path"]:row["sha256"] for row in json.loads(z.read("manifest.json"))["files"]}
    if len(baseline)!=98:
        raise ValueError("frozen allowlist differs")
    return older,manager,baseline


def review(bundle,baseline):
    assert_members(bundle,set(baseline),VERSION)
    with ZipFile(bundle) as archive:
        actual={name:sha256(archive.read(name)).hexdigest() for name in baseline}
    if {name:h for name,h in actual.items() if h!=baseline[name]}!=REVIEWED:
        raise ValueError("source content differs from audited .119 delta")


def verify(artifact,review_dir,older,older_manager,baseline):
    if PIN and checksum(artifact)!=PIN:
        raise ValueError("outer checksum differs from frozen .119")
    with ZipFile(artifact) as archive:
        names={BUNDLE,MANAGER,"README.md"}
        if set(archive.namelist())!=names|{"SHA256SUMS.json"} or len(archive.namelist())!=4:
            raise ValueError("unexpected outer inventory")
        sums=json.loads(archive.read("SHA256SUMS.json"))
        if set(sums)!=names:
            raise ValueError("incorrect checksum inventory")
        for name,digest in sums.items():
            raw=archive.read(name)
            if sha256(raw).hexdigest()!=digest or (name==MANAGER and raw!=older_manager):
                raise ValueError("outer payload checksum or reviewed manager differs")
            put(review_dir/name,raw)
    review(review_dir/BUNDLE,baseline)
    put(review_dir/PRIOR_BUNDLE,older)
    print(json.dumps({"outer_sha256":checksum(artifact),"inventory":98,"changes":3,"sha256":sums}),flush=True)

    base=[sys.executable,"-I","-B","-X","utf8"]
    def command(execute,cwd,env,*args):
        return json.loads(execute([*base,*map(str,args)],cwd,env).splitlines()[-1])

    def installed_check(execute,installed,env,case):
        harness=case/"fixture"
        put(harness/"tests/__init__.py",b"")
        n="tests/test_picture_crop.py"
        put(harness/n,preview._read_member(ROOT/n))
        flow=command(execute,installed,env,"-c",JOURNEY,harness)
        asr,bad,assets,store=(case/n for n in ("ASR 合成","bad bytes","role stub","chosen models 合成"))
        for folder in (asr,bad,assets,store):
            folder.mkdir()
        for directory,model in ((asr,b"synthetic model"),(bad,b"wrong bytes")):
            put(directory/"tokens.txt",b"synthetic text")
            put(directory/"model.int8.onnx",model)
        dispatch=command(execute,case,env,"-c",MANAGER_PROBE,case/"copy/manager.pyz",installed.parent.parent,
                         installed,asr,bad,assets,store,PRIOR_VERSION)
        runtime=command(execute,installed,env,"-c",RUNTIME_PROBE,json.dumps(dispatch),asr)
        return {"picture_journey":flow,"installed_soft_asr":runtime,
                "invalid_asr_path_kept_typing":dispatch["invalid_path_to_type"]}

    def after_rollback(execute,case,root,old,new,env,make_visible):
        expected={"model_store":str(case/"chosen models 合成")}
        legacy=case/PRIOR_MANAGER
        put(legacy,older_manager)
        def cli(manager,*args):
            return command(execute,case,env,manager,"--root",root,*args)
        if cli(legacy,"verify",review_dir/PRIOR_BUNDLE)["verified"]!=old:
            raise RuntimeError("exact .118 manager no longer verifies old package")
        if cli(legacy,"activate",old)!={"active":old} or cli(legacy,"model-store","show")!=expected:
            raise RuntimeError("old package or isolated settings not recoverable")
        make_visible(new)
        if cli(case/"copy/manager.pyz","model-store","show")!=expected:
            raise RuntimeError("settings changed after return to .119")
        return {"actual_older_manager_verified":True,"isolated_model_store_survived":True}

    evidence=run(review_dir/MANAGER,review_dir/PRIOR_BUNDLE,review_dir/BUNDLE,
                 private_probe=True,installed_check=installed_check,return_check=after_rollback)
    print(json.dumps(evidence),flush=True)


def main():
    p=ArgumentParser(description=__doc__)
    p.add_argument("--replay",action="store_true")
    args=p.parse_args()
    old,manager,baseline=frozen()
    if not args.replay and OUTER.exists():
        raise SystemExit("preview already exists; use --replay")
    with TemporaryDirectory(dir=ROOT/"build",prefix=".windows-picture119-") as temp:
        stage=Path(temp)
        if args.replay:
            if not PIN:
                raise ValueError("preview pin not frozen")
            verify(OUTER,stage/"review",old,manager,baseline)
            return
        snapshot(stage,set(baseline),VERSION)
        dist=stage/"build/windows-preview"
        review(dist/BUNDLE,baseline)
        payload={n:preview._read_member(dist/n) for n in (BUNDLE,MANAGER)}
        payload["README.md"]=GUIDE.encode("utf8")
        payload["SHA256SUMS.json"]=(json.dumps({n:sha256(b).hexdigest() for n,b in sorted(payload.items())},
                                              indent=2)+"\n").encode("utf8")
        candidate=stage/OUTER.name
        with ZipFile(candidate,"x") as z:
            for name,raw in sorted(payload.items()):
                preview._zip_entry(z,name,raw)
        verify(candidate,stage/"review",old,manager,baseline)
        preview._walk(OUTER.parent.parent,True)
        OUTER.parent.mkdir(exist_ok=True)
        publish([(candidate,OUTER)])
        print(OUTER.relative_to(ROOT))


if __name__=="__main__":
    main()
