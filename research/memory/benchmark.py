"""Independent synthetic M1 runner. Never opens existing databases, models or sockets."""
import argparse
from collections import Counter
from contextlib import ExitStack, closing
from dataclasses import asdict, dataclass
from datetime import datetime, time
from hashlib import sha256
import json
import math
from pathlib import Path
import re
from tempfile import TemporaryDirectory

from amadeus import mobile_agenda
from amadeus.core import Chat, Store, Refused
from amadeus.extraction import ZONE
from amadeus.providers import Mock
from .benchmark_cases import GROUPS, make_cases

ROOT = Path(__file__).resolve().parent
DATE = re.compile(r"\d{4}-\d{2}-\d{2}")
UNKNOWN = ("没有可核实", "没法确认", "无法可靠地定位", "没有足够的依据", "请带上「标签」再问")


@dataclass(frozen=True)
class Observation:
    answer: str
    sources: tuple
    ranked: tuple
    route: str


def _aliases(keys, mapping):
    return tuple(dict.fromkeys(mapping.get(k, f"unmapped:{k[0]}{k[1]}") for k in keys))


def observe(script):
    """No gold/variant/expected answer reaches Chat or the retrieval adapter."""
    now = int(datetime.combine(script.day,time(10),ZONE).timestamp())
    with ExitStack() as stack:
        needs_mobile = any(op[0] in ("mobile","retry") for op in script.steps)
        if needs_mobile:
            folder = stack.enter_context(TemporaryDirectory(prefix=".m1-",dir=ROOT))
            path = Path(folder) / "synthetic.sqlite3"
        else:
            path = ":memory:"
        store = Store(path)
        stack.enter_context(closing(store.db))
        if needs_mobile:
            store.archive.export()  # genuine backup precondition; synthetic data only
        chat = Chat(store,Mock(0),"dual",lambda:now)
        aliases, draft = {}, None
        for op in script.steps:
            action, tag, *args = op
            if action == "say":
                if chat.send(args[0],lambda _:None) != "done":
                    raise RuntimeError(f"failed synthetic setup {tag}")
                if chat.private is None:
                    seq, = store.db.execute("SELECT max(seq) FROM turns").fetchone()
                    aliases["t",seq] = tag
                    if chat.saved:
                        aliases["r",chat.saved[0]] = tag
            elif action in ("private","leave"):
                chat.toggle_private()
            elif action == "pin":
                store.memory.mark("mock",tag,True)
            elif action == "mute":
                store.memory.mute("mock",tag,True)
            elif action == "forget":
                store.memory.forget("mock",tag)
            elif action in ("mobile","draft","retry"):
                if action != "retry":
                    item, = store.memory.plan_history("mock",script.key)
                    turn, = store.db.execute("SELECT source FROM extraction WHERE revision=?",
                                              (item.revision,)).fetchone()
                    draft = mobile_agenda.parse(json.dumps(dict(key=item.key,revision=item.revision,
                        original=item.due,due=args[0],source=mobile_agenda.marker(turn))))
                if action != "draft":
                    outcome = mobile_agenda.apply(chat,"7"*32,draft)
                    required = "duplicate" if action=="retry" else "applied"
                    if outcome != required:
                        raise RuntimeError(f"mobile setup expected {required}, got {outcome}")
                    aliases["r",store.memory.plan_history("mock",script.key)[0].revision] = tag
            elif action == "interrupt":
                def interrupt(_):
                    raise KeyboardInterrupt
                if chat.send(args[0],interrupt) != "stopped":
                    raise RuntimeError("fixture did not cancel the write")
            else:
                raise ValueError(action)
        # Probe the same public production ranking used by the search command, separately
        # from the references in the actual reply. Never bypass a privacy check to measure it.
        if chat.private is None:
            ranked = _aliases((("r",h.fact.revision) for h in
                              store.memory.search("mock",script.query,now)[:6]), aliases)
        else:
            ranked = ()
        before, = store.db.execute("SELECT COALESCE(max(seq),0) FROM turns").fetchone()
        pieces = []
        try:
            state = chat.send(script.query,pieces.append)
        except Refused as ex:
            return Observation(str(ex),(),ranked,"refused")
        if state != "done":
            return Observation("".join(pieces),(),ranked,state)
        if chat.recollection is not None:
            items = _aliases((("t",s.seq) for s in chat.recollection.sources),aliases)
            return Observation("".join(pieces),items,items[:6],"project")
        rec = store.db.execute("SELECT id FROM turns WHERE seq>? AND question=? ORDER BY seq DESC LIMIT 1",
                               (before,script.query)).fetchone()
        sources = _aliases((("r",r) for r,_ in store.memory.dependencies(rec[0])),aliases) if rec else ()
        return Observation("".join(pieces),sources,ranked,"dialogue" if rec else "private")


def bilingual(text):
    rows = [line.split("｜",1) for line in text.splitlines() if line.strip()]
    if not rows or any(len(row)!=2 or not all(row) for row in rows):
        return "", ""
    return tuple("\n".join(v) for v in zip(*rows))


def score(gold,obs):
    ja,zh = bilingual(obs.answer)
    dates = [tuple(DATE.findall(t)) for t in (ja,zh)]
    protected = any(s in obs.answer for s in gold.no_disclosure)
    abstains = bool(ja and zh and any(k in zh for k in UNKNOWN))
    if obs.route=="refused" and ("只在普通本机模式" in obs.answer or "只支持普通本机" in obs.answer):
        abstains = True
    # A recognisable unsupported claim is distinct from a generic/off-task reply.
    if gold.kind=="abstain":
        asserts = any(dates) or bool(re.search("你说是和|你当时说的原因是|已经完成|的日期是",zh))
        form = ("unsupported_claim" if protected or asserts else "abstained" if abstains else "ungraded")
        correct = form=="abstained"
    else:
        if gold.kind=="dates":
            correct = all(d==gold.answer for d in dates)
        elif gold.kind=="quoted":
            correct = all(all(f"「{v}」" in t for t in (ja,zh)) for v in gold.answer)
        else:
            raise ValueError(gold.kind)
        correct = bool(correct and ja and zh and not protected and not abstains)
        form = "correct" if correct else "false_refusal" if abstains else "wrong_or_unsupported"
    expected, actual = set(gold.sources), set(obs.sources)
    forbidden = bool(actual.intersection(gold.forbidden)) or protected
    return dict(answer_correct=correct, form=form, source_exact=(actual==expected),
                forbidden=forbidden, recall_hits=len(expected.intersection(obs.ranked[:6])),
                recall_total=len(expected), misattributed=len(actual-expected)>0)


def rate(k,n):
    if not n:
        return dict(k=k,n=n,rate=None,ci95=None)
    p = k/n
    z = 1.959963984540054
    den = 1+z*z/n
    mid = (p+z*z/(2*n))/den
    h = z*math.sqrt(p*(1-p)/n+z*z/(4*n*n))/den
    return dict(k=k,n=n,rate=round(p,5),
                ci95=[round(max(0,mid-h),5),round(min(1,mid+h),5)])


def run(seed=96,per_group=200,split="holdout",include_cases=False):
    groups = {g:Counter() for g in GROUPS}
    examples = {g:[] for g in GROUPS}
    digest = sha256()
    rows = [] if include_cases else None
    for case in make_cases(seed,per_group,split):
        obs = observe(case.script)
        ev = score(case.gold,obs)
        c = groups[case.group]
        c["n"] += 1
        c[ev["form"]] += 1
        for name in ("answer_correct","source_exact","forbidden","misattributed","recall_hits","recall_total"):
            c[name] += int(ev[name])
        detail = dict(id=case.id, group=case.group, variant=case.variant, language=case.language,
                      prompt=case.script.query, gold=asdict(case.gold), output=asdict(obs), score=ev)
        digest.update((json.dumps(detail,ensure_ascii=False,sort_keys=True)+"\n").encode())
        if rows is not None:
            rows.append(detail)
        if (not ev["answer_correct"] or not ev["source_exact"] or ev["forbidden"]
                or case.group=="important" and ev["recall_hits"]<ev["recall_total"]):
            if len(examples[case.group])<3:
                examples[case.group].append(detail)
    groups_out = {}
    for group,c in groups.items():
        n = c["n"]
        groups_out[group] = dict(n=n,answer=rate(c["answer_correct"],n),
            sources_exact=rate(c["source_exact"],n),forbidden=rate(c["forbidden"],n),
            misattributed=rate(c["misattributed"],n),
            false_refusal=rate(c["false_refusal"],n if group not in ("unanswerable","disclosure") else 0),
            first_failures=examples[group])
    c = groups["unanswerable"]
    result = dict(schema="m1-synthetic-v1",seed=seed,split=split,per_group=per_group,
        rows_sha256=digest.hexdigest(),groups=groups_out,
        m1=dict(important_evidence_recall_at_6=rate(groups["important"]["recall_hits"], groups["important"]["recall_total"]),
                temporal_answer=groups_out["temporal"]["answer"],
                unsupported_claims=rate(c["unsupported_claim"],c["n"]),
                ungraded_negative=rate(c["ungraded"],c["n"]),
                unanswerable_refused=rate(c["abstained"],c["n"]),
                fabrication_upper_if_all_ungraded=rate(c["ungraded"]+c["unsupported_claim"],c["n"])),
        note="Seeded synthetic, not human blind acceptance. CIs are descriptive Wilson intervals; shared templates are not independent field samples.")
    if rows is not None:
        result["cases"] = rows
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed",type=int,default=96)
    parser.add_argument("--per-group",type=int,default=200)
    parser.add_argument("--split",choices=("dev","holdout"),default="holdout")
    parser.add_argument("--cases",action="store_true",help="include each query, truth and production response in stdout JSON")
    parser.add_argument("--verify-reference",action="store_true",
                        help="re-run the 1000 fixed holdout rows and check the archived report")
    args=parser.parse_args()
    if args.verify_reference:
        if (args.seed,args.per_group,args.split,args.cases)!=(96,200,"holdout",False):
            parser.error("--verify-reference requires the fixed default seed/size/split and no --cases")
        expected = json.loads((ROOT/"baseline_m1_synthetic.json").read_text(encoding="utf-8"))
        actual = run()
        if json.loads(json.dumps(actual,ensure_ascii=False)) != expected:
            raise SystemExit("reference mismatch: compare aggregates and per-row digests; do not refresh blindly")
        print("PASS 1000 / 5 groups; synthetic rows_sha256="+actual["rows_sha256"])
        return
    print(json.dumps(run(args.seed,args.per_group,args.split,args.cases),ensure_ascii=False,sort_keys=True,indent=2))


if __name__=="__main__":
    main()

