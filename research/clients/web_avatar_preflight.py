"""Local read-only report. No network, model output, sidecar, archive, default path or credentials."""
import argparse
import json
from pathlib import Path
from amadeus.web_avatar_preflight import prepare


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--inspect-kurisu-dir", type=Path,
                        help="Explicit local kurisu-new model directory; verifies fixed project pins in memory.")
    args = parser.parse_args(argv)
    if args.inspect_kurisu_dir is None:
        model = prepare()
    else:
        from amadeus.avatar import AI_POET, AI_POET_ENTRY
        try:
            model = prepare(args.inspect_kurisu_dir, AI_POET_ENTRY, AI_POET)
        except ValueError:
            print(json.dumps({"status": "not_verified", "exposed": False}))
            return 2
    print(json.dumps({**model.summary(), "exposed": False, "packaged": False, "uploaded": False}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
