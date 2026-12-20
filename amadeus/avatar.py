"""Opt-in local Live2D sidecar. Only render assets and numeric pose leave Tk."""
from hashlib import sha256
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from math import isfinite
from pathlib import Path
import json
import os
import secrets
from subprocess import DEVNULL, Popen, TimeoutExpired
from tempfile import TemporaryDirectory
from threading import Thread
from time import perf_counter

from .motion import Affect

ROOT = Path(__file__).resolve().parents[1]
MAJOR = "amadeusV1.model3.json"
KURISU = {
    MAJOR: "2723fbf70246911a3b61507c8cd527734f31ad2815876c0cd154c957089249a3",
    "amadeusV1.moc3": "8a155e35d1a62c1ca7f706bfc372162f6c9040e34077bbfb1f7f841f79f8f0f1",
    "amadeusV1.cdi3.json": "f0d9154139140a4edcb80b4d409212b51c917dfbbdd4547d6663a07b3c79cf57",
    "amadeusV1.physics3.json": "b507aa328abbc4d8aaf02d527c3618a850e6001dc97b83d1c3eabeeb4e45d093",
    "amadeusV1.1024/texture_00.png": "ffdcf1c647e3a3a3f39f74afa3fcaf705811e378cacb6d376ca0f3338beb0920",
    "motions/idle.motion3.json": "0159246f230f6afd370bbc188918cfd63b50b5df9210fc24738c5b88d687af98",
}
RUNTIME = {
    "pixi.min.js": "712a3e1943b062a907d86c5bb56b67c7b32a3f03b3654768b00b7016d30a24c6",
    "cubism4.min.js": "3167dbb6baa75762be5bd8acec8d6f1e29f4b966041e9884976b178137095438",
    "live2dcubismcore.min.js": "913e10e881aa7abec8e65bbb8c2540db3fe9acf987c7537befa521f8a7f51009",
}
MIME = {".html": "text/html; charset=utf-8", ".css": "text/css; charset=utf-8",
        ".js": "text/javascript; charset=utf-8", ".png": "image/png",
        ".json": "application/json", ".moc3": "application/octet-stream"}
FIELDS = ("mouth", "smile", "lids", "gaze_x", "gaze_y", "breath")
CSP = ("default-src 'none'; script-src 'self' 'unsafe-eval'; style-src 'self'; "
       "img-src 'self' data: blob:; connect-src 'self'; form-action 'none'; "
       "frame-ancestors 'none'; base-uri 'none'")
NEUTRAL = (0, 0, 1, 0, 0, 0)


def verified(path, expected):
    limit = 15 * 1024 * 1024
    if path.stat().st_size > limit:
        raise ValueError(f"角色资源过大：{path.name}")
    with path.open("rb") as source:
        raw = source.read(limit + 1)
    if len(raw) > limit:
        raise ValueError(f"角色资源过大：{path.name}")
    if sha256(raw).hexdigest() != expected:
        raise ValueError(f"角色资源校验不符：{path.name}")
    return raw


def load_files(root=ROOT):
    assets = root / "assets" / "live2d"
    view = root / "clients" / "live2d"
    paths = {name: (view / name).read_bytes() for name in ("index.html", "viewer.js", "viewer.css", "runtime-config.js")}
    for name, expected in RUNTIME.items():
        paths[f"vendor/{name}"] = verified(assets / "runtime" / name, expected)
    for name, expected in KURISU.items():
        paths[f"kurisu/{name}"] = verified(assets / "kurisu" / name, expected)
    return paths


def numeric_pose(pose):
    numbers = []
    for index, key in enumerate(FIELDS):
        value = float(getattr(pose, key))
        if not isfinite(value):
            value = NEUTRAL[index]
        numbers.append(round(max(0 if key in ("mouth", "lids") else -1, min(1, value)), 4))
    return numbers


class LocalServer(ThreadingHTTPServer):
    daemon_threads = True

    def handle_error(self, request, client_address):
        # No renderer request logging, including cancelled browser connections.
        pass


class AvatarHost:
    def __init__(self, files):
        self.token = secrets.token_urlsafe(24)
        self.pose = json.dumps(NEUTRAL).encode("ascii")
        self.closed = False
        owner = self

        class Handler(BaseHTTPRequestHandler):
            timeout = 4

            def log_message(self, *args):
                pass

            def do_GET(self):
                hostname = f"127.0.0.1:{self.server.server_port}"
                prefix = f"/{owner.token}/"
                required = f"http://{hostname}"
                if (self.headers.get("Host") != hostname or not self.path.startswith(prefix)
                        or self.headers.get("Origin", required) != required
                        or self.headers.get("Sec-Fetch-Site") in ("cross-site", "same-site")):
                    self.send_error(404)
                    return
                name = self.path[len(prefix):]
                raw = owner.pose if name == "pose.json" else files.get(name)
                if raw is None:
                    self.send_error(404)
                    return
                self.send_response(200)
                self.send_header("Content-Type", MIME[Path(name).suffix])
                self.send_header("Content-Length", str(len(raw)))
                self.send_header("Cache-Control", "no-store")
                self.send_header("Content-Security-Policy", CSP)
                self.send_header("Cross-Origin-Resource-Policy", "same-origin")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.send_header("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
                self.send_header("Referrer-Policy", "no-referrer")
                self.end_headers()
                self.wfile.write(raw)

        self.server = LocalServer(("127.0.0.1", 0), Handler)
        self.worker = Thread(target=self.server.serve_forever, kwargs={"poll_interval": .1}, daemon=True)
        try:
            self.worker.start()
        except RuntimeError:
            self.server.server_close()
            raise
        self.url = f"http://127.0.0.1:{self.server.server_port}/{self.token}/index.html"

    def update(self, pose):
        self.pose = json.dumps(numeric_pose(pose), separators=(",", ":")).encode("ascii")

    def reset(self):
        self.pose = json.dumps(NEUTRAL).encode("ascii")

    def close(self):
        if not self.closed:
            self.closed = True
            self.server.shutdown()
            self.server.server_close()
            self.worker.join(1)


def find_browser():
    options = (("ProgramFiles(x86)", "Microsoft/Edge/Application/msedge.exe"),
               ("ProgramFiles", "Microsoft/Edge/Application/msedge.exe"),
               ("ProgramFiles", "Google/Chrome/Application/chrome.exe"),
               ("LOCALAPPDATA", "Google/Chrome/Application/chrome.exe"))
    for base, suffix in options:
        if directory := os.environ.get(base):
            path = Path(directory) / suffix
            if path.is_file():
                return path
    raise FileNotFoundError("找不到已安装的 Edge 或 Chrome。")


def command(browser, directory, url, *, headless=False, position=None):
    args = [str(browser), f"--user-data-dir={directory}", "--no-first-run",
            "--no-default-browser-check", "--disable-extensions", "--disable-background-networking",
            "--disable-sync", "--disable-component-update", "--disable-default-apps"]
    if headless:
        return [*args, "--headless=new", "--use-angle=swiftshader", "--enable-unsafe-swiftshader", url]
    if position:
        args.append(f"--window-position={position[0]},{position[1]}")
    return [*args, "--window-size=520,710", f"--app={url}"]


def prepare_avatar(verified_files=None):
    # Inspection only: no renderer process, listening socket or Tk resources.
    browser = find_browser()
    files = load_files() if verified_files is None else verified_files
    return browser, files


class Avatar:
    def __init__(self, root, output, state, private, *, verified_files=None, prepared=None):
        if prepared is not None and verified_files is not None:
            raise ValueError("只接受一份已核对的角色来源。")
        self.browser, files = prepare_avatar(verified_files) if prepared is None else prepared
        self.host = AvatarHost(files)
        self.root, self.output, self.state, self.private = root, output, state, private
        self.started = self.changed = perf_counter()
        self.affect = Affect()
        self.process = self.profile = None
        self.tick_id = root.after(0, self.tick)

    def show(self):
        if self.process is not None and self.process.poll() is None:
            return
        if self.profile:
            self.profile.cleanup()
        self.profile = TemporaryDirectory(prefix="amadeus-avatar-", ignore_cleanup_errors=True)
        try:
            x = self.root.winfo_rootx() + self.root.winfo_width() + 12
            y = max(28, self.root.winfo_rooty() - 26)
            position = (x, y) if 0 <= x <= self.root.winfo_screenwidth() - 540 else None
            args = command(self.browser, self.profile.name, self.host.url, position=position)
            self.process = Popen(args, stdout=DEVNULL, stderr=DEVNULL)
        except OSError:
            self.profile.cleanup()
            raise

    def tick(self):
        now = perf_counter()
        if self.private() or self.process is None or self.process.poll() is not None:
            self.host.reset()
        else:
            age = max(0, now-self.changed)
            affect = Affect(*(getattr(self.affect, name) * 2 ** (-age / half)
                              for (name, _), half in zip(Affect._fields_, (900, 300, 600, 1200, 180))))
            self.host.update(self.output.frame(int((now-self.started)*1000), self.state(), affect))
        self.tick_id = self.root.after(33, self.tick)

    def reflect(self, mood):
        self.changed = perf_counter()
        self.affect = Affect() if mood is None else Affect(*(getattr(mood, n) for n, _ in Affect._fields_))

    def close(self):
        self.root.after_cancel(self.tick_id)
        self.host.close()
        if self.process is not None and self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(timeout=2)
            except TimeoutExpired:
                self.process.kill()
                self.process.wait(2)
        if self.profile:
            self.profile.cleanup()
