"""Read-only detection of an empty failed-restore target."""
from contextlib import closing
from pathlib import Path
import sqlite3

from .core import Store


def _schema(db):
    return tuple(db.execute("SELECT type,name,tbl_name,sql FROM sqlite_schema ORDER BY type,name"))


def recovery_state(path):
    """Return missing/empty only for a same-path witness and a known blank main."""
    path = Path(path)
    try:
        if not Path(str(path) + ".recovery.sqlite3").is_file():
            return "normal"
        if path.is_symlink():
            return "unrecognized"
        if not path.exists():
            return "missing"
        with closing(sqlite3.connect(path.absolute().as_uri()+"?mode=ro", uri=True, timeout=0)) as db:
            db.execute("PRAGMA query_only=ON")
            db.execute("PRAGMA trusted_schema=OFF")
            actual = _schema(db)
            if not actual:
                return "unrecognized"
            if any(name == "backup_anchor" for _, name, _, _ in actual):
                return "normal"
            with closing(Store(":memory:").db) as blank:
                expected = _schema(blank)
                # An unsuccessful pre-index restore can leave an empty preview.7
                # schema. Accept exactly that schema, never arbitrary subsets.
                added = {"by_control_candidates","by_provider_card","note_labels","by_label",
                         "label_insert","label_update","label_delete"}
                indexed = tuple(row for row in expected if row[2] != "pocket_cache")
                previous = tuple(row for row in indexed if row[1] not in added)
                if actual not in (expected, indexed, previous):
                    return "unrecognized"
            for kind, name, _, _ in actual:
                if kind == "table":
                    identifier = name.replace('"', '""')
                    if db.execute(f'SELECT 1 FROM main."{identifier}" LIMIT 1').fetchone():
                        return "populated"
            if db.execute("PRAGMA quick_check(1)").fetchone() != ("ok",):
                return "unrecognized"
            return "empty"
    except (OSError, ValueError, sqlite3.Error):
        return "unrecognized"
