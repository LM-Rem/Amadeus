"""One pinned Windows .118 failure/recovery gate; no actual Ollama or devices."""
from contextlib import closing
import gc
from hashlib import sha256
import http.client
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Event, Thread
from time import monotonic, sleep
from types import SimpleNamespace
from unittest.mock import patch
from zipfile import ZipFile


VERSION = "0.1.0-preview.118"
OUTER = f"Amadeus-Windows-Input-{VERSION}.zip"
INNER = f"Amadeus-{VERSION}.zip"
MANAGER = f"Amadeus-Manager-{VERSION}.pyz"
PINS = {
    OUTER: "3cc3582341f3f2dc3c75794ec4d542472126c02c596f235c7d2dc3e7b464f0ec",
    INNER: "417d3da9cdd5cdb8ae3d5ce0ac15a259d23fa0d553746e9e168c75686db5e1a7",
    MANAGER: "09e784a119e483c661b36634fd8766fdbf140bca279bb82ee61aa037ebeefc1a",
}
ROOT = Path(__file__).resolve().parents[2]
BUILD = ROOT / "build"
SOURCE = BUILD / "windows-input-preview" / OUTER
HOST = "127.0.0.1"
CHECK = [("GET", path, 200) for path in ("/api/version", "/api/tags", "/api/ps")]
DRAFT = "合成草稿：雨停后先晒伞，还是先检查锁？"
JA, ZH = "鍵を先に確認して。", "先检查门锁。"
MISSING = "SYNTHETIC_SERVER_BODY_NOT_FOR_DISPLAY"


def installed(stage):
    """Only the installed product path is made importable in the child."""
    version = Path.cwd().resolve()
    assert sys.flags.isolated and version == stage / "install" / "versions" / VERSION
    profile = stage / "profile"
    assert Path(os.environ["LOCALAPPDATA"]) == Path(os.environ["APPDATA"]) == profile
    path = profile / "Amadeus" / "p1.sqlite3"
    assert not path.exists()
    sys.path.insert(0, str(version))
    from amadeus import desktop, readiness_panel, windows_material
    from amadeus.local import GEMMA, Ollama

    registered = Event()
    seen, attempts, faults = [], [], []
    # Bind but do not listen at first: there is an owned port with no accepting
    # server. Then activate this same socket instead of racing to rebind it.
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def reply(self, status, value, content_type="application/json"):
            seen.append((self.command, self.path, status))
            data = (json.dumps(value, ensure_ascii=False) + "\n").encode()
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            answers = {"/api/version": {"version": "synthetic"},
                       "/api/tags": {"models": [{"model": GEMMA}] if registered.is_set() else []},
                       "/api/ps": {"models": []}}
            self.reply(200, answers[self.path])

        def do_POST(self):
            size = int(self.headers.get("Content-Length", "0"))
            assert self.path == "/api/chat" and 0 < size < 32000
            value = json.loads(self.rfile.read(size))
            assert value["model"] == GEMMA and value["format"] and value["messages"][-1]["content"] == DRAFT
            if not registered.is_set():
                self.reply(404, {"error": MISSING})
            else:
                self.reply(200, {"message": {"content": json.dumps({"ja": JA, "zh": ZH}, ensure_ascii=False)},
                                 "done": True, "done_reason": "stop"}, "application/x-ndjson")

    with HTTPServer((HOST, 0), Handler, bind_and_activate=False) as service:
        service.server_bind()
        endpoint = service.server_address
        assert endpoint[0] == HOST and endpoint[1] != 11434
        listener = Thread(target=lambda:service.serve_forever(poll_interval=.02), daemon=True)
        forbidden_imports = {"sounddevice", "onnxruntime", "sherpa_onnx", "torch"}

        def audit(event, args):
            if event == "socket.connect":
                if args[1] != endpoint:
                    raise AssertionError("non-fixture network")
                attempts.append(args[1])
            elif event in ("socket.bind", "subprocess.Popen", "os.startfile", "os.system"):
                raise AssertionError("non-fixture side effect: " + event)
            elif event == "import" and args[0].split(".")[0] in forbidden_imports:
                raise AssertionError("device/ML import")
        sys.addaudithook(audit)

        original_window = desktop.Window
        original_provider = Ollama.__init__
        original_toplevel = desktop.tk.Toplevel.__init__

        def configure_local_provider(self, model, **_):
            assert model == GEMMA
            original_provider(self, model, port=endpoint[1])

        def hidden_toplevel(self, *args, **kwargs):
            original_toplevel(self, *args, **kwargs)
            self.withdraw()

        def exercise(root, session, style, **options):
            root.withdraw()
            root.report_callback_exception = lambda _kind, value, _tb: faults.append(value)
            ui = original_window(root, session, style, **options)
            assert Path(session.path) == path and style == "F1" and not options
            ui.voiced.set(False)

            def poll():
                root.update()
                if faults:
                    raise faults[0]
                assert not root.winfo_viewable()
                if ui.readiness_panel:
                    assert not ui.readiness_panel.win.winfo_viewable()

            def until(check, seconds=4):
                end = monotonic() + seconds
                while monotonic() < end:
                    poll()
                    if check():
                        return
                    sleep(.008)
                raise AssertionError("timed out at current checkpoint")

            def idle(attempt_count, expected, seconds=.7):
                end = monotonic() + seconds
                while monotonic() < end:
                    poll()
                    assert len(attempts) == attempt_count and seen == expected
                    sleep(.008)

            def rows():
                with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
                    return db.execute("SELECT question,status,answer FROM turns ORDER BY rowid").fetchall()

            def status(fragment, summary):
                until(lambda: fragment in ui.readiness_panel.model.get())
                assert summary in ui.local_model_note.get() and ui.entry.get() == DRAFT

            failure = (DRAFT, "failed", "")
            expected404 = CHECK + [("POST", "/api/chat", 404)]
            expected_recovered = expected404 + CHECK
            try:
                until(lambda:not ui.busy)
                assert "尚未核对本机模型" in ui.local_model_note.get()
                ui.entry.insert(0, DRAFT)
                idle(0, [])
                assert rows() == [] and ui.entry.get() == DRAFT
                ui.readiness_btn.invoke()
                status("本机 Ollama 未响应", "本机服务未响应")
                assert rows() == [] and len(attempts) == 1 and not seen
                ui.close_readiness()
                ui.send_btn.invoke()
                until(lambda:not ui.busy)
                assert "无法读取本机 Ollama 响应" in ui.log.get("1.0", "end")
                assert ui.entry.get() == DRAFT and "草稿已放回" in ui.status.get()
                assert rows() == [failure]
                idle(2, [])
                print("offline: readiness + explicit send both refused; draft restored, no delivered HTTP", flush=True)

                service.server_activate()
                listener.start()
                idle(2, [])
                ui.readiness_btn.invoke()
                status("未在登记清单中找到目标模型", "未登记目标模型")
                assert rows() == [failure]
                assert seen == CHECK and len(attempts) == 5
                ui.close_readiness()
                ui.send_btn.invoke()
                until(lambda:not ui.busy)
                transcript = ui.log.get("1.0", "end")
                assert "Ollama HTTP 404，请核对模型和本机服务。" in transcript and MISSING not in transcript
                assert ui.entry.get() == DRAFT and "草稿已放回" in ui.status.get()
                assert rows() == [failure, failure]
                idle(6, expected404)
                print("unregistered: three GETs, then one explicit HTTP 404; draft restored, raw error not echoed", flush=True)

                registered.set()
                idle(6, expected404)
                ui.readiness_btn.invoke()
                status("检查时未驻留", "已登记目标模型")
                assert rows() == [failure, failure]
                ui.close_readiness()
                idle(9, expected_recovered)
                assert ui.entry.get() == DRAFT
                ui.send_btn.invoke()
                until(lambda:not ui.busy)
                assert rows() == [failure, failure, (DRAFT, "done", f"{JA}｜{ZH}")]
                assert ui.entry.get() == "" and ZH in ui.log.get("1.0", "end")
                idle(10, expected_recovered + [("POST", "/api/chat", 200)])
                print("registered: three read-only GETs, one explicit HTTP 200, one saved bilingual answer", flush=True)
            finally:
                root.mainloop = lambda:None
                for ops, callback in ui.captions.mode.trace_info():
                    ui.captions.mode.trace_remove(ops, callback)
                ui.close()
            return ui

        def forbidden(*_args, **_kwargs):
            raise AssertionError("unexpected hardware/service initialization")

        try:
            with patch.object(Ollama, "__init__", configure_local_provider), \
                 patch.object(desktop.tk.Toplevel, "__init__", hidden_toplevel), \
                 patch.object(desktop, "Window", exercise), \
                 patch.object(desktop, "LocalOllama", side_effect=forbidden), \
                 patch.object(desktop, "JapaneseVoice", side_effect=forbidden), \
                 patch.object(desktop, "HoldRecorder", side_effect=forbidden), \
                 patch.object(readiness_panel, "inspect_dependencies", return_value=SimpleNamespace(lines=())):
                assert windows_material.main(["gemma"]) == 0
        finally:
            if listener.is_alive():
                service.shutdown()
                listener.join(2)
            assert not listener.is_alive()
    gc.collect()
    origins = [Path(mod.__file__).resolve() for name, mod in sys.modules.items()
               if (name == "amadeus" or name.startswith("amadeus.")) and getattr(mod, "__file__", None)]
    assert origins and all(version in path.parents for path in origins)
    print(f"loaded installed-only product modules={len(origins)}; owned listener stopped", flush=True)


def run():
    if os.name != "nt" or sha256(SOURCE.read_bytes()).hexdigest() != PINS[OUTER]:
        raise RuntimeError("requires exact frozen Windows .118")
    with TemporaryDirectory(prefix=".installed118-recovery06-", dir=BUILD) as tmp:
        stage = Path(tmp).resolve()
        target, profile = stage / "install", stage / "profile"
        profile.mkdir()
        with ZipFile(SOURCE) as archive:
            assert set(archive.namelist()) == {INNER, MANAGER, "README.md", "SHA256SUMS.json"}
            for name in (INNER, MANAGER):
                data = archive.read(name)
                assert sha256(data).hexdigest() == PINS[name]
                (stage / name).write_bytes(data)
        flag = [sys.executable, "-I", "-B", "-X", "utf8", "-X", "faulthandler"]
        env = dict(os.environ, APPDATA=str(profile), LOCALAPPDATA=str(profile), TEMP=str(stage), TMP=str(stage))
        def manager(*argv):
            result = subprocess.run([*flag, str(stage / MANAGER), "--root", str(target), *map(str,argv)],
                                    env=env, cwd=stage, capture_output=True, text=True, encoding="utf-8",
                                    timeout=30, check=True)
            return json.loads(result.stdout.strip().splitlines()[-1])
        assert not target.exists()
        assert manager("verify", stage / INNER)["verified"] == VERSION
        assert manager("install", stage / INNER) == {"installed": VERSION, "activated": False}
        assert manager("activate", VERSION) == {"active": VERSION}
        assert manager("status") == {"active": VERSION, "installed": [VERSION]}
        print("frozen identities: " + json.dumps(PINS), flush=True)
        subprocess.run([*flag, str(Path(__file__).resolve()), "--installed", str(stage)],
                       cwd=target / "versions" / VERSION, env=env, timeout=22, check=True)
    assert not stage.exists()
    print("strict .118 installed recovery passed; temporary root removed", flush=True)


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--installed":
        installed(Path(sys.argv[2]).resolve())
    elif len(sys.argv) == 1:
        run()
    else:
        raise SystemExit("run this fixture without arguments")
