"""Strict member contract for the later daily provider service slot (not a deployment command)."""
import io
from pathlib import Path
import zipfile
from tools import build_web_host_candidate as base,daily_bundle79 as previous

BUNDLE="Amadeus-Daily85-Runtime.zip"
MANIFEST="MANIFEST.json"
ADD=("amadeus/web_daily_provider85.py","amadeus/web_provider_profile85.py","amadeus/web_provider_ledger85.py",
     "amadeus/web_cost_reservation.py","amadeus/web_metered_speech.py","amadeus/web_soft_budget.py","amadeus/web_daily_avatar.py",
     "clients/avatar86/bridge.js","clients/avatar86/frame.html","clients/avatar86/frame.js","clients/avatar86/pins.json")
REVISED=("amadeus/web_cloud_tts.py","amadeus/web_current_speech.py","clients/current76/current.html","clients/current76/current.js")
MEMBERS=tuple(sorted((*previous.MEMBERS,*ADD)))


def entries(files):
    if set(files)!=set(MEMBERS) or any(base._source_text(v)!=v or previous.frozen._NOTICEABLE_SECRET.search(v) for v in files.values()):
        raise ValueError("daily85_invalid_members_or_content")
    return {**files,MANIFEST:base._canonical({"format":"amadeus-daily85-code","state":"AMF1","default":"offline",
            "runtimeAssetsIncluded":False,"files":[[n,base._sha(files[n])] for n in MEMBERS]})}


def check(path,*,expected,extract=None):
    raw=base._read(Path(path).absolute(),base.MAX_ZIP)
    if not isinstance(expected,str) or not base._DIGEST.fullmatch(expected) or base._sha(raw)!=expected:
        raise ValueError("daily85_digest_mismatch")
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        if z.namelist()!=sorted((*MEMBERS,MANIFEST)) or any(i.compress_type!=zipfile.ZIP_STORED or
                not 0<i.file_size<=base.MAX_MEMBER or i.file_size!=i.compress_size for i in z.infolist()):
            raise ValueError("daily85_shape_refused")
        docs=entries({n:z.read(n) for n in MEMBERS})
    if base._archive(docs)!=raw:raise ValueError("daily85_repacked_source")
    if extract is not None:
        dest=Path(extract).absolute();base._parents(dest);dest.mkdir()
        for n,value in docs.items():
            p=dest/n;base._mkdir(p.parent)
            with p.open("xb") as f:f.write(value)
    return {"sha256":expected,"bytes":len(raw),"files":len(docs)}
