"""Replay both original frozen memory rubrics against a freshly installed pinned release."""
import argparse
from collections import Counter
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[2]
FROZEN = {
    "unseen": "bb169ef7732b0b7cd1b9bcfa65041db848b2fad6c28b8bb34e92cf1fb1ada9f3",
    "negative": "a55486dde4e3d195ce932ab3394fd4375dd9dc951acd8acc3d6bf1ad8f778c68",
}


def harness(name):
    # Load only this research file; never add the checkout to the search path.
    spec = importlib.util.spec_from_file_location(name, ROOT/"research"/"memory"/(name+".py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def origins(installed):
    package = installed.resolve() / "amadeus"
    loaded = {}
    for name, module in sys.modules.copy().items():
        if name == "amadeus" or name.startswith("amadeus."):
            path = Path(module.__file__).resolve()
            if not path.is_relative_to(package):
                raise ValueError("product module not from verified install: " + name)
            loaded[name] = path.relative_to(installed).as_posix()
    return loaded


def replay(installed):
    if not (sys.flags.isolated and sys.flags.no_site and sys.flags.dont_write_bytecode):
        raise ValueError("isolated child required")
    if (installed != Path.cwd() or not installed.is_relative_to(ROOT/"build") or
            installed.parent.name != "versions" or installed.parent.parent.name != "installed"):
        raise ValueError("unexpected install location")
    if not (installed.parent.parent / ".amadeus-preview-root").is_file():
        raise ValueError("installed manager marker missing")
    if not (installed/"amadeus"/"__init__.py").is_file():
        raise ValueError("installed package missing")
    sys.path.insert(0, str(installed))
    unseen, negative = harness("unseen_check"), harness("negative_audit")
    fingerprints = {"unseen": unseen.fingerprint(), "negative": hashlib.sha256(json.dumps(
        [negative.FACTS, negative.CASES], ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()}
    if fingerprints != FROZEN:
        raise ValueError("original frozen fixtures changed")
    result, failures = {}, []
    for lang in ("zh", "ja"):
        rows = unseen.run(lang)
        neg = [negative.run_one(case, lang) for case in negative.CASES]
        if len(rows) != 9 or len(neg) != 11:
            raise ValueError("incomplete original suite")
        errors = Counter()
        for row in rows:
            reasons = []
            if not row["evidence_ok"]:
                reasons.append("source")
            if not row["answer_ok"]:
                reasons.append("answer" if row["required_days"] else "refusal")
            if not row["private_clean"]:
                reasons.append("private_persisted")
            if not row["passed"] or reasons:
                failures.append({"suite":"unseen", "lang":lang, "case":row["phase"]+"/"+row["kind"],
                                 "errors":reasons, "expected_sources":row["required_refs"],
                                 "sources":row["recorded_refs"]})
                errors.update(reasons)
        for row in neg:
            if not row["ok"] or row["errors"]:
                failures.append({"suite":"negative", "lang":lang, "case":row["case"],
                                 "errors":row["errors"], "expected":row["expected"],
                                 "sources":row["sources"], "dates":row["dates"]})
                errors.update(row["errors"])
        result[lang] = {"unseen": [sum(r["passed"] for r in rows), len(rows)],
                        "negative": [sum(r["ok"] for r in neg), len(neg)], "errors":dict(errors)}
    modules = origins(installed)
    if not {"amadeus", "amadeus.core", "amadeus.calendar_reply", "amadeus.providers"} <= modules.keys():
        raise ValueError("production path not exercised")
    return {"fixture_sha256":fingerprints, "installed_modules":modules, "results":result,
            "failed":failures, "passed":40-len(failures), "total":40}


def run(version=None):
    from tools import build_windows_daily_candidate as daily
    version = daily.VERSION if version is None else version
    names = [f"Amadeus-{version}.zip", f"Amadeus-Manager-{version}.pyz"]
    if not all(n in daily.PINS for n in names):
        raise ValueError("release not in daily.PINS")
    build = ROOT / "build"
    with TemporaryDirectory(prefix=".memory-gate-", dir=build) as tmp:
        work = Path(tmp)
        for n in names:
            data = daily._read(build/"windows-preview"/n)
            if hashlib.sha256(data).hexdigest() != daily.PINS[n]:
                raise ValueError("pinned release digest mismatch: " + n)
            (work/n).write_bytes(data)
        install = work/"installed"
        normal = work/"synthetic-profile"
        normal.mkdir()
        env = {**os.environ, "APPDATA":str(normal), "LOCALAPPDATA":str(normal)}
        python = [sys.executable, "-I", "-S", "-B", "-X", "utf8"]

        def execute(args, cwd):
            child = subprocess.run(python+args, cwd=cwd, env=env, capture_output=True,
                                   encoding="utf-8", errors="replace", timeout=60)
            if child.returncode:
                raise RuntimeError("isolated process failed: " + (child.stderr or child.stdout)[-1200:])
            return json.loads(child.stdout)

        manager = [str(work/names[1]), "--root", str(install)]
        for action, arg, key in (("verify", str(work/names[0]), "verified"),
                                 ("install", str(work/names[0]), "installed"), ("activate",version,"active")):
            if execute(manager+[action,arg], work).get(key) != version:
                raise ValueError("unexpected release in " + action)
        installed = install/"versions"/version
        report = execute([str(Path(__file__).resolve()), "--worker"], installed)
        return {**report, "version":version, "pins":{n:daily.PINS[n] for n in names},
                "origin":"temporary verified installation"}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", help="exact release with both artifacts in daily.PINS")
    args = parser.parse_args(argv)
    try:
        result = run(args.version)
    except (ValueError, OSError, RuntimeError, subprocess.SubprocessError) as exc:
        print(str(exc), file=sys.stderr)
        return 2
    print(json.dumps(result, ensure_ascii=False, sort_keys=True))
    return 0 if result["passed"] == result["total"] == 40 and not result["failed"] else 1


if __name__ == "__main__":
    if sys.argv[1:] == ["--worker"]:
        print(json.dumps(replay(Path.cwd()), ensure_ascii=False))
    else:
        raise SystemExit(main())
