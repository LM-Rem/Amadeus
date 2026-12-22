"""Independent TTS-only operator trial. The shipped .pyz contains no private data."""
import argparse
import getpass
import hashlib
import importlib.abc
import importlib.util
import io
import json
import os
from pathlib import Path
import re
import stat
import sys
from threading import Event
import time
import warnings
import wave
import zipfile

BASE_SHA = "816106f08da15cbaebafdf31f20252f43295291e11202c1d134aa2890721f3fe"
BASE = Path("/opt/amadeus-unified60/releases") / BASE_SHA / "Amadeus-Unified-Loopback.zip"
STATE = Path("/var/lib/amadeus-tts-probe72")
LEDGER = "attempt72.sqlite3"
MODEL, VOICE, SAY = "qwen3-tts-flash", "Maia", "こんにちは。"
PINS = {
    "amadeus.web_cloud_tts": "6b983bf8be7e81dc09f32801ba9d110462ae734605a160b2b37c3aad15a35430",
    "amadeus.web_dashscope_tts": "8198676a82506fc557fce526b62a91ab1568e12616065bd083f93eff3a8426e9",
}
# Literal projection, not an allow-any string from a server/exception.
CODES = frozenset((
    "LOCAL_UNKNOWN",
    "InvalidApiKey", "invalid_api_key", "AccessDenied", "access_denied", "Model.AccessDenied",
    "Workspace.AccessDenied", "Arrearage", "AllocationQuota.FreeTierOnly", "InvalidParameter",
    "ModelNotFound", "NotFound", "Throttling", "Throttling.AllocationQuota", "InternalError",
    "BailianGateway.Workspace.NotAuthorised", "DataInspectionFailed", "ServiceUnavailable",
    "LOCAL_HTTP_ERROR", "LOCAL_MEDIA_TYPE", "LOCAL_HTTP_RESPONSE", "LOCAL_SSE_SHAPE",
    "LOCAL_SSE_INCOMPLETE", "LOCAL_AUDIO", "LOCAL_PROVIDER_ERROR",
))


HTTP_STATUSES = frozenset({200, 201, 202, 204, 301, 302, 303, 307, 308, 400, 401, 402, 403,
                           404, 405, 408, 409, 413, 415, 422, 429, 500, 502, 503, 504})


def report(status, **fields):
    print(json.dumps({"status":status, **fields}, separators=(",",":")), flush=True)


def valid(label):
    return (isinstance(label, str) and len(label) <= 63
            and bool(re.fullmatch(r"(?:llm|ws)-[a-z0-9]+(?:-[a-z0-9]+)*", label)))


def entry_name(module):
    return "sealed/" + module.rsplit(".",1)[-1] + ".py"


class _Sealed(importlib.abc.MetaPathFinder, importlib.abc.Loader):
    def __init__(self, sources):
        self._sources = sources

    def find_spec(self, fullname, path=None, target=None):
        if fullname in self._sources:
            return importlib.util.spec_from_loader(fullname, self, origin="sealed-tts72")
        return None

    def create_module(self, spec):
        return None

    def exec_module(self, mod):
        # Sources were validated in memory. No path hooks or user-controlled replacement modules.
        data = self._sources[mod.__name__]
        exec(compile(data, "<sealed:" + mod.__name__ + ">", "exec", dont_inherit=True), mod.__dict__)


def load_runtime(base, pyz):
    if any(k == "amadeus" or k.startswith("amadeus.") for k in sys.modules):
        raise ValueError("unexpected_runtime")
    if (not base.is_absolute() or not base.is_file() or base.is_symlink() or
            base.stat().st_size != 694216 or hashlib.sha256(base.read_bytes()).hexdigest() != BASE_SHA):
        raise ValueError("wrong_base")
    entries = {entry_name(name) for name in PINS} | {"__main__.py"}
    if pyz.is_symlink() or not pyz.is_file() or not 0 < pyz.stat().st_size <= 128 * 1024:
        raise ValueError("wrong_overlay")
    with zipfile.ZipFile(pyz) as z:
        if set(z.namelist()) != entries or len(z.infolist()) != len(entries):
            raise ValueError("wrong_overlay_members")
        sources = {}
        for name, sha in PINS.items():
            info = z.getinfo(entry_name(name))
            if info.compress_type != zipfile.ZIP_STORED or not 0 < info.file_size <= 64 * 1024:
                raise ValueError("wrong_overlay_member")
            data = z.read(info)
            if hashlib.sha256(data).hexdigest() != sha:
                raise ValueError("wrong_overlay_digest")
            sources[name] = data
    sys.path.insert(0, str(base))
    seal = _Sealed(sources)
    sys.meta_path.insert(0, seal)
    try:
        from amadeus import web_cloud_budget as budget
        from amadeus.web_dashscope_tts import DashScopeTTSBackend
        if any(sys.modules[name].__loader__ is not seal for name in PINS):
            raise ValueError("wrong_overlay_import")
    finally:
        sys.meta_path.remove(seal)
    return DashScopeTTSBackend, budget


def secret():
    if not sys.platform.startswith("linux") or not (sys.stdin.isatty() and sys.stderr.isatty()):
        raise ValueError
    import resource
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    with warnings.catch_warnings():
        warnings.simplefilter("error", getpass.GetPassWarning)
        return getpass.getpass("Dedicated Beijing API key (hidden): ")


def check_state(folder):
    st = folder.lstat()
    if not stat.S_ISDIR(st.st_mode) or stat.S_IMODE(st.st_mode) != 0o700 or st.st_uid != os.geteuid():
        raise ValueError
    if os.path.lexists(folder / LEDGER):
        raise FileExistsError


def diagnostics(exc):
    code = getattr(exc, "code", None)
    http = getattr(exc, "http_status", None)
    return {"code":code if type(code) is str and code in CODES else "LOCAL_UNKNOWN",
            "httpStatus":http if type(http) is int and http in HTTP_STATUSES else None}


def once(runtime, label, folder, read):
    cancel, at = Event(), None
    try:
        if not valid(label):
            raise ValueError
        check_state(folder)
        tts_cls, budget = runtime
        tts = tts_cls(workspace=label, model=MODEL, voice=VOICE, api_key=read(),
                      enabled=True, max_requests=1, diagnostics=True)
        ledger = budget.RequestBudget.create(folder / LEDGER, daily=1, monthly=1)
        tts = budget.wrap_tts_backend(tts, ledger)
        at = time.monotonic()
        with wave.open(io.BytesIO(tts.synthesize(SAY, cancel)), "rb") as audio:
            frames = audio.getnframes()
            if (audio.getsampwidth(),audio.getnchannels(),audio.getframerate()) != (2,1,24000) or frames <= 0:
                raise ValueError
        report("tts_ok", elapsedMs=round((time.monotonic()-at)*1000), pcmFrames=frames)
        return 0
    except FileExistsError:
        report("already_used")
    except (KeyboardInterrupt, EOFError):
        cancel.set()
        report("stopped")
    except Exception as exc:
        if at is None:
            report("setup_refused")
        else:
            report("tts_failed", elapsedMs=round((time.monotonic()-at)*1000), **diagnostics(exc))
    return 1


class Parser(argparse.ArgumentParser):
    def error(self, message):
        self.exit(2, '{"status":"invalid_arguments"}\n')


def main(argv=None):
    p = Parser(description="No network by default. TTS-only, separate one-shot approval required.",
               allow_abbrev=False)
    modes = p.add_mutually_exclusive_group()
    modes.add_argument("--check-runtime", action="store_true")
    modes.add_argument("--run-tts-once", action="store_true")
    p.add_argument("--workspace", metavar="BEIJING_WORKSPACE_ID")
    a = p.parse_args(argv)
    if a.run_tts_once != (a.workspace is not None) or (a.run_tts_once and not valid(a.workspace)):
        p.error("")
    if not (a.run_tts_once or a.check_runtime):
        report("dry_run", requestsSent=0)
        return 0
    if (not sys.platform.startswith("linux") or not sys.flags.isolated or not sys.flags.no_site
            or not sys.dont_write_bytecode):
        report("requires_linux_python_I_S_B")
        return 1
    try:
        runtime = load_runtime(BASE, Path(sys.argv[0]).absolute())
    except Exception:
        report("frozen_runtime_refused")
        return 1
    if a.check_runtime:
        report("runtime_ok", requestsSent=0)
        return 0
    return once(runtime, a.workspace, STATE, secret)


if __name__ == "__main__":
    raise SystemExit(main())
