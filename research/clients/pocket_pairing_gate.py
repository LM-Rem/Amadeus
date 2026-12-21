"""Compile actual Pocket/Link sources and run host-only synthetic pairing assertions.

This gate never invokes ADB, uses a network connection, signs, or writes an APK:
run python -m research.clients.pocket_pairing_gate with the existing Windows SDK.
"""
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from research.clients.p9_private_selection_smoke import SDK

ROOT = Path(__file__).resolve().parents[2]
ANDROID = ROOT / "clients/android"
TOOLS = ROOT / "build/android-tools"
PLATFORM = TOOLS / "android-36/android.jar"
KOTLIN = TOOLS / "gradle-9.1.0/lib"
STDLIB = KOTLIN / "kotlin-stdlib-2.2.0.jar"
JBR = SDK.parent / "Android Studio/jbr/bin"
CHECKS = Path(__file__).with_name("PocketPairingCheck.kt")
MODULES = [ANDROID / name for name in ("pocket", "link", "motion/src/main/java", "app/src/main/java")]


def run(*args):
    subprocess.run([str(x) for x in args], cwd=ROOT, check=True, timeout=180)


def main():
    java = JBR / "java.exe"
    with TemporaryDirectory(prefix="amadeus-pocket-pairing-") as tmp:
        out = Path(tmp)
        j_sources = sorted(p for module in MODULES for p in module.rglob("*.java"))
        k_sources = sorted(p for module in MODULES for p in module.rglob("*.kt"))
        assert j_sources and k_sources and PLATFORM.is_file() and STDLIB.is_file()
        run(JBR / "javac.exe", "--release", "17", "-encoding", "UTF-8", "-d", out, *j_sources)
        run(java, "-cp", KOTLIN / "*", "org.jetbrains.kotlin.cli.jvm.K2JVMCompiler",
            "-no-stdlib", "-no-reflect", "-jvm-target", "17",
            "-classpath", f"{PLATFORM};{STDLIB};{out}", "-d", out, *k_sources, CHECKS)
        print(f"Compiled {len(j_sources)} Java and {len(k_sources)} Kotlin Android sources against the local SDK.", flush=True)
        run(java, "-cp", f"{out};{STDLIB}", "org.amadeus.pocket.PocketPairingCheckKt")


if __name__ == "__main__":
    main()