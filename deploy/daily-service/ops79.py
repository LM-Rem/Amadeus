"""Reuse pinned ECS60 slot and stopped-state operations, in an independent AMF1 process/namespace."""
import json
import os
from pathlib import Path
import sqlite3
import sys
import zipfile

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
import ops60 as ops
from tools import daily_bundle79

ops.APP=Path("/opt/amadeus-daily79")
ops.STATE=Path("/var/lib/amadeus-daily79")
ops.BACKUPS=Path("/root/amadeus-daily79-backups")
ops.ANCHORS=Path("/etc/amadeus-daily79-anchors")
ops.EMPTY_FLOOR={"format":"amadeus-daily79-initial-floor"}
ops.bundle=daily_bundle79
ops.gate.MAIN_TYPES={0x414D4631:{"cloud"}}


if __name__=="__main__":
    try: ops.main()
    except (OSError,ValueError,KeyError,TypeError,sqlite3.Error,zipfile.BadZipFile):
        sys.exit("Daily79 maintenance refused; no live restore.")
