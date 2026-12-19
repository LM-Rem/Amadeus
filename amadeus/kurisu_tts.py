"""Opt-in local audio-only worker. No HTTP or audio files."""
import base64
import json
from pathlib import Path
from queue import Empty, Full, Queue
import subprocess
import sys
from threading import Thread
from time import monotonic

ROOT = Path(__file__).resolve().parents[1]
MODEL = ROOT / "build" / "kurisu-ov-cpu"
PILOT = ROOT / "build" / "kurisu-pilot" / "ov-stable" / "cpu"
WORKER = ROOT / "amadeus" / "kurisu_voice_worker.py"
STYLES = ("kurisu", "amadeus", "phone", "pilot")
MAX_SAMPLES = 24_000 * 32


class LocalKurisu:
    rate = 24_000

    def __init__(self, style, launch=None):
        if style not in STYLES:
            raise ValueError("未知本机音色")
        self.style = style
        self.launch = launch or self._launch
        self.process = None
        self.messages = None
        self.ready = self.synthesizing = False

    def _launch(self):
        folder = PILOT if self.style == "pilot" else MODEL
        if not (folder / "amadeus-runtime.json").is_file():
            raise FileNotFoundError("没有已核对的本机 Kurisu 运行包")
        return subprocess.Popen([sys.executable, "-I", "-B", "-X", "utf8", str(WORKER), self.style],
                          cwd=ROOT, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                          encoding="utf-8", text=True, bufsize=1,
                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))

    def close(self):
        process, self.process = self.process, None
        self.ready = False
        if process is None:
            return
        if process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=2)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=2)
        for pipe in (process.stdin, process.stdout):
            if pipe:
                pipe.close()

    def _read(self, deadline, ticket):
        while self.process:
            if ticket.is_set():
                self.close()
                return None
            if monotonic() >= deadline:
                raise TimeoutError("本机音色超时")
            try:
                row = self.messages.get(timeout=.045)
            except Empty:
                continue
            if row is None:
                raise OSError("本机音色进程已结束")
            return row

    def _start(self, ticket):
        if self.process:
            return True
        if ticket.is_set():
            return False
        p = self.launch()
        queue = Queue(2)
        self.process, self.messages = p, queue

        def receive():
            try:
                for line in iter(lambda: p.stdout.readline(MAX_SAMPLES * 6 + 150), ""):
                    try:
                        row = json.loads(line)
                    except ValueError:
                        break
                    queue.put(row, timeout=.25)
            except (OSError, ValueError, Full):
                pass
            finally:
                try:
                    queue.put(None, timeout=.25)
                except Full:
                    pass
        Thread(target=receive, name="kurisu-pcm", daemon=True).start()
        row = self._read(monotonic() + 22, ticket)
        if row is None:
            return False
        if row != {"ready": True}:
            raise ValueError("本机音色启动失败")
        self.ready = True
        return True

    def warm(self, shutdown):
        try:
            self._start(shutdown)
        except Exception:
            self.close()
            raise

    def generate(self, text, ticket):
        if not 1 <= len(text) <= 90 or not text.isprintable():
            raise ValueError("本机音色只接受短句")
        try:
            if not self._start(ticket):
                return None
            self.process.stdin.write(json.dumps({"text": text}, ensure_ascii=False) + "\n")
            self.process.stdin.flush()
            self.synthesizing = True
            row = self._read(monotonic() + 18, ticket)
            if row is None:
                return None
            if not isinstance(row, dict) or row.get("rate") != self.rate:
                raise ValueError("本机音色未交付有效波形")
            raw = base64.b64decode(row["pcm"], validate=True)
            import numpy as np
            pcm = np.frombuffer(raw, dtype="<f4").copy()
            if not 0 < len(pcm) <= MAX_SAMPLES or not np.isfinite(pcm).all() or np.max(np.abs(pcm)) < 1e-5:
                raise ValueError("本机音色波形无效")
            return np.clip(pcm, -1, 1)
        except Exception:
            self.close()
            raise
        finally:
            self.synthesizing = False


class KurisuOrFixed:
    """Synthesis fallback keeps existing F1 and reports it once for this run."""
    def __init__(self, style, fallback, notify):
        self.local = LocalKurisu(style)
        self.fallback_factory, self.notify = fallback, notify
        self.fixed = None
        self.has_fallback = False
        self.last_error = None
        self.rate = LocalKurisu.rate

    def _fallback(self):
        self.local.close()
        if not self.has_fallback:
            self.has_fallback = True
            self.notify()
        if self.fixed is None:
            self.fixed = self.fallback_factory()
        self.rate = self.fixed.rate
        return self.fixed

    def prime(self, shutdown):
        if self.has_fallback or shutdown.is_set():
            return
        try:
            self.local.warm(shutdown)
        except Exception:
            if not shutdown.is_set():
                self._fallback().generate("こんにちは。")

    def generate_interruptible(self, text, ticket):
        if ticket.is_set():
            return None
        if not self.has_fallback:
            try:
                return self.local.generate(text, ticket)
            except Exception as exc:
                self.last_error = type(exc).__name__
                if ticket.is_set():
                    return None
        return self._fallback().generate(text)

    def close(self):
        self.local.close()
