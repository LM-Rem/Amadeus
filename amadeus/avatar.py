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
from urllib.parse import quote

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
AI_POET_DIRECTORY = "kurisu-new"
AI_POET_ENTRY = "红莉栖.model3.json"
AI_POET = {
    AI_POET_ENTRY: "a39aec5f4e22c433a9c136eec37a54bde085b62ab6e041a9c667466ffa9c5185",
    "红莉栖.moc3": "89d5eebcdf36fd6d1706db07bbe721830fd890676288dd31b92af4c3c524a4fb",
    "红莉栖.2048/texture_00.png": "3c2ecfdd289000014882b55bb937360cda4e450724079b92c4f9b06e8d5b2728",
    "红莉栖.physics3.json": "53fdbb3a49f26bea96f705226c876ded8f1d6ef3b4f4617907b5520d758cec72",
    "红莉栖.cdi3.json": "75fad194e550c8d34856a6966ebb5a6da25fadda03dbbdf243eda92d8190be84",
    "anger.exp3.json": "dfec45350435b24e9c0c5676026739240dd4fe69507cfe661edabe93a95e1ac7",
    "anger.motion3.json": "8b5253434f063c4dc1d6934e75d59868c1fe98ccfb38312c58b8a69b1645db60",
    "joy.exp3.json": "c3521b7ce898c835700f09774fc1d042c63a12aa6100097d890e8a19a940edb6",
    "joy.motion3.json": "c54f5dca5e91bb9a8fa5056fdc379b57db907b4e17cbc9587918c47b7ef964b4",
    "neutral.exp3.json": "06ed46f2e6bcc4dd987ad380cbb8e62134a5fcbe4d35689895cc38e7ff613468",
    "neutral.motion3.json": "808628f2a74e30ecbac54214c54a682e5f9a0001badbc087ac5a12a0cbe5a0de",
    "random1.motion3.json": "4defeba47411fdc8bf9e9fd31ce4711f214c1d1c40a013eb123b129641fef2fc",
    "random2.motion3.json": "4d8a069cee8accedd65eff4af85d55e41e6f94c68407d0ba42ec90a09e91656d",
    "random3.motion3.json": "779ad7c940c32fc43fa71e0c60d6ff5f34f0ff207313b783ab16add2a5299b3a",
    "random4.motion3.json": "6a6262cf9a6c53a7fc8b1a2c7bd049c4c1c7db497628670b55eb99a9a8a88b22",
    "random5.motion3.json": "3c4dcabe56fcaddbb8891479fa62895ae14690212c9471181c69d9b45914ba82",
    "sadness.exp3.json": "c93b67f070b7e0b69889a9b940cdd032364e73e2e799992f8a3645d7e5a9d55b",
    "sadness.motion3.json": "8e9623549effb80cb81f9bf711ca3aadeca0285accdc986ef5e7ee6e146f3475",
    "shy.exp3.json": "50a42da510a34bdf4ae8b62aafd95f66a70aaac0985f840e7739d84e2c07c4e1",
    "shy.motion3.json": "22a00f47245c7b8d384f129c6aa68a2c190804f41ae6671670612cd5334c7fa2",
    "shy2.exp3.json": "883e7db9d08eaa475d0f090de27e52690228070c596051343ed4fddfbe217077",
    "shy2.motion3.json": "03613250b751b88bc6dfbb7affaf9227d2c941e6766245e688dbbe938822f96d",
    "smile1.exp3.json": "c3521b7ce898c835700f09774fc1d042c63a12aa6100097d890e8a19a940edb6",
    "smile1.motion3.json": "f3c5bd81007cb3657c77534c4f0440fc1c66f1ab5021f89731b4fe68f5f40dfb",
    "smile2.exp3.json": "c3521b7ce898c835700f09774fc1d042c63a12aa6100097d890e8a19a940edb6",
    "smile2.motion3.json": "53ce04ba45614fae9042c49100bf6574cdba4b1cb532bc8ed089b448cbe60875",
    "surprise.exp3.json": "136fb85b2086a992d4d5ca122ce28dff3b7ff5c208398b15eaed4949558345aa",
    "surprise.motion3.json": "235428727196e0217ebc62129552c17d435ba68b03e26f5a892bea2664315c4d",
    "unhappy.exp3.json": "c93b67f070b7e0b69889a9b940cdd032364e73e2e799992f8a3645d7e5a9d55b",
    "unhappy.motion3.json": "33878d5962860f80b7a6efb30be334cfe183664dffd9662b9f04a8d4925daed8",
}
LEGACY_FALLBACK = "新角色素材缺失或未通过核对；已切回旧版红莉栖。"
SOURCE_VIEWER_FALLBACK = "此版本不包含源码新角色渲染器；已切回旧版红莉栖。"
ASSET_LIMIT = 15 * 1024 * 1024
# "neutral" clears the overlay; "neutral_pose" selects the authored neutral asset.
EXPRESSION_ASSETS = {
    "neutral_pose": "neutral", "anger": "anger", "joy": "joy", "sadness": "sadness",
    "shy": "shy", "shy2": "shy2", "smile1": "smile1", "smile2": "smile2",
    "surprise": "surprise", "unhappy": "unhappy",
}
EXPRESSIONS = ("neutral", *EXPRESSION_ASSETS, "smile")  # Compatibility alias for smile1.
MOTIONS = ("neutral", "anger", "joy", "sadness", "shy", "shy2", "smile1", "smile2",
           "surprise", "unhappy", "random1", "random2", "random3", "random4", "random5")


def motion_time(motion):
    # Rounded up from Meta.Duration of the pinned source motion files.
    if motion not in MOTIONS:
        return 0
    if motion.startswith("random"):
        return 3.0
    return 3.34 if motion in ("shy", "surprise") else 4.3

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
    limit = ASSET_LIMIT
    if path.stat().st_size > limit:
        raise ValueError(f"角色资源过大：{path.name}")
    with path.open("rb") as source:
        raw = source.read(limit + 1)
    if len(raw) > limit:
        raise ValueError(f"角色资源过大：{path.name}")
    if sha256(raw).hexdigest() != expected:
        raise ValueError(f"角色资源校验不符：{path.name}")
    return raw


def _verified_source_asset(path, expected):
    from tools.build_windows_preview import _walk, _windows_read
    if os.name != "nt":
        _walk(path.absolute(), False)
        return verified(path, expected)
    # The portable material reader accepts only ordinary files on a fixed drive,
    # holds the directory handles during the bounded read, and rejects junctions.
    raw = _windows_read(path.absolute(), ASSET_LIMIT)
    if len(raw) > ASSET_LIMIT or sha256(raw).hexdigest() != expected:
        raise ValueError(f"角色资源校验不符：{path.name}")
    return raw


class AvatarFiles(dict):
    notice = None
    expressions = False


def _legacy_assets(assets, read):
    return {f"kurisu/{name}": read(assets / "kurisu" / name, digest)
            for name, digest in KURISU.items()}


def _viewer_selection(paths, model, label, *, notice=None, fallback=None, expressions=False):
    # Only static model paths and display labels enter the trusted viewer config.
    choice = json.dumps({"model": model, "label": label, "notice": notice, "fallback": fallback,
                         "expressions": expressions,
                         **({"expressionAssets": {**EXPRESSION_ASSETS, "smile": "smile1"},
                             "motions": MOTIONS} if expressions else {})})
    paths["runtime-config.js"] += f"\nglobalThis.amadeusAvatar = Object.freeze({choice});\n".encode("ascii")
    paths.notice = notice
    paths.expressions = expressions


def load_files(root=ROOT, *, model=None):
    if model not in (None, "auto", "legacy"):
        raise ValueError("未知的本机角色选择。")
    assets = root / "assets" / "live2d"
    view = root / "clients" / "live2d"
    paths = AvatarFiles((name, (view / name).read_bytes()) for name in
                        ("index.html", "viewer.js", "viewer.css", "runtime-config.js"))
    read = _verified_source_asset if model is not None else verified
    for name, expected in RUNTIME.items():
        paths[f"vendor/{name}"] = read(assets / "runtime" / name, expected)
    # Preserve the byte-pinned portable viewer and serve the source variant only
    # for an explicit source selection, under the same single viewer.js route.
    if model is not None:
        try:
            paths["viewer.js"] = (view / "source-viewer.js").read_bytes()
        except FileNotFoundError:
            paths.update(_legacy_assets(assets, read))
            if model == "auto":
                paths.notice = SOURCE_VIEWER_FALLBACK
            return paths
    legacy_url = f"kurisu/{MAJOR}"
    if model == "auto":
        try:
            # Browsers percent-encode the Unicode relative URLs from model3.json.
            # The host looks up those exact keys, never converting a URL to a file path.
            chosen = {quote(f"{AI_POET_DIRECTORY}/{name}"):
                      read(assets / AI_POET_DIRECTORY / name, digest)
                      for name, digest in AI_POET.items()}
        except (OSError, ValueError):
            paths.update(_legacy_assets(assets, read))
            _viewer_selection(paths, legacy_url, "红莉栖 · 旧版", notice=LEGACY_FALLBACK)
        else:
            fallback = None
            try:
                paths.update(_legacy_assets(assets, read))
            except (OSError, ValueError):
                pass
            else:
                fallback = legacy_url
            paths.update(chosen)
            _viewer_selection(paths, quote(f"{AI_POET_DIRECTORY}/{AI_POET_ENTRY}"),
                              "红莉栖 · ai-poet", fallback=fallback, expressions=True)
    else:
        paths.update(_legacy_assets(assets, read))
        if model == "legacy":
            _viewer_selection(paths, legacy_url, "红莉栖 · 旧版")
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
    def __init__(self, files, *, expression_debug=False):
        self.expression_debug = expression_debug is True
        self.token = secrets.token_urlsafe(24)
        self.pose = json.dumps(NEUTRAL).encode("ascii")
        self.expressions = getattr(files, "expressions", False) is True
        self._expression = (0, "neutral", b'[0,"neutral"]', False, "none")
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
                if name == "pose.json":
                    raw = owner.pose
                elif name == "expression.json":
                    raw = owner._expression[2] if owner.expressions else None
                else:
                    raw = files.get(name)
                if raw is None:
                    self.send_error(404)
                    return
                if owner.expression_debug and name == "runtime-config.js":
                    raw += b"\nglobalThis.amadeusExpressionDebug = true;\n"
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

    def set_expression(self, value, *, release=False, motion="none"):
        if self.expressions:
            value = value if type(value) is str and value in EXPRESSIONS else "neutral"
            motion = motion if type(motion) is str and motion in MOTIONS and not release else "none"
            revision, previous, _, previous_release, previous_motion = self._expression
            soft = (release is True and value == "neutral"
                    and (previous != "neutral" or previous_release or previous_motion != "none"))
            if (value, soft, motion) != (previous, previous_release, previous_motion):
                revision += 1
                fields = ((revision, value, "play", motion) if motion != "none" else
                          (revision, value, "release") if soft else (revision, value))
                payload = json.dumps(fields, separators=(",", ":")).encode("ascii")
                self._expression = (revision, value, payload, soft, motion)
            return revision
        return None

    def reset(self):
        self.pose = json.dumps(NEUTRAL).encode("ascii")
        if getattr(self, "expressions", False):
            self.set_expression("neutral")

    def close(self):
        if not self.closed:
            self.reset()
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


def prepare_avatar(verified_files=None, *, model=None):
    # Inspection only: no renderer process, listening socket or Tk resources.
    if verified_files is not None and model is not None:
        raise ValueError("安装预览只使用核对过的专用角色。")
    browser = find_browser()
    files = (verified_files if verified_files is not None else
             load_files(model=model) if model is not None else load_files())
    return browser, files


class Avatar:
    def __init__(self, root, output, state, private, *, verified_files=None, prepared=None, model=None,
                 expression_debug=False):
        if expression_debug and (verified_files is not None or (prepared is None and model != "auto")):
            raise ValueError("表情调试只接受源码角色。")
        if prepared is not None and (verified_files is not None or model is not None):
            raise ValueError("只接受一份已核对的角色来源。")
        self.browser, files = (prepared if prepared is not None else
                               prepare_avatar(verified_files, model=model) if model is not None else
                               prepare_avatar(verified_files))
        self.notice = getattr(files, "notice", None)
        self.expressions = getattr(files, "expressions", False) is True
        self.host = AvatarHost(files, expression_debug=True) if expression_debug else AvatarHost(files)
        self.root, self.output, self.state, self.private = root, output, state, private
        self.started = self.changed = perf_counter()
        self.affect = Affect()
        self.process = self.profile = None
        self.tick_id = root.after(0, self.tick)

    def show(self):
        if self.process is not None and self.process.poll() is None:
            return
        self.host.reset()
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

    def expression_player(self):
        if self.expressions and self.process is not None and self.process.poll() is None:
            return self.process
        return None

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
