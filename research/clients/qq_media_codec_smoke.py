"""Offline smoke for the optional QQ Tencent SILK encoder (synthetic waveform only)."""
import argparse
from array import array
from hashlib import sha256
from importlib import metadata
import io
import json
from math import cos, pi, sin
from pathlib import Path, PurePosixPath
import platform
import struct
import sys
from tempfile import TemporaryDirectory
from time import perf_counter
from zipfile import ZipFile
import wave


ROOT = Path(__file__).resolve().parents[2]
LOCK = ROOT / "requirements-qq-silk-linux314.txt"


def unpack_for_test(wheels, private):
    """Only exact pinned, bounded, flat-layout wheels, in a throw-away import path."""
    expected = {}
    for line in LOCK.read_text("utf-8").splitlines():
        if line and not line.startswith("#"):
            name, digest = line.split(" --hash=sha256:")
            expected[digest] = name
    files = tuple(wheels.glob("*.whl"))
    if len(expected) != 3 or len(files) != len(expected):
        raise ValueError("expected exactly three pinned wheels")
    for path in sorted(files):
        if path.is_symlink() or not path.is_file() or path.stat().st_size > 600_000:
            raise ValueError("unexpected wheel")
        raw = path.read_bytes()
        if expected.pop(sha256(raw).hexdigest(), None) is None:
            raise ValueError("wheel checksum mismatch")
        with ZipFile(io.BytesIO(raw)) as z:
            if sum(e.file_size for e in z.infolist()) > 8*1024*1024:
                raise ValueError("wheel size mismatch")
            for e in z.infolist():
                rel = PurePosixPath(e.filename)
                if rel.is_absolute() or ".." in rel.parts or "\\" in e.filename:
                    raise ValueError("invalid wheel layout")
            z.extractall(private)
    if expected:
        raise ValueError("incomplete wheelhouse")


def _band(samples, hz, rate):
    # Only a signal fingerprint. We do not record or use real speech.
    return abs(sum(v*complex(cos(2*pi*hz*i/rate),sin(2*pi*hz*i/rate))
                   for i,v in enumerate(samples))) / len(samples)


def smoke(rate):
    from amadeus import qq_media
    import pysilk
    frame = rate//50
    # Non-frame-aligned length verifies the final speech fragment is not lost.
    frames = rate + rate//100
    half = rate//2
    samples = array("h",(round(9000*sin(2*pi*(440 if i<half else 880)*i/rate)) for i in range(frames)))
    if sys.byteorder != "little":
        samples.byteswap()
    wav = io.BytesIO()
    with wave.open(wav,"wb") as w:
        w.setparams((1,2,rate,0,"NONE","not compressed"))
        w.writeframes(samples.tobytes())
    plan = qq_media.plan_reply({"ja":"音の試験だよ。","zh":"这是音频测试。","qq":{"voice":True}},
                               allow_voice=True)
    encode = qq_media.installed_silk_encoder()
    start = perf_counter()
    result = qq_media.build_media(plan, wav=wav.getvalue(), silk_encoder=encode)
    latency_ms = round((perf_counter()-start)*1000,1)
    if result.notices or len(result.items)!=1:
        raise RuntimeError("native encode did not produce voice: " + ",".join(result.notices))
    voice, = result.items
    if voice.kind != "voice" or voice.file_type != 3 or voice.filename != "voice.silk":
        raise RuntimeError("incorrect QQ media envelope")
    # Validate packet boundaries and count independently from the adapter.
    data = voice.data
    header = b"\x02#!SILK_V3"
    if not data.startswith(header):
        raise RuntimeError("not Tencent SILK")
    pos, packets = len(header), 0
    while pos < len(data):
        n, = struct.unpack_from("<H",data,pos)
        if not 0 < n <= 1250 or pos+2+n > len(data):
            raise RuntimeError("invalid native packet")
        pos += 2+n
        packets += 1
    if packets != (frames+frame-1)//frame:
        raise RuntimeError("unexpected packet count")
    # Only ever decode bytes made by the trusted encoder above.
    decoded = io.BytesIO()
    # 24 kHz matches the internal encoder sampling cap and the project's cloud TTS.
    out_rate = 24000
    pysilk.decode(io.BytesIO(data),decoded,out_rate)
    pcm = array("h")
    pcm.frombytes(decoded.getvalue())
    if sys.byteorder != "little":
        pcm.byteswap()
    if len(pcm) != packets*(out_rate//50):
        raise RuntimeError("decoded duration differs from packet count")
    for offset,hz,other in [(out_rate//5,440,880),(4*out_rate//5,880,440)]:
        block = pcm[offset:offset+out_rate//10]
        if _band(block,hz,out_rate) < max(100,5*_band(block,other,out_rate)):
            raise RuntimeError("decoded signal mismatch")
    return {"inputRate":rate,"inputFrames":frames,"silkBytes":len(data),"packets":packets,
            "decodedRate":out_rate,"decodedFrames":len(pcm),"decodedMs":len(pcm)*1000//out_rate,
            "encodeMs":latency_ms}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--wheels",required=True,type=Path)
    args=parser.parse_args()
    if (not sys.flags.isolated or not sys.flags.no_site or sys.platform != "linux"
            or sys.implementation.name != "cpython" or sys.version_info[:2] != (3,14)
            or platform.machine() != "x86_64"):
        parser.error("run offline on CPython 3.14/Linux x86_64 with python3 -I -S -B")
    with TemporaryDirectory(prefix="amadeus-qq-codec-") as temp:
        unpack_for_test(args.wheels, temp)
        sys.path[:0] = [temp,str(ROOT)]
        for package,version in (("silk-python","0.2.9"),("cffi","2.0.0"),("pycparser","2.23")):
            if metadata.version(package) != version:
                raise RuntimeError("installed version mismatch")
        # Probe actual local extension before speaking to any external system.
        results = [smoke(rate) for rate in (16000,24000,44100)]
        print(json.dumps({"status":"native_codec_ok","sdk":"silk-python/0.2.9","network":False,
                          "syntheticOnly":True,"audioPlayed":False,"results":results}))


if __name__ == "__main__":
    main()