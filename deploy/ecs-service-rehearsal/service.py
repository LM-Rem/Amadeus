"""Launch only the adjacent frozen mock host. No address, provider or DB arguments."""
import os
from pathlib import Path
import sys

PORT = 18767


def main():
    if os.geteuid() == 0 or len(sys.argv) != 1:
        raise SystemExit("nonroot systemd service with no arguments required")
    root = Path(__file__).resolve().parent / "frozen"
    credentials = Path(os.environ["CREDENTIALS_DIRECTORY"])
    state = Path(os.environ["STATE_DIRECTORY"])
    if not credentials.is_absolute() or not state.is_absolute() or not state.is_dir():
        raise SystemExit("missing isolated systemd directories")
    password = (credentials / "password").read_bytes()
    if len(password) != 65 or password[-1:] != b"\n" or any(c not in b"0123456789abcdef" for c in password[:-1]):
        raise SystemExit("invalid synthetic credential")
    # The host requires its existing in-process password input; no argv, shell or log.
    os.environ["AMADEUS_HOST_PASSWORD"] = password[:-1].decode("ascii")
    sys.path.insert(0, str(root))
    from amadeus import web_host_candidate as host
    if not sys.platform.startswith("linux"):
        raise SystemExit("this transport profile is Linux only")
    # The frozen cross-platform server forbids reuse for Windows semantics.
    # Linux SO_REUSEADDR permits an immediate restart after TIME_WAIT, not
    # a second live TCP listener. Never enable SO_REUSEPORT.
    host._HostServer.allow_reuse_address = True
    host.main(["--db", str(state / "rehearsal.sqlite3"), "--cert", str(credentials / "cert.pem"),
          "--key", str(credentials / "key.pem"), "--port", str(PORT)])


if __name__ == "__main__":
    main()
