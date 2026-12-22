"""Run the Windows/WSL Web host preview only from a verified unpacked candidate.

No network beyond 127.0.0.1, no sound device, no actual copy of user data.
"""
from __future__ import annotations

import argparse
import base64
from contextlib import contextmanager
from hashlib import sha256
from http.client import HTTPSConnection
from http.cookies import SimpleCookie
from io import BytesIO
import json
import os
from pathlib import Path
from queue import Empty, Queue
import re
from secrets import token_urlsafe
import shutil
import ssl
import subprocess
import sys
import tempfile
from threading import Thread
from time import monotonic, sleep
from uuid import uuid4
import wave

ROOT = Path(__file__).resolve().parents[2]
MODULE = "amadeus.web_host_candidate"
CLI = (sys.executable, "-B", "-X", "utf8", "-m", MODULE)
def operation_id():
    return str(uuid4())


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def clean_env(password):
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith(("AMADEUS_", "PYTHON"))}
    return {**env, "PYTHONNOUSERSITE": "1", "AMADEUS_HOST_PASSWORD": password}


def unpack(bundle, content, expected):
    argv = [sys.executable, "-B", "-X", "utf8", str(ROOT / "tools/build_web_host_candidate.py"),
            "check", str(bundle), "--sha256", expected, "--extract", str(content)]
    checked = subprocess.run(argv, cwd=ROOT, check=True, capture_output=True, text=True, encoding="utf-8", timeout=30)
    result = json.loads(checked.stdout)
    require(result["sha256"] == expected, "Wrong checked archive identity")
    require(Path(result["extracted"]).resolve() == content.resolve(), "Wrong extraction directory")
    files = [p for p in content.rglob("*") if p.is_file()]
    prohibited_parts = {"assets", "models", "recordings", "data", "logs", "secrets", "__pycache__"}
    allowed_suffixes = {".py", ".html", ".css", ".js", ".mjs", ".md", ".txt", ".json"}
    for p in files:
        rel = p.relative_to(content)
        require(not (set(rel.parts) & prohibited_parts) and p.suffix in allowed_suffixes and not p.name.startswith("."),
                "Unexpected package content type: " + rel.as_posix())
        require(not re.search(rb"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----", p.read_bytes()),
                "Private key in package")
    require((content / "amadeus/web_host_candidate.py").is_file(), "Missing actual candidate module")
    return len(files)


def make_certificate(openssl, target):
    cert, key = target / "test.cert.pem", target / "test.key.pem"
    subprocess.run([openssl, "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "2",
                    "-subj", "/CN=127.0.0.1", "-addext", "subjectAltName=IP:127.0.0.1",
                    "-keyout", str(key), "-out", str(cert)],
                   cwd=target, check=True, timeout=20, capture_output=True)
    return cert, key


@contextmanager
def serve(content, db, cert, key, env):
    proc = subprocess.Popen([*CLI, "--db", str(db), "--cert", str(cert), "--key", str(key), "--port", "0"],
                            cwd=content, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            text=True, encoding="utf-8")
    events = Queue()
    def gather():
        for line in proc.stdout:
            events.put(line)

    reader = Thread(target=gather, daemon=True)
    reader.start()
    try:
        stop_at = monotonic() + 12
        while monotonic() < stop_at and proc.poll() is None:
            try:
                line = events.get(timeout=.15)
            except Empty:
                continue
            match = re.search(r"https://127\.0\.0\.1:(\d+)/", line)
            if match:
                yield int(match[1])
                return
        raise RuntimeError("Owned candidate did not publish an isolated HTTPS loopback URI")
    finally:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(4)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(4)
        reader.join(2)
        proc.stdout.close()


class Client:
    def __init__(self, port, trusted):
        self.port, self.trusted = port, trusted
        self.origin = "https://127.0.0.1:" + str(port)
        self.cookie, self.csrf, self.device = "", "", None

    def call(self, path, body=None):
        headers = {"Accept": "application/json"}
        if self.cookie:
            headers["Cookie"] = self.cookie
        if body is not None:
            headers.update({"Content-Type": "application/json", "Origin": self.origin})
            if self.csrf:
                headers["X-CSRF-Token"] = self.csrf
        conn = HTTPSConnection("127.0.0.1", self.port, context=self.trusted, timeout=3)
        try:
            conn.request("POST" if body is not None else "GET", path,
                         None if body is None else json.dumps(body, ensure_ascii=False).encode("utf-8"), headers=headers)
            resp = conn.getresponse()
            raw = resp.read(2_100_001)
            require(len(raw) <= 2_100_000, "An unbounded candidate response")
            if resp.getheader("Content-Type", "").startswith("application/json"):
                raw = json.loads(raw)
            return resp.status, raw, resp.getheader("Set-Cookie", "")
        finally:
            conn.close()

    def api(self, path, body=None, status=200):
        result = self.call("/api/" + path, body)
        require(result[0] == status, f"{path}: expected {status}, observed {result[0]}")
        return result[1]

    def login(self, password, name):
        status, raw, offered = self.call("/api/login", {"password": password, "device_name": name})
        require(status == 200, "Correct candidate password rejected")
        jar = SimpleCookie()
        jar.load(offered)
        require(len(jar) == 1, "Missing browser cookie")
        cookie, = jar.values()
        require(cookie["secure"] and cookie["httponly"], "HTTPS session cookie flags absent")
        self.cookie = cookie.key + "=" + cookie.value
        self.csrf, self.device = raw["csrf"], raw["device_id"]
        return raw


def waiting(callback, detail, seconds=9):
    end = monotonic() + seconds
    while monotonic() < end:
        result = callback()
        if result:
            return result
        sleep(.08)
    raise RuntimeError(detail)


def read_demo(owner, message):
    caps = owner.api("voice")
    require(caps["backend"] == "mock" and caps.get("avatar") is False and not caps.get("handoff"), "Candidate activated a non-demo voice or role")
    start = owner.api("voice/start", {"message_id": message["id"]})
    ticket = start["ticket"]
    frames = 0
    for index in range(start["part_count"]):
        req = {"ticket": ticket, "index": index}

        def ready():
            part = owner.api("voice/next", req)
            require(part.get("status") in {"waiting", "ready"}, "Unexpected candidate voice state")
            return part if part["status"] == "ready" else None

        part = waiting(ready, "No completed demo frame")
        require(bool(part["ja"] and part["zh"]), "Missing paired subtitles")
        with wave.open(BytesIO(base64.b64decode(part["wav"], validate=True))) as pcm:
            samples = pcm.readframes(pcm.getnframes())
            require(pcm.getnchannels() == 1 and pcm.getsampwidth() == 2 and any(samples),
                    "Synthetic audio was empty or not mono PCM")
            frames += pcm.getnframes()
        owner.api("voice/ack", req)
    require(owner.api("voice/next", {"ticket": ticket, "index": start["part_count"]}).get("status") == "done",
            "Incomplete demo drain")
    owner.api("voice/stop", {"ticket": ticket})
    return {"parts": start["part_count"], "pcmFrames": frames}


def run(bundle, expected, openssl):
    root = Path(tempfile.gettempdir()).resolve()
    with tempfile.TemporaryDirectory(prefix="amadeus-web-host-smoke-", dir=root) as raw:
        temp = Path(raw).resolve()
        require(temp.parent == root and temp.name.startswith("amadeus-web-host-smoke-"), "Unexpected smoke directory")
        content = temp / "candidate"
        nfiles = unpack(bundle, content, expected)
        password = token_urlsafe(28)
        env = clean_env(password)
        help_result = subprocess.run([*CLI, "--help"], cwd=content, env=env, capture_output=True, check=True,
                                     text=True, encoding="utf-8", timeout=12).stdout
        require(all(not re.search(r"(?<!\w)" + x + r"(?![\w-])", help_result)
                    for x in ("--bind", "--allow-lan", "--peer", "--compute", "--voice", "--public")),
                "Unsupported network or model switch appeared in candidate")
        cert, key = make_certificate(openssl, temp)
        db = temp / "empty.sqlite3"
        trusted = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        trusted.load_verify_locations(cafile=str(cert))
        title = "合成候选验收：纸桥日程"
        ask = "合成验收：怎样做纸船？"
        with serve(content, db, cert, key, env) as port:
            untrusted = Client(port, ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT))
            try:
                untrusted.call("/")
            except ssl.SSLCertVerificationError:
                pass
            else:
                raise RuntimeError("Candidate trusted without its individual test certificate")
            owner = Client(port, trusted)
            require(owner.call("/")[0] == 200 and owner.call("/app.js")[0] == 200, "Missing packaged static assets")
            owner.api("session", status=401)
            session = owner.login(password, "合成候选主会话")
            require(session.get("host_candidate") is True and session.get("standalone_pc") is True,
                    "Ordinary desktop node was launched instead of candidate")
            require(owner.call("/api/voice/avatar/")[0] == 404, "Candidate should not serve role resources")
            owner.api("agenda", {"op_id": operation_id(), "title": title, "date": "2027-03-23"})
            def ready_model():
                result = owner.api("compute")
                return result if "fixture-b" in result["models"] else None

            caps = waiting(ready_model, "Candidate has no built-in synthetic model")
            require(caps["backend"] == "mock" and caps["models"] == ["fixture-a", "fixture-b"], "Unexpected installed candidate model")
            write = {"op_id": operation_id(), "model": "fixture-b", "text": ask}
            owner.api("compute/start", write)
            waiting(lambda: owner.api("compute/status", {"op_id": write["op_id"]})["status"] == "done",
                    "Bundled fixture could not generate on its own")
            messages = owner.api("state")["messages"]
            msg = next(row for row in messages if row["role"] == "assistant")
            require("fixture-b" in msg["text"], "Wrong requested fixture ran")
            audio = read_demo(owner, msg)
            other = Client(port, trusted)
            other.login(password, "合成候选待撤销会话")
            old_cookie = other.cookie
            owner.api("revoke", {"id": other.device})
            other.api("state", status=401)
            owner.api("logout", {})
            owner.api("session", status=401)
        # Restart the single process on its own database. The ephemeral live
        # session need not be rebound, while committed conversation/date must.
        with serve(content, db, cert, key, env) as port:
            fresh = Client(port, trusted)
            fresh.cookie = old_cookie
            fresh.api("session", status=401)
            fresh.cookie = ""
            fresh.login(password, "合成候选新进程")
            state = fresh.api("state")
            require(state["messages"] == messages, "Written dialogue changed after candidate restart")
            require(len(state["agenda"]) == 1 and state["agenda"][0]["title"] == title,
                    "Calendar did not survive candidate restart")
            fresh.api("logout", {})
        return {"ok": True, "sha256": expected, "files": nfiles, "platform": sys.platform,
                "isolatedLoopback": True, "certWithoutTrustDenied": True, "fixture": "fixture-b",
                "singleProcessNoPC": True, "revokedAndLoggedOut": True, "stateSurvives": True, **audio}


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--bundle", required=True, type=Path)
    cli.add_argument("--sha256", help="Expected hex from a separately recorded builder receipt")
    cli.add_argument("--openssl", default=shutil.which("openssl"), help="Path to preinstalled OpenSSL; no download")
    args = cli.parse_args()
    bundle = args.bundle.resolve(strict=True)
    expected = args.sha256.lower() if args.sha256 else sha256(bundle.read_bytes()).hexdigest()
    if not re.fullmatch(r"[0-9a-f]{64}", expected):
        cli.error("invalid --sha256")
    if not args.openssl:
        cli.error("preinstalled OpenSSL required (use --openssl)")
    try:
        output = run(bundle, expected, args.openssl)
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as err:
        cli.exit(1, f"Candidate smoke stopped: {err}\n")
    print(json.dumps(output, ensure_ascii=False))


if __name__ == "__main__":
    main()
