"""Copy locally installed verified rendering libraries; never downloads or runs them."""
import argparse
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from amadeus.avatar import ROOT, RUNTIME, verified


def prepare(reference):
    modules = reference / "node_modules"
    inputs = {
        "pixi.min.js": modules / "pixi.js/dist/pixi.min.js",
        "cubism4.min.js": modules / "pixi-live2d-display/dist/cubism4.min.js",
        "live2dcubismcore.min.js": ROOT / "assets/Amadeus2026_assets/live2dcubismcore.min.js",
    }
    checked = {name: verified(path, RUNTIME[name]) for name, path in inputs.items()}
    dest = ROOT / "assets/live2d/runtime"
    dest.mkdir(exist_ok=True)
    for name in RUNTIME:
        target = dest / name
        if target.exists():
            verified(target, RUNTIME[name])
    for name, raw in checked.items():
        target = dest / name
        if not target.exists():
            with target.open("xb") as out:
                out.write(raw)
    print("Verified 3 local rendering libraries; no downloads.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("reference", type=Path, help="本机已有的 Amadeus2026 amadeus 目录")
    args = parser.parse_args()
    prepare(args.reference.resolve(strict=True))
