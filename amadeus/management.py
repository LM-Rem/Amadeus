"""Read-only, provider-scoped management views built from the source database."""
from dataclasses import dataclass
from datetime import datetime

from .episodes import ACK, LINK_ACK, parse, Relation, catalog
from .extraction import ZONE
from .timeline import Episode

PAGE = 40


@dataclass(frozen=True)
class Row:
    title: str
    text: str
    action: str
    value: object
    seq: int
    sources: tuple = ()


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


def conversations(store, scope, query, before):
    if query:
        yield from store.timeline.find(scope,query,before,PAGE+1)
        return
    rows = store.db.execute("""
        SELECT t.seq, et.recorded, t.question, t.answer, t.status,
               EXISTS(SELECT 1 FROM pictures p WHERE p.turn=t.id)
        FROM turns t LEFT JOIN episode_time et ON et.turn=t.id
        WHERE t.provider=? AND t.seq<? ORDER BY t.seq DESC LIMIT ?""",
        (scope, before or 2**63-1, PAGE+1))
    for row in rows:
        yield Episode(*row)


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
    bases = dict(db.execute("""
        SELECT experience_tag(t.question,1),min(t.seq) FROM turns t JOIN episode_time et ON et.turn=t.id
        WHERE t.provider=? AND t.status='done' AND t.answer IN (?,?,?)
          AND NOT EXISTS(SELECT 1 FROM pictures WHERE turn=t.id)
        GROUP BY experience_tag(t.question,1)""",(scope,*ACK.values())))
    edges = db.execute("""
        SELECT t.seq,t.question,et.recorded FROM turns t JOIN episode_time et ON et.turn=t.id
        WHERE t.provider=? AND t.status='done' AND t.answer IN (?,?,?) AND t.seq<?
          AND NOT EXISTS(SELECT 1 FROM pictures WHERE turn=t.id) ORDER BY t.seq DESC""",
        (scope,*LINK_ACK.values(),before or 2**63-1))
    for seq, question, at in edges:
        try:
            link = parse(question)
        except ValueError:
            continue
        if not isinstance(link,Relation) or query.casefold() not in question.casefold():
            continue
        if any(bases.get(label,seq) >= seq for label in (link.left,link.right)):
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
    if section in ("timeline","pocket"):
        items = (Row(f"{e.when()}   {e.question[:30]}",
                     f"#{e.seq}   ·   {e.when()}   ·   {e.status}\n\n你\n{e.question}\n\nAmadeus\n{e.answer}",
                     "episode",e,e.seq) for e in conversations(store,scope,query,before))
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
    return Page(section,query,before,chunk[:PAGE],chunk[PAGE-1].seq if len(chunk)>PAGE else None,
                scope,persona,store.archive.active,store.usage(),total,sum(n for _,n in counts),counts)
