"""Next-version, non-root Linux service admission. Only the independently approved current text can leave."""
import contextlib
import json
import os
from pathlib import Path
import re
import sqlite3
import stat
import sys
import time

from . import web, web_unified as unified
from .web_cloud_budget import RequestBudget
from .web_dashscope_text import DashScopeTextBackend

PORT = 18773
# Deliberately conservative fixed gates. Counts are not a provider-currency billing cutoff.
DAILY, MONTHLY, PROCESS = 2, 5, 2
APP = 0x414D4631  # AMF1
_SUFFIX = ".cn-beijing.maas.aliyuncs.com"
BASE = {"password", "cert.pem", "key.pem"}
EXTRA = {"provider-policy.json", "dashscope.key"}
FILES = ("cloud.db", "cloud.db.sync.sqlite3", "budget.sqlite3")
AGREE = "send-current-text-once"


def refuse():
    raise ValueError("service_profile_refused")


# ECS81: POSIX ACL mode's group bits represent the MASK, not owning group grants.
_CREDENTIAL81 = Path("/run/credentials/amadeus-daily79.service")


def _exact_acl81(path, perm, *, directory=False):
    """Exact binary Linux POSIX access ACL; no other named user/group fits this profile."""
    import errno
    import struct
    uid = os.geteuid()
    if uid == 0 or uid >= 0xffffffff:
        return False
    no_id = 0xffffffff
    entries = ((1, perm, no_id), (2, perm, uid), (4, 0, no_id),
               (16, perm, no_id), (32, 0, no_id))
    expected = struct.pack("<I", 2) + b"".join(struct.pack("<HHI", *e) for e in entries)
    def attribute(name):
        return os.getxattr(path, name) if isinstance(path, int) else os.getxattr(path, name, follow_symlinks=False)
    try:
        if attribute("system.posix_acl_access") != expected:
            return False
        if directory:
            try:
                attribute("system.posix_acl_default")
            except OSError as exc:
                if exc.errno != errno.ENODATA:
                    return False
            else:
                return False
    except (OSError, AttributeError, TypeError, ValueError):
        return False
    return True


def _systemd_dir81(path):
    if not sys.platform.startswith("linux") or path != _CREDENTIAL81:
        return False
    try:
        if path.resolve(strict=True) != path or not path.is_mount() or not (os.statvfs(path).f_flag & os.ST_RDONLY):
            return False
        for parent in (path.parent, path.parent.parent):
            info = parent.lstat()
            if (not stat.S_ISDIR(info.st_mode) or (info.st_uid, info.st_gid) != (0, 0)
                    or info.st_mode & 0o022):
                return False
        info = path.lstat()
        fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            s = os.fstat(fd)
            return (os.path.samestat(info, s) and stat.S_ISDIR(s.st_mode) and stat.S_IMODE(s.st_mode) == 0o550
                    and (s.st_uid, s.st_gid) == (0, 0) and os.fstatvfs(fd).f_flag & os.ST_RDONLY
                    and _exact_acl81(fd, 5, directory=True))
        finally:
            os.close(fd)
    except (OSError, AttributeError, RuntimeError, ValueError):
        return False


def _systemd_file81(path, info, opened=None):
    if (path.parent != _CREDENTIAL81 or path.name not in BASE | EXTRA or not stat.S_ISREG(info.st_mode)
            or stat.S_IMODE(info.st_mode) != 0o440 or not _systemd_dir81(path.parent)):
        return False
    fd = None
    try:
        if opened is None:
            fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        target = opened if opened is not None else fd
        s = os.fstat(target)
        return (os.path.samestat(info, s) and stat.S_ISREG(s.st_mode) and stat.S_IMODE(s.st_mode) == 0o440
                and (s.st_uid, s.st_gid, s.st_nlink) == (0, 0, 1) and _exact_acl81(target, 4))
    except (OSError, AttributeError, ValueError):
        return False
    finally:
        if fd is not None:
            os.close(fd)


def protected_dir(value, *, state=False):
    if not sys.platform.startswith("linux") or os.geteuid() == 0 or not value:
        refuse()
    p = Path(value)
    if not p.is_absolute() or p.resolve(strict=True) != p:
        refuse()
    info = p.lstat()
    if not state and _systemd_dir81(p):
        return p
    if (not stat.S_ISDIR(info.st_mode) or info.st_uid not in ((os.geteuid(),) if state else (0, os.geteuid())) or
            stat.S_IMODE(info.st_mode) not in ((0o700,) if state else (0o500, 0o700))):
        refuse()
    return p


def file_info(path, *, credential=False):
    s = path.lstat()
    if credential and _systemd_file81(path, s):
        return s
    if (not stat.S_ISREG(s.st_mode) or s.st_nlink != 1 or s.st_uid not in
            ((0, os.geteuid()) if credential else (os.geteuid(),)) or s.st_mode & 0o077):
        refuse()
    return s


def credential(directory, name, limit):
    source = directory / name
    info = file_info(source, credential=True)
    if not 0 < info.st_size <= limit:
        refuse()
    fd = os.open(source, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as f:
        if not os.path.samestat(info, os.fstat(f.fileno())):
            refuse()
        if info.st_mode & 0o077 and not _systemd_file81(source, info, f.fileno()):
            refuse()
        b = f.read(limit + 1)
    if not 0 < len(b) <= limit:
        refuse()
    return b


def secret(directory, name):
    raw = credential(directory, name, 260).removesuffix(b"\n")
    if not 16 <= len(raw) <= 256 or any(not 33 <= i <= 126 for i in raw):
        refuse()
    return raw.decode("ascii")


def unique(pairs):
    x = dict(pairs)
    if len(x) != len(pairs):
        refuse()
    return x


def policy(creds):
    """Read only nonsensitive release declaration. Never open a Key for status or mock."""
    files = {p.name for p in creds.iterdir()}
    if files in (BASE, BASE | EXTRA):
        for name in files:
            file_info(creds / name, credential=True)  # metadata/ACL, never Key bytes
    if files == BASE:
        return None
    if files != BASE | EXTRA:
        refuse()
    cfg = json.loads(credential(creds, "provider-policy.json", 1024), object_pairs_hook=unique)
    if type(cfg) is not dict or set(cfg) != {"version", "mode", "workspace", "provider_billing_stop"}:
        refuse()
    w = cfg["workspace"]
    if (type(cfg["version"]) is not int or cfg["version"] != 1 or cfg["mode"] != "current-text"
            or cfg["provider_billing_stop"] != "operator-verified" or type(w) is not str or len(w) > 63
            or not re.fullmatch(r"(?:ws|llm)-[a-z0-9]+(?:-[a-z0-9]+)*", w)):
        refuse()
    return w


class _Store(unified._UnifiedStore):
    _application_id = APP


class _Pair(unified.UnifiedPair):
    _store_type = _Store


def init(state):
    if any(state.iterdir()):
        refuse()
    RequestBudget.create(state / FILES[2], daily=DAILY, monthly=MONTHLY)
    _Pair(state / FILES[0], "cloud").stop()
    for name in FILES:
        (state / name).chmod(0o600)


def startup_state(state):
    if os.path.lexists(state / "INSPECTION_ONLY"):
        refuse()
    for name in FILES:
        file_info(state / name)
    # Existing empty or foreign files must not be 'repaired' by the ordinary store constructors.
    for name, expected in zip(FILES[:2], (APP, 0x41575331)):
        with contextlib.closing(sqlite3.connect((state/name).as_uri()+"?mode=ro", uri=True)) as db:
            db.execute("PRAGMA trusted_schema=OFF")
            if db.execute("PRAGMA application_id").fetchone() != (expected,):
                refuse()
    budget = RequestBudget(state / FILES[2])
    usage = budget.usage()
    if (usage["daily_limit"], usage["monthly_limit"]) != (DAILY, MONTHLY):
        refuse()
    return budget


def public_status(enabled):
    return {"profile": "explicit-current-text" if enabled else "offline-fixture", "region": "cn-beijing" if enabled else None,
            "textModel": "qwen-flash" if enabled else "mock", "tts": "mock", "historyToProvider": False,
            "dailyRequests": DAILY, "monthlyRequests": MONTHLY, "providerBillingVerifiedHere": False,
            "publicListener": False, "startupProbe": False}


class _Handler(unified._Handler):
    def _headers_ok(self):
        if (self.client_address[0] != "127.0.0.1" or self.server.server_address[0] != "127.0.0.1" or
                any(h.lower() == "forwarded" or h.lower().startswith("x-forwarded-") for h in self.headers)):
            raise web._Problem(403, "direct_loopback_required")
        if self.server.provider_enabled and self.path in ("/provider73", "/provider73.js"):
            web._Handler._headers_ok(self)
            if self.command != "GET":
                raise web._Problem(404, "not_found")
            return
        super()._headers_ok()
        if (self.server.provider_enabled and self.path == "/api/compute/start" and
                self.headers.get_all("X-Amadeus-Submit", []) != [AGREE]):
            raise web._Problem(403, "confirm_current_text")

    def _get(self):
        if self.server.provider_enabled and self.path in ("/provider73", "/provider73.js"):
            with self.server.gate:
                self.server.prune(time.monotonic())
                self._session()
            js = self.path.endswith(".js")
            kind = "text/javascript" if js else "text/html"
            self._reply(200, (web._ROOT.parent / "provider73" / ("send.js" if js else "send.html")).read_bytes(),
                        kind + "; charset=utf-8")
            return
        if self.server.provider_enabled and self.path == "/":
            html = (web._ROOT / "index.html").read_bytes()
            mark = b'<form id="chat-form"'
            if html.count(mark) != 1:
                raise web._Problem(500, "static_unavailable")
            note = '<p class="memory-jump"><a href="/provider73">本次文字交给北京百炼…</a><small>需另行确认；普通日程对话不外发，朗读为模拟。</small></p>'
            return self._reply(200, html.replace(mark, note.encode() + mark), "text/html; charset=utf-8")
        super()._get()

    def _json(self, status, value, **kw):
        # Only the deliberate current-text form may submit paid work. Don't advertise an
        # inoperable dropdown on the ordinary page; its local rule-based chat still works.
        if status == 200 and self.server.provider_enabled and self.path == "/api/compute" and "models" in value:
            value = {**value, "models": []}
        super()._json(status, value, **kw)


@contextlib.contextmanager
def open_service(statedir, credentialdir, *, port=PORT, transport=None):
    """Transport substitution is for offline tests only. No runtime URL/transport option."""
    state, creds = protected_dir(statedir, state=True), protected_dir(credentialdir)
    if state == creds or state in creds.parents or creds in state.parents:
        refuse()
    # POSIX flock on the actual directory FD: no new state file, no races via unlinking a lock file.
    import fcntl
    lock = os.open(state, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        workspace = policy(creds)
        usage = startup_state(state)
        password = secret(creds, "password")
        for name in ("cert.pem", "key.pem"):
            file_info(creds / name, credential=True)
        backend = None
        if workspace is not None:
            key = secret(creds, "dashscope.key")
            if key == password:
                refuse()
            backend = DashScopeTextBackend(endpoint="https://" + workspace + _SUFFIX + "/compatible-mode/v1/chat/completions",
                         model="qwen-flash", enabled=True, api_key=key, max_requests=PROCESS,
                         timeout=12., max_tokens=128, transport=transport)
        pair = _Pair(state / FILES[0], "cloud")
        try:
            with unified.make_browser(pair, password, creds / "cert.pem", creds / "key.pem", port,
                    text_api=backend, budget=usage if backend is not None else None, local_memory=False) as server:
                server.cookie_name = "__Host-amadeus_provider73_" + str(server.server_port)
                server.provider_enabled = backend is not None
                server.RequestHandlerClass = _Handler
                yield server
        finally:
            pair.stop()
    finally:
        os.close(lock)


def main(argv=None):
    args = sys.argv[1:] if argv is None else argv
    if args not in (["init"], ["check"], ["serve"]):
        raise ValueError("choose_init_check_or_serve")
    os.umask(0o077)
    # Store credentials are the only accepted source; remove ambient credentials, API endpoint,
    # proxy and TLS debug/override env by NAME, never read their values or emit them.
    for k in tuple(os.environ):
        if k.startswith("AMADEUS_") or k.upper() in {
            "HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "SSLKEYLOGFILE", "SSL_CERT_FILE", "SSL_CERT_DIR"}:
            del os.environ[k]
    state = protected_dir(os.environ.get("STATE_DIRECTORY"), state=True)
    if args == ["init"]:
        init(state)
        print("Independent empty fixture and capped request ledger initialized.")
        return
    creds = protected_dir(os.environ.get("CREDENTIALS_DIRECTORY"))
    if args == ["check"]:
        startup_state(state)
        print(json.dumps(public_status(policy(creds) is not None), separators=(",", ":")))
        return
    with open_service(state, creds) as server:
        print("Provider73 service: https://127.0.0.1:18773/ (no startup probe)", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, RuntimeError, TypeError, KeyError, sqlite3.Error):
        sys.exit("Provider73 refused. Verify the private fixture state and explicit approved profile locally.")
