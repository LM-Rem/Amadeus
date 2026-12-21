"""Owned loopback Ollama; never stop an instance started by another application."""
import http.client
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import time

HOST = "127.0.0.1"
PORT = 11434
MODEL_CONFIG = Path(__file__).resolve().parents[1] / "ollama.local.json"


def configured_models(config=MODEL_CONFIG):
    """Only this process or an ignored local checkout file can set the model store."""
    raw = os.environ.get("OLLAMA_MODELS")
    if not raw:
        try:
            with config.open("rb") as f:
                data = f.read(4097)
        except FileNotFoundError:
            return None
        if len(data) > 4096:
            raise ValueError("model path config too large")
        row = json.loads(data)
        if not isinstance(row, dict) or set(row) != {"models"}:
            raise ValueError("invalid model path config")
        raw = row["models"]
    return model_store_path(raw)


def model_store_path(raw):
    if (not isinstance(raw, str) or not 0 < len(raw) <= 1024
            or any(ord(ch) < 32 for ch in raw) or raw.startswith(("//", "\\"))):
        raise ValueError("invalid local path")
    folder = Path(raw)
    if not folder.is_absolute():
        raise ValueError("local model path must be absolute")
    folder = folder.resolve(strict=True)
    if str(folder).startswith(("//", "\\")) or not folder.is_dir():
        raise ValueError("model store is not a local directory")
    return folder


def available(port=PORT):
    link = http.client.HTTPConnection(HOST, port, timeout=.4)
    try:
        link.request("GET", "/api/version")
        response = link.getresponse()
        response.read(512)
        return response.status == 200
    except (OSError, http.client.HTTPException):
        return False
    finally:
        link.close()


def target_registered(model, port):
    from .local_readiness import _get, _listed
    try:
        return _listed(_get("/api/tags", port=port), model) is True
    except (OSError, ValueError, http.client.HTTPException, RecursionError):
        return False


def local_port():
    with socket.socket() as sock:
        sock.bind((HOST, 0))
        return sock.getsockname()[1]


class LocalOllama:
    def __init__(self):
        self.process = None
        self.port = PORT
        self.problem = None

    def _launch(self, port, models=None):
        executable = shutil.which("ollama.exe" if os.name == "nt" else "ollama")
        if not executable:
            return False
        env = dict(os.environ, OLLAMA_HOST=f"{HOST}:{port}", OLLAMA_NO_CLOUD="1", OLLAMA_NOPRUNE="1")
        if models is not None:
            env["OLLAMA_MODELS"] = str(models)
        try:
            self.process = subprocess.Popen([executable, "serve"], env=env,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except OSError:
            return False
        return True

    def start(self, timeout=7):
        """Existing fixtures and callers that require the canonical 11434 route."""
        if available():
            return True
        if not self._launch(PORT):
            return False
        until = time.monotonic() + timeout
        while time.monotonic() < until:
            if available():
                return True
            if self.process.poll() is not None:
                break
            time.sleep(.14)
        return available()

    def start_for(self, model, timeout=12, *, model_store=None):
        """Choose a service only if it actually lists the exact selected tag."""
        if target_registered(model, PORT):
            return True
        try:
            models = configured_models() if model_store is None else model_store_path(os.fspath(model_store))
        except (OSError, ValueError, RuntimeError):
            self.problem = "invalid_path"
            return False
        if models is None and available():
            self.problem = "missing_tag"
            return False
        try:
            port = local_port() if models is not None else PORT
        except OSError:
            self.problem = "not_ready"
            return False
        if (models is not None and port == PORT) or not self._launch(port, models):
            self.problem = "not_ready"
            return False
        deadline = time.monotonic() + timeout
        verified_listener = False
        while self.process.poll() is None and time.monotonic() < deadline:
            verified_listener = available(port)
            if verified_listener and target_registered(model, port) and self.process.poll() is None:
                self.port = port
                return True
            if verified_listener:
                break  # This is an already-built local catalogue, never wait for a pull.
            time.sleep(.14)
        self.close()
        self.problem = "missing_tag" if verified_listener else "not_ready"
        return False

    def close(self):
        process, self.process = self.process, None
        if process is not None and process.poll() is None:
            process.terminate()
            try:
                process.wait(2)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(2)
