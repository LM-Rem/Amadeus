"""Reviewed source-slot bootstrap; installability only, no automatic deployment."""
import os
from pathlib import Path
import sqlite3
import stat
import sys

root = Path("/opt/amadeus-provider73/reviewed")
if not sys.flags.isolated or not sys.flags.no_site or os.geteuid() == 0 or root.resolve(strict=True) != root:
    sys.exit("Approved non-root source slot required.")
for folder in (root, root.parent, root.parent.parent):
    info = folder.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != 0 or info.st_mode & 0o022:
        sys.exit("Approved source slot ownership required.")
sys.path.insert(0, str(root))
from amadeus.web_provider_service import main
try:
    main()
except (OSError, ValueError, RuntimeError, TypeError, KeyError, sqlite3.Error):
    sys.exit("Provider73 startup refused; inspect local prepared inputs.")
