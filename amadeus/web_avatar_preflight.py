"""Pinned, in-memory Cubism model candidate. No listener, disk export, auto-discovery or runtime JS."""
from __future__ import annotations

from contextlib import ExitStack
from dataclasses import dataclass
from hashlib import sha256
import json
import math
import os
from pathlib import Path
import re
import stat
from types import MappingProxyType
import unicodedata

ENTRY = "model.model3.json"
MAX_FILES = 64
MAX_TOTAL = 24 << 20
MAX_MEMBER = 8 << 20
LEAF = {
    ".cdi3.json": {"Version", "Parameters", "ParameterGroups", "Parts", "CombinedParameters"},
    ".physics3.json": {"Version", "Meta", "PhysicsSettings"},
    ".exp3.json": {"Type", "Parameters", "FadeInTime", "FadeOutTime"},
    ".motion3.json": {"Version", "Meta", "Curves", "UserData"},
}
HEADERS = (("Cache-Control", "private, no-store"), ("Vary", "Cookie"),
           ("Cross-Origin-Resource-Policy", "same-origin"), ("X-Content-Type-Options", "nosniff"),
           ("Referrer-Policy", "no-referrer"))


def _check(value):
    if not value:
        raise ValueError("avatar_profile_rejected")


def _path(name, *, relative=False):
    _check(type(name) is str and len(name) <= 200 and unicodedata.normalize("NFC", name) == name)
    if relative:
        name = name.removeprefix("./")
    pieces = name.split("/")
    _check(1 <= len(pieces) <= 4)
    for piece in pieces:
        _check(1 <= len(piece) <= 80 and piece[0] != "." and piece[-1] != "." and
               all(c.isalnum() or c in "._-" for c in piece) and
               not re.fullmatch(r"(?i:CON|NUL|PRN|AUX|COM[1-9]|LPT[1-9])", piece.split(".")[0]))
    return name


def _read(path, limit):
    if os.name == "nt":
        # Fixed drive, no reparse points, pin directory handles during the read.
        from tools.build_windows_preview import _windows_read
        data = _windows_read(path, limit)
    else:
        # Walk from / via held directory descriptors. No path substitution between check and use.
        with ExitStack() as stack:
            flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_DIRECTORY
            d = os.open("/", flags)
            stack.callback(os.close, d)
            for part in path.parts[1:-1]:
                d = os.open(part, flags, dir_fd=d)
                stack.callback(os.close, d)
            fd = os.open(path.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=d)
            with os.fdopen(fd, "rb") as stream:
                info = os.fstat(fd)
                _check(stat.S_ISREG(info.st_mode) and info.st_size <= limit and info.st_nlink == 1)
                data = stream.read(limit + 1)
    _check(0 < len(data) <= limit)
    return data


def _unique(pairs):
    obj = {}
    for k, v in pairs:
        _check(k not in obj)
        obj[k] = v
    return obj


def _json(raw):
    obj = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique)
    _check(type(obj) is dict)
    return obj


def _simple(value):
    return type(value) is str and re.fullmatch(r"[A-Za-z0-9_-]{1,64}", value) is not None


def _closed_values(obj, depth=0):
    _check(depth <= 32)
    if type(obj) is dict:
        for k, v in obj.items():
            _check(_simple(k) and k.lower() not in {"file", "files", "url", "uri", "src", "sound", "script", "filereferences"})
            _closed_values(v, depth + 1)
    elif type(obj) is list:
        for v in obj: _closed_values(v, depth + 1)
    elif type(obj) is str:
        _check(len(obj) <= 256 and all(c.isprintable() or c == "\u3000" for c in obj) and
               not any(c in obj for c in ("/", "\\", ":", "%", "<", ">")))
    elif type(obj) is float:
        _check(math.isfinite(obj))


def _manifest(obj, get):
    _check(type(obj.get("Version")) is int and obj["Version"] == 3 and
           not (set(obj) - {"Version", "FileReferences", "Groups"}) and "FileReferences" in obj)
    refs = obj["FileReferences"]
    _check(type(refs) is dict and {"Moc", "Textures"} <= set(refs) <=
           {"Moc", "Textures", "Physics", "DisplayInfo", "Expressions", "Motions"})
    refs["Moc"] = get(refs["Moc"], ".moc3")
    textures = refs["Textures"]
    _check(type(textures) is list and 1 <= len(textures) <= 4)
    refs["Textures"] = [get(t, ".png") for t in textures]
    for key, suffix in (("Physics", ".physics3.json"), ("DisplayInfo", ".cdi3.json")):
        if key in refs: refs[key] = get(refs[key], suffix)
    expressions = refs.get("Expressions", [])
    _check(type(expressions) is list and len(expressions) <= 32)
    names = set()
    for ent in expressions:
        _check(type(ent) is dict and set(ent) == {"Name", "File"} and _simple(ent["Name"]) and ent["Name"] not in names)
        names.add(ent["Name"])
        ent["File"] = get(ent["File"], ".exp3.json")
    motions = refs.get("Motions", {})
    _check(type(motions) is dict and len(motions) <= 32)
    for group, entries in motions.items():
        _check(_simple(group) and type(entries) is list and 1 <= len(entries) <= 16)
        for ent in entries:
            _check(type(ent) is dict and set(ent) == {"File"})
            ent["File"] = get(ent["File"], ".motion3.json")
    groups = obj.get("Groups", [])
    _check(type(groups) is list and len(groups) <= 8)
    for group in groups:
        _check(type(group) is dict and set(group) == {"Target", "Name", "Ids"} and group["Target"] == "Parameter" and
               _simple(group["Name"]) and type(group["Ids"]) is list and len(group["Ids"]) <= 40 and
               all(_simple(v) for v in group["Ids"]))
    return json.dumps(obj, separators=(",", ":"), ensure_ascii=True, allow_nan=False).encode("ascii")


@dataclass(frozen=True, repr=False)
class Reply:
    status: int
    kind: str
    body: bytes
    headers: tuple = HEADERS


class ModelAssets:
    """Only server-owned request/session validation may supply the callback. No session cache or public path."""
    def __init__(self, contents=None):
        self._parts = MappingProxyType(dict(contents or {}))

    def summary(self):
        return {"configured": bool(self._parts), "files": len(self._parts),
                "bytes_in_memory": sum(len(b) for _, b in self._parts.values())}

    def get(self, key, *, method, same_origin, authorize):
        denied = Reply(404, "application/octet-stream", b"")
        if method != "GET" or same_origin is not True or type(key) is not str or len(key) > 48 or not callable(authorize):
            return denied
        # Authorization checked live on every request, including texture/motion fetches.
        try:
            ok = authorize() is True
        except Exception:
            ok = False
        if not ok or key not in self._parts:
            return denied
        kind, body = self._parts[key]
        return Reply(200, kind, body)


def prepare(root=None, entry=None, pins=None):
    """Explicit server-side source and trusted external digest map. Never learn pins from the files."""
    if root is None and entry is None and pins is None:
        return ModelAssets()
    try:
        root = Path(root)
        _check(root.is_absolute() and ".." not in root.parts and len(root.parts) > 1)
        entry = _path(entry)
        _check("/" not in entry and entry.endswith(".model3.json"))
        _check(type(pins) is dict and 2 < len(pins) <= MAX_FILES and entry in pins)
        pins = dict(pins)
        _check(all(_path(k) == k and type(v) is str and re.fullmatch(r"[0-9a-f]{64}", v) for k, v in pins.items()))
        _check(len({k.casefold() for k in pins}) == len(pins))
        used, sizes, parts = {}, 0, {}
        def read(rel, limit):
            nonlocal sizes
            _check(rel in pins and sizes < MAX_TOTAL)
            data = _read(root / rel, min(limit, MAX_TOTAL - sizes))
            _check(sha256(data).hexdigest() == pins[rel])
            sizes += len(data)
            return data
        manifest = _json(read(entry, 64 << 10))
        def member(ref, suffix):
            rel = _path(ref, relative=True)
            _check(rel.endswith(suffix) and rel != entry)
            if rel in used:
                return used[rel]
            data = read(rel, 512 << 10 if suffix.endswith(".json") else MAX_MEMBER)
            if suffix == ".moc3":
                _check(len(data) >= 64 and data.startswith(b"MOC3"))
                mime = "application/octet-stream"
            elif suffix == ".png":
                _check(len(data) >= 33 and data[:16] == b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR" and
                       all(0 < int.from_bytes(data[i:i+4], "big") <= 4096 for i in (16, 20)))
                mime = "image/png"
            else:
                obj = _json(data)
                _check(obj and not set(obj) - LEAF[suffix])
                _closed_values(obj)
                mime = "application/json"
            alias = f"part/{len(used):02d}{suffix}"
            used[rel] = alias
            parts[alias] = mime, data
            return alias
        output = _manifest(manifest, member)
        _check(set(used) | {entry} == set(pins))
        parts[ENTRY] = "application/json", output
        _check(sum(len(blob) for _, blob in parts.values()) <= MAX_TOTAL)
        return ModelAssets(parts)
    except (TypeError, OSError, RuntimeError, RecursionError, ValueError, KeyError, UnicodeError, OverflowError):
        # Never echo paths, raw contents or which specific asset is installed.
        raise ValueError("avatar_profile_rejected") from None
