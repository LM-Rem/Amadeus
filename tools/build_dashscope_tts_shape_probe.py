"""Produce the fixed, standalone, TTS-only diagnostic trial. No network or credentials."""
import hashlib
from tools import build_dashscope_tts_recheck as baseline

ROOT = baseline.ROOT
NAME = "Amadeus-TTS78-Once.pyz"
# The already-reviewed entry is identical except for three release identifiers, source pin and codes.
ENTRY72 = "09c9b0eb79cd892cb85fbd5917fb4b3ac4622c1c34540e390d433960ee325bcd"
BASE_TTS = "6b983bf8be7e81dc09f32801ba9d110462ae734605a160b2b37c3aad15a35430"
OLD_PROVIDER = "8198676a82506fc557fce526b62a91ab1568e12616065bd083f93eff3a8426e9"
PROVIDER75 = "b95d40722f0377faf3b9aca1896ced3b62ced6cbf5236b8114a77ba9b50b6f4d"
SHAPE_CODES = (
    "LOCAL_SSE_LIMIT", "LOCAL_SSE_JSON", "LOCAL_SSE_ENVELOPE", "LOCAL_SSE_OUTPUT_TYPE",
    "LOCAL_SSE_AUDIO_TYPE", "LOCAL_SSE_DATA_TYPE", "LOCAL_SSE_EMPTY_CHUNK",
    "LOCAL_SSE_FINISH_REASON", "LOCAL_SSE_STATUS", "LOCAL_SSE_EVENT_CONFLICT",
    "LOCAL_SSE_AFTER_STOP", "LOCAL_SSE_DONE_MARKER",
)


def render_entry():
    data = baseline.canonical(ROOT/"tools"/"dashscope_tts_recheck.py")
    if hashlib.sha256(data).hexdigest() != ENTRY72:
        raise ValueError("reviewed runner changed")
    s = data.decode("utf8")
    replacements = (("amadeus-tts-probe72", "amadeus-tts-probe78"),
                    ("attempt72.sqlite3", "attempt78.sqlite3"), ("sealed-tts72","sealed-tts78"),
                    (OLD_PROVIDER, PROVIDER75),
                    ('    "LOCAL_UNKNOWN",', '    "LOCAL_UNKNOWN",\n    '+
                     ", ".join('"'+code+'"' for code in SHAPE_CODES)+","))
    for old,new in replacements:
        if s.count(old) != 1:
            raise ValueError("runner contract mismatch")
        s = s.replace(old,new)
    return s.encode("utf8")


def build_bytes():
    return baseline.pack({"__main__.py":render_entry(),
        "sealed/web_cloud_tts.py":baseline.pinned_source("web_cloud_tts",71,BASE_TTS),
        "sealed/web_dashscope_tts.py":baseline.pinned_source("web_dashscope_tts",75,PROVIDER75)})


def main():
    data=build_bytes(); sha=hashlib.sha256(data).hexdigest()
    target=ROOT/"build"/"tts-shape-recheck"/sha[:16]/NAME
    target.parent.mkdir(parents=True,exist_ok=True)
    try:
        with target.open("xb") as f: f.write(data)
    except FileExistsError:
        if target.is_symlink() or target.read_bytes()!=data:
            raise ValueError("existing artifact differs")
    print(str(target.relative_to(ROOT)),len(data),sha)


if __name__ == "__main__":
    main()
