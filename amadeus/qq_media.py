"""One offline QQ reply plan. Model output is data, not filesystem or send authority."""
from array import array
from dataclasses import dataclass, field
from io import BytesIO
import os
from pathlib import Path
import re
import stat
import struct
import sys
import zlib

MAX_MEDIA = 2 * 1024 * 1024
MAX_PIXELS = 1024 * 1024
MAX_SECONDS = 30
_ID = re.compile(r"[a-z][a-z0-9_-]{0,31}\Z", re.ASCII)
_FILE = re.compile(r"[A-Za-z0-9_-]{1,64}\.(?:png|jpg|jpeg)\Z", re.ASCII | re.I)
_PNG = b"\x89PNG\r\n\x1a\n"
_SILK = b"\x02#!SILK_V3"
_RATES = (8000, 12000, 16000, 24000, 32000, 44100, 48000)


@dataclass(frozen=True)
class ReplyPlan:
    text: str = field(repr=False)
    voice_text: str | None = field(default=None, repr=False)
    sticker_id: str | None = None


@dataclass(frozen=True)
class Attachment:
    kind: str
    file_type: int
    filename: str
    mime: str
    data: bytes = field(repr=False)


@dataclass(frozen=True)
class MediaResult:
    items: tuple[Attachment, ...]
    notices: tuple[str, ...]


def _text(value):
    if type(value) is list:
        if not 0 < len(value) <= 32 or any(type(s) is not str or len(s) > 2000 for s in value):
            raise ValueError("qq_invalid_reply")
        value = "".join(value)
    if (type(value) is not str or not 0 < len(value) <= 2000 or not value.strip()
            or not value.isprintable()):
        raise ValueError("qq_invalid_reply")
    return value


def plan_reply(reply, *, allow_voice=False, sticker_ids=()):
    """Use a previously validated Amadeus bilingual reply. Never calls a model.

    Web 'face'/desktop 'expression' and 'motion' are Live2D only and do NOT
    imply permission to send a sticker. Only the optional QQ object opts in.
    """
    if type(reply) is not dict:
        raise ValueError("qq_invalid_reply")
    ja, zh = _text(reply.get("ja")), _text(reply.get("zh"))
    qq = reply.get("qq")
    default = ReplyPlan(zh)
    if type(qq) is not dict or qq.keys() - {"voice", "sticker_id"}:
        return default
    voice, sid = qq.get("voice", False), qq.get("sticker_id")
    if type(voice) is not bool or not (sid is None or type(sid) is str and _ID.fullmatch(sid)):
        return default
    if sid is not None and (type(sticker_ids) not in (tuple, list, set, frozenset) or sid not in sticker_ids):
        sid = None
    return ReplyPlan(zh, ja if voice and allow_voice is True else None, sid)


def _bad_sticker():
    raise ValueError("qq_sticker_unavailable")


def _read_file(root, filename):
    path = root / filename
    if os.name == "nt":
        # Existing Windows reader pins every path component, refuses junctions,
        # network drives/reparse points, and reads at most the configured cap.
        from .document_input import read_fixed_selection
        if path.lstat().st_nlink != 1:
            _bad_sticker()
        raw, _ = read_fixed_selection(str(path), formats={".png":1, ".jpg":1, ".jpeg":1},
                                      limit=MAX_MEDIA, format_error="qq_sticker_unavailable")
    else:
        # Pin the root and each ancestor to exclude symlinked parents as well.
        flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_DIRECTORY
        fd = os.open(root.anchor, flags)
        try:
            for part in root.parts[1:]:
                new = os.open(part, flags, dir_fd=fd)
                os.close(fd)
                fd = new
            file_fd = os.open(filename, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd)
            with os.fdopen(file_fd, "rb") as stream:
                info = os.fstat(stream.fileno())
                if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or not 0 < info.st_size <= MAX_MEDIA:
                    _bad_sticker()
                raw = stream.read(MAX_MEDIA + 1)
        finally:
            os.close(fd)
    if not 0 < len(raw) <= MAX_MEDIA:
        _bad_sticker()
    return raw


def _chunk(kind, data):
    return struct.pack(">I",len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))


def _clean_png(raw):
    """Static 8-bit RGBA/RGB/grayscale PNG, dependency-free. Rebuild pixel data only."""
    if not raw.startswith(_PNG):
        _bad_sticker()
    pos, ends, ihdr, compressed = len(_PNG), False, None, bytearray()
    count = 0
    while pos + 12 <= len(raw):
        length, = struct.unpack_from(">I", raw, pos)
        kind = raw[pos+4:pos+8]
        end = pos + length + 12
        count += 1
        if count > 2048 or end > len(raw) or ends:
            _bad_sticker()
        data = raw[pos+8:end-4]
        if zlib.crc32(kind + data) != struct.unpack_from(">I", raw, end-4)[0]:
            _bad_sticker()
        if ihdr is None and kind != b"IHDR":
            _bad_sticker()
        if kind == b"IHDR":
            if ihdr is not None or length != 13:
                _bad_sticker()
            ihdr = data
            w,h,depth,color,comp,flt,interlace = struct.unpack(">IIBBBBB",data)
            if not (0 < w <= 2048 and 0 < h <= 2048 and w*h <= MAX_PIXELS):
                _bad_sticker()
            if color not in (0,2,4,6) or depth != 8 or comp or flt or interlace:
                _bad_sticker()
        elif kind == b"IDAT":
            compressed.extend(data)
        elif kind == b"IEND":
            if length or end != len(raw):
                _bad_sticker()
            ends = True
        elif kind in (b"acTL", b"fcTL", b"fdAT", b"tRNS") or not (kind[0] & 32):
            _bad_sticker()
        pos = end
    if not ends or not compressed:
        _bad_sticker()
    stride = w * {0:1, 2:3, 4:2, 6:4}[color] + 1
    expected = stride*h
    inflater = zlib.decompressobj()
    pixels = inflater.decompress(compressed, expected+1)
    if (not inflater.eof or inflater.unused_data or len(pixels) != expected
            or any(pixels[row] > 4 for row in range(0, expected, stride))):
        _bad_sticker()
    out = _PNG + _chunk(b"IHDR",ihdr) + _chunk(b"IDAT",zlib.compress(pixels)) + _chunk(b"IEND",b"")
    if len(out) > MAX_MEDIA:
        _bad_sticker()
    return out


def _clean_jpeg(raw):
    # Reuse the repository's existing optional Pillow dependency, never install it.
    from PIL import Image, ImageOps
    if not raw.startswith(b"\xff\xd8\xff"):
        _bad_sticker()
    with Image.open(BytesIO(raw), formats=("JPEG",)) as im:
        if max(im.size) > 2048 or im.width * im.height > MAX_PIXELS:
            _bad_sticker()
        shown = ImageOps.exif_transpose(im).convert("RGB")
        clean = Image.frombytes("RGB", shown.size, shown.tobytes())
        buf = BytesIO()
        clean.save(buf, "PNG")
        out = buf.getvalue()
    if len(out) > MAX_MEDIA:
        _bad_sticker()
    return out


class StickerCatalog:
    """Explicit owner manifest, only basenames under a dedicated local qq-stickers directory."""
    def __init__(self, root, manifest):
        root = Path(root)
        if (not root.is_absolute() or root.name != "qq-stickers" or ".." in root.parts
                or str(root).startswith(("//","\\\\")) or any("live2d" in p.casefold() for p in root.parts)
                or type(manifest) is not dict or len(manifest)>32):
            _bad_sticker()
        if any(type(k) is not str or not _ID.fullmatch(k) or type(v) is not str or not _FILE.fullmatch(v)
               or v.partition(".")[0].upper() in {"CON","NUL","AUX","PRN",*("COM"+str(i) for i in range(10)),
                                                   *("LPT"+str(i) for i in range(10))}
               for k,v in manifest.items()):
            _bad_sticker()
        self._root, self._names = root, dict(manifest)

    @property
    def ids(self):
        return tuple(self._names)

    def get(self, sid):
        if type(sid) is not str or sid not in self._names:
            _bad_sticker()
        name = self._names[sid]
        try:
            raw = _read_file(self._root, name)
            data = _clean_png(raw) if name.lower().endswith(".png") else _clean_jpeg(raw)
        except Exception:
            raise ValueError("qq_sticker_unavailable") from None
        return Attachment("image",1,"sticker.png","image/png",data)


def _samples(wav, pcm, rate):
    # Canonical mono PCM16 WAV only. F1/PC and Web adapters already emit this.
    if wav is not None:
        if (pcm is not None or rate is not None or type(wav) is not bytes
                or not 44 < len(wav) <= 44+MAX_SECONDS*2*max(_RATES)):
            raise ValueError
        header, size, kind, fmt, fmtlen, codec, channels, rate, br, align, bits, tag, n = struct.unpack_from(
            "<4sI4s4sIHHIIHH4sI",wav)
        if ((header,kind,fmt,fmtlen,codec,channels,br,align,bits,tag) !=
                (b"RIFF",b"WAVE",b"fmt ",16,1,1,rate*2,2,16,b"data")
                or size != len(wav)-8 or n != len(wav)-44):
            raise ValueError
        pcm = wav[44:]
    if (type(rate) is not int or rate not in _RATES or type(pcm) is not bytes or len(pcm)%2
            or not 0 < len(pcm) <= rate*2*MAX_SECONDS):
        raise ValueError
    return pcm,rate


def installed_silk_encoder():
    """Return the in-memory adapter if the optional local silk-python package exists."""
    try:
        from pysilk import encode
    except (ImportError, OSError):
        return None
    def convert(pcm, rate):
        pcm, rate = _samples(None, pcm, rate)
        if rate == 44100:
            # pysilk 0.2.9's native frame reader rejects 44.1 kHz input even
            # though the SILK API advertises it. Upsample 160:147 to 48 kHz
            # using the standard library; no new frequencies are downsampled.
            src = array("h")
            src.frombytes(pcm)
            if sys.byteorder != "little":
                src.byteswap()
            n = len(src)
            out = array("h")
            for i in range((n * 160 + 146)//147):
                at, frac = divmod(i * 147, 160)
                out.append(((160-frac)*src[at] + frac*src[min(at+1, n-1)] + 80)//160)
            if sys.byteorder != "little":
                out.byteswap()
            pcm, rate = out.tobytes(), 48000
        # SILK consumes 20 ms frames: pad the final frame, never truncate speech.
        frame = rate//50 * 2
        output = BytesIO()
        encode(BytesIO(pcm + bytes((-len(pcm)) % frame)), output, rate, 24000, tencent=True)
        return output.getvalue()
    return convert


def _checked_silk(data):
    if type(data) is not bytes or not len(_SILK)+2 < len(data) <= MAX_MEDIA or not data.startswith(_SILK):
        raise ValueError
    pos = len(_SILK)
    while pos < len(data):
        size, = struct.unpack_from("<H",data,pos)
        if not 0 < size <= 1250 or pos+2+size > len(data):
            raise ValueError
        pos += 2+size
    return data


def build_media(plan, *, wav=None, pcm=None, rate=None, silk_encoder=None, stickers=None, is_current=None):
    """Only materialize already requested media; no synthesis, upload, routing or retries.

    Encoder receives (mono little-endian PCM16 bytes, rate), returns Tencent SILK_v3
    bytes. None means disabled, never auto-install/probe an encoder or start TTS.
    Caller rechecks authorization/freshness at send time, even after this check.
    """
    if not isinstance(plan, ReplyPlan):
        raise ValueError("qq_invalid_reply")
    items, notices = [], []
    def current():
        if is_current is None:
            return True
        try:
            return is_current() is True
        except Exception:
            return False
    if not current():
        return MediaResult((), ("qq_stale",))
    if plan.voice_text:
        if silk_encoder is None:
            notices.append("qq_voice_codec_unavailable")
        else:
            try:
                data = _checked_silk(silk_encoder(*_samples(wav,pcm,rate)))
                items.append(Attachment("voice",3,"voice.silk","audio/silk",data))
            except Exception:
                notices.append("qq_voice_unavailable")
    if not current():
        return MediaResult((), ("qq_stale",))
    if plan.sticker_id:
        try:
            if not isinstance(stickers, StickerCatalog):
                _bad_sticker()
            items.append(stickers.get(plan.sticker_id))
        except Exception:
            notices.append("qq_sticker_unavailable")
    return MediaResult(tuple(items),tuple(notices)) if current() else MediaResult((), ("qq_stale",))