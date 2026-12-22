"""Daily AMF1 code-only runtime archive; an independent digest is always required before use."""
from pathlib import Path
import io
import zipfile

from tools import build_web_host_candidate as base, build_web_unified as frozen

BUNDLE = "Amadeus-Daily-Runtime.zip"
MANIFEST = "MANIFEST.json"
EXTRA = ("amadeus/web_provider_service.py","amadeus/web_current_speech.py","clients/provider73/send.html",
         "clients/provider73/send.js","clients/current76/current.html","clients/current76/current.js")
PATCHED = ("amadeus/web_cloud_tts.py","amadeus/web_dashscope_tts.py")
MEMBERS = tuple(sorted((*frozen.MEMBERS,*EXTRA)))


def entries(files):
    if set(files) != set(MEMBERS) or any(base._source_text(v)!=v or frozen._NOTICEABLE_SECRET.search(v)
                                         for v in files.values()):
        raise ValueError("daily_members_or_source_refused")
    return {**files,MANIFEST:base._canonical({"format":"amadeus-daily-private-v1","store":"AMF1",
            "budget":"AMB1","tts":"per-segment-mock","files":[[n,base._sha(files[n])] for n in MEMBERS]})}


def check(path, *, expected, extract=None):
    raw = base._read(Path(path).absolute(),base.MAX_ZIP)
    if not isinstance(expected,str) or not base._DIGEST.fullmatch(expected) or base._sha(raw)!=expected:
        raise ValueError("daily_digest_mismatch")
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        if z.namelist()!=sorted((*MEMBERS,MANIFEST)) or any(i.compress_type!=zipfile.ZIP_STORED or
                not 0<i.file_size<=base.MAX_MEMBER or i.compress_size!=i.file_size for i in z.infolist()):
            raise ValueError("daily_shape_refused")
        files=entries({n:z.read(n) for n in MEMBERS})
        if base._archive(files)!=raw: raise ValueError("daily_noncanonical")
    if extract is not None:
        target=Path(extract).absolute();base._parents(target);target.mkdir()
        for n,blob in files.items():
            dest=target/n;base._mkdir(dest.parent)
            with dest.open("xb") as f: f.write(blob)
    return {"sha256":expected,"files":len(files)}
