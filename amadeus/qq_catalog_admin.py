"""Local owner-managed QQ sticker library. No network, enumeration of source folders or models."""
from contextlib import contextmanager
from io import BytesIO
import json
import os
from pathlib import Path
import stat
import struct
import tempfile
import zlib
import uuid

from .qq_media import StickerCatalog, _ID, _clean_jpeg, _clean_png, _read_file
from .qq_runtime import _private_file, read_config
from .web_live_context import VALID_FACES


class CatalogError(ValueError):
    """Stable errors only. Never put private filenames or credential contents in output."""


def _fail(code):
    raise CatalogError(code)


def _path(value):
    # Check the lexical path before calling resolve; neither URLs nor model directories are sources.
    p = Path(value)
    if (not p.is_absolute() or str(value).startswith(("//", "\\\\")) or ".." in p.parts
            or any("live2d" in part.casefold() for part in p.parts)
            or any(any(c in part for c in (":", "\\", "*", "?", "\x00")) for part in p.parts[1:])):
        _fail("local_absolute_path_required")
    if os.name == "nt":
        import ctypes
        if ctypes.windll.kernel32.GetDriveTypeW(str(p.anchor)) != 3:
            _fail("local_fixed_drive_required")
    return p


def _dir(value):
    p = _path(value)
    if not p.is_dir() or p.resolve(strict=True) != p or p.parent == p:
        _fail("unsafe_catalog_directory")
    for component in (p, *p.parents):
        s = component.lstat()
        if stat.S_ISLNK(s.st_mode) or getattr(s, "st_file_attributes", 0) & 0x400:
            _fail("unsafe_catalog_directory")
    if os.name == "posix" and p.stat().st_mode & 0o077:
        _fail("private_directory_required")
    return p


def _plain(s):
    return (stat.S_ISREG(s.st_mode) and s.st_nlink == 1
            and not (getattr(s, "st_file_attributes", 0) & 0x400))


def _optional_stat(path):
    try:
        s = path.lstat()
    except FileNotFoundError:
        return None
    if not _plain(s):
        _fail("unsafe_catalog_file")
    return s


@contextmanager
def _lock(directory, name):
    path = _dir(directory) / name
    _optional_stat(path)
    flags = os.O_CREAT | os.O_RDWR | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    fd = os.open(path, flags, 0o600)
    try:
        s = os.fstat(fd)
        if (not _plain(s) or not os.path.samestat(s, path.lstat())
                or os.name == "posix" and s.st_mode & 0o077):
            _fail("unsafe_catalog_lock")
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise CatalogError("catalog_busy") from None
        yield
    finally:
        # A stable inode + OS-owned lock: never unlink the lock, even after success.
        os.close(fd)


def credentials_lock(credentials_dir):
    """Context manager for the entire config read -> write transaction, also used by qq_control165."""
    return _lock(credentials_dir, ".qq-operator.lock")


def _fsync_dir(path):
    if os.name == "posix":
        fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


def _atomic(path, data):
    _optional_stat(path)
    fd, name = tempfile.mkstemp(prefix=".qq-write-", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(name, path)
        _fsync_dir(path.parent)
    finally:
        Path(name).unlink(missing_ok=True)


def _save(path, value):
    raw = (json.dumps(value, ensure_ascii=False, indent=2) + "\n").encode()
    _atomic(path, raw)


def _pairs(pairs):
    out = dict(pairs)
    if len(out) != len(pairs):
        _fail("duplicate_catalog_key")
    return out


def _load(path, limit, *, optional=False):
    if _optional_stat(path) is None and optional:
        return {}
    return json.loads(_private_file(path, limit), object_pairs_hook=_pairs)


def _id(sid):
    if type(sid) is not str or not _ID.fullmatch(sid):
        _fail("invalid_sticker_id")
    return sid


def _label(value):
    if type(value) is not str or len(value) > 80 or value and not value.isprintable():
        _fail("invalid_sticker_label")
    return value.strip()


def _png(raw):
    try:
        return _clean_png(raw)
    except ValueError:
        pass
    # Paletted/tRNS and interlaced still images are common owner input. Decode
    # only pixel-related chunks; never give Pillow ancillary text/profiles.
    signature = b"\x89PNG\r\n\x1a\n"
    if not raw.startswith(signature):
        _fail("invalid_png")
    pos = len(signature)
    kept = bytearray(signature)
    variant = False
    for i in range(2048):
        if pos + 12 > len(raw):
            _fail("invalid_png")
        n, kind = struct.unpack_from(">I4s", raw, pos)
        end = pos + 12 + n
        if (end > len(raw) or struct.unpack_from(">I", raw, end - 4)[0] != zlib.crc32(raw[pos + 4:end - 4])
                or kind in (b"acTL", b"fcTL", b"fdAT") or not i and kind != b"IHDR"):
            _fail("invalid_or_animated_png")
        if kind == b"IHDR":
            if i or n != 13:
                _fail("invalid_png")
            w, h = struct.unpack_from(">II", raw, pos + 8)
            depth, color, comp, filt, interlace = struct.unpack_from("5B", raw, pos + 16)
            variant = depth != 8 or color == 3 or interlace == 1
            if comp or filt or interlace not in (0, 1):
                _fail("invalid_png")
            if min(w, h) <= 0 or max(w, h) > 2048 or w * h > 1024 * 1024:
                _fail("invalid_image_dimensions")
        if kind == b"tRNS":
            variant = True
        if kind in (b"IHDR", b"PLTE", b"tRNS", b"IDAT", b"IEND"):
            kept.extend(raw[pos:end])
        elif not kind[0] & 32:
            _fail("unknown_png_chunk")
        if kind == b"IEND":
            if n or end != len(raw):
                _fail("invalid_png")
            break
        pos = end
    else:
        _fail("invalid_png")
    if not variant:
        _fail("invalid_png")  # Do not route a malformed standard PNG around the strict decoder.
    from PIL import Image
    with Image.open(BytesIO(kept), formats=("PNG",)) as img:
        clean = Image.frombytes("RGBA", img.size, img.convert("RGBA").tobytes())
        out = BytesIO()
        clean.save(out, "PNG")
    return _clean_png(out.getvalue())


def _pixels(source):
    try:
        p = _path(source)
        ext = p.suffix.casefold()
        if ext not in (".png", ".jpg", ".jpeg") or "qq-stickers" in (x.casefold() for x in p.parts):
            _fail("ordinary_png_jpeg_required")
        raw = _read_file(p.parent, p.name)
        return _png(raw) if ext == ".png" else _clean_jpeg(raw)
    except ImportError:
        raise CatalogError("needs_installed_pillow_or_static_8bit_rgb_png") from None
    except CatalogError:
        raise
    except Exception:
        raise CatalogError("unreadable_or_unsupported_image") from None


def prepare(source, destination):
    """Create a single, new clean PNG for manual transfer; no configuration or account needed."""
    path = _path(destination)
    if path.suffix.casefold() != ".png" or not path.parent.is_dir() or path.parent.resolve() != path.parent:
        _fail("unsafe_or_non_png_destination")
    if _optional_stat(path) is not None:
        _fail("destination_already_exists")
    data = _pixels(source)
    # O_EXCL prevents overwrites; publish only after a complete private file is synced.
    fd, tmp = tempfile.mkstemp(prefix=".qq-prepare-", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        # Atomic no-replace on local NTFS/ext4; refuse filesystems without hard links.
        os.link(tmp, path)
    finally:
        Path(tmp).unlink(missing_ok=True)
    _fsync_dir(path.parent)
    return {"status": "prepared", "format": "PNG", "bytes": len(data)}


def _new_image(root, pixels):
    # A removed/re-added ID must never resolve to new pixels in an old runtime snapshot.
    if not root.exists():
        root.mkdir(mode=0o700)
        _fsync_dir(root.parent)
    _dir(root)
    name = "s-" + uuid.uuid4().hex + ".png"
    path = root / name
    with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as f:
        f.write(pixels)
        f.flush()
        os.fsync(f.fileno())
    _fsync_dir(root)
    return name


def operate(state_dir, credentials_dir, action, *, sid=None, source=None, label="", face=None):
    """Owner CLI only. Input files selected exactly, never globbed. Does not grant live sending."""
    state = _dir(state_dir)
    creds = _dir(credentials_dir)
    if state == creds or state in creds.parents or creds in state.parents:
        _fail("state_and_credentials_must_be_separate")
    manifest_path, labels_path = state / "stickers.json", state / "sticker-labels.json"
    config_path, root = creds / "qq-config.json", state / "qq-stickers"
    with credentials_lock(creds), _lock(state, ".qq-catalog.lock"):
        manifest = _load(manifest_path, 16384, optional=True)
        catalog = StickerCatalog(root, manifest)
        if root.is_symlink() or root.exists():
            _dir(root)
        labels = _load(labels_path, 32768, optional=True)
        if (not isinstance(labels, dict) or len(labels) > 64
                or any(_id(k) != k or _label(v) != v for k, v in labels.items())):
            _fail("invalid_catalog_labels")
        # Keep existing optional flags precisely as supplied. Never touch the separate AppSecret.
        read_config(config_path)
        config = _load(config_path, 16384)
        mapping = config["sticker_map"]
        if action == "list":
            return {"stickers": [{"id": k, "label": labels.get(k, ""),
                                  "faces": sorted(f for f, v in mapping.items() if v == k)}
                                 for k in sorted(catalog.ids)]}
        if action != "unmap":
            _id(sid)
        if action == "add":
            if sid in manifest or len(manifest) >= 32:
                _fail("duplicate_id_or_catalog_full")
            text = _label(label)
            name = _new_image(root, _pixels(source))
            # labels first: orphan labels are not exposed (list joins on the published manifest).
            labels = {k: v for k, v in labels.items() if k in manifest}
            labels[sid] = text
            try:
                _save(labels_path, labels)
                _save(manifest_path, {**manifest, sid: name})
            except OSError:
                # Failed publishes never become discoverable; if replace happened but dir sync
                # failed, leave the now-referenced file alone. No enumeration or unsafe cleanup.
                if _load(manifest_path, 16384, optional=True).get(sid) != name:
                    (root / name).unlink(missing_ok=True)
                raise
        elif action == "unmap":
            if not isinstance(face, str) or face not in mapping:
                _fail("unknown_face_mapping")
            del mapping[face]
            _save(config_path, config)
        elif sid not in manifest:
            _fail("unknown_sticker_id")
        elif action == "describe":
            labels[sid] = _label(label)
            _save(labels_path, labels)
        elif action == "map":
            if face not in VALID_FACES or face not in mapping and len(mapping) >= 10:
                _fail("invalid_face_or_mapping_full")
            mapping[face] = sid
            _save(config_path, config)
        elif action == "remove":
            filename = manifest[sid]
            path = root / filename
            present = _optional_stat(path)
            shared = [k for k, v in manifest.items() if k != sid
                      and os.path.normcase(v) == os.path.normcase(filename)]
            if present is not None and shared:
                # Keep surviving legacy aliases usable after refresh, revoke the old file for
                # already mounted catalogs too. The source remains registered until unlink.
                name = _new_image(root, catalog.get(sid).data)
                manifest.update({k: name for k in shared})
                _save(manifest_path, manifest)
            if present is not None:
                path.unlink()
                _fsync_dir(root)
            # If interrupted after unlink, retry the same ID; it cannot be read by old catalogs.
            remaining = {f: v for f, v in mapping.items() if v != sid}
            if remaining != mapping:
                config["sticker_map"] = remaining
                _save(config_path, config)
            if sid in labels:
                del labels[sid]
                _save(labels_path, labels)
            del manifest[sid]
            _save(manifest_path, manifest)
        else:
            _fail("unknown_catalog_action")
        return {"status": action, "restartRequired": action != "describe"}
