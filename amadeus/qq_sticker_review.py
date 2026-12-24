"""Owner-only preparation of a QQ sticker publication plan. No installer, send, or restart."""
import argparse
from contextlib import closing
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import sqlite3
import stat
import struct
import tempfile

from .qq_catalog_admin import (CatalogError, _dir, _fsync_dir, _id, _label, _load, _lock,
                               _optional_stat, credentials_lock)
from .qq_media import MAX_MEDIA, StickerCatalog, _clean_png
from .qq_runtime import read_config
from .web_admin_stickers import StickerAdmin, _APP, _canonical
from .web_live_context import VALID_FACES

_HEX = re.compile(r"[0-9a-f]{64}")
_REV = re.compile(r"d:[0-9a-f]{64}:[1-9][0-9]{0,18}")
_PLAN_LIMIT = 131072


def _fail(code):
    raise CatalogError(code)


def _hash(raw):
    return sha256(raw).hexdigest()


def _encode(obj):
    return _canonical(obj).encode("utf-8")


def _context(state, credentials, reviews):
    owner = StickerAdmin(state, credentials)
    box = _dir(reviews)
    if any(box == p or box in p.parents or p in box.parents for p in (owner.state, owner.creds)):
        _fail("private_separate_review_directory_required")
    # Preparing is not enrollment: refuse to create the normal operator locks.
    if any(_optional_stat(p) is None for p in
           (owner.state / ".qq-catalog.lock", owner.creds / ".qq-operator.lock", owner.path)):
        _fail("no_staged_sticker_draft")
    return owner, box


def _db(owner):
    s = _optional_stat(owner.path)
    if s is None or os.name == "posix" and s.st_mode & 0o077:
        _fail("unsafe_sticker_draft")
    # Only a clean closed rollback-journal database under the real writer locks.
    # Never open a WAL sidecar or cause SQLite to recover/write the live draft.
    if any(_optional_stat(Path(str(owner.path) + suffix)) is not None
           for suffix in ("-wal", "-shm", "-journal")):
        _fail("draft_not_quiescent")
    db = sqlite3.connect(owner.path.as_uri() + "?mode=ro&immutable=1", uri=True)
    try:
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("PRAGMA query_only=ON")
        db.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, MAX_MEDIA + 65536)
        if (db.execute("PRAGMA application_id").fetchone() != (_APP,)
                or db.execute("PRAGMA user_version").fetchone() != (1,)
                or db.execute("PRAGMA journal_mode").fetchone() != ("delete",)
                or set(db.execute("SELECT type,name FROM sqlite_schema WHERE name NOT LIKE 'sqlite_%'"))
                != {("table", "draft"), ("table", "image")}):
            _fail("unsafe_sticker_draft")
        return db
    except BaseException:
        db.close()
        raise


def _summary(raw):
    # Drafts must already be static sanitized PNGs, including JPEG->PNG imports.
    # Rebuilding below allows distinct harmless PNG compression levels. Reject
    # ancillary chunks rather than silently certifying metadata the owner didn't see.
    if type(raw) is not bytes or not 0 < len(raw) <= MAX_MEDIA:
        _fail("unsafe_sticker_pixels")
    clean = _clean_png(raw)
    offset = 8
    while offset < len(raw):
        size, kind = struct.unpack_from(">I4s", raw, offset)
        if kind not in (b"IHDR", b"IDAT", b"IEND"):
            _fail("unexpected_sticker_metadata")
        offset += size + 12
    return {"sha256": _hash(clean), "bytes": len(clean)}


def _describe(rows, pixels):
    seen = set()
    result = []
    for sid, row in sorted(rows.items()):
        _id(sid)
        label, faces = _label(row["label"]), row["faces"]
        if (label != row["label"] or type(faces) is not list or len(faces) > 10
                or any(type(f) is not str or f not in VALID_FACES or f in seen for f in faces)
                or len(set(faces)) != len(faces)):
            _fail("invalid_catalog_mapping")
        seen.update(faces)
        result.append({"id": sid, "label": label, "faces": sorted(faces), **pixels(sid, row)})
    if len(seen) > 10:
        _fail("invalid_catalog_mapping")
    return result


def _snapshot(owner, expected_revision):
    if type(expected_revision) is not str or not _REV.fullmatch(expected_revision):
        _fail("exact_draft_revision_required")
    manifest = _load(owner.state / "stickers.json", 16384, optional=True)
    labels = _load(owner.state / "sticker-labels.json", 32768, optional=True)
    config = read_config(owner.creds / "qq-config.json")  # fixed config only, never the QQ secret
    mapping = config["sticker_map"]
    catalog = StickerCatalog(owner.state / "qq-stickers", manifest)
    if (type(labels) is not dict or not set(labels) <= set(manifest)
            or any(_id(k) != k or _label(v) != v for k, v in labels.items())
            or any(face not in VALID_FACES or sid not in manifest for face, sid in mapping.items())):
        _fail("inconsistent_active_catalog")
    base = _hash(_encode([manifest, labels, mapping]))
    active = {sid: {"label": labels.get(sid, ""), "faces": sorted(f for f in mapping if mapping[f] == sid),
                    "source": "active"} for sid in manifest}
    with closing(_db(owner)) as db:
        db.execute("BEGIN")
        rev, rows, pending, stale, _ = owner._current(db, base, active)
        if not pending or stale or rev != expected_revision:
            _fail("sticker_draft_changed")
        draft_ids = {k for k, v in rows.items() if v["source"] == "draft"}
        if (len(draft_ids) != db.execute("SELECT count(*) FROM image").fetchone()[0]
                or draft_ids != {r[0] for r in db.execute("SELECT id FROM image LIMIT 33")}
                or any(k not in active for k, v in rows.items() if v["source"] == "active")):
            _fail("inconsistent_sticker_draft")
        before = _describe(active, lambda sid, _: _summary(catalog.get(sid).data))
        old = {v["id"]: v for v in before}

        def pixels(sid, row):
            if row["source"] == "active":
                return {key: old[sid][key] for key in ("sha256", "bytes")}
            raw, = db.execute("SELECT pixels FROM image WHERE id=?", (sid,)).fetchone()
            return _summary(raw)

        after = _describe(rows, pixels)
    index = {v["id"]: v for v in after}
    added, removed = sorted(index.keys() - old.keys()), sorted(old.keys() - index.keys())
    changed = sorted(k for k in index.keys() & old.keys() if old[k] != index[k])
    if not (added or removed or changed):
        _fail("no_sticker_changes")
    return {"format": "amadeus.qq.sticker.review/1", "effect": "review_only", "restartRequired": True,
            "base": base, "revision": rev, "configFingerprint": _hash(_encode(config)),
            "before": before, "after": after, "added": added, "removed": removed, "changed": changed}


def _read(box, name):
    path = box / name
    s = _optional_stat(path)
    if (s is None or not 0 < s.st_size <= _PLAN_LIMIT or os.name == "posix" and s.st_mode & 0o077):
        _fail("unsafe_or_missing_sticker_plan")
    fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0))
    with os.fdopen(fd, "rb") as f:
        now = os.fstat(fd)
        if not stat.S_ISREG(now.st_mode) or now.st_nlink != 1 or not os.path.samestat(now, s):
            _fail("unsafe_or_missing_sticker_plan")
        return f.read(_PLAN_LIMIT + 1)


def _save_once(box, name, raw):
    if _optional_stat(box / name) is not None:
        if _read(box, name) != raw:
            _fail("sticker_plan_content_mismatch")
        return
    fd, tmp = tempfile.mkstemp(prefix=".sticker-review-", dir=box)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(raw)
            f.flush()
            os.fsync(f.fileno())
        # Publish a complete private file without replacing any existing name.
        os.link(tmp, box / name)
    finally:
        Path(tmp).unlink(missing_ok=True)
    _fsync_dir(box)


def prepare(state, credentials, reviews, expected_revision):
    """Create/reuse an exact content-addressed plan only; input directories are never updated."""
    owner, box = _context(state, credentials, reviews)
    with credentials_lock(owner.creds), _lock(owner.state, ".qq-catalog.lock"):
        plan = _snapshot(owner, expected_revision)
        raw = _encode(plan) + b"\n"
        digest = _hash(raw)
        _save_once(box, f"sticker-review-{digest}.json", raw)
    return {"status": "prepared_not_published", "sha256": digest, "plan": plan}


def check(state, credentials, reviews, expected_revision, expected_sha256):
    """Rebuild, verify file bytes and CAS, never apply. Caller supplies the reviewer-approved SHA."""
    if type(expected_sha256) is not str or not _HEX.fullmatch(expected_sha256):
        _fail("exact_plan_digest_required")
    owner, box = _context(state, credentials, reviews)
    with credentials_lock(owner.creds), _lock(owner.state, ".qq-catalog.lock"):
        raw = _read(box, f"sticker-review-{expected_sha256}.json")
        if _hash(raw) != expected_sha256:
            _fail("sticker_plan_content_mismatch")
        plan = _snapshot(owner, expected_revision)
        if _encode(plan) + b"\n" != raw:
            _fail("sticker_plan_no_longer_current")
    return {"status": "current_not_published", "sha256": expected_sha256, "plan": plan}


def main(argv=None):
    parser = argparse.ArgumentParser(description="Prepare/check only. Never installs, sends or restarts.")
    subs = parser.add_subparsers(dest="action", required=True)
    for verb in ("prepare", "check"):
        sub = subs.add_parser(verb)
        for arg in ("state", "credentials", "reviews", "revision"):
            sub.add_argument("--" + arg, required=True)
        if verb == "check":
            sub.add_argument("--sha256", required=True)
    args = parser.parse_args(argv)
    try:
        common = (args.state, args.credentials, args.reviews, args.revision)
        res = prepare(*common) if args.action == "prepare" else check(*common, args.sha256)
    except (OSError, ValueError, sqlite3.Error, TypeError, KeyError, ImportError) as exc:
        code = str(exc) if isinstance(exc, CatalogError) and re.fullmatch(r"[a-z0-9_]{1,80}", str(exc)) else "sticker_plan_unavailable"
        print(json.dumps({"status": "refused", "code": code}))
        return 2
    print(json.dumps({k: res[k] for k in ("status", "sha256")}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
