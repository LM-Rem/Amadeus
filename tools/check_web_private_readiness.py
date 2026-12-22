"""Offline material inventory for the *fixed* #31 synthetic HTTPS loopback ZIP.

No socket, runtime import, database open, extraction, trust-store change or
private-key read. No supplied artifact means no file search. Use -B when
running from checkout. A successful result is not permission to launch.
"""
import argparse
import json
import os
from pathlib import Path
import re
import ssl
import stat
import time

if __package__:
    from . import build_web_host_candidate as candidate
else:  # python -B tools/check_web_private_readiness.py
    import build_web_host_candidate as candidate


# Trusted release identity recorded in handoff #30, not a .sha256 from the archive.
RELEASE = "16459ab019ceee6ec77906dfab3c32eeffa742a7d6d90db02b06855b47acd714"
PREFIX = re.compile(r"amadeus-synthetic-[a-z0-9][a-z0-9-]{0,47}\Z")
NOT_VERIFIED = (
    "key_matches_leaf_and_trusted_tls_handshake", "login_and_password_separation",
    "port_available_and_filesystem_write_access", "physical_independent_host",
    "phone_access_and_trust", "pc_off_mobile_network_availability", "independent_restore",
)


class Refused(ValueError):
    pass


def require(value, code):
    if not value:
        raise Refused(code)


def local_path(value):
    raw = os.fspath(value)
    path = Path(raw)
    require(path.is_absolute() and not raw.startswith(("\\\\", "//")) and ".." not in path.parts,
            "absolute_local_path_required")
    if os.name == "nt":
        from ctypes import windll
        require(all(":" not in part and not part.endswith((" ", ".")) and not os.path.isreserved(part)
                    for part in path.parts[1:]), "absolute_local_path_required")
        require(windll.kernel32.GetDriveTypeW(path.anchor) in (2, 3, 6), "local_drive_required")
    candidate._parents(path)
    return path


def regular(path, limit):
    info = path.lstat()
    require(not candidate._redirects(info) and stat.S_ISREG(info.st_mode) and info.st_nlink == 1
            and 0 < info.st_size <= limit, "regular_bounded_file_required")
    return info


def fixed_release(value):
    path = local_path(value)
    require(path.suffix.lower() == ".zip", "candidate_zip_required")
    candidate.check(path, sha256=RELEASE)  # never extract
    return "recorded_zip_and_allowlist_match"


def fresh_dir(value):
    path = local_path(value)
    require(PREFIX.fullmatch(path.name), "named_synthetic_directory_required")
    info = path.lstat()
    require(not candidate._redirects(info) and stat.S_ISDIR(info.st_mode), "plain_directory_required")
    # Only look at the explicitly named synthetic directory, never open a database.
    with os.scandir(path) as children:
        require(next(children, None) is None, "synthetic_directory_not_empty")
    return "empty_synthetic_directory_for_new_candidate.sqlite3"


def test_leaf(value):
    path = local_path(value)
    before = regular(path, 64 * 1024)
    # If a key is accidentally passed here, never read beyond its header.
    with path.open("rb", buffering=0) as source:
        require(source.readline(40).rstrip(b"\r\n") == b"-----BEGIN CERTIFICATE-----", "single_public_leaf_required")
        while source.tell() < before.st_size:
            line = source.readline(1024).rstrip(b"\r\n")
            if line == b"-----END CERTIFICATE-----":
                break
            require(re.fullmatch(rb"[A-Za-z0-9+/=]+", line), "single_public_leaf_required")
        else:
            raise Refused("single_public_leaf_required")
        # Do not read beyond the public footer, even if another kind of PEM was appended.
        require(source.tell() == before.st_size, "single_public_leaf_required")
    # CPython/OpenSSL metadata decoder; unsupported Python fails closed. No private key or socket.
    decode = getattr(getattr(ssl, "_ssl", None), "_test_decode_cert", None)
    require(decode is not None, "certificate_metadata_decoder_unavailable")
    leaf = decode(os.fspath(path))
    require(tuple(leaf.get("subjectAltName", ())) == (("IP Address", "127.0.0.1"),),
            "loopback_only_ip_san_required")
    start = ssl.cert_time_to_seconds(leaf["notBefore"])
    end = ssl.cert_time_to_seconds(leaf["notAfter"])
    require(start <= time.time() < end and 0 < end - start <= 7 * 86400, "current_short_lived_leaf_required")
    after = regular(path, 64 * 1024)
    require((before.st_dev, before.st_ino, before.st_size, before.st_mtime_ns) ==
            (after.st_dev, after.st_ino, after.st_size, after.st_mtime_ns), "certificate_changed")
    return "current_test_leaf_loopback_only"


def key_metadata(value):
    regular(local_path(value), 64 * 1024)
    return "regular_file_metadata_only"


def inspect(*, bundle=None, synthetic_dir=None, cert=None, key=None, bind="127.0.0.1", port=8767):
    checks = {}
    blocked = []

    def collect(name, source, probe):
        if source is None:
            checks[name] = "not_supplied"
            blocked.append(name)
            return
        try:
            checks[name] = probe(source)
        except Refused as exc:
            checks[name] = str(exc)
        except (OSError, ValueError, KeyError, OverflowError):
            checks[name] = "missing_or_invalid_input"
        else:
            return
        blocked.append(name)

    def scope(_):
        require(bind == "127.0.0.1" and type(port) is int and 1024 <= port <= 65535,
                "exact_loopback_and_unprivileged_port_required")
        return "loopback_plan_only_not_probed"

    def credential(_):
        # Inspect only the designated host password; never read other services' secrets.
        value = os.environ.get("AMADEUS_HOST_PASSWORD")
        require(value is not None and 16 <= len(value) <= 256 and value.strip() and value.isprintable(),
                "separate_host_password_required")
        return "password_shape_only"

    collect("scope", True, scope)
    if bundle is not None and key is not None and Path(bundle) == Path(key):
        checks["bundle"] = "separate_files_required"
        blocked.append("bundle")
    else:
        collect("bundle", bundle, fixed_release)
    collect("data", synthetic_dir, fresh_dir)
    if cert is not None and key is not None and Path(cert) == Path(key):
        checks["certificate"] = checks["key"] = "separate_files_required"
        blocked.extend(("certificate", "key"))
    else:
        collect("certificate", cert, test_leaf)
        collect("key", key, key_metadata)
    collect("credential", True, credential)
    return {"profile": "host-preview-31-loopback-new-synthetic-db", "materials_ready": not blocked,
            "checks": checks, "not_verified": list(NOT_VERIFIED), "service_started": False}


class Parser(argparse.ArgumentParser):
    def error(self, message):
        self.exit(2, "invalid arguments; use --help (never pass passwords on the command line)\n")


def main(argv=None):
    parser = Parser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--bundle", help="absolute local path to the #31 candidate ZIP")
    parser.add_argument("--synthetic-dir", help="existing empty amadeus-synthetic-<id> directory; "
                        "planned new DB name is candidate.sqlite3 (existing databases never accepted)")
    parser.add_argument("--cert", help="one current public test leaf PEM; IP SAN 127.0.0.1 only, at most 7 days")
    parser.add_argument("--key", help="separate local candidate key path, checked by metadata only")
    parser.add_argument("--bind", default="127.0.0.1", help="planned literal scope; cannot enable LAN")
    parser.add_argument("--port", type=int, default=8767)
    report = inspect(**vars(parser.parse_args(argv)))
    print(json.dumps(report, ensure_ascii=True, sort_keys=True))
    return 0 if report["materials_ready"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
