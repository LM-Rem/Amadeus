"""Conservative helpers for the opt-in Live2D F1 fast path."""
import json
import re

MAX_FIELD = 240
MAX_PREFIX = 1024
PUNCTUATION = "。！？!?"
OPEN = {"「":"」", "『":"』", "（":"）", "(":")", "【":"】", "[":"]", "“":"”", "‘":"’"}
DECODER = json.JSONDecoder()


def closed_first_japanese(prefix):
    """Return a completed first top-level ja string or None, never partial text."""
    if len(prefix) > MAX_PREFIX:
        return None
    at = 0

    def skip():
        nonlocal at
        while at < len(prefix) and prefix[at] in " \t\r\n":
            at += 1

    def token(c):
        nonlocal at
        skip()
        if at >= len(prefix) or prefix[at] != c:
            return False
        at += 1
        return True

    try:
        if not token("{"):
            return None
        skip()
        key, at = DECODER.raw_decode(prefix, at)
        if key != "ja" or not token(":"):
            return None
        skip()
        phrase, at = DECODER.raw_decode(prefix, at)
        if not token(",") or not isinstance(phrase, str):
            return None
    except (ValueError, RecursionError):
        return None
    if (not 0 < len(phrase) <= MAX_FIELD or not phrase.isprintable()
            or "｜" in phrase or not re.search("[ぁ-んァ-ヶ]", phrase)):
        return None
    return phrase


def first_sound_blocks(text):
    """Split at most once at a complete Japanese sentence outside quotations."""
    text = text.strip()
    closes = []
    for i, ch in enumerate(text[:64]):
        if ch in OPEN:
            closes.append(OPEN[ch])
        elif closes and ch == closes[-1]:
            closes.pop()
        elif ch in PUNCTUATION and not closes:
            end = i+1
            while end < len(text) and text[end] in PUNCTUATION:
                end += 1
            first, rest = text[:end], text[end:].strip()
            if 12 <= len(first) <= 68 and len(rest) >= 6:
                return first, rest
            break  # A very short opener or an ambiguous tail stays attached.
    return (text,) if text else ()

