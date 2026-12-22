"""Hard-coded no-egress, no-provider profile, Linux only. No generic flags/port forwarding."""
import os
from pathlib import Path
import stat
import sys

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
import ops


def state_dir():
    s = Path(os.environ["STATE_DIRECTORY"])
    if not s.is_absolute() or not s.is_dir() or s.stat().st_uid != os.geteuid() or stat.S_IMODE(s.stat().st_mode) != 0o700:
        raise ValueError("private_state_required")
    if os.path.lexists(s / "INSPECTION_ONLY"):
        raise ValueError("inspection_copy_cannot_serve")
    return s


def main():
    if not sys.platform.startswith("linux") or os.geteuid() == 0 or sys.argv[1:] not in (["init"],["serve"]):
        raise ValueError("nonroot_named_profile_required")
    state = state_dir()
    os.umask(0o077)
    # Never import a host API key/proxy/provider selection, even if the manager has one.
    for name in list(os.environ):
        if name.startswith("AMADEUS_") or name.upper() in ("HTTP_PROXY","HTTPS_PROXY","ALL_PROXY","SSLKEYLOGFILE"):
            del os.environ[name]
    init = sys.argv[1] == "init"
    with ops.lock(ROOT, exclusive=init):
        tree = ops.verify_slot(ROOT, ops.active(ROOT)["active"])
        sys.path.insert(0, str(tree))
        from amadeus.web_unified import UnifiedPair, make_browser
        from amadeus.web_cloud_budget import RequestBudget
        creds = Path(os.environ["CREDENTIALS_DIRECTORY"])
        if not creds.is_absolute():
            raise ValueError("invalid_credential_directory")
        # Copied by systemd from a separately root-owned anchor at unit start.
        floor = ops.read_json(creds / "floor.json")
        if init:
            if floor != ops.EMPTY_FLOOR or any(state.iterdir()):
                raise ValueError("initialisation_requires_empty_state")
            # Only this separate, explicit init operation creates DBs; no repair or reset, no remote calls.
            RequestBudget.create(state / "budget.sqlite3", daily=1, monthly=1)
            UnifiedPair(state / "cloud.db", "cloud").stop()
            ops.snapshot(state.resolve())
            print("ECS60 isolated synthetic state initialized; no service or network started.", flush=True)
            return
        now = ops.snapshot(state.resolve())  # complete AMU1/AWS1/AMB1 trio is mandatory
        if floor != ops.EMPTY_FLOOR:
            ops.compare_previous(floor["state"], now)
        raw = (creds / "password").read_bytes()
        if len(raw) != 65 or raw[-1:] != b"\n" or any(x not in b"0123456789abcdef" for x in raw[:-1]):
            raise ValueError("invalid_service_password")
        pair = UnifiedPair(state / "cloud.db", "cloud")
        try:
            with make_browser(pair, raw[:-1].decode("ascii"), creds / "cert.pem", creds / "key.pem",
                              18760, local_memory=False) as server:
                print("Amadeus unified ECS60 fixture HTTPS: https://127.0.0.1:18760/", flush=True)
                server.serve_forever()
        finally: pair.stop()


if __name__ == "__main__":
    try: main()
    except (OSError, ValueError, TypeError, KeyError, RuntimeError):
        sys.exit("ECS60 refused startup: verify the approved release, private complete state and synthetic credentials.")
