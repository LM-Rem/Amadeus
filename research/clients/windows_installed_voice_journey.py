"""Fixed .119 installed voice journey: real CPU ASR, bounded synthetic rest."""
from contextlib import ExitStack, closing
from hashlib import sha256
from http.server import BaseHTTPRequestHandler, HTTPServer
import inspect
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Thread
from time import monotonic, sleep
from types import SimpleNamespace
from unittest.mock import patch
from zipfile import ZipFile


HERE = Path(__file__).resolve()
REPO = HERE.parents[2]
BUILD = REPO / "build"
VERSION = "0.1.0-preview.119"
OUTER = f"Amadeus-Windows-Pictures-{VERSION}.zip"
INNER = f"Amadeus-{VERSION}.zip"
MANAGER = f"Amadeus-Manager-{VERSION}.pyz"
PINS = {
    OUTER: "d808d9dfc1185251279f5d584d3b78e8fc1f2543f6c129ca9d3ea21879c9c678",
    INNER: "9a61419bfa11fd913549e9fd5c0835c3291944bb7193af3fc086ef55e5dd0461",
    MANAGER: "09e784a119e483c661b36634fd8766fdbf140bca279bb82ee61aa037ebeefc1a",
}
PACKAGE = BUILD / "windows-picture-preview" / OUTER
ASR = REPO / "models/sensevoice"
UTTERANCE = REPO / "research/voice/private/F1.wav"  # prior #12/#13 pinned synthetic input only
UTTERANCE_PIN = "a956e9929f45659a3e021b800e977cd921f23635e0126bafe304fe59ed601b5d"
HEARD = "こんにちは今日は何を調べますか"
EDIT = "　赤い帽子について。"
INTERRUPTED = "合成题：你怎么看星空？"
WIRE = "合成题：散步的时候你会看什么？"
PRIVATE = "合成私密边界专用文本。"
PAIRS = (("帽子が赤いね。", "帽子是红色的。"),
         ("形も面白いね。", "形状也很有意思。"),
         ("よく似合ってるよ。", "很适合你。"))
WIRE_PAIR = ("木漏れ日を見るよ。鳥の声も聞く。", "我会看树间漏下的阳光。也会听鸟鸣。")
LATE = "合成迟到内容不应出现。"
HOST = "127.0.0.1"


def file_digest(path):
    return sha256(path.read_bytes()).hexdigest()


def run():
    assert os.name == "nt" and file_digest(PACKAGE) == PINS[OUTER]
    assert not UTTERANCE.is_symlink() and UTTERANCE.is_file() and file_digest(UTTERANCE) == UTTERANCE_PIN
    assert all((ASR / name).is_file() and not (ASR / name).is_symlink()
               for name in ("model.int8.onnx", "tokens.txt"))
    start = monotonic()
    with TemporaryDirectory(prefix=".installed119-voice03-", dir=BUILD) as folder:
        work = Path(folder).resolve()
        target, material = work / "install", work / "synthetic-role"
        material.mkdir()
        with ZipFile(PACKAGE) as z:
            assert set(z.namelist()) == {INNER, MANAGER, "README.md", "SHA256SUMS.json"}
            for name in (INNER, MANAGER):
                raw = z.read(name)
                assert sha256(raw).hexdigest() == PINS[name]
                (work / name).write_bytes(raw)
        py = [sys.executable, "-I", "-B", "-X", "utf8", "-X", "faulthandler"]
        env = {**os.environ, "TEMP": str(work), "TMP": str(work)}
        base = [str(work / MANAGER), "--root", str(target)]

        def manager(*args):
            result = subprocess.run([*py, *base, *args], cwd=work, env=env,
                                    capture_output=True, encoding="utf-8", timeout=25, check=True)
            return json.loads(result.stdout)
        assert not target.exists()
        assert manager("verify", str(work / INNER))["verified"] == VERSION
        assert manager("install", str(work / INNER)) == {"installed": VERSION, "activated": False}
        assert manager("activate", VERSION) == {"active": VERSION}
        assert manager("status") == {"active": VERSION, "installed": [VERSION]}
        print("all three fixed .119 identities pinned; clean manager verify/install/activate", flush=True)

        sys.path.insert(0, str(work / MANAGER))
        from amadeus import windows_release
        assert str(windows_release.__file__).startswith(str(work / MANAGER))
        original_run = subprocess.run
        installed = target / "versions" / VERSION
        initial_sqlite = {p.relative_to(target).as_posix() for p in target.rglob("*.sqlite*")}
        assert initial_sqlite == {".release-lock.sqlite3"}
        routed = []

        def dispatch(command, **options):
            expected = ["amadeus.windows_material", "live2d", "--material-root", str(material), "--asr-root", str(ASR)]
            assert list(command[7:]) == expected and options["cwd"] == installed
            assert Path(options["env"]["APPDATA"]).is_relative_to(work)
            assert options["env"]["LOCALAPPDATA"] == options["env"]["APPDATA"]
            routed.append(tuple(expected))
            return original_run([*py, str(HERE), "--child", str(work), *command[7:]],
                                cwd=options["cwd"], env=options["env"], timeout=30, check=True)
        # Only replace the hand-off to the instrumented interpreter; .119's
        # matching manager still validates the install and builds the argv.
        import tempfile
        with patch.dict(os.environ, env), patch.object(tempfile, "tempdir", str(work)), \
             patch.object(windows_release.subprocess, "run", dispatch):
            assert windows_release.main(["--root", str(target), "launch", "live2d",
                                         "--material-root", str(material), "--asr-root", str(ASR)]) == 0
        assert len(routed) == 1
        assert {p.relative_to(target).as_posix() for p in target.rglob("*.sqlite*")} == initial_sqlite
        assert file_digest(PACKAGE) == PINS[OUTER] and file_digest(UTTERANCE) == UTTERANCE_PIN
    assert not work.exists()
    print(f"ok: owned installation and profile removed, total {monotonic()-start:.2f}s", flush=True)


def child(work, command):
    import numpy as np
    import sherpa_onnx
    import soundfile as sf
    import tkinter as tk

    install = Path.cwd().resolve()
    assert sys.flags.isolated and install == work / "install" / "versions" / VERSION
    profile = Path(os.environ["LOCALAPPDATA"])
    assert profile.is_relative_to(work) and Path(os.environ["APPDATA"]) == profile and not any(profile.iterdir())
    assert command == ["amadeus.windows_material", "live2d", "--material-root",
                       str(work / "synthetic-role"), "--asr-root", str(ASR)]
    sys.path.insert(0, str(install))
    from amadeus import avatar, capture, desktop, motion, windows_material
    from amadeus.local import GEMMA, Ollama

    signal, rate = sf.read(UTTERANCE, dtype="float32")
    assert signal.ndim == 1 and 1 < len(signal)/rate < 6
    resampled = np.interp(np.arange(0,len(signal),rate/capture.RATE), np.arange(len(signal)), signal)
    pcm = np.clip(resampled*32767, -32768, 32767).astype("<i2").tobytes()
    form = lambda pair: "｜".join(pair)
    done_answer = "\n".join(map(form, PAIRS))
    failures, wire, calls, synthesized, poses, outputs, opens, engines = [], [], [], [], [], [], [], []
    visits, roots, sessions = [], [], []
    phase = SimpleNamespace(late=False, cpu_release=0., send=0.)
    expected = dict(zip((pair[0] for pair in (*PAIRS, WIRE_PAIR)), (.27,1.10,.31,.44)))

    class Wire(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass
        def do_POST(self):
            try:
                n = int(self.headers.get("Content-Length", "0"))
                assert self.path == "/api/chat" and 0 < n < 32000
                body = json.loads(self.rfile.read(n))
                item = body["messages"][-1]
                assert body["model"] == GEMMA and body["format"] and body["stream"] is True
                assert item["content"] == WIRE and "images" not in item and "audio" not in item
                assert PRIVATE not in json.dumps(body,ensure_ascii=False)
                wire.append(1)
                data = (json.dumps({"message":{"content":json.dumps(dict(zip(("ja","zh"),WIRE_PAIR)),ensure_ascii=False)},
                                    "done":True,"done_reason":"stop"},ensure_ascii=False)+"\n").encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/x-ndjson")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
            except BaseException as exc:
                failures.append(exc)

    with HTTPServer((HOST, 0), Wire) as upstream:
        endpoint = upstream.server_address
        assert endpoint[0] == HOST and endpoint[1] != 11434
        thread = Thread(target=lambda:upstream.serve_forever(poll_interval=.02),daemon=True)
        thread.start()
        try:
            audit = SimpleNamespace(connects=0)
            deny = {"sounddevice","winsound","pyaudio","supertonic","torch","onnxruntime"}
            def guard(event, args):
                if event == "socket.connect":
                    assert args[1] == endpoint, "unexpected address"
                    audit.connects += 1
                elif event in ("socket.bind", "subprocess.Popen", "os.startfile", "os.system"):
                    raise AssertionError("unexpected process or endpoint")
                elif event == "import" and args[0].split(".")[0] in deny:
                    raise AssertionError("unexpected physical device or ML runtime")
            sys.addaudithook(guard)
            actual_init, actual_stream = Ollama.__init__, Ollama.stream_with_preview

            def route(self, model, **_):
                assert model == GEMMA
                actual_init(self, model, port=endpoint[1])

            def reply(self, body, emit, preview, stop):
                data = json.loads(body)
                item = data["messages"][-1]
                assert not {"audio", "images"} & item.keys()
                assert PRIVATE not in json.dumps(data,ensure_ascii=False)
                message = item["content"]
                calls.append(message)
                if message.endswith(EDIT):
                    for pair in PAIRS:
                        emit(form(pair)+"\n")
                elif message == INTERRUPTED:
                    assert stop.wait(4)
                    phase.late = True
                    emit("古い返事だよ。｜"+LATE+"\n")  # product cancellation must discard it
                else:
                    assert message == WIRE
                    return actual_stream(self, body, emit, preview, stop)

            class PinnedPCM:
                def __init__(self, callback):
                    opens.append(self)
                    self.callback = callback
                    self.closed = False
                def start(self):
                    size = 2*capture.BLOCK
                    for start in range(0,len(pcm),size):
                        packet = pcm[start:start+size]
                        self.callback(packet,len(packet)//2,None,False)
                def abort(self):
                    pass
                def close(self):
                    self.closed = True

            actual_engine = sherpa_onnx.OfflineRecognizer.from_sense_voice
            signature = inspect.signature(actual_engine)
            def cpu(*args, **kwargs):
                auth = signature.bind(*args,**kwargs)
                auth.apply_defaults()
                files = [Path(auth.arguments[name]) for name in ("model","tokens")]
                assert auth.arguments["provider"] == "cpu" and auth.arguments["num_threads"] == 4
                assert files[0].parent == files[1].parent and files[0].parent.is_relative_to(work)
                assert {p.name for p in files[0].parent.iterdir()} == {"model.int8.onnx","tokens.txt"}
                engines.append(files[0].parent)
                return actual_engine(*args,**kwargs)

            class FixedWave:
                rate = 16000
                def __init__(self, style, *, model_dir):
                    assert style == "F1" and model_dir.is_relative_to(work)
                def prime(self, _stop):
                    pass
                def generate(self, text):
                    synthesized.append(text)
                    return np.full(int(self.rate*expected[text]), .24, dtype=np.float32)

            class SoftwareCard(windows_material.SilentDriver):
                def query_devices(self, **_):
                    raise self.PortAudioError
                def OutputStream(self, *, callback, finished_callback, **options):
                    mark = SimpleNamespace(blocks=0, drained=False, finished=False)
                    outputs.append(mark)
                    def count(out, frames, stamp, status):
                        try:
                            callback(out, frames, stamp, status)
                        except self.CallbackStop:
                            mark.drained=True
                            raise
                        finally:
                            if np.any(out):
                                mark.blocks += 1
                    def ended():
                        mark.finished=True
                        finished_callback()
                    result=super().OutputStream(callback=count,finished_callback=ended,**options)
                    mark.stream=result
                    return result
            sound = SoftwareCard()
            def output(controller, **options):
                assert isinstance(controller,windows_material.PortablePose)
                return motion.Output(controller,driver=sound,**options)

            class PoseTap:
                reset_value = tuple(avatar.NEUTRAL)
                def __init__(self, files):
                    assert files == {}
                    self.pose = self.reset_value
                    self.closed = False
                def update(self, pose):
                    self.pose = tuple(avatar.numeric_pose(pose))
                    assert len(self.pose) == 6 and all(type(x) in (int,float) for x in self.pose)
                    poses.append(self.pose)
                def reset(self):
                    self.pose = self.reset_value
                def close(self):
                    self.closed = True
            def show(role):
                def terminate():
                    role.process.poll = lambda:0
                if role.process is None:
                    role.process = SimpleNamespace(poll=lambda:None, terminate=terminate, wait=lambda **_:0)
            def synthetic_material(directory, destination):
                assert directory == work / "synthetic-role" and destination.is_relative_to(work)
                return {}
            actual_tk, actual_window = tk.Tk, desktop.Window
            def hidden_tk():
                root = actual_tk()
                root.withdraw()
                return root

            def create(root, session, **options):
                assert options["live2d"] and session.asr_enabled
                assert Path(session.path).is_relative_to(work)
                roots.append(root)
                sessions.append(session)
                ui = actual_window(root, session, **options)
                real_viewable = root.winfo_viewable
                root.winfo_viewable = lambda:1   # only a logical subtitle gate
                root.report_callback_exception = lambda _type, value, _tb: failures.append(value)

                def poll():
                    root.update()
                    if failures:
                        raise failures[0]
                    assert root.state() == "withdrawn" and not real_viewable()
                def until(condition, name, seconds=5):
                    deadline = monotonic()+seconds
                    while monotonic() < deadline:
                        poll()
                        if condition():
                            return
                        sleep(.006)
                    raise AssertionError("checkpoint: "+name)
                def rows():
                    path = Path(session.path).resolve().as_uri()+"?mode=ro"
                    with closing(sqlite3.connect(path,uri=True)) as db:
                        return db.execute("SELECT question,status,answer FROM turns ORDER BY rowid").fetchall()
                def log():
                    return ui.log.get("1.0","end")
                def checkpoint(number):
                    return (ui.speaker.playing_index(ui.ticket) == number
                            and ui.captions.display.get() == PAIRS[number-1][1]
                            and ui.avatar.host.pose[0] > .02)
                def insert_send(text):
                    assert ui.entry.get() == ""
                    ui.entry.insert(0,text)
                    ui.send_btn.invoke()
                try:
                    until(lambda:not ui.busy,"startup")
                    assert not engines and not opens and not calls and not rows()
                    ui.press()
                    until(lambda: "录音中" in ui.status.get(),"record acknowledged")
                    assert ui.activity() == motion.LISTEN and len(opens) == 1
                    phase.cpu_release=monotonic()
                    ui.release()
                    until(lambda:not ui.busy and bool(ui.entry.get()),"real CPU draft",8)
                    heard=ui.entry.get()
                    assert "".join(i for i in heard if i.isalnum()) == HEARD
                    assert len(engines) == 1 and opens[0].closed and not calls and not rows()
                    assert "转写草稿" in ui.status.get()
                    print(f"real CPU SenseVoice, release to editable draft {monotonic()-phase.cpu_release:.3f}s; no send",flush=True)
                    ui.entry.insert("end",EDIT)
                    final = ui.entry.get()
                    phase.send = monotonic()
                    ui.send_btn.invoke()
                    until(lambda:checkpoint(1),"first logical caption/pose")
                    print(f"controlled three-block reply, click to first software caption/pose {monotonic()-phase.send:.3f}s",flush=True)
                    first=ui.ticket
                    until(lambda:not ui.busy and checkpoint(2) and ui.speaker.drained_for(first) == {1},
                          "first drained and second rotating")
                    assert rows() == [(final,"done",done_answer)]
                    ui.stop()  # same callback bound to Escape, no screen focus
                    assert first.is_set() and ui.captions.display.get() == "" and ui.avatar.host.pose == avatar.NEUTRAL
                    assert tuple(i for i,_ in ui.resume.remaining()) == (2,3)
                    assert ui.resume_btn.cget("state") == "normal"
                    until(lambda:ui.speaker.output_idle(),"old clip relinquished")
                    assert outputs[0].drained and outputs[1].finished and not outputs[1].drained
                    ui.resume_btn.invoke()
                    second = ui.ticket
                    assert second is not first
                    until(lambda:checkpoint(2),"resumed second logical caption/pose")
                    until(lambda:checkpoint(3),"resumed third logical caption/pose")
                    until(lambda:ui.speaker.drained_for(second)=={2,3} and "3/3" in ui.voice_delivery_note.get(),
                          "resumed receipt completion")
                    assert synthesized == [PAIRS[0][0],PAIRS[1][0],PAIRS[1][0],PAIRS[2][0]]
                    assert calls == [final] and not wire and audit.connects == 0
                    print("Escape cleared old pose/caption; explicit continue submitted only blocks 2/3, final software receipt 3/3",flush=True)
                    insert_send(INTERRUPTED)
                    until(lambda:len(calls) == 2,"in-flight second turn")
                    assert ui.activity() == motion.THINK
                    old_generation = ui.ticket
                    ui.stop()
                    until(lambda:phase.late and not ui.busy,"late old result retired")
                    assert old_generation.is_set() and LATE not in log()
                    assert rows()[-1] == (INTERRUPTED,"stopped","")
                    assert ui.resume_btn.cget("state") == "disabled"

                    insert_send(WIRE)
                    until(lambda:not ui.busy and ui.captions.display.get()==WIRE_PAIR[1] and ui.avatar.host.pose[0]>.02,
                          "single ordinary wire caption/pose")
                    current=ui.ticket
                    assert ui.resume.blocks==[(1,WIRE_PAIR[0])] and rows()[-1]==(WIRE,"done",form(WIRE_PAIR))
                    until(lambda:ui.speaker.drained_for(current)=={1} and "1/1" in ui.voice_delivery_note.get(),
                          "single actual wire receipt")
                    assert synthesized[-1] == WIRE_PAIR[0] and len(synthesized)==5 and wire==[1] and audit.connects==1
                    assert LATE not in log()
                    print("real installed Ollama adapter via one isolated synthetic HTTP POST: two prose sentences, one delivery group; no old text/PCM",flush=True)

                    before=rows()
                    ui.privacy.invoke()
                    until(lambda:ui.private and not ui.busy,"private entered")
                    assert ui.avatar.host.pose==avatar.NEUTRAL and ui.activity()==motion.IDLE
                    assert not ui.captions.display.get() and WIRE not in log()
                    ui.press()
                    assert len(opens)==1 and ui.recorder is None
                    insert_send(PRIVATE)
                    until(lambda:not ui.busy and PRIVATE in log(),"private mock turn")
                    assert rows()==before and len(calls)==3 and len(synthesized)==5 and audit.connects==1
                    assert ui.avatar.host.pose==avatar.NEUTRAL and not ui.captions.display.get()
                    ui.privacy.invoke()
                    until(lambda:not ui.private and not ui.busy and WIRE in log(),"return ordinary")
                    assert PRIVATE not in log() and WIRE_PAIR[1] in log() and len(rows())==3 and not ui.entry.get()
                    assert len(outputs)==5 and all(item.finished and item.blocks>0 for item in outputs)
                    assert [item.drained for item in outputs]==[True,False,True,True,True]
                    assert poses and len(calls)==3
                    visits.append((ui,ui.avatar.host))
                    print("private typed mock stays ephemeral and neutral; three ordinary records only, no additional network/audio",flush=True)
                finally:
                    root.winfo_viewable = real_viewable
                    root.mainloop = lambda:None
                    for ops, callback in ui.captions.mode.trace_info():
                        ui.captions.mode.trace_remove(ops,callback)
                    ui.close()
                return ui

            with ExitStack() as context:
                for owner, name, value in (
                    (tk,"Tk",hidden_tk),(desktop,"Window",create),(desktop,"Output",output),
                    (desktop,"attach_window_layout",lambda *_args,**_kw:None),
                    (desktop,"JapaneseVoice",FixedWave),(desktop,"HoldRecorder",lambda cb:capture.HoldRecorder(cb,PinnedPCM)),
                    (avatar,"AvatarHost",PoseTap),(avatar,"find_browser",lambda:"synthetic-not-executable"),
                    (avatar.Avatar,"show",show),(windows_material,"load",synthetic_material),
                    (Ollama,"__init__",route),(Ollama,"stream_with_preview",reply),
                    (sherpa_onnx.OfflineRecognizer,"from_sense_voice",cpu),
                ):
                    context.enter_context(patch.object(owner,name,value))
                assert windows_material.main(command[1:])==0
            assert len(roots)==len(sessions)==len(visits)==1
            owner, role = visits[0]
            assert not owner.speaker.worker.is_alive() and role.closed and not sessions[0].worker.is_alive()
            assert not engines[0].exists() and all(not item.stream.worker.is_alive() for item in outputs)
        finally:
            upstream.shutdown()
            thread.join(2)
        assert not thread.is_alive()
    origins = [Path(module.__file__).resolve() for name,module in sys.modules.items()
               if (name=="amadeus" or name.startswith("amadeus.")) and getattr(module,"__file__",None)]
    assert origins and all(install in path.parents for path in origins)
    print(f"same installed window, {len(origins)} installed-only modules, owned workers/loopback stopped; "
          "logic captions, numeric pose, synthetic output only (no physical devices, browser or Gemma)",flush=True)


if __name__ == "__main__":
    if sys.argv[1:2] == ["--child"]:
        child(Path(sys.argv[2]).resolve(),sys.argv[3:])
    else:
        assert len(sys.argv)==1
        run()
