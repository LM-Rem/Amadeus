"""Standalone ECS60 provider first trial. Default: zero I/O beyond printing status."""
import argparse
import getpass
import hashlib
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

SHA = "816106f08da15cbaebafdf31f20252f43295291e11202c1d134aa2890721f3fe"
BUNDLE = Path("/opt/amadeus-unified60/releases") / SHA / "Amadeus-Unified-Loopback.zip"
STATE = Path("/var/lib/amadeus-first-probe69")
LEDGER = "attempt69.sqlite3"
TEXT, TTS, VOICE = "qwen-flash", "qwen3-tts-flash", "Maia"
ASK = "请用一句简短的日语问好，并给出对应的中文翻译。"
SAY = "こんにちは。"


def report(status, **counts):
    print(json.dumps({"status": status, **counts}, separators=(",", ":")), flush=True)


def workspace(value):
    return isinstance(value, str) and len(value) <= 63 and re.fullmatch(
        r"(?:ws|llm)-[a-z0-9]+(?:-[a-z0-9]+)*", value) is not None


def frozen(bundle):
    # Never import a checkout, installed package, another slot, active pointer, or mutable extract.
    if any(name == "amadeus" or name.startswith("amadeus.") for name in sys.modules):
        raise ValueError("unexpected_runtime")
    if (not bundle.is_absolute() or bundle.is_symlink() or not bundle.is_file()
            or bundle.stat().st_size != 694216 or hashlib.sha256(bundle.read_bytes()).hexdigest() != SHA):
        raise ValueError("wrong_frozen_bundle")
    sys.path.insert(0, str(bundle))
    from amadeus import web_cloud_budget as budget
    from amadeus.web_dashscope_text import DashScopeTextBackend
    from amadeus.web_dashscope_tts import DashScopeTTSBackend
    return DashScopeTextBackend, DashScopeTTSBackend, budget


def private_tty():
    if not sys.platform.startswith("linux") or not (sys.stdin.isatty() and sys.stderr.isatty()):
        raise ValueError("private_terminal_required")
    import resource
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    # getpass falls back to echoing when termios is unavailable; do not accept that fallback.
    with warnings.catch_warnings():
        warnings.simplefilter("error", getpass.GetPassWarning)
        return getpass.getpass("Dedicated Beijing API key (hidden): ")


def check_state(folder):
    st = folder.lstat()
    if (not stat.S_ISDIR(st.st_mode) or stat.S_IMODE(st.st_mode) != 0o700
            or st.st_uid != os.geteuid()):
        raise ValueError("private_state_required")
    if os.path.lexists(folder / LEDGER):
        raise FileExistsError


def run_once(runtime, label, folder, read_key):
    # Path is never supplied by the operator. Protect against races by exclusive DB creation.
    # Validate the inexpensive no-secret front door before asking for the key.
    stage = "setup"
    cancel = Event()
    try:
        if not workspace(label):
            raise ValueError
        check_state(folder)
        text_cls, tts_cls, budget = runtime
        key = read_key()
        host = label + ".cn-beijing.maas.aliyuncs.com"
        text = text_cls(endpoint="https://" + host + "/compatible-mode/v1/chat/completions",
                        model=TEXT, api_key=key, enabled=True, max_requests=1, max_tokens=80)
        tts = tts_cls(workspace=label, model=TTS, voice=VOICE, api_key=key,
                      enabled=True, max_requests=1)
        del key
        # Never reopen an old ledger, even on a different calendar day or after a failed attempt.
        # If interrupted from here, the file survives and a subsequent run is denied.
        ledger = budget.RequestBudget.create(folder / LEDGER, daily=2, monthly=2)
        text = budget.wrap_text_backend(text, ledger)
        tts = budget.wrap_tts_backend(tts, ledger)
        stage = "text"
        at = time.monotonic()
        text.generate(TEXT, ASK, cancel)  # validates bilingual content; nobody sees or stores it
        report("text_ok", elapsedMs=round((time.monotonic()-at)*1000))
        stage = "tts"
        at = time.monotonic()
        # Deliberately independent of the text result: never relay generated or personal data.
        with wave.open(io.BytesIO(tts.synthesize(SAY, cancel)), "rb") as audio:
            frames = audio.getnframes()
            if (audio.getsampwidth(), audio.getnchannels(), audio.getframerate()) != (2, 1, 24000) or frames <= 0:
                raise ValueError
        report("tts_ok", elapsedMs=round((time.monotonic()-at)*1000), pcmFrames=frames)
        return 0
    except FileExistsError:
        report("already_used")
    except (KeyboardInterrupt, EOFError):
        cancel.set()
        report("stopped")
    except Exception:
        # Network libraries and remote text can contain confidential values. NEVER print errors.
        if stage == "setup":
            report("setup_refused")
        else:
            report(stage + "_failed", elapsedMs=round((time.monotonic()-at)*1000))
    return 1


class Parser(argparse.ArgumentParser):
    def error(self, message):
        # Do not echo arbitrary bad option values, which could include an accidental secret.
        self.exit(2, '{"status":"invalid_arguments"}\n')


def main(argv=None):
    p = Parser(description="Dry-run by default. No credentials in arguments or environment.",
               allow_abbrev=False)
    modes = p.add_mutually_exclusive_group()
    modes.add_argument("--check-runtime", action="store_true")
    modes.add_argument("--run-once", action="store_true", help="only after explicit cost approval")
    p.add_argument("--workspace", metavar="BEIJING_WORKSPACE_ID")
    a = p.parse_args(argv)
    if a.run_once != (a.workspace is not None) or a.run_once and not workspace(a.workspace):
        p.error("")
    if not (a.run_once or a.check_runtime):
        report("dry_run", requestsSent=0)
        return 0
    if (not sys.platform.startswith("linux") or not sys.flags.isolated or not sys.flags.no_site
            or not sys.dont_write_bytecode):
        report("requires_linux_python_I_S_B")
        return 1
    try:
        runtime = frozen(BUNDLE)
    except Exception:
        report("frozen_runtime_refused")
        return 1
    if a.check_runtime:
        report("runtime_ok", requestsSent=0)
        return 0
    return run_once(runtime, a.workspace, STATE, private_tty)


if __name__ == "__main__":
    raise SystemExit(main())
