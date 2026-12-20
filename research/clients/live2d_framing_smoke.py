"""One local-only native Chromium run plus a different cold profile; no audio or user DB."""
import json
import os
from pathlib import Path
from queue import Empty, Queue
import shutil
import subprocess
from tempfile import TemporaryDirectory
from threading import Thread
from time import monotonic
from types import SimpleNamespace

from amadeus.avatar import AvatarHost, FIELDS, NEUTRAL, load_files, find_browser, command
from amadeus.windows_material import close_owned_browser

HERE = Path(__file__).resolve().parent


def trial(node, browser, host, parent, scope):
    directory = parent / scope
    argv = command(browser,str(directory),host.url,headless=True)
    flags = ["--remote-debugging-port=0","--remote-debugging-address=127.0.0.1",
             "--disable-breakpad","--disable-crash-reporter","--no-pings",
             "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1",
             "--proxy-server=http://127.0.0.1:1","--proxy-bypass-list=127.0.0.1"]
    hidden = getattr(subprocess,"CREATE_NO_WINDOW",0)
    renderer = subprocess.Popen([*argv[:-1],*flags,argv[-1]],stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL,creationflags=hidden)
    probe = None
    messages = Queue()
    reader = None
    report = None
    diagnostics = []
    try:
        probe = subprocess.Popen([node,str(HERE/"live2d_framing_probe.mjs"),str(directory),host.url,str(parent),scope],
                                 stdout=subprocess.PIPE,stderr=subprocess.STDOUT,creationflags=hidden,text=True,
                                 encoding="utf-8",errors="replace")
        def pipe():
            for line in probe.stdout:
                messages.put(line)
            messages.put(None)
        reader = Thread(target=pipe,daemon=True)
        reader.start()
        deadline = monotonic()+42
        while monotonic()<deadline:
            try:
                line=messages.get(timeout=.25)
            except Empty:
                continue
            if line is None:
                break
            try:
                item=json.loads(line)
            except ValueError:
                diagnostics.append(line)
                continue
            if item.get("event")=="neutral":
                assert scope=="primary"
                host.reset()
            else:
                report=item
        if probe.poll() is None:
            probe.wait(timeout=2)
        if probe.returncode or report is None:
            raise RuntimeError("No verified report from the owned renderer. "+"".join(diagnostics)[-1800:])
        return report
    finally:
        if probe is not None:
            if probe.poll() is None:
                probe.terminate()
                probe.wait(3)
            if reader is not None:
                reader.join(2)
            if probe.stdout:
                probe.stdout.close()
        try:
            close_owned_browser(SimpleNamespace(process=renderer),directory)
        finally:
            if renderer.poll() is None:
                renderer.terminate()
                try:
                    renderer.wait(3)
                except subprocess.TimeoutExpired:
                    renderer.kill()
                    renderer.wait(3)


def compare(parent):
    from PIL import Image, ImageChops

    def file(name):
        with Image.open(parent/(name+".png")) as img:
            return img.convert("RGB")

    def figure(name,background):
        d=ImageChops.difference(file(name),file(background))
        dr,dg,db=d.split()
        maximum=ImageChops.lighter(dr,ImageChops.lighter(dg,db))
        mask=maximum.point(lambda value:255 if value>20 else 0)
        return mask.histogram()[255],mask.getbbox()

    figures={name:figure(name,bg) for name,bg in (
        ("fit","bg"),("half","bg"),("close","bg"),("restored","bg"),("cold","bg"),
        ("small_close","small_bg"),("wide_half","wide_bg"))}
    available={key:pair for key,pair in figures.items() if pair[0]>13000 and pair[1] is not None}
    assert available==figures,figures
    counts={mode:pair[0] for mode,pair in figures.items()}
    assert counts["fit"]*1.13<counts["half"]<counts["close"]*.88,figures
    assert figures["half"][1][1]>=4 and figures["close"][1][1]>=8,figures
    base=counts["fit"]
    assert all(abs(counts[mode]-base)/base <.06 for mode in ("restored","cold")),figures
    return figures


def main():
    if os.name!="nt":
        raise RuntimeError("Native Windows renderer smoke only.")
    node=shutil.which("node.exe")
    if not node:
        raise RuntimeError("A local Node with WebSocket support is required.")
    files=load_files()
    browser=find_browser()
    with TemporaryDirectory(prefix="amadeus-live2d-framing-") as temp:
        parent=Path(temp)
        host=AvatarHost(files)
        try:
            fields=list(NEUTRAL)
            fields[0]=.72
            host.update(SimpleNamespace(**dict(zip(FIELDS,fields,strict=True))))
            report=trial(node,browser,host,parent,"primary")
            assert isinstance(report["paths"],list) and set(report["paths"])<=(set(files)|{"pose.json"})
            assert json.loads(host.pose)==list(NEUTRAL)
            cold=trial(node,browser,host,parent,"cold")
            assert cold=={"cold":True,"params":report["params"]}
            stats=compare(parent)
        finally:
            host.close()
        assert not host.worker.is_alive()
        print(json.dumps({"local_runtime":True,"pose_routes_only":True,"cold_fit":True,
                          "parameter_binding":report["params"].split(),"foreground":stats},ensure_ascii=False))


if __name__=="__main__":
    main()
