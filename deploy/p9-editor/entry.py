"""Independent, loopback-only P9 editor pilot for synthetic fixtures."""
import argparse
import json
from pathlib import Path
import signal
from sqlite3 import Error as SQLiteError
import sys

from amadeus import p9_editor, p9_pilot
from amadeus.p9_pilot_state import open_state

LEGACY = frozenset(("init", "make-config", "client", "backup", "verify-backup", "rebuild"))


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv and argv[0] in LEGACY:
        return p9_pilot.main(argv)
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False,
                                     epilog="Also available: " + ", ".join(sorted(LEGACY)))
    commands = parser.add_subparsers(dest="action", required=True)
    for mode in ("preflight", "serve"):
        command = commands.add_parser(mode, allow_abbrev=False)
        for option in ("--config", "--state", "--editor-cert"):
            command.add_argument(option, required=True, type=Path)
    args = parser.parse_args(argv)
    try:
        if args.action == "preflight":
            _, _, pins = p9_pilot.check_config(args.config)
            p9_editor.editor_pins(pins, p9_pilot.certificate_id(args.editor_cert))
            with open_state(args.state):
                pass
            print(json.dumps({"preflight":"passed", "state_checked":True, "network_checked":False,
                              "production_ready":False}), flush=True)
        else:
            old = signal.signal(signal.SIGTERM, p9_pilot.on_term)
            try:
                p9_editor.serve(args.config, args.state, args.editor_cert)
            except KeyboardInterrupt:
                print('{"stopped":true,"production_ready":false}', flush=True)
            finally:
                signal.signal(signal.SIGTERM, old)
    except (OSError, ValueError, RuntimeError, SQLiteError):
        print('{"error":"editor_start_or_io_rejected","production_ready":false}', flush=True)
        return 3
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
