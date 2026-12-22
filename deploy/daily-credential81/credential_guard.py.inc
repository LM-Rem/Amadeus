# ECS81: POSIX ACL mode's group bits represent the MASK, not owning group grants.
_CREDENTIAL81 = Path("/run/credentials/amadeus-daily79.service")


def _exact_acl81(path, perm, *, directory=False):
    """Exact binary Linux POSIX access ACL; no other named user/group fits this profile."""
    import errno
    import struct
    uid = os.geteuid()
    if uid == 0 or uid >= 0xffffffff:
        return False
    no_id = 0xffffffff
    entries = ((1, perm, no_id), (2, perm, uid), (4, 0, no_id),
               (16, perm, no_id), (32, 0, no_id))
    expected = struct.pack("<I", 2) + b"".join(struct.pack("<HHI", *e) for e in entries)
    def attribute(name):
        return os.getxattr(path, name) if isinstance(path, int) else os.getxattr(path, name, follow_symlinks=False)
    try:
        if attribute("system.posix_acl_access") != expected:
            return False
        if directory:
            try:
                attribute("system.posix_acl_default")
            except OSError as exc:
                if exc.errno != errno.ENODATA:
                    return False
            else:
                return False
    except (OSError, AttributeError, TypeError, ValueError):
        return False
    return True


def _systemd_dir81(path):
    if not sys.platform.startswith("linux") or path != _CREDENTIAL81:
        return False
    try:
        if path.resolve(strict=True) != path or not path.is_mount() or not (os.statvfs(path).f_flag & os.ST_RDONLY):
            return False
        for parent in (path.parent, path.parent.parent):
            info = parent.lstat()
            if (not stat.S_ISDIR(info.st_mode) or (info.st_uid, info.st_gid) != (0, 0)
                    or info.st_mode & 0o022):
                return False
        info = path.lstat()
        fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            s = os.fstat(fd)
            return (os.path.samestat(info, s) and stat.S_ISDIR(s.st_mode) and stat.S_IMODE(s.st_mode) == 0o550
                    and (s.st_uid, s.st_gid) == (0, 0) and os.fstatvfs(fd).f_flag & os.ST_RDONLY
                    and _exact_acl81(fd, 5, directory=True))
        finally:
            os.close(fd)
    except (OSError, AttributeError, RuntimeError, ValueError):
        return False


def _systemd_file81(path, info, opened=None):
    if (path.parent != _CREDENTIAL81 or path.name not in BASE | EXTRA or not stat.S_ISREG(info.st_mode)
            or stat.S_IMODE(info.st_mode) != 0o440 or not _systemd_dir81(path.parent)):
        return False
    fd = None
    try:
        if opened is None:
            fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        target = opened if opened is not None else fd
        s = os.fstat(target)
        return (os.path.samestat(info, s) and stat.S_ISREG(s.st_mode) and stat.S_IMODE(s.st_mode) == 0o440
                and (s.st_uid, s.st_gid, s.st_nlink) == (0, 0, 1) and _exact_acl81(target, 4))
    except (OSError, AttributeError, ValueError):
        return False
    finally:
        if fd is not None:
            os.close(fd)
