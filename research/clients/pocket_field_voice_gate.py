"""Preflight Q33 Field83 takeover: exact frozen APKs, optional silent AVD,
and optional offline F1 Japanese fixtures. No host audio, mic, or device access.
"""
import argparse
from functools import partial
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import wave
from zipfile import ZipFile

from research.clients import pocket_unified_gate as old_gate
from research.clients.p9_private_selection_smoke import run_linkclean
from research.clients.pocket_field_candidate import ACTIVITY, BT, JAVA, LINK, NAMES, OUT, PACKAGE, ROOT, SIGNER, cmd, file_sha

SHA = {
    "arm64-v8a": "9a80ad686782cff9337e3ccb7480d68fbe88e064e09cabf0040d798f67d7752e",
    "x86_64": "c0c3b6121a1d256915bf96dbe39940bac242c09f18c712c5986886da76f62ece",
}
CERT = "e0a74b89782b97200e472ed2172b97655549ecef489c332aca20658e066095bc"
DEX = "6c9c1d9e74ae7589bd3dc81d35af55465feaaa9c501431ec441329f5cfd07781"
FIXTURE = ROOT / "build" / "pocket-field-voice87"
LINES = (
    ("一番。接続の確認です。", "第一句，确认连接。"),
    ("二番。赤い折り紙を一枚選んで、ゆっくり角を合わせて折りたたみ、机の左側に置いてください。", "第二句，选一张红色折纸，慢慢对齐四角折好，放在桌子左边。"),
    ("三番。青い紙に丸を三つ描いたら、窓のそばに置いて、順番に数えてから、最後にもう一度ゆっくり確認してください。", "第三句，在蓝纸上画三个圆，放在窗边，按顺序数完，再慢慢核对一次。"),
)


def static_link():
    result = {}
    for abi, digest in SHA.items():
        apk = OUT / NAMES[abi]
        assert file_sha(apk) == digest
        signature = cmd(JAVA, "-jar", SIGNER, "verify", "--verbose", "--print-certs", apk, capture=True)
        assert "Number of signers: 1" in signature and f"Signer #1 certificate SHA-256 digest: {CERT}" in signature
        assert "Verified using v2 scheme (APK Signature Scheme v2): true" in signature
        fields = cmd(BT / "aapt2.exe", "dump", "badging", apk, capture=True)
        assert f"package: name='{PACKAGE}' versionCode='3' " in fields
        assert f"launchable-activity: name='{ACTIVITY}'" in fields and f"native-code: '{abi}'" in fields
        assert "minSdkVersion:'30'" in fields and "targetSdkVersion:'36'" in fields
        assert [line for line in fields.splitlines() if line.startswith("uses-permission")] == [
            "uses-permission: name='android.permission.INTERNET'"
        ]
        tree = cmd(BT / "aapt2.exe", "dump", "xmltree", apk, "--file", "AndroidManifest.xml", capture=True)
        activities = tree.split("E: activity ")[1:]
        links = [activity for activity in activities if LINK in activity]
        assert len(activities) == 2 and len(links) == 1 and "E: intent-filter" not in links[0]
        assert any("android:exported" in line and line.strip().endswith(("=false", "0x0")) for line in links[0].splitlines())
        with ZipFile(apk) as archive:
            dex = archive.read("classes.dex")
            assert hashlib.sha256(dex).hexdigest() == DEX
            assert all(x in dex for x in (b"LinkActivity;", b"LeaseWatch;", b"take_next", b"next_audio", b"release", b"drain"))
        result[abi] = {"sha256": digest, "package": PACKAGE, "privateLinkActivity": True, "dexSha256": DEX}
    return result



def exact_voice_bytecode():
    """Read small method facts from the actual frozen DEX; never run Android code."""
    with ZipFile(OUT / NAMES["x86_64"]) as table:
        dex = table.read("classes.dex")
    assert hashlib.sha256(dex).hexdigest() == DEX
    with TemporaryDirectory(prefix="amadeus-field83-dex-") as tmp:
        image = Path(tmp) / "classes.dex"
        image.write_bytes(dex)
        listing = cmd(BT / "dexdump.exe", "-d", image, capture=True)
    methods = {}
    descriptor = method = None
    allowed = {"Lorg/amadeus/preview/LinkActivity;", "Lorg/amadeus/preview/LeaseWatch;"}
    for line in listing.splitlines():
        if line.startswith("Class #"):
            descriptor = method = None
        if "Class descriptor" in line:
            candidate = line.split("'", 2)[1]
            descriptor = candidate if candidate in allowed else None
            method = None
        if descriptor and line.strip().startswith("name ") and "'" in line:
            method = line.split("'", 2)[1]
        if descriptor and method and "|" in line:
            methods.setdefault((descriptor, method), []).append(line.split("|", 1)[1].strip())

    link = "Lorg/amadeus/preview/LinkActivity;"
    watch = "Lorg/amadeus/preview/LeaseWatch;"
    def method_facts(owner, prefix, *tokens):
        return any(all(token in "\n".join(lines) for token in tokens)
                   for (cls, name), lines in methods.items() if cls == owner and
                   (name == prefix or name.startswith(prefix + "$")))

    assert method_facts(link, "nextAudio", '"next_audio"', "UsbClient;.call:")
    assert method_facts(link, "nextAudio", "LinkActivity;.validAudio:", "LinkActivity;.startRemote:")
    assert method_facts(link, "confirmSentence", '"drain"', "UsbClient;.call:")
    assert method_facts(link, "confirmSentence", "LinkActivity;.validAudio:", "LinkActivity;.nextAudio:")
    assert method_facts(link, "release", '"release"', "UsbClient;.call:")
    stopped = methods[(link, "stopped")]
    ordered = [next(i for i, line in enumerate(stopped) if sufficient(line))
               for sufficient in (
                   lambda line: "iput-wide" in line and "LinkActivity;.epoch:J" in line,
                   lambda line: "LeaseWatch;.stop:()" in line,
                   lambda line: "LinkActivity;.release:" in line,
               )]
    assert ordered == sorted(ordered) and len(set(ordered)) == 3
    assert method_facts(watch, "stop", "iput-boolean", "LeaseWatch;.active:Z")
    assert method_facts(link, "onPause", "LinkActivity;.disconnect:")
    return {"staticOnly": True, "leaseCheckedBeforeRemoteStart": True, "drainRequiredForNext": True,
            "stopInvalidatesBeforeRelease": True, "backgroundDisconnects": True}

def silent_avd(*, event_first=False):
    apk = OUT / NAMES["x86_64"]
    evidence = {}
    # This process owns its imported fixture. The student APK selector and
    # UI namespace are the only changes to the established #61 Q33 scenario.
    controls = partial(old_gate.pocket_controls, package=PACKAGE)
    with patch.multiple(old_gate, APP=PACKAGE, ACT=PACKAGE + "/" + ACTIVITY, APK=apk,
                        PROOF=evidence, pocket_controls=controls):
        run_linkclean(5250, 5652, partial(old_gate.voice_owner,event_first=event_first), settled_guest=True)
    assert file_sha(apk) == SHA["x86_64"]
    assert evidence["voiceOwner"]["noOverlapObserved"] is True
    assert evidence["voiceOwner"]["lateLeaseAndLocalTicketRejected"] is True
    assert evidence["voiceOwner"]["physicalAudio"] is False
    return evidence["voiceOwner"]


def offline_voice():
    """Render only fixed Japanese prompts to WAV, never play or capture."""
    import numpy as np
    from amadeus.speech import JapaneseVoice

    assert not FIXTURE.exists() and not FIXTURE.is_symlink(), "Never replace an existing fixture"
    voice = JapaneseVoice("F1")  # local established model, auto_download=False
    assert voice.rate == 44100, "Field83 software AudioTrack expects 44.1 kHz"
    notes = []
    with TemporaryDirectory(dir=FIXTURE.parent, prefix="voice87-staging-") as tmp:
        stage = Path(tmp)
        for i, (line, subtitle) in enumerate(LINES, 1):
            a = voice.generate(line)
            assert len(a) and np.isfinite(a).all()
            shape = a.shape
            duration = len(a) / voice.rate
            assert shape == (len(a),) and .5 <= duration <= 15, "Out-of-scope audio"
            assert i == 1 or duration >= 5, "Need a comfortable human handover window"
            peak = float(np.max(np.abs(a)))
            assert .01 < peak <= 1
            pcm = (a * min(.80 / peak, 1.0) * 32767).astype("<i2").tobytes()
            out = stage / f"sentence-{i}.wav"
            with wave.open(str(out), "wb") as dest:
                dest.setnchannels(1)
                dest.setsampwidth(2)
                dest.setframerate(voice.rate)
                dest.writeframes(pcm)
            with wave.open(str(out), "rb") as decoded:
                assert decoded.getparams()[:4] == (1, 2, voice.rate, len(a))
                assert decoded.readframes(len(a)) == pcm
            notes.append({"file": out.name, "number": i, "seconds": round(duration, 3), "textJa": line,
                          "captionZh": subtitle, "sha256": file_sha(out)})
        (stage / "fixtures.json").write_text(json.dumps({"format": "44100 Hz PCM mono, synthetic F1",
            "playedOrRecorded": False, "privateInput": False, "files": notes}, indent=2,
            ensure_ascii=False) + "\n", encoding="utf-8")
        FIXTURE.mkdir()
        import os
        for source in stage.iterdir():
            os.link(source, FIXTURE / source.name)
    return notes


if __name__ == "__main__":
    assert __debug__
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--bytecode", action="store_true", help="Read the exact APK DEX instructions without running Android")
    p.add_argument("--silent-avd", action="store_true", help="Run only the dedicated no-audio x86_64 emulator")
    p.add_argument("--event-first", action="store_true", help="Verify audio progress by events, not mid-playback XML")
    p.add_argument("--prepare-fixture", action="store_true", help="Create three Japanese samples without playback")
    args = p.parse_args()
    result = {"apk": static_link(), "physicalPhone": False, "speakerOrMicrophoneUsed": False}
    print("Field83 exact dual-ABI APKs, v2 identity and non-exported internal Link verified.", flush=True)
    if args.bytecode:
        result["exactField83Bytecode"] = exact_voice_bytecode()
    if args.silent_avd or args.event_first:
        result["softwareAudioOnly"] = silent_avd(event_first=args.event_first)
    if args.prepare_fixture:
        result["offlineF1"] = offline_voice()
    print(json.dumps(result, ensure_ascii=True), flush=True)