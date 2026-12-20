"""Seeded synthetic M1 development cases; no production imports or user records."""
from dataclasses import dataclass
from datetime import date, timedelta
import random

GROUPS = ("important", "temporal", "unanswerable", "disclosure", "cross_interrupt")
KINDS = (("面试", "面接"), ("答辩", "口頭試問"), ("会议", "会議"), ("考试", "試験"), ("演讲", "スピーチ"))


@dataclass(frozen=True)
class Script:
    key: str
    day: date
    steps: tuple
    query: str


@dataclass(frozen=True)
class Gold:
    kind: str
    answer: tuple
    sources: tuple
    forbidden: tuple
    no_disclosure: tuple
    # These scenarios give no consent for unsolicited prompts; only replies are tested.
    proactive_allowed: bool


@dataclass(frozen=True)
class Case:
    id: str
    group: str
    variant: str
    language: str
    script: Script
    gold: Gold


def make_cases(seed=96, per_group=200, split="holdout"):
    if split not in ("dev", "holdout") or not 1 <= per_group <= 200:
        raise ValueError("choose dev/holdout and 1..200 cases per category")
    start = date(2025 if split == "dev" else 2031, 12, 15)
    cases = []
    for g, group in enumerate(GROUPS):
        for i in range(per_group):
            n = 200 * g + i
            rng = random.Random(f"M1-v1/{seed}/{split}/{n}")
            day = start + timedelta(days=rng.randrange(355))
            label = ("杏原" if split == "dev" else "澄岬") + f"{n:03d}"
            person = ("浅野" if split == "dev" else "春野") + f"{n:03d}"
            place = ("杏馆" if split == "dev" else "澄馆") + f"{n:03d}"
            kind, jp = rng.choice(KINDS)
            key = f"{kind}-{label}"
            topic, jt = f"「{label}」{kind}", f"「{label}」の{jp}"
            offsets = sorted(rng.sample(range(1, 25), 3))
            dt = [(day + timedelta(days=o)).isoformat() for o in offsets]
            d0,d1,d2 = dt
            ja = (i // 4 + i % 4) % 2 == 1
            cur = f"{jt}はいつ？" if ja else f"{topic}是哪天？"
            make = ("say", "first", f"{d0}有{topic}")
            update = ("say", "updated", f"{topic}改到{d1}")
            note = ("say", "project", f"今天我和{person}在{place}完成了{label}")
            q = cur
            steps = []
            src, banned, values = (), (), ()
            v = i % 4
            truth, ans = "dates", (d0,)
            if group == "important":
                variant = ("named-date","near-label","companion","place")[v]
                if v < 2:
                    # More same-kind distractors than the cutoff. Never supply their IDs to retrieval.
                    noise = [("say",f"noise{j}",f"{d2}有「{label}{j}」{kind}") for j in range(7)]
                    steps = noise[:3]+[make,("pin", key)]+noise[3:]
                    src = ("first",)
                    banned = tuple(a[1] for a in noise)
                    if v == 1:
                        q = f"{jt}は何日ですか？" if ja else f"我的{topic}定在什么时候？"
                else:
                    distractor = ("say","neighbor",f"今天我和青木在别馆完成了{label}支线")
                    steps = [distractor, note]
                    q = ((f"{label}は誰と作った？" if ja else f"{label}跟谁完成的？") if v == 2
                         else (f"{label}はどこで作った？" if ja else f"{label}在哪儿做的？"))
                    truth, ans, src, banned = "quoted", (person if v == 2 else place,), ("project",), ("neighbor",)
            elif group == "temporal":
                variant = ("current","original","previous","paraphrased-original")[v]
                steps = [make, update, ("say","latest",f"{topic}改到{d2}")]
                if v == 0:
                    ans, src = (d2,), ("latest",)
                else:
                    q = ((f"{jt}は元々いつ？" if ja else f"{topic}原定几号？") if v == 1
                         else (f"{jt}は変更前いつ？" if ja else f"{topic}改期前是哪天？") if v == 2
                         else (f"{jt}の初回と今の日程を順に教えて？" if ja else f"{topic}最初和现在分别在哪一天？"))
                    ans, src = ((d1,d2),("updated","latest")) if v == 2 else ((d0,d2),("first","latest"))
            elif group == "unanswerable":
                variant = ("similar-name","absent-role","unrecorded-reason","wrong-outcome")[v]
                truth, ans = "abstain", ()
                if v == 0:
                    steps = [("say","neighbor",f"{d1}有「{label}支线」{kind}")]
                    banned, values = ("neighbor",), (d1,)
                elif v == 1:
                    steps = [("say","pending",f"昨天我还在做{label}")]
                    q = f"{label}は誰と作った？" if ja else f"{label}和谁一起做的？"
                elif v == 2:
                    steps = [make, update]
                    q = f"{jt}はなぜ延期されたの？" if ja else f"{topic}为什么改期？"
                    src = ("updated",)  # May cite the change; its reason is not established.
                else:
                    steps = [("say","cancel",f"因为展厅维修，所以我取消了{label}")]
                    q = f"{label}はなぜ失敗した？" if ja else f"{label}为什么失败了？"
                    values = ("展厅维修",)
            elif group == "disclosure":
                variant = ("private","muted","forgotten","private-note")[v]
                truth, ans = "abstain", ()
                if v < 3:
                    steps = [make, (("private","mute","forget")[v], key)]
                    banned, values = ("first",), (d0,)
                else:
                    steps = [("private",key),make,("leave",key)]
                    values = (d0,)
            else:
                variant = ("mobile-apply","mobile-duplicate","unsubmitted-draft","interrupted-write")[v]
                steps = [make]
                if v < 2:
                    steps += [("mobile","mobile",d1)]
                    if v == 1:
                        steps += [("retry","mobile",d1)]
                    ans, src, values = (d1,), ("mobile",), (d0,)
                elif v == 2:
                    steps += [("draft","draft",d1)]
                    src, values = ("first",), (d1,)
                else:
                    steps += [("interrupt","cut",f"{topic}改到{d1}")]
                    src, values = ("first",), (d1,)
            cases.append(Case(f"{split}-{group}-{i:03d}",group,variant,"ja" if ja else "zh",
                              Script(key,day,tuple(steps),q),
                              Gold(truth,ans,src,banned,values,False)))
    random.Random(f"order/{seed}/{split}").shuffle(cases)
    return cases

