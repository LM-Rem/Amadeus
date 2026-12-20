"""Opt-in same-account snapshots and an independent, transactional change log."""
from contextlib import closing
from hashlib import sha256
import json
import os
from pathlib import Path
import re
from uuid import uuid4

from .protection import transform

# Column order is part of archive v1. Key columns always come first.
TABLES = {
    "turns": "seq,id,provider,question,answer,status,card,lang",
    "episode_time": "turn,recorded",
    "favorites": "turn",
    "pictures": "turn,png",
    "quote_links": "child,parent",
    "ledger": "id,period,amount,pending",
    "facts": "revision,scope,name,value,recorded",
    "preferences": "scope,auto",
    "pocket_cache": "identity,scope,state,checked",
    "pins": "revision",
    "muted": "revision",
    "extraction": "revision,source,due",
    "evidence": "turn,revision",
    "impulses": "turn,recorded,kind",
    "pocket_receipts": "identity,digest,removed",
}
MAGIC = b"AMADEUS-WIN-1\n"
LIMIT = 4 * 1024 * 1024


class ArchiveError(ValueError):
    pass


def encode(obj):
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def rows(db, table):
    return db.execute(f"SELECT {TABLES[table]} FROM main.{table} ORDER BY 1,2"
                      if "," in TABLES[table] else f"SELECT {TABLES[table]} FROM main.{table} ORDER BY 1")


def sequence(db):
    return db.execute("SELECT coalesce(max(seq),0) FROM sqlite_sequence WHERE name='facts'").fetchone()[0]


def save_sequence(db, value):
    db.execute("DELETE FROM sqlite_sequence WHERE name='facts'")
    db.execute("INSERT INTO sqlite_sequence(name,seq) VALUES('facts',?)", (value,))


def record(db, table, op, values):
    if table not in TABLES or op not in ("INSERT", "UPDATE", "DELETE"):
        raise ArchiveError("未知记录类型。")
    columns = TABLES[table].split(",")
    keys = 2 if table == "evidence" else 1
    where = " AND ".join(f"{c}=?" for c in columns[:keys])
    if op == "DELETE":
        sql = f"DELETE FROM {table} WHERE {where}"
    elif op == "UPDATE":
        assignments = ",".join(f"{c}=?" for c in columns[keys:])
        sql = f"UPDATE {table} SET {assignments} WHERE {where}"
        values = values[keys:] + values[:keys]
    else:
        # Preferences are written with INSERT OR REPLACE by the live store.
        mode = "OR REPLACE" if table == "preferences" else ""
        marks = ",".join("?" for _ in columns)
        sql = f"INSERT {mode} INTO {table}({TABLES[table]}) VALUES({marks})"
    if db.execute(sql, values).rowcount != 1:
        raise ArchiveError("增量引用了不存在的记录。")


def digest(db):
    result = sha256()
    for name in TABLES:
        result.update(name.encode())
        for row in rows(db, name):
            result.update(encode(row) + b"\n")
    result.update(encode(sequence(db)))
    return result.digest()


def write_file(db, path, token):
    checksum = sha256()
    with path.open("xb") as out:
        def write(data):
            checksum.update(data)
            out.write(data)
        def block(data):
            encrypted = transform(bytes(data))
            if len(encrypted) > LIMIT:
                raise ArchiveError("单条记录超过归档限制。")
            write(len(encrypted).to_bytes(4, "big") + encrypted)
        write(MAGIC)
        batch = bytearray(encode([token, sequence(db)]) + b"\n")
        for name in TABLES:
            for row in rows(db, name):
                batch.extend(encode([name, row]) + b"\n")
                if len(batch) >= 256 * 1024:
                    block(batch)
                    batch.clear()
        if batch:
            block(batch)
        out.flush()
        os.fsync(out.fileno())
    return checksum.hexdigest()


def read_file(db, path, token, expected):
    checksum = sha256()
    high = None
    with path.open("rb") as src:
        def read(n):
            data = src.read(n)
            checksum.update(data)
            return data
        if read(len(MAGIC)) != MAGIC:
            raise ArchiveError("归档版本不匹配。")
        while prefix := read(4):
            n = int.from_bytes(prefix, "big")
            if len(prefix) != 4 or not 0 < n <= LIMIT:
                raise ArchiveError("归档分块异常。")
            chunk = read(n)
            if len(chunk) != n:
                raise ArchiveError("归档截断。")
            for line in transform(chunk, decrypt=True).split(b"\n")[:-1]:
                name, values = json.loads(line)
                if high is None:
                    if name != token:
                        raise ArchiveError("归档与撤销记录不匹配。")
                    high = values
                else:
                    record(db, name, "INSERT", values)
    if high is None or checksum.hexdigest() != expected:
        raise ArchiveError("快照校验未通过。")
    save_sequence(db, high)


class Archive:
    def __init__(self, db, path, recover=False):
        self.db = db
        self.root = Path(str(path) + ".backups")
        self.witness = Path(str(path) + ".recovery.sqlite3")
        journal = self.root / "changes.sqlite3"
        self.active = False
        if str(path) == ":memory:":
            return
        linked = db.execute("SELECT 1 FROM sqlite_master WHERE name='backup_anchor'").fetchone()
        if not linked and not journal.exists() and not self.witness.exists() and not recover:
            return
        if not journal.is_file() or not self.witness.is_file():
            raise ArchiveError("增量记录或独立恢复凭据缺失，不能核实撤销状态。")
        self.attach()
        if (not linked and not db.execute("SELECT 1 FROM archive_head").fetchone() and not recover
                and not db.execute("SELECT 1 FROM recovery_head").fetchone()):
            return
        if recover:
            if linked or any(db.execute(f"SELECT 1 FROM {name} LIMIT 1").fetchone() for name in TABLES):
                raise ArchiveError("仅允许恢复到空白数据库，未覆盖现有记录。")
            self.restore()
        if not db.execute("SELECT 1 FROM sqlite_master WHERE name='backup_anchor'").fetchone():
            raise ArchiveError("检测到独立备份，请先使用 --restore 恢复。")
        self.check()
        self.install()

    def attach(self):
        if self.db.execute("PRAGMA main.journal_mode").fetchone()[0] != "delete":
            raise ArchiveError("备份需要本地磁盘和 DELETE 日志模式。")
        self.root.mkdir(parents=True, exist_ok=True)
        self.db.execute("ATTACH DATABASE ? AS vault", (str(self.root / "changes.sqlite3"),))
        self.db.execute("ATTACH DATABASE ? AS witness", (str(self.witness),))
        if any(self.db.execute(f"PRAGMA {schema}.journal_mode").fetchone()[0] != "delete"
               for schema in ("vault", "witness")):
            raise ArchiveError("增量库日志模式不兼容。")
        self.db.executescript("""
            PRAGMA vault.secure_delete=ON;
            CREATE TABLE IF NOT EXISTS vault.archive_head(
                id INTEGER PRIMARY KEY CHECK(id=1), token TEXT, checksum TEXT, position INTEGER);
            CREATE TABLE IF NOT EXISTS vault.archive_delta(
                position INTEGER PRIMARY KEY, payload BLOB NOT NULL);
            CREATE TABLE IF NOT EXISTS witness.recovery_head(
                id INTEGER PRIMARY KEY CHECK(id=1), token TEXT, position INTEGER, proof BLOB);
        """)

    def head(self):
        row = self.db.execute("SELECT token,checksum,position FROM vault.archive_head").fetchone()
        if not row or not re.fullmatch("[a-f0-9]{32}", row[0]):
            raise ArchiveError("缺少有效的独立备份记录。")
        witness = self.db.execute("SELECT token,position,proof FROM witness.recovery_head").fetchone()
        if not witness or witness[:2] != (row[0], row[2]):
            raise ArchiveError("备份落后于独立撤销记录，不能恢复。")
        if transform(witness[2], decrypt=True) != encode(row[:2]):
            raise ArchiveError("独立恢复凭据不匹配。")
        return row

    def check(self):
        token, checksum, end = self.head()
        if self.db.execute("SELECT token,position FROM main.backup_anchor").fetchone() != (token,end):
            raise ArchiveError("本机库与增量记录代次不一致，拒绝使用旧副本。")
        if self.db.execute("SELECT coalesce(max(position),0) FROM vault.archive_delta").fetchone()[0] != end:
            raise ArchiveError("增量记录尾部缺失。")

    def install(self):
        db = self.db
        def seal(*args):
            return transform(encode(args))
        db.create_function("archive_seal", -1, seal)
        for table, names in TABLES.items():
            for op in ("INSERT", "UPDATE", "DELETE"):
                columns = names.split(",")
                if op == "DELETE":
                    columns = columns[:2 if table == "evidence" else 1]
                values = ",".join(("OLD." if op == "DELETE" else "NEW.") + c for c in columns)
                db.execute(f"""CREATE TEMP TRIGGER watch_{table}_{op} AFTER {op} ON main.{table}
                BEGIN
                    UPDATE backup_anchor SET position=position+1;
                    UPDATE archive_head SET position=position+1;
                    UPDATE recovery_head SET position=position+1;
                    INSERT INTO archive_delta SELECT position,
                      archive_seal(token,position,'{table}','{op}',{values}) FROM archive_head;
                END""")
        self.active = True

    def export(self):
        db = self.db
        if not any(row[1] == "vault" for row in db.execute("PRAGMA database_list")):
            self.attach()
        token = uuid4().hex
        path = self.root / (token + ".ama")
        with db:
            db.execute("BEGIN IMMEDIATE")
            if self.active:
                self.check()
            checksum = write_file(db, path, token)
            db.execute("CREATE TABLE IF NOT EXISTS main.backup_anchor(token TEXT,position INTEGER)")
            db.execute("DELETE FROM main.backup_anchor")
            db.execute("INSERT INTO main.backup_anchor VALUES(?,0)", (token,))
            db.execute("DELETE FROM vault.archive_delta")
            db.execute("INSERT OR REPLACE INTO vault.archive_head VALUES(1,?,?,0)", (token,checksum))
            db.execute("INSERT OR REPLACE INTO witness.recovery_head VALUES(1,?,0,?)",
                       (token, transform(encode((token,checksum)))))
            self.verify()
        if not self.active:
            self.install()
        return path

    def replay(self, stage):
        token, checksum, end = self.head()
        # Cascades were captured as explicit changes. Replay each exactly once.
        stage.execute("PRAGMA foreign_keys=OFF")
        stage.execute("PRAGMA temp_store=MEMORY")
        with stage:
            read_file(stage, self.root / (token + ".ama"), token, checksum)
            count = 0
            for number, blob in self.db.execute("SELECT position,payload FROM vault.archive_delta ORDER BY position"):
                count += 1
                generation, pos, table, op, *values = json.loads(transform(blob, decrypt=True))
                if generation != token or pos != number or number != count:
                    raise ArchiveError("增量记录乱序或缺失。")
                record(stage, table, op, values)
            if count != end or stage.execute("PRAGMA foreign_key_check").fetchone():
                raise ArchiveError("撤销或来源记录不完整。")
        stage.execute("PRAGMA foreign_keys=ON")
        return token, end

    def verify(self):
        from .core import Store
        self.check()
        with closing(Store(":memory:").db) as stage:
            self.replay(stage)
            if digest(stage) != digest(self.db):
                raise ArchiveError("恢复演练与当前数据不一致。")
            return self.head()[2]

    def restore(self):
        from .core import Store
        with closing(Store(":memory:").db) as stage, self.db:
            self.db.execute("BEGIN IMMEDIATE")
            token, end = self.replay(stage)
            for name, columns in TABLES.items():
                marks = ",".join("?" for _ in columns.split(","))
                self.db.executemany(f"INSERT INTO main.{name}({columns}) VALUES({marks})", rows(stage,name))
            save_sequence(self.db, sequence(stage))
            if digest(stage) != digest(self.db):
                raise ArchiveError("恢复校验失败。")
            self.db.execute("CREATE TABLE main.backup_anchor(token TEXT,position INTEGER)")
            self.db.execute("INSERT INTO main.backup_anchor VALUES(?,?)", (token,end))
