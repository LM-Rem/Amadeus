"""Exclusive ownership for the synthetic Live Preview directory; never adopt unmarked data."""
from contextlib import contextmanager
import hashlib
import os
from pathlib import Path
import stat


MARK = "preview122.owner"
_RESERVED = ("INSPECTION_ONLY", "recovery119.binding", "latest119.json", "owner.sqlite3", "pc.db")
_ALLOWED = {MARK, "cloud.db", "cloud.db.sync.sqlite3", "live_settings.json", "live_sessions.json",
            "live_proactive117.json"}
_PAIR = {"cloud.db", "cloud.db.sync.sqlite3"}


class PreviewDirectoryRefused(ValueError):
    """Stable operator-facing code; never includes paths, sessions or credentials."""


def _need(ok, code):
    if not ok:
        raise PreviewDirectoryRefused(code)


def _alias(st):
    return stat.S_ISLNK(st.st_mode) or bool(getattr(st,"st_file_attributes",0) & 0x400)


def _root(value):
    p=Path(value)
    _need(p.is_absolute() and p.parent!=p and ".." not in p.parts and
          not str(p).startswith(("//","\\\\")), "preview_absolute_local_directory_required")
    if os.name=="nt":
        _need(all(":" not in s and s.rstrip(" .")==s for s in p.parts[1:]),"preview_path_alias")
    _need(p.resolve(strict=False)==p, "preview_path_alias")
    # Direct components only (no POSIX link/Windows junction anywhere in the chain).
    for d in reversed([p,*p.parents]):
        if not os.path.lexists(d):
            _need(d==p,"preview_parent_must_exist")
            continue
        st=d.lstat()
        _need(stat.S_ISDIR(st.st_mode) and not _alias(st),"preview_path_alias")
        _need(not any(os.path.lexists(d/n) for n in _RESERVED),"preview_foreign_or_recovery_directory")
        if d!=p:
            _need(not os.path.lexists(d/MARK),"nested_preview_directory")
    try:
        p.mkdir(mode=0o700)
    except FileExistsError:
        pass
    st=p.lstat()
    _need(stat.S_ISDIR(st.st_mode) and not _alias(st) and
          (os.name!="posix" or st.st_uid==os.geteuid() and not st.st_mode&0o077),"preview_private_directory_required")
    return p,st


def _plain(st):
    return (stat.S_ISREG(st.st_mode) and not _alias(st) and st.st_nlink==1 and
            (os.name!="posix" or st.st_uid==os.geteuid() and not st.st_mode&0o022))


def _contents(p):
    names=set()
    for entry in p.iterdir():
        _need(entry.name in _ALLOWED and _plain(entry.lstat()),"unexpected_preview_state")
        names.add(entry.name)
    _need(not (names&_PAIR) or _PAIR<=names, "incomplete_preview_database_pair")


def _stamp(p,st):
    # A scope marker, not a secret or signature. A copied or moved marker must not
    # give a different directory preview ownership. Do not store its absolute path.
    loc=os.fsencode(os.path.normcase(str(p)))
    identity=f"{st.st_dev}:{st.st_ino}:".encode()
    _need(st.st_ino!=0,"preview_directory_identity_unavailable")
    return b"AMADEUS-SYNTHETIC-PREVIEW/v1 "+hashlib.sha256(identity+loc).hexdigest().encode()+b"\n"


@contextmanager
def _locked(fd):
    os.lseek(fd,0,os.SEEK_SET)
    try:
        if os.name=="nt":
            import msvcrt
            msvcrt.locking(fd,msvcrt.LK_NBLCK,1)
        elif os.name=="posix":
            import fcntl
            fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
        else:
            raise PreviewDirectoryRefused("unsupported_preview_lock")
    except OSError:
        raise PreviewDirectoryRefused("preview_directory_in_use") from None
    try:
        yield
    finally:
        if os.name=="nt":
            os.lseek(fd,0,os.SEEK_SET)
            msvcrt.locking(fd,msvcrt.LK_UNLCK,1)
        else:
            fcntl.flock(fd,fcntl.LOCK_UN)


@contextmanager
def guard_preview_directory(state_dir):
    root,dst=_root(state_dir)
    marker=root/MARK
    stamp=_stamp(root,dst)
    created=False
    flags=os.O_RDWR|getattr(os,"O_BINARY",0)|getattr(os,"O_NOFOLLOW",0)
    if not os.path.lexists(marker):
        # Read names only. An old synthetic preview is indistinguishable from a
        # real service of the same schema: refuse untouched instead of migrating.
        _need(not any(root.iterdir()), "unmarked_nonempty_preview_refused")
        try:
            fd=os.open(marker,flags|os.O_CREAT|os.O_EXCL,0o600)
            created=True
        except FileExistsError:
            raise PreviewDirectoryRefused("preview_directory_in_use") from None
    else:
        _need(_plain(marker.lstat()),"invalid_preview_marker")
        fd=os.open(marker,flags)
    try:
        st=os.fstat(fd)
        _need(_plain(st) and os.path.samestat(st,marker.lstat()), "invalid_preview_marker")
        with _locked(fd):
            _need(os.path.samestat(dst,root.lstat()) and os.path.samestat(st,marker.lstat()),
                  "preview_path_changed")
            if created:
                _need({f.name for f in root.iterdir()}=={MARK},"preview_path_changed")
                _need(os.write(fd,stamp)==len(stamp),"preview_marker_write_failed")
                os.fsync(fd)
            else:
                _need(st.st_size==len(stamp),"invalid_preview_marker")
                _need(os.read(fd,len(stamp)+1)==stamp,"invalid_preview_marker")
            _contents(root)
            yield root
    finally:
        os.close(fd)

