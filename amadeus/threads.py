"""On-demand topic review from local user statements. No stored inferences."""
from dataclasses import dataclass
from datetime import timedelta
import re

from .extraction import day_at
from .self_view import ALLOWED
from .timeline import canonical

WINDOW = 500
CONTEXT_SECONDS = 15 * 60
CONTEXT_TURNS = 8
FINISHED = re.compile(r"(?:现在|终于|已经)?(?:全部|全都|都|整个项目)(?:搞定|完成|做完|弄好)了")
TIME = r"(?:今天|昨天|前天|刚才|刚|明天|这周|上周|最近|上午|下午|晚上|终于|已经|又|正在)"
TOPIC = r"[\w-]{2,24}"
PERSON = r"(?:和|跟)(?P<person>[\w-]{1,12}?)"
PLACE = r"在(?P<place>[\w-]{1,18}?)"
SETTING = tuple(re.compile(
    rf"(?P<day>昨天|前天|今天)?我(?P<when>昨天|前天|今天)?{prefix}(?:一起)?"
    rf"(?P<event>(?:开始做|完成了|做完了|提交了|取消了|放弃了){TOPIC})"
) for prefix in (PERSON + "(?:一起)?" + PLACE, PLACE + PERSON, PLACE, PERSON))
PLAN = re.compile(
    rf"(?:前两天|前几天|{TIME})*(?:我们|我)?"
    rf"(?:(?:刚|又)?(?:买了|拿到|收到了|找了|准备好了)[\w-]{{1,30}}[，,])?"
    rf"(?:我)?(?:打算|计划|准备|想)(?:做|搭|写|设计|制作|整理|练习|规划|布置|拍摄)(?:一个|一套|一首|一本|一篇|个|套)?(?P<topic>{TOPIC})"
)
PARTIAL = re.compile(
    rf"(?:[\w-]{{1,60}}[，,](?:不过|但是|但|可|只是)?)?"
    rf"(?P<part>{TOPIC}?)(?:还没|尚未|仍未)(?:有)?(?:搞定|完成|做完|弄好|修好|解决|接通|调通|定|定好|选好|想好|决定|确定)"
)
REPORT = re.compile(
    rf"(?P<revision>更正一下[，,：:]|我说错了[，,：:])?"
    rf"{TIME}*(?:我们|我)?{TIME}*"
    rf"(?:(?P<verb>还没完成|还没做完|准备做|打算做|计划做|开始做|开始了|完成了|做完了|提交了|取消了|放弃了|还在做|正在做|在做)"
    rf"(?P<object>{TOPIC})|(?:把)?(?P<subject>{TOPIC}?){TIME}*"
    r"(?P<state>还没完成|还没做完|做完了|完成了|通过了|失败了|取消了|暂停了|提交了|开始了|定好了|选好了|想好了|决定了|确定了|搞定了|解决了|弄好了))"
)
COMMENT = re.compile(rf"{TIME}*我(?P<kind>觉得|猜|估计|认为)(?P<topic>{TOPIC}?)(?:可能|应该|大概|很|太|挺|有点|不太).+")
UNSAFE = re.compile(r"如果|假如|假设|比如|例如|据说|听说|小说|故事|他说|她说|可能|也许|大概|应该|以为|希望|是否|并非|不是|不要|没有|别把|并没|想象|[？?吗呢吧]")
PENDING = {"还没完成", "还没做完", "准备做", "打算做", "计划做", "开始做", "开始了", "在做", "还在做", "正在做"}


@dataclass(frozen=True)
class Report:
    topic: str
    kind: str
    pending: bool | None
    part: str = ""
    anchor: int | None = None
    action: str = ""
    person: str = ""
    place: str = ""
    reason: str = ""


def control(clause, topic=TOPIC):
    withdrawal = re.fullmatch(rf"我?撤回关于({topic})的说法", clause)
    if withdrawal:
        return Report(canonical(withdrawal[1]), "撤回", False)
    pause = re.fullmatch(rf"(?:请)?(?:别再问|不要再问|别再提|不要再提)({topic}?)(?:了)?", clause)
    if pause:
        return Report(canonical(pause[1]), "暂停跟进", None)
    resume = re.fullmatch(rf"可以继续问({topic}?)(?:了)?", clause)
    if resume:
        return Report(canonical(resume[1]), "恢复跟进", None)


def detect(text):
    text = text.strip()
    if len(text) > 160 or not text.isprintable():
        return None
    clause = text.rstrip("。！!")
    if FINISHED.fullmatch(clause):
        return None
    if re.search(r"[？?。！!；;「」“”]", clause):
        return None
    instruction = control(clause)
    if instruction:
        return instruction
    comment = COMMENT.fullmatch(clause)
    if comment:
        kind = "推测" if re.search("猜|估计|可能|大概|应该", clause) else "评价"
        return Report(canonical(comment["topic"]), kind, None)
    writing = re.fullmatch(r"(?:我)?(?:打算|计划|准备|想)写(?:一篇|一本|一个)?((?:短篇|长篇|科幻|推理|童话|冒险)?(?:小说|故事))", clause)
    if writing:
        return Report(writing[1], "计划", True)
    if UNSAFE.search(clause) or re.search("为什么|怎么会|哪里|谁|要是|假使|除非|但|然而|快要|差点|据称|似乎|好像", clause):
        return None
    plan = PLAN.fullmatch(clause)
    if plan and not re.search("还是|或者|取消|放弃|不做|没做|的话|什么|怎么|哪个|而已", plan["topic"]):
        return Report(canonical(plan["topic"]), "计划", True)
    # Preserve the reason verbatim. Never infer a cause from adjacent turns.
    reason = ""
    if clause.startswith("因为"):
        reason, sep, clause = clause.partition("，所以")
        reason = reason[2:]
        if not sep or not re.fullmatch(r"[\w-]{1,40}", reason):
            return None
    person = place = ""
    for pattern in SETTING:
        setting = pattern.fullmatch(clause)
        if not setting:
            continue
        person = setting.groupdict().get("person") or ""
        place = setting.groupdict().get("place") or ""
        if re.search("不|没|说|猜|似乎|想|打算|准备|以为|正在|听|一起|昨天|今天|前天", person + place):
            return None
        clause = setting["event"]
        break
    match = REPORT.fullmatch(clause)
    if not match:
        return None
    topic = match["object"] or match["subject"]
    if match["verb"] in PENDING and topic.endswith("了"):
        topic = topic[:-1]
    if len(topic) < 2 or topic.endswith(("快", "将", "即将", "马上", "快要")):
        return None
    if re.search(r"没|不|说|想|猜|觉得|认为|估计|或|如果|等到|能否|会不会|计划做|完成了|还要", topic):
        return None
    verb = match["verb"] or match["state"]
    if "明天" in clause and verb not in ("准备做", "打算做", "计划做"):
        return None
    kind = "更正" if match["revision"] else "自述"
    return Report(canonical(topic), kind, verb in PENDING, action=verb,
                  person=person, place=place, reason=reason)


@dataclass(frozen=True)
class Evidence:
    seq: int
    stamp: int
    text: str
    report: Report

    @property
    def event_day(self):
        # The date applies to the user's report, not to the deadline it may mention.
        day = day_at(self.stamp)
        if self.report.pending is None or self.report.kind == "撤回":
            return day
        match = re.match(r"(?:因为[\w-]+，所以)?(?:(?:更正一下|我说错了)[，,：:])?(?:我们|我)?(昨天|前天)", self.text.strip())
        return day - timedelta(days=1 if match[1] == "昨天" else 2) if match else day

    @property
    def order(self):
        return self.event_day, self.stamp, self.seq

    def date_label(self):
        day = day_at(self.stamp)
        if self.event_day == day:
            return str(day)
        return f"{day} 记录 · 自述日期 {self.event_day}"


def continuation(text, anchor):
    """Attach only recognizable fragments to a nearby explicit project."""
    clause = text.strip().rstrip("。！!")
    if not 1 <= len(clause) <= 160 or not clause.isprintable():
        return None
    if re.search(r"[？?。！!；;「」“”吗呢]|如果|假如|要是|假设|听说|据说|他说|她说|另一个|换个话题", clause):
        return None
    kind, pending, part = None, None, ""
    if re.fullmatch(r"(?:我)?(?:本来|原本|原先)(?:想|计划|打算)[\w-]+[，,](?:看来|估计|可能|大概|恐怕)?(?:要|得|得要)?(?:拖到|推到|推迟到|延到|延期到)[\w-]+", clause):
        kind = "预计延期（未确认）"
    elif re.match(r"(?:我)?(?:原本|本来|还|一直)?以为", clause):
        kind = "先前猜测" + (" · 险些发生" if "差点" in clause else "")
    elif UNSAFE.search(clause) or "差点" in clause:
        return None
    elif re.fullmatch(rf"(?:后来|之后|最后)?{TIME}*我?(?:才|终于)?(?:发现|查出|弄清楚)(?:了)?(?:是|原来)[\w-]+", clause):
        kind = "后续发现"
    elif match := PARTIAL.fullmatch(clause):
        kind, pending, part = "尚未完成", True, match["part"]
        if re.search(r"(?:已经|可以|能正常|成功|做好了|完成了)[\w-]*[，,]", clause):
            kind = "部分进展 · 尚未完成"
    elif re.fullmatch(r"(?:[\w-]+[，,])?[\w-]+(?:不亮|没反应|连不上|打不开|跑不起来|报错|不出声|卡住了|失败了)", clause):
        kind = "遇到问题"
    elif FINISHED.fullmatch(clause):
        kind, pending = "整体完成", False
    if kind:
        return Report(anchor.report.topic, kind, pending, part, anchor.seq)
    return None


def review_threads(db, scope, now):
    if scope not in ALLOWED:
        raise ValueError("自然经历只支持普通本机模式。")
    rows = db.execute("""
        SELECT t.seq, et.recorded, t.question
        FROM turns t JOIN episode_time et ON et.turn=t.id
        WHERE t.provider=? AND t.status='done' AND et.recorded<=?
          AND NOT EXISTS (SELECT 1 FROM pictures p WHERE p.turn=t.id)
        ORDER BY t.seq DESC LIMIT ?""", (scope, now, WINDOW))
    return project_rows(reversed(rows.fetchall()))


def project_rows(rows):
    """Project retained turns in ascending write order, keeping gaps intact."""
    timeline, anchor = [], None
    for seq, stamp, text in rows:
        if anchor and (seq != timeline[-1].seq + 1 or seq - anchor.seq > CONTEXT_TURNS
                       or stamp < timeline[-1].stamp or stamp - anchor.stamp > CONTEXT_SECONDS):
            anchor = None
        report = detect(text)
        if anchor and not report:
            report = continuation(text, anchor)
        if not report:
            anchor = None
            continue
        item = Evidence(seq, stamp, text, report)
        timeline.append(item)
        if report.anchor is None:
            anchor = item if report.pending else None
        elif report.pending is False:
            anchor = None
    groups, withdrawn = {}, set()
    for item in reversed(timeline):
        report = item.report
        if report.topic not in withdrawn:
            groups.setdefault(report.topic, []).append(item)
            if report.kind == "撤回":
                withdrawn.add(report.topic)
    return groups


def paused(items):
    return next((i.report.kind == "暂停跟进" for i in items
                 if i.report.kind in ("暂停跟进", "恢复跟进")), False)


def pending_state(groups, items):
    state = max((i for i in items if i.report.pending is not None and i.report.kind != "撤回"),
                key=lambda i: i.order, default=None)
    if not state or not state.report.pending or paused(items):
        return None
    if state.report.part:
        # A later outcome for the named part can invalidate this prompt.
        # It cannot establish that the parent project has finished.
        part = groups.get(canonical(state.report.part), ())
        if paused(part) or any(i.order > state.order and i.report.pending is not None for i in part):
            return None
    return state


def format_threads(groups):
    lines = [f"最近 {WINDOW} 条已完成的本机文字记录 · 日期为记录日（北京时间）",
             "按同名主题和邻近叙述归组，续句归属待核对。未安排提醒。"]
    if not groups:
        lines.append("暂无匹配的经历。可在聊天时说「我开始做北辰原型了」。")
    for topic, items in groups.items():
        latest = pending_state(groups, items)
        lines.extend(("", f"「{topic}」"))
        if latest:
            subject = f"「{latest.report.part}」" if latest.report.part else ""
            lines.append(f"可跟进 · {subject}现在有新进展吗？（依据 #{latest.seq}）")
        for item in items:
            link = f" · 可能续接 #{item.report.anchor}" if item.report.anchor else ""
            lines.append(f"#{item.seq} · {item.date_label()} · {item.report.kind}{link}  {item.text}")
    return "\n".join(lines)
