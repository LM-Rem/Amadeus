"""Build current ordinary Pocket Java/Kotlin and DEX, then verify task privacy on the host.

No APK, ADB, model, network, phone, user history or Android Activity is started.
Uses the already installed offline Android SDK and Kotlin compiler.
"""
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory

from research.clients.pocket_pairing_gate import (
    JBR, KOTLIN, MODULES, PLATFORM, ROOT, SDK, STDLIB, run,
)
from research.clients.pocket_field_candidate import GUIDE
from research.clients.pocket_field_voice_gate import SHA, OUT, NAMES, file_sha
from research.clients.pocket_package_compat import ORDINARY, PACKAGES

CHECKS = Path(__file__).with_name("PocketPrivateRestoreCheck.kt")
HELPER = b"Lorg/amadeus/pocket/PocketPrivateRestore;"
D8 = SDK / "build-tools/36.0.0/lib/d8.jar"


def frozen():
    for key, (path, expected) in PACKAGES[ORDINARY].items():
        assert file_sha(path) == expected, f"Frozen ordinary {key} changed"
    for abi, digest in SHA.items():
        assert file_sha(OUT / NAMES[abi]) == digest, f"Frozen Field83 {abi} changed"
    for name, digest in GUIDE.items():
        assert file_sha(ROOT / name) == digest, f"Prior pairing source changed: {name.name}"


def method(disassembly, name):
    match = re.search(r"\n  (?:public|protected|private)[^\n]*?\b" + re.escape(name) +
                      r"\([^;\n]*\);(.*?)(?=\n  (?:public|protected|private) [^\n]+;\n|\Z)",
                      disassembly, re.S)
    assert match is not None, "Missing compiled Activity method " + name
    return match[1]


def ordered(disassembly, name, *symbols):
    text = method(disassembly, name)
    places = [text.find(symbol) for symbol in symbols]
    assert all(i >= 0 for i in places) and places == sorted(set(places)), (name, symbols)


def main():
    assert __debug__, "Run with assertions enabled"
    frozen()
    java = JBR / "java.exe"
    j_sources = sorted(p for module in MODULES for p in module.rglob("*.java"))
    k_sources = sorted(p for module in MODULES for p in module.rglob("*.kt"))
    with TemporaryDirectory(prefix="amadeus-pocket-private-source-") as tmp:
        stage = Path(tmp)
        app, test = (stage / "classes"), (stage / "tests")
        app.mkdir()
        test.mkdir()
        classpath = f"{app};{PLATFORM};{STDLIB}"
        run(JBR / "javac.exe", "--release", "17", "-encoding", "UTF-8", "-d", app, *j_sources)

        def kotlin(target, *sources):
            run(java, "-cp", KOTLIN / "*", "org.jetbrains.kotlin.cli.jvm.K2JVMCompiler",
                "-no-stdlib", "-no-reflect", "-jvm-target", "17", "-classpath", classpath,
                "-d", target, *sources)

        kotlin(app, *k_sources)
        listing = subprocess.check_output([str(JBR/"javap.exe"), "-c", "-p", "-classpath", str(app),
                                           "org.amadeus.pocket.PocketActivity"],
                                          text=True, encoding="utf-8", errors="replace", timeout=20)
        ordered(listing, "onCreate", "PocketPrivateRestore.restore:", "setContentView:", "reload:", "restoreExport:")
        ordered(listing, "onSaveInstanceState", "PocketPrivateRestore.save:", "pendingExport:")
        ordered(listing, "restoreExport", "canExport:", "Bundle.getIntArray:")
        ordered(listing, "reload", "PocketPrivateRestore.rows:", "redraw:")
        ordered(listing, "onPause", "PocketSync.stop", "cancel:", "privateMode:", "redraw:")
        archive = stage / "classes.jar"
        run(JBR/"jar.exe", "cf", archive, "-C", app, ".")
        run(java, "-cp", D8, "com.android.tools.r8.D8", "--min-api", "30",
            "--lib", PLATFORM, "--output", stage, archive, STDLIB)
        assert HELPER in (stage/"classes.dex").read_bytes(), "Recovery is absent from production DEX"
        print(f"Current source: {len(j_sources)} Java + {len(k_sources)} Kotlin, D8 and five Activity path orders.", flush=True)
        kotlin(test, f"-Xfriend-paths={app}", CHECKS)
        run(java, "-cp", f"{test};{app};{STDLIB}", "org.amadeus.pocket.PocketPrivateRestoreCheckKt")
    frozen()
    print("Frozen ordinary/Field83 APKs and prior pairing source unchanged. Temporary build removed.")


if __name__ == "__main__":
    main()
