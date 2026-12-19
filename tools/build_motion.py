"""Build the optional Windows preview controller with the local MinGW toolchain."""
from pathlib import Path
import subprocess


def build():
    root = Path(__file__).resolve().parents[1]
    dest = root / "build" / "amadeus_motion.dll"
    dest.parent.mkdir(exist_ok=True)
    subprocess.run(["g++", "-std=c++17", "-O2", "-Wall", "-Wextra", "-Werror",
                    "-static-libgcc", "-static-libstdc++", "-shared",
                    str(root / "native/performance/motion.cpp"), "-o", str(dest)], check=True)
    print(dest)


if __name__ == "__main__":
    build()
