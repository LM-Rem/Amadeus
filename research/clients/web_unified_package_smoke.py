"""Exercise a verified unified archive from an empty directory; fixture-only localhost.

Run from the checkout. The controller uses repository test helpers for disposable
certificates and HTTP assertions; ALL serving processes run from the extracted ZIP
using -E -S (no PYTHONPATH/site) and a minimal synthetic environment.
"""
import argparse
import base64
from contextlib import contextmanager
import io
import json
import os
from pathlib import Path
from queue import Empty, Queue
import re
import secrets
import socket
import ssl
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Thread
from time import monotonic
import wave

from research.clients.web_host_smoke import Client, make_certificate, operation_id, require, waiting
from research.clients.web_tls_fixture import make_test_pair, _openssl_bin
from tools.build_web_unified import check

PY = [sys.executable, "-E", "-S", "-B", "-X", "utf8"]
CLI = [*PY, "-m", "amadeus.web_unified"]


def _env(secret, home):
    allowed = ("SystemRoot", "WINDIR", "PATH", "TEMP", "TMP", "TMPDIR", "LANG")
    env = {k: os.environ[k] for k in allowed if k in os.environ}
    return {**env, "HOME": str(home), "USERPROFILE": str(home), "LOCALAPPDATA": str(home),
            "APPDATA": str(home), "AMADEUS_UNIFIED_PASSWORD": secret}


@contextmanager
def verified_server(content, env, args):
    child = subprocess.Popen([*CLI, *args], cwd=content, env=env, stdin=subprocess.DEVNULL,
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf8")
    events = Queue()
    def read():
        for line in child.stdout:
            events.put(line)
    thread = Thread(target=read, daemon=True)
    thread.start()
    try:
        deadline = monotonic() + 15
        while child.poll() is None and monotonic() < deadline:
            try:
                line = events.get(timeout=.1)
            except Empty:
                continue
            m = re.search(r"https://127\.0\.0\.1:(\d+)/", line)
            if m:
                yield int(m[1])
                return
        raise RuntimeError("extracted unified process did not publish a loopback URI")
    finally:
        if child.poll() is None:
            child.terminate()
            try:
                child.wait(timeout=5)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait(timeout=5)
        thread.join(2)
        child.stdout.close()


def _voice(owner, mid):
    ticket = owner.api("voice/start", {"message_id": mid})
    total = 0
    for i in range(ticket["part_count"]):
        req = {"ticket": ticket["ticket"], "index": i}
        def part():
            p = owner.api("voice/next", req)
            return p if p["status"] == "ready" else None
        clip = waiting(part, "no fixture audio")
        require(clip["ja"] and clip["zh"], "no bilingual subtitles")
        with wave.open(io.BytesIO(base64.b64decode(clip["wav"], validate=True))) as f:
            require(f.getnchannels() == 1 and f.getsampwidth() == 2 and any(f.readframes(f.getnframes())),
                    "invalid mock PCM")
            total += f.getnframes()
        owner.api("voice/ack", req)
    require(owner.api("voice/next", {"ticket": ticket["ticket"], "index": ticket["part_count"]})["status"] == "done",
            "no playback completion")
    return total


def run(bundle, digest, openssl):
    with TemporaryDirectory(prefix="amadeus-unified56-") as tmp:
        root = Path(tmp).resolve()
        content = root / "empty"
        result = check(bundle, expected=digest, extract=content)
        web_cert, web_key = make_certificate(openssl, root)
        tls = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        tls.load_verify_locations(cafile=str(web_cert))
        ids = root / "identities"
        ids.mkdir()
        cloud_identity, pc_identity = make_test_pair(ids, openssl)
        with socket.socket(socket.AF_INET) as pick:
            pick.bind(("127.0.0.1", 0))
            node_port = pick.getsockname()[1]
        def args(node, identity=None):
            a = ["--node", node, "--db", str(root / (node+".sqlite3")), "--cert", str(web_cert),
                 "--key", str(web_key), "--port", "0"]
            if identity is not None:
                a += ["--node-port", str(node_port)]
                for key, flag in (("ca", "node-ca"), ("cert", "node-cert"), ("key", "node-key"),
                                  ("peer_sha256", "peer-sha256")):
                    a += ["--" + flag, str(identity[key])]
            return a
        password = secrets.token_urlsafe(28)
        env = _env(password, root)
        def job(argv, code=0):
            p = subprocess.run(argv, cwd=content, env=env, stdin=subprocess.DEVNULL, capture_output=True,
                               text=True, encoding="utf-8", timeout=10)
            require(p.returncode == code, "incorrect packaged CLI result: " + str(p.returncode))
            return p.stdout

        # Import the exact code under test without inheriting checkout/site packages.
        job([*PY, "-c", "import amadeus.web_unified,amadeus.web_private_tls,amadeus.web_memory_context,"
             "amadeus.web_cloud_budget,amadeus.web_dashscope_tts;import pathlib;"
             "assert pathlib.Path(amadeus.web_unified.__file__).resolve().parent.parent == pathlib.Path.cwd()"])
        job([*CLI, *args("cloud"), "--tts-api", "dashscope"], 2)
        # Programmatic no-provider gate exercise in separate Python processes.
        # No transport configured, and neither this nor the fixture below can incur provider cost.
        ledger = str(root / "counts.sqlite3")
        budget = [*PY, "-m", "amadeus.web_cloud_budget"]
        require(json.loads(job([*budget, "init", "--ledger", ledger, "--daily", "1", "--monthly", "2"]))["remaining"] == 1,
                "no fresh shared count")
        reserve = [*PY, "-c", "import sys;from amadeus.web_cloud_budget import RequestBudget;"
                   "RequestBudget(sys.argv[1]).reserve(sys.argv[2])", ledger]
        job([*reserve, "tts"])
        require(json.loads(job([*budget, "status", "--ledger", ledger]))["remaining"] == 0, "limit reset")
        job([*reserve, "text"], 1)
        with verified_server(content, env, args("cloud", cloud_identity)) as port:
            c = Client(port, tls)
            try:
                Client(port, ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)).call("/")
            except ssl.SSLCertVerificationError:
                pass
            else:
                raise RuntimeError("browser accepted an untrusted server")
            c.api("state", status=401)
            for path in ("/", "/app.js", "/style.css"):
                require(c.call(path)[0] == 200, "packaged web file unavailable")
            caps = c.login(password, "合成候选云")
            require(caps.get("unified_preview") is True and c.api("voice")["backend"] == "mock",
                    "unexpected entry or live TTS enabled")
            require(caps.get("memory_sources") is True, "expected authenticated local preview")
            for path in ("/memory", "/memory.js", "/memory.css"):
                require(c.call(path)[0] == 200, "missing packaged local memory page")
            require(c.call("/internal/compute")[0] == 404, "unexpected internal browser route")
            fixture = "合成发布纸桥"
            agenda = c.api("agenda", {"op_id": operation_id(), "title": fixture, "date": "2034-03-22"})["agenda"][0]
            def ready():
                cap = c.api("compute")
                return cap if cap.get("models") else None
            catalog = waiting(ready, "no packaged model")
            require(catalog["backend"] == "mock" and "fixture-b" in catalog["models"], "non-fixture model")
            send = {"model": "fixture-b", "op_id": operation_id(), "text": "合成演练：怎样折纸船？"}
            c.api("compute/start", send)
            waiting(lambda: c.api("compute/status", {"op_id": send["op_id"]})["status"] == "done", "fixture stalled")
            answer = next(m for m in c.api("state")["messages"] if m["role"] == "assistant")
            frames = _voice(c, answer["id"])
            with verified_server(content, env, args("pc", pc_identity)) as pc_port:
                p = Client(pc_port, tls)
                p.login(password, "合成候选电脑")
                def mirrored():
                    state = p.api("state")
                    return agenda in state["agenda"] and any(m["id"] == answer["id"] for m in state["messages"])
                waiting(mirrored, "companion did not replicate exact agenda and message IDs", seconds=16)
                p.api("logout", {})
            c.api("logout", {})
        with verified_server(content, env, args("cloud") + ["--no-local-memory"]) as port:
            fresh = Client(port, tls)
            session = fresh.login(password, "合成候选重启")
            require(not session["memory_sources"] and fresh.call("/memory")[0] == 404,
                    "disabled local evidence page still visible")
            state = fresh.api("state")
            require(agenda in state["agenda"] and any(m["id"] == answer["id"] for m in state["messages"]),
                    "persisted data missing after fresh process")
        result.update(platform=sys.platform, isolatedEmptyTree=True, liveProviders=False, loopbackHTTPS=True,
                      sameBusinessIDsViaMTLS=True, survivesRestart=True, capSurvivesProcess=True, pcmFrames=frames)
        return result


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--bundle", type=Path, required=True)
    p.add_argument("--sha256", required=True)
    p.add_argument("--openssl", type=Path)
    a = p.parse_args(argv)
    print(json.dumps(run(a.bundle.absolute(), a.sha256, _openssl_bin(a.openssl))))


if __name__ == "__main__":
    main()
