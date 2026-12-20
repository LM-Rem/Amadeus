"""Manual, offline Pocket history import. Imported turns are browse-only."""
from dataclasses import dataclass
from hashlib import sha256
import json
import stat
from pathlib import Path

FORMAT = "amadeus-pocket-history-v1"
SCOPE = "pocket"
LIMIT = 768 * 1024
TABLE = """
CREATE TABLE IF NOT EXISTS pocket_receipts(
 identity TEXT PRIMARY KEY, digest TEXT NOT NULL, removed INTEGER NOT NULL CHECK(removed IN (0,1)));
"""


@dataclass(frozen=True)
class Turn:
    at: int
    q: str
    a: str


@dataclass(frozen=True)
class Entry:
    turn: Turn
    state: str


@dataclass(frozen=True)
class Plan:
    entries: tuple[Entry, ...]

    @property
    def additions(self):
        return sum(e.state == "new" for e in self.entries)


def unique(pairs):
    result = {}
    for key, val in pairs:
        if key in result:
            raise ValueError("交接文件含重复字段。")
        result[key] = val
    return result


def parse(data):
    if not 1 <= len(data) <= LIMIT:
        raise ValueError("交接文件须不超过 768 KiB。")
    try:
        payload = json.loads(data.decode("utf-8"), object_pairs_hook=unique)
    except (UnicodeError, json.JSONDecodeError, RecursionError) as exc:
        raise ValueError("无法读取 UTF-8 手机交接文件。") from exc
    if not isinstance(payload, dict) or set(payload) != {"format","turns"} or payload["format"] != FORMAT:
        raise ValueError("不是 Pocket 官方导出格式。")
    source = payload["turns"]
    if not isinstance(source, list) or not 1 <= len(source) <= 30:
        raise ValueError("一次只核对 1–30 轮 Pocket 普通对话。")
    result = []
    for row in source:
        if not isinstance(row, dict) or set(row) != {"at","question","answer"}:
            raise ValueError("手机历史记录字段不匹配。")
        at, q, a = (row[k] for k in ("at","question","answer"))
        if type(at) is not int or not 946684800000 <= at < 4102444800000:
            raise ValueError("手机时间戳超出 2000–2099 年，请核对原设备时间。")
        for value, maximum in ((q, 12000), (a, 12000)):
            if (not isinstance(value, str) or not value.strip() or len(value) > maximum
                    or any(not c.isprintable() and c not in "\t\r\n" for c in value)):
                raise ValueError("手机记录为空、过长或含无效字符。")
        result.append(Turn(at, q, a))
    return tuple(sorted(result, key=lambda r:r.at))


def local_path(path):
    p = Path(path)
    if not p.is_absolute() or p.suffix.lower() != ".json" or str(p).startswith(chr(92)*2):
        raise ValueError("请选择复制到本机磁盘的 Pocket JSON 文件。")
    if p.drive.endswith(":"):
        import ctypes
        if ctypes.windll.kernel32.GetDriveTypeW(p.anchor) != 3:
            raise ValueError("请先把文件复制到本机固定磁盘。")
    return p


def read(path):
    p = local_path(path)
    for part in (*reversed(p.parents),p):
        info = part.lstat()
        if stat.S_ISLNK(info.st_mode) or (getattr(info,"st_file_attributes",0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
            raise ValueError("不能从链接、重解析点或云占位文件导入，请复制到普通本机目录。")
    p = local_path(p.resolve(strict=True))
    if not p.is_file():
        raise ValueError("未选中普通 JSON 文件。")
    with p.open("rb") as source:
        return parse(source.read(LIMIT + 1))

def key(*fields):
    return sha256(json.dumps(fields, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()


def prepare(store, turns, *, private=False):
    if private:
        raise ValueError("私密模式不可看或合并手机记录。")
    variants = {}
    for t in turns:
        variants.setdefault(key(t.at, t.q), set()).add(key(t.at, t.q, t.a))
    entries, in_batch = [], set()
    for turn in turns:
        ident, digest = key(turn.at, turn.q), key(turn.at, turn.q, turn.a)
        row = store.db.execute("SELECT digest,removed FROM pocket_receipts WHERE identity=?", (ident,)).fetchone()
        if row:
            state = "removed" if row[1] else "duplicate" if row[0] == digest else "conflict"
        elif len(variants[ident]) != 1:
            state = "conflict"
        elif ident in in_batch:
            state = "duplicate"
        else:
            state = "new"
        in_batch.add(ident)
        entries.append(Entry(turn, state))
    return Plan(tuple(entries))


def apply(store, plan, *, private=False):
    if private:
        raise ValueError("私密模式不可合并。")
    if not isinstance(plan, Plan):
        raise ValueError("请先预览文件。")
    if not plan.additions:
        return 0
    if not store.archive.active:
        raise ValueError("请先在「版本与恢复」导出同机加密快照，确认可恢复后再合并。")
    with store.db:
        store.db.execute("BEGIN IMMEDIATE")
        if prepare(store, tuple(e.turn for e in plan.entries)) != plan:
            raise ValueError("电脑记录已有变化，请重新预览，不覆盖任何记录。")
        for entry in plan.entries:
            if entry.state != "new":
                continue
            t = entry.turn
            ident, digest = key(t.at, t.q), key(t.at, t.q, t.a)
            item = "pocket-" + ident
            store.db.execute("INSERT INTO pocket_receipts VALUES (?,?,0)", (ident,digest))
            store.db.execute("""INSERT INTO turns(id,provider,question,answer,status,card,lang)
                                 VALUES(?,?,?,?,'done','pocket-import','zh')""", (item,SCOPE,t.q,t.a))
            store.db.execute("INSERT INTO episode_time VALUES (?,?)", (item,t.at//1000))
    return plan.additions


def erase(store, plan, *, private=False):
    if private or plan.scope != SCOPE:
        raise ValueError("不能删除其它模式的记录。")
    with store.db:
        store.db.execute("BEGIN IMMEDIATE")
        if store.timeline.preview(SCOPE, plan.seq) != plan:
            raise ValueError("记录已变化，请再次预览。")
        if len(plan.ids) != 1 or not plan.ids[0].startswith("pocket-"):
            raise ValueError("无法核实手机来源。")
        item = plan.ids[0]
        n = store.db.execute("UPDATE pocket_receipts SET removed=1,digest='' WHERE identity=? AND removed=0",
                             (item[7:],)).rowcount
        if n != 1:
            raise ValueError("手机来源已变化。")
        store.db.execute("UPDATE pocket_cache SET state='pending',checked=0 WHERE scope='pocket'")
        store.db.execute("DELETE FROM turns WHERE id=? AND provider=?", (item,SCOPE))

