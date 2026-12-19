"""Explicit portable preview assets; no imports or binaries from material roots."""
import argparse
import http.client
from hashlib import sha256
import json
import math
import os
from time import monotonic
from pathlib import Path
from tempfile import TemporaryDirectory

from .windows_release import ReleaseError, _chain, fixed_material_location
from .avatar import KURISU, RUNTIME, ROOT

F1 = {
    "config.json": "4099082b107a9d4029849ac76b89eca65e03732660969c2babe5bf308c7357f2",
    "onnx/duration_predictor.onnx": "c3eb91414d5ff8a7a239b7fe9e34e7e2bf8a8140d8375ffb14718b1c639325db",
    "onnx/text_encoder.onnx": "c7befd5ea8c3119769e8a6c1486c4edc6a3bc8365c67621c881bbb774b9902ff",
    "onnx/tts.json": "42078d3aef1cd43ab43021f3c54f47d2d75ceb4e75f627f118890128b06a0d09",
    "onnx/unicode_indexer.json": "9bf7346e43883a81f8645c81224f786d43c5b57f3641f6e7671a7d6c493cb24f",
    "onnx/vector_estimator.onnx": "883ac868ea0275ef0e991524dc64f16b3c0376efd7c320af6b53f5b780d7c61c",
    "onnx/vocoder.onnx": "085de76dd8e8d5836d6ca66826601f615939218f90e519f70ee8a36ed2a4c4ba",
    "voice_styles/F1.json": "bbdec6ee00231c2c742ad05483df5334cab3b52fda3ba38e6a07059c4563dbc2",
}


def material_root(value, forbidden=()):
    supplied = Path(value)
    if ".." in supplied.parts:
        raise ReleaseError("素材目录不得含上级跳转。")
    directory = supplied.absolute()
    fixed_material_location(directory)
    # Check lexical user selections; never resolve a reparse point into a usable path.
    for location in directory.parts[1:]:
        if ":" in location or location.rstrip(" .") != location:
            raise ReleaseError("素材目录路径不是普通本机目录。")
    for blocked in forbidden:
        blocked = Path(blocked).absolute()
        if directory == blocked or directory.is_relative_to(blocked):
            raise ReleaseError("不可从已安装预览或普通应用数据目录读取素材。")
    _chain(directory)
    if not directory.is_dir():
        raise ReleaseError("未找到指定素材目录。")
    return directory


def _load(directory, name, digest, limit):
    from tools.build_windows_preview import _windows_read
    path = directory.joinpath(*name.split("/"))
    try:
        raw = _windows_read(path, limit)
    except (OSError, ValueError):
        raise ReleaseError("本机素材缺失或不是核验过的普通文件：" + name) from None
    if len(raw) > limit or sha256(raw).hexdigest() != digest:
        raise ReleaseError("本机素材与指定版本不匹配：" + name)
    return raw


def load(directory, staging=None):
    # Packaged application files are the only source of app renderer code.
    view = ROOT / "clients/live2d"
    files = {name:(view/name).read_bytes() for name in (
        "index.html","viewer.js","viewer.css","runtime-config.js")}
    for prefix, subdir, manifest in (("vendor","runtime",RUNTIME),("kurisu","kurisu",KURISU)):
        for name,digest in manifest.items():
            files[prefix+"/"+name] = _load(directory,"assets/live2d/"+subdir+"/"+name,digest,15*1024**2)
    for name,digest in F1.items():
        # Copy only verified immutable bytes to a disposable process-owned location.
        # The voice library never traverses the provided material tree.
        raw = _load(directory,"models/supertonic-3/"+name,digest,300*1024**2)
        if staging is not None:
            target = staging.joinpath(*name.split("/"))
            target.parent.mkdir(parents=True,exist_ok=True)
            with target.open("xb") as out:
                out.write(raw)
        del raw
    return files


class PortablePose:
    """Small packaged idle/envelope controller, never loads an external DLL."""
    def envelope(self, samples, rate):
        import numpy as np
        a = np.asarray(samples, dtype=np.float32)
        step = max(1, rate//100)
        return tuple(min(1.,float(np.max(np.abs(a[i:i+step])))*2) for i in range(0,len(a),step))

    def pose(self, elapsed, mode, affect, curve=None, media=-1):
        from .motion import Pose
        out = Pose()
        out.lids = 1
        out.breath = .5 + .35*math.sin(elapsed/1250)
        if curve and 0 <= media//10 < len(curve):
            out.mouth = curve[media//10]
        return out


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode",choices=("check","live2d","live2d-smoke","live2d-verify"))
    parser.add_argument("--material-root",required=True,type=Path)
    args=parser.parse_args(argv)
    try:
        directory=material_root(args.material_root, (ROOT,*[os.environ[k] for k in ("APPDATA","LOCALAPPDATA") if os.environ.get(k)]))
        if args.mode=="check":
            load(directory)
            from .avatar import find_browser
            from importlib.util import find_spec
            browser=bool(find_browser())
            voice_runtime=all(find_spec(item) is not None for item in ("supertonic","numpy","onnxruntime","sounddevice"))
            print(json.dumps({"pinned_live2d":True,"pinned_f1":True,"browser_found":browser,
                              "voice_modules_found":voice_runtime,"gemma_online":None,"device_verified":False}))
            return 0 if browser and voice_runtime else 2
        if args.mode=="live2d-verify":
            readiness=resident_check()
            if not readiness["ready_for_qualification"]:
                print(json.dumps({**readiness,"qualified":False,"inference_attempted":False}))
                return 3
        with TemporaryDirectory(prefix="amadeus-preview-materials-") as tmp:
            folder=Path(tmp)
            files=load(directory,folder/"f1")
            if args.mode=="live2d-verify":
                result=qualify(files,folder)
                print(json.dumps({**result, "resident_before":readiness["resident"]}))
                return 0 if all(result.values()) else 2
            if args.mode == "live2d-smoke":
                result=qualify(files,folder,fixture=True)
                print(json.dumps({"synthetic_fixture":True,**result}))
                return 0 if all(result.values()) else 2
            return launch_window(args.mode,files,folder)
    except (ReleaseError, OSError, ValueError) as exc:
        print("Portable materials unavailable: "+str(exc))
        return 2



def resident_check():
    """Allow only the installed target, without replacing another loaded runner."""
    from .local import GEMMA
    from .local_readiness import _get, inspect
    readiness = inspect(GEMMA)
    if readiness.service != "responsive" or readiness.installed is not True or readiness.resident is None:
        return {"service":readiness.service,"installed":readiness.installed,"resident":readiness.resident,
                "ready_for_qualification":False}
    # The one explicit verification may load this already installed model.
    # Never displace a different resident model or an incompatible runner.
    try:
        models = _get("/api/ps")["models"]
        same = isinstance(models,list) and all(
            (row.get("model",row.get("name")) or "").casefold()==GEMMA.casefold()
            and row.get("context_length")==8192 for row in models)
    except (OSError, http.client.HTTPException, ValueError, KeyError, TypeError, AttributeError):
        same = False
    return {"service":readiness.service,"installed":True,"resident":readiness.resident,"ready_for_qualification":same}


class SilentDriver:
    """Exercise the actual Output callback against disposable PCM, never a device."""
    class CallbackStop(Exception):
        pass
    class CallbackAbort(Exception):
        pass
    class PortAudioError(Exception):
        pass

    def __init__(self):
        self.frames = 0
        self.signalled = False

    def OutputStream(self, *, samplerate, blocksize, callback, finished_callback, **_):
        from threading import Event, Thread
        from time import perf_counter
        from types import SimpleNamespace
        import numpy as np
        owner=self
        class SilentStream:
            stop=Event()
            worker=None

            def start(self):
                def run():
                    try:
                        out=np.zeros((blocksize,1),dtype=np.float32)
                        while not self.stop.is_set():
                            now=perf_counter()
                            try:
                                callback(out,blocksize,SimpleNamespace(currentTime=now,outputBufferDacTime=now),None)
                            except owner.CallbackAbort:
                                return
                            except owner.CallbackStop:
                                owner.frames+=blocksize
                                owner.signalled |= bool(np.any(np.abs(out)>.001))
                                self.stop.wait(blocksize/samplerate)
                                return
                            owner.frames+=blocksize
                            owner.signalled |= bool(np.any(np.abs(out)>.001))
                            self.stop.wait(blocksize/samplerate)
                    finally:
                        finished_callback()
                self.worker=Thread(target=run,daemon=True)
                self.worker.start()

            def abort(self):
                self.stop.set()

            def close(self):
                self.stop.set()
                if self.worker:
                    self.worker.join(1)
        return SilentStream()



def close_owned_browser(avatar, profile):
    """Ask the owned Edge instance to shut down without generating crash dumps."""
    import base64
    from hashlib import sha1
    import re
    import secrets
    import socket

    proc=avatar.process
    if proc is None or proc.poll() is not None:
        return
    try:
        clock=(profile/"DevToolsActivePort").read_text("ascii").splitlines()
        if (len(clock)!=2 or not re.fullmatch(r"[0-9]{1,5}",clock[0])
                or not re.fullmatch(r"/devtools/browser/[0-9a-fA-F-]{36}",clock[1])):
            return
        port,path=int(clock[0]),clock[1]
        nonce=base64.b64encode(secrets.token_bytes(16)).decode("ascii")
        accept=base64.b64encode(sha1((nonce+"258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode("ascii")).digest())
        with socket.create_connection(("127.0.0.1",port),timeout=1) as conn:
            conn.sendall((f"GET {path} HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nConnection: Upgrade\r\n"
                          f"Upgrade: websocket\r\nSec-WebSocket-Version: 13\r\nSec-WebSocket-Key: {nonce}\r\n\r\n").encode("ascii"))
            with conn.makefile("rb") as headers:
                status=headers.readline(256)
                if not status.startswith(b"HTTP/1.1 101 "):
                    return
                seen=False
                for _ in range(24):
                    line=headers.readline(512)
                    if line==b"\r\n":
                        break
                    if line.lower().startswith(b"sec-websocket-accept:"):
                        seen=line.partition(b":")[2].strip()==accept
                else:
                    return
                if not seen:
                    return
                payload=b'{"id":1,"method":"Browser.close"}'
                mask=secrets.token_bytes(4)
                conn.sendall(bytes((0x81,0x80|len(payload)))+mask
                             +bytes(c^mask[i%4] for i,c in enumerate(payload)))
                proc.wait(timeout=5)
    except (OSError,ValueError,UnicodeError):
        return
    except Exception as exc:
        import subprocess
        if not isinstance(exc,subprocess.TimeoutExpired):
            raise

def qualify(files, folder, *, fixture=False):
    import subprocess
    import sqlite3
    import tkinter as tk
    from contextlib import closing
    from time import perf_counter
    from unittest.mock import patch
    from .avatar import command,find_browser
    from .core import Refused
    from .desktop import Window
    from .local import GEMMA,Ollama
    from .motion import Output
    from .persona import pair
    from .providers import Mock
    from .session import Session

    class VerificationGemma(Ollama):
        def stream_with_preview(self,body,emit,preview,cancelled):
            if not resident_check()["ready_for_qualification"]:
                raise Refused("Gemma residency changed before the test.")
            request=json.loads(body)
            request["options"]["num_predict"]=96
            return super().stream_with_preview(json.dumps(request,ensure_ascii=False).encode(),emit,None,cancelled)

    root=tk.Tk()
    root.withdraw()
    driver=SilentDriver()
    output=Output(PortablePose(),driver=driver)
    errors=[]
    root.report_callback_exception=lambda _kind, value, _tb:errors.append(value)
    session=Session(folder/"qualification.sqlite3",Mock(0) if fixture else VerificationGemma(GEMMA),motion=True,persona="kurisu-v3")
    with patch.object(Window,"show_avatar",lambda _:None):
        window=Window(root,session,live2d=True,installed_preview=(files,folder/"f1",output.controller))
    window.speaker.sink=output
    provider_key="mock_session" if fixture else "real_gemma"
    result={provider_key:False,"valid_bilingual":False,"f1_pcm_silent":False,"live2d_render":False,"published_pcm_mouth":False}
    started=False
    profile=folder/"edge-qualification"
    def close_window():
        if window.avatar:
            close_owned_browser(window.avatar,profile)
        window.close()
    try:
        avatar=window.avatar
        if not avatar:
            return result
        avatar.output=output
        argv=command(find_browser(),str(folder/"edge-readiness"),avatar.host.url,headless=True)
        probe=subprocess.run([*argv[:-1],"--dump-dom","--virtual-time-budget=6000",argv[-1]],
                             stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,timeout=25,check=False)
        result["live2d_render"] = probe.returncode==0 and b'data-ready="true"' in probe.stdout
        if not result["live2d_render"]:
            return result
        browser=command(find_browser(),str(profile),avatar.host.url,headless=True)
        avatar.process=subprocess.Popen([*browser[:-1],"--disable-breakpad","--disable-crash-reporter","--remote-debugging-port=0",browser[-1]],
                                        stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,
                                        creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
        # Only numeric PCM-driven poses are observed, not captured system audio.
        commit=avatar.host.update
        def observe(pose):
            if pose.mouth > .02 and output.active is not None:
                result["published_pcm_mouth"]=True
            commit(pose)
        avatar.host.update=observe
        deadline=perf_counter()+130
        def step():
            nonlocal started
            if errors or perf_counter()>=deadline:
                close_window()
                return
            if not started and not window.busy:
                started=True
                window.entry.insert(0,"请用一句日语回答，并给一句简体中文翻译：纸飞机为什么能滑行？")
                window.send_btn.invoke()
            elif started and not window.busy and driver.signalled and output.active is None:
                with closing(sqlite3.connect(session.path)) as db:
                    rows=db.execute("SELECT answer,provider,card FROM turns WHERE status='done'").fetchall()
                if len(rows)==1 and rows[0][1:]==("mock" if fixture else "ollama","kurisu-v3"):
                    result[provider_key]=True
                    try:
                        ja,zh=pair(rows[0][0])
                        import re
                        result["valid_bilingual"]=bool(re.search("[ぁ-ヶ]",ja) and re.search("[一-龯]",zh)
                                                       and zh in window.log.get("1.0","end"))
                    except ValueError:
                        pass
                result["f1_pcm_silent"]=driver.frames>0
                close_window()
                return
            root.after(20,step)
        root.after(50,step)
        root.mainloop()
        return result
    finally:
        if avatar and not avatar.host.closed:
            close_window()
        elif not avatar:
            close_window()
        window.speaker.close()
        session.worker.join(2)

def launch_window(mode, files, folder):
    import tkinter as tk
    from .avatar import find_browser
    from .desktop import Window
    from .local import GEMMA, Ollama
    from .session import Session

    if mode != "live2d" or not find_browser():
        raise ReleaseError("未找到受支持的本机浏览器。")
    root=tk.Tk()
    session=Session(folder/"preview.sqlite3",Ollama(GEMMA),motion=True,persona="kurisu-v3")
    window=Window(root,session,live2d=True,installed_preview=(files,folder/"f1",PortablePose()))
    try:
        root.mainloop()
    finally:
        window.speaker.close()
        session.worker.join(2)
    return 0


if __name__=="__main__":
    raise SystemExit(main())
