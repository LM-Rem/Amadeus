"""Start a locally installed Ollama only for the explicitly chosen all-in-one entry."""
import http.client
import os
import shutil
import subprocess
import time

HOST = "127.0.0.1"
PORT = 11434


def available():
    link = http.client.HTTPConnection(HOST, PORT, timeout=.4)
    try:
        link.request("GET", "/api/version")
        response = link.getresponse()
        response.read(512)
        return response.status == 200
    except (OSError, http.client.HTTPException):
        return False
    finally:
        link.close()


class LocalOllama:
    def __init__(self):
        self.process = None

    def start(self, timeout=7):
        if available():
            return True
        executable = shutil.which("ollama.exe" if os.name == "nt" else "ollama")
        if not executable:
            return False
        env = dict(os.environ, OLLAMA_HOST=f"{HOST}:{PORT}", OLLAMA_NO_CLOUD="1")
        try:
            self.process = subprocess.Popen([executable, "serve"], env=env,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except OSError:
            return False
        until = time.monotonic() + timeout
        while time.monotonic() < until:
            if available():
                return True
            if self.process.poll() is not None:
                break
            time.sleep(.14)
        return available()

    def close(self):
        if self.process and self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(2)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait(2)
