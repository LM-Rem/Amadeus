"""Read-only, provider-scoped management views built from the source database."""
from dataclasses import dataclass
from datetime import datetime

from .episodes import ACK, LINK_ACK, parse, Note, Relation, catalog, entries
from .extraction import ZONE
from .timeline import Episode

PAGE = 40


@dataclass(frozen=True)
class Trail:
    summary: str
    action: str
    key: str
    changed: bool = False


@dataclass(frozen=True)
class Row:
    title: str
    text: str
    action: str
    value: object
    seq: int
    sources: tuple = ()
    turn_id: str | None = None
    favorite: bool = False
    trails: tuple[Trail, ...] = ()


def source_text(store, scope, turn_id):
    # A deleted turn's numeric sequence can be reused. Resolve by stable ID.
    row = store.db.execute("""
        SELECT t.seq, et.recorded, t.question, t.answer, t.status,
               EXISTS(SELECT 1 FROM pictures p WHERE p.turn=t.id)
        FROM turns t LEFT JOIN episode_time et ON et.turn=t.id
        WHERE t.provider=? AND t.id=? AND t.status='done'""", (scope, turn_id)).fetchone()
    if not row:
        raise ValueError("原文已删除或不属于当前模式，请刷新。")
    e = Episode(*row)
    return f"对话 #{e.seq}   ·   {e.when()}\n\n你\n{e.question}\n\nAmadeus\n{e.answer}"


@dataclass(frozen=True)
class Page:
    section: str
    query: str
    before: int | None
    rows: tuple[Row, ...]
    older: int | None
    scope: str
    persona: str
    archived: bool
    usage: tuple
    revision_count: int
    turn_count: int
    card_counts: tuple
    cache_status: str = ''
    history_status: str = ''


def conversations(store, scope, query, before, favorites=False):
    if query:
        yield from store.timeline.find(scope,query,before,PAGE+1,favorites=favorites)
        return
    source = "favorites f CROSS JOIN turns t ON f.turn=t.id AND t.status='done'" if favorites else "turns t"
    rows = store.db.execute(f"""
        SELECT t.seq, et.recorded, t.question, t.answer, t.status,
               EXISTS(SELECT 1 FROM pictures p WHERE p.turn=t.id)
        FROM {source} LEFT JOIN episode_time et ON et.turn=t.id
        WHERE t.provider=? AND t.seq<? ORDER BY t.seq DESC LIMIT ?""",
        (scope, before or 2**63-1, PAGE+1))
    for row in rows:
        yield Episode(*row)


def on_day(store, scope, query, before):
    try:
        day = datetime.strptime(query, "%Y-%m-%d").replace(tzinfo=ZONE)
        if day.date().isoformat() != query or day.year < 1970:
            raise ValueError
    except ValueError:
        raise ValueError("请按 YYYY-MM-DD 输入有效日期，例如 2026-12-31。") from None
    start = int(day.timestamp())
    rows = store.db.execute("""
        SELECT t.seq,et.recorded,t.question,t.answer,t.status,
               EXISTS(SELECT 1 FROM pictures p WHERE p.turn=t.id)
        FROM episode_time et CROSS JOIN turns t ON t.id=et.turn
        WHERE et.recorded>=? AND et.recorded<? AND t.provider=? AND t.status='done'
          AND t.seq<? ORDER BY t.seq DESC LIMIT ?""",
        (start, start+86400, scope, before or 2**63-1, PAGE+1))
    return [Episode(*row) for row in rows]


def revision_trails(store, scope, ids):
    if not ids:
        return {}
    marks = ",".join("?" for _ in ids)
    rows = store.db.execute(f"""
        SELECT e.turn,f.name,f.revision,x.source,latest.revision,latest.value
        FROM evidence e JOIN facts f ON f.revision=e.revision
        LEFT JOIN extraction x ON x.revision=f.revision
        JOIN facts latest ON latest.revision=(
            SELECT max(n.revision) FROM facts n WHERE n.scope=f.scope AND n.name=f.name)
        WHERE f.scope=? AND e.turn IN ({marks}) ORDER BY f.revision""", (scope,*ids))
    hidden = store.memory.hidden(scope)
    result = {}
    for uid, key, rev, source, latest, value in rows:
        role = "提取来源" if uid == source else "关联修订"
        pause = " · 已暂停" if key in hidden else ""
        label = f"{key} · {role} #{rev}{pause}"
        if rev != latest:
            label += f" → 最新修订 #{latest}  {value}"
        result.setdefault(uid, []).append(Trail(label, "detail", key, rev != latest))
    return result


def experience_trails(db, scope, episodes):
    notes, labels = {}, set()
    for e in episodes:
        if e.status != "done" or e.picture or e.stamp is None:
            continue
        if e.answer not in (*ACK.values(), *LINK_ACK.values()):
            continue
        try:
            note = parse(e.question)
        except ValueError:
            continue
        if isinstance(note, Note) and e.answer in ACK.values():
            notes[e.seq] = (note.label,)
        elif isinstance(note, Relation) and e.answer in LINK_ACK.values():
            notes[e.seq] = (note.left,note.right)
        else:
            continue
        labels.update(notes[e.seq])
    if not labels:
        return {}
    # One query per visible page, including later corrections outside the page.
    marks = ",".join("?" for _ in labels)
    rows = db.execute(f"""
        SELECT t.label,min(CASE WHEN t.original THEN t.seq END),
               max(t.seq),max(CASE WHEN NOT t.original THEN t.seq END)
        FROM note_candidates t CROSS JOIN episode_time et ON et.turn=t.id
        WHERE t.provider=? AND t.status='done' AND t.answer IN (?,?,?)
          AND t.label IN ({marks})
          AND NOT EXISTS (SELECT 1 FROM pictures p WHERE p.turn=t.id)
        GROUP BY label""", (scope,*ACK.values(),*labels))
    spans = {key:(first,last,correction) for key,first,last,correction in rows if first}
    result = {}
    for seq, keys in notes.items():
        if any(key not in spans or spans[key][0] > seq for key in keys):
            result[seq] = [Trail("缺少此前原始经历，不能据此还原更正或关联。", "", "")]
            continue
        for key in keys:
            _, last, correction = spans[key]
            label = f"经历「{key}」 · 最新记录 #{last}"
            if correction and correction > seq:
                label += f" · 后续更正 #{correction}"
            result.setdefault(seq, []).append(Trail(label,"experiences",key,last > seq))
    return result


def history_rows(store, scope, query, before, section):
    episodes = (on_day(store, scope, query, before) if section=="day" else
                list(conversations(store, scope, query, before, section=="favorites")))
    if not episodes:
        return
    marks = ",".join("?" for _ in episodes)
    metadata = {seq: (uid, bool(saved)) for seq, uid, saved in store.db.execute(f"""
        SELECT t.seq,t.id,f.turn IS NOT NULL FROM turns t LEFT JOIN favorites f ON f.turn=t.id
        WHERE t.provider=? AND t.status='done' AND t.seq IN ({marks})""",
        (scope, *(e.seq for e in episodes)))} if scope != "pocket" else {}
    facts = revision_trails(store, scope, [uid for uid, _ in metadata.values()])
    notes = experience_trails(store.db, scope, episodes) if metadata else {}
    for e in episodes:
        uid, saved = metadata.get(e.seq, (None, False))
        trails = (*facts.get(uid, ()), *notes.get(e.seq, ()))
        flag = "有更新 · " if any(t.changed for t in trails) else ""
        star = "★ " if saved else ""
        yield Row(f"{star}{flag}{e.when()}   {e.question[:30]}",
                  f"#{e.seq}   ·   {e.when()}   ·   {e.status}\n\n你\n{e.question}\n\nAmadeus\n{e.answer}",
                  "episode", e, e.seq, turn_id=uid, favorite=saved, trails=trails)


def revisions(store, scope, query, before):
    hidden = store.memory.hidden(scope)
    rows = store.db.execute("""
        SELECT f.revision,f.name,f.value,f.recorded,t.seq,t.question,x.due,t.id,
            (SELECT n.recorded FROM facts n WHERE n.scope=f.scope AND n.name=f.name
             AND n.revision>f.revision ORDER BY n.revision LIMIT 1)
        FROM facts f LEFT JOIN extraction x ON x.revision=f.revision
        LEFT JOIN turns t ON t.id=x.source AND t.provider=f.scope AND t.status='done'
        WHERE f.scope=? AND f.revision<? AND
          (instr(episode_normal(f.name),episode_normal(?)) OR instr(episode_normal(f.value),episode_normal(?)))
        ORDER BY f.revision DESC LIMIT ?""", (scope,before or 2**63-1,query,query,PAGE+1))

    def stamp(at):
        return datetime.fromtimestamp(at,ZONE).strftime("%Y-%m-%d %H:%M")

    for rev, key, value, at, seq, question, due, turn_id, until in rows:
        state = "历史" if until is not None else "当前"
        if key in hidden:
            state += " · 已暂停"
        period = stamp(at)+" 至 "+(stamp(until) if until is not None else "现在")
        source = f"对话 #{seq}\n{question}" if seq else store.memory.source(scope,rev)
        detail = f"{state}   ·   修订 #{rev}\n{period}（北京时间）\n\n{key}\n{value}"
        if due:
            detail += "\n计划日期  " + due
        links = (("核对原文", turn_id),) if turn_id else ()
        yield Row(f"{state}   {key}   ·   #{rev}",detail+"\n\n来源\n"+source,"detail",key,rev,links)


def graph(db, scope, query, before):
    edges = db.execute("""
        SELECT t.seq,t.question,et.recorded FROM note_candidates t CROSS JOIN episode_time et ON et.turn=t.id
        WHERE t.provider=? AND t.label IS NULL AND t.answer IN (?,?,?) AND t.seq<?
          AND NOT EXISTS(SELECT 1 FROM pictures WHERE turn=t.id) ORDER BY t.seq DESC""",
        (scope,*LINK_ACK.values(),before or 2**63-1))
    for seq, question, at in edges:
        try:
            link = parse(question)
        except ValueError:
            continue
        if not isinstance(link,Relation) or query.casefold() not in question.casefold():
            continue
        if not all(entries(db,scope,label,seq,limit=1,base=True) for label in (link.left,link.right)):
            continue
        when = datetime.fromtimestamp(at,ZONE).strftime("%Y-%m-%d %H:%M")
        yield Row(f"{link.left}  ↔  {link.right}",
                  f"用户明确关联   ·   #{seq}\n{when}（北京时间）\n\n{question}",
                  "edge",(link.left,link.right),seq)


def experiential_directory(store, scope, query, before):
    for item in catalog(store.db,scope,query,before,limit=PAGE+1):
        when = datetime.fromtimestamp(item.recorded,ZONE).strftime("%Y-%m-%d %H:%M")
        detail = (f"经历「{item.label}」\n\n"
                  f"最早保留的原始经历 #{item.first_seq} · 最新保留记录 #{item.latest_seq}\n"
                  f"最新记录时间 {when}（北京时间）\n"
                  f"从这条原始记录起，现保留 {item.records} 条经历或更正。\n\n"
                  "点击「打开经历时间线」核对原文和更正。标签相同并不证明是同一事件。")
        links = [("最早原文", item.first_id)]
        if item.latest_seq != item.first_seq:
            links.append(("最新原文", item.latest_id))
        yield Row(f"{item.label}   ·   #{item.latest_seq}",detail,"experience",item.label,item.latest_seq,tuple(links))


def page(store, scope, persona, section="timeline", query="", before=None):
    from itertools import islice
    query = query.strip()
    if len(query)>64 or (before is not None and (type(before) is not int or before<1)):
        raise ValueError("搜索词最多 64 字，请核对分页位置。")
    if section == "pocket":
        scope = "pocket"
    if section in ("timeline","pocket","favorites","day"):
        items = history_rows(store,scope,query,before,section)
    elif section == "facts":
        items = revisions(store,scope,query,before)
    elif section == "graph":
        items = graph(store.db,scope,query,before)
    elif section == "episodes":
        items = experiential_directory(store,scope,query,before)
    elif section == "system":
        items = ()
    else:
        raise ValueError("未知管理页面。")
    chunk = tuple(islice(items,PAGE+1))
    counts = tuple(store.db.execute("SELECT card,count(*) FROM turns WHERE provider=? GROUP BY card ORDER BY card",(scope,)))
    total, = store.db.execute("SELECT count(*) FROM facts WHERE scope=?",(scope,)).fetchone()
    from .phone_memory import cache_summary, history_summary
    return Page(section,query,before,chunk[:PAGE],chunk[PAGE-1].seq if len(chunk)>PAGE else None,
                scope,persona,store.archive.active,store.usage(),total,sum(n for _,n in counts),counts,
                cache_summary(store.db,scope) if section=='system' else '',
                history_summary(store.db) if section=='system' else '')
