"""Verify the final .107 ZIP through its own .cmd, then recover the prior .102 profile."""
import argparse
from contextlib import contextmanager
import json
import os
import tempfile
from types import SimpleNamespace

from research.clients.windows_conversation_candidate_smoke import run as copied_cmd
from research.clients.windows_preview_roundtrip import run as rollback
from . import build_windows_daily_candidate as daily
from . import build_windows_recovery_candidate as prior


@contextmanager
def repository_scratch(base):
    # The probe and rollback runner each already create, own and clean their
    # separate TemporaryDirectory. Avoid nesting another temporary parent.
    root = str(daily._directory(base))
    keys = ("TMPDIR", "TMP", "TEMP")
    before = {k: os.environ.get(k) for k in keys}
    saved = tempfile.tempdir
    try:
        for key in keys:
            os.environ[key] = root
        tempfile.tempdir = root
        yield
    finally:
        tempfile.tempdir = saved
        for k, value in before.items():
            if value is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = value


def verify(integration=None, expected=None):
    if os.name != "nt":
        raise RuntimeError("Requires local Windows Tk and DPAPI.")
    # Reassemble trusted wrappers and compare the entire existing outer ZIP before
    # executing its command. Never execute a wrapper on its own SHA256SUMS alone.
    inner, manager, outer = daily.generate(integration=integration, expected=expected)
    before = daily.ROOT / "build/windows-preview" / f"Amadeus-{prior.VERSION}.zip"
    if daily.digest(daily._read(before)) != prior.PINS[before.name]:
        raise ValueError("Prior .102 is missing or its bytes differ from the pinned release.")
    pins = {inner.name: expected or daily.PINS[daily.BUNDLE],
            manager.name: daily.PINS[daily.MANAGER]}
    with repository_scratch(daily.ROOT/"build"):
        copied_cmd(outer, release=SimpleNamespace(PINS=pins), wrong_bundle=before, verify_recovery=True)
        result = rollback(manager, before, inner)
    if result.get("versions") != [prior.VERSION, daily.VERSION, prior.VERSION]:
        raise RuntimeError("Wrong activation/rollback sequence.")
    print(json.dumps(result, ensure_ascii=False, sort_keys=True))
    print("Confirmed .107's exact three-frame viewer bytes; no real device or rendering tested.")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--integration")
    p.add_argument("--preview-sha256")
    args = p.parse_args()
    verify(args.integration, args.preview_sha256)
