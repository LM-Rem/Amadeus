"""QQ-only short local speech requests, one bounded media envelope, no paid fallback."""
from struct import unpack_from
from time import monotonic
from amadeus import web_voice
from amadeus.qq_media import MAX_SECONDS

MAX_CHARS = 32
MAX_PARTS = 8
MAX_ELAPSED = 110.0
_END = "。！？!?"
_PAUSE = "、，；;・ "


def short_parts(text):
    if type(text) is not str or not text.strip() or not text.isprintable():
        raise ValueError("qq_voice_invalid_text")
    rest=text.strip();parts=[]
    while rest:
        if len(rest)<=MAX_CHARS: cut=len(rest)
        else:
            # Prefer natural sentence endings; otherwise a clause, then a hard cap.
            window=rest[:MAX_CHARS]
            end=max((i+1 for i,ch in enumerate(window) if ch in _END),default=0)
            pause=max((i+1 for i,ch in enumerate(window) if ch in _PAUSE),default=0)
            cut=end if end>=8 else pause if pause>=12 else MAX_CHARS
        part=rest[:cut].strip();rest=rest[cut:].strip()
        if part:parts.append(part)
        if len(parts)>MAX_PARTS:raise ValueError("qq_voice_too_long")
    return tuple(parts)


def synthesize_bounded_voice(synthesize,text,cancel,*,current=lambda:True,clock=monotonic):
    """Call the existing explicit PC route once per short part, validate and join PCM.

    Never replay a failed part, truncate, mix rates, or return a partial answer.
    Cancel/withdrawal is checked before and after each local call; the existing
    bridge bounds each call. Only complete audio is eligible for upload.
    """
    parts=short_parts(text);deadline=clock()+MAX_ELAPSED;chunks=[];rate=None;size=0
    def check():
        if cancel.is_set() or not current():raise ValueError("qq_voice_cancelled")
        if clock()>=deadline:raise ValueError("qq_voice_deadline")
    for part in parts:
        check()
        wav=web_voice._checked_wav(synthesize(part,cancel,pc_only=True))
        check()
        this_rate,=unpack_from("<I",wav,24)
        if rate is None:rate=this_rate
        if this_rate!=rate:raise ValueError("qq_voice_rate_changed")
        pcm=wav[44:];size+=len(pcm)
        if size>2*rate*MAX_SECONDS:raise ValueError("qq_voice_too_long")
        chunks.append(pcm)
    check()
    return web_voice._wav(rate,b"".join(chunks))
