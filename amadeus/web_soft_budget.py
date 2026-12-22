"""Offline opt-in advisory CNY plan; hard counts for this ledger, not a provider invoice cap."""
from contextlib import closing, contextmanager
from datetime import date
import hashlib
import json
import os
from pathlib import Path
import sqlite3
from uuid import uuid4

from . import web_cost_reservation as strict

CONSENT = "soft-budget-may-exceed-supplier-bill-v1"
APP = 0x414D5331  # AMS1, incompatible with strict AMC1 and attempt AMB1
UNIT = 1_000_000_000  # integer nano-CNY, not the supplier's invoice precision
PLANS = (1, 5, 10)
INPUT_PLAN = 4096  # an assumption; never describe this as a provider input cap
AUDIT_CALLS, AUDIT_DAYS = 25, 7


def _int(n, maximum=10**12):
    return type(n) is int and 0 <= n <= maximum


def _origin(s):
    if type(s) is not str or len(s) > 230 or not strict._PREFIX.fullmatch(s) or len(s.split(".")[0][8:]) > 63:
        raise ValueError("dedicated_beijing_workspace_required")
    return hashlib.sha256(s.encode("ascii")).hexdigest()


def plan(yuan):
    if type(yuan) is not int or yuan not in PLANS:
        raise ValueError("choose_1_5_or_10")
    return dict(yuan=yuan, textDay=6*yuan, ttsDay=2*yuan, textMonth=150*yuan, ttsMonth=35*yuan,
                thresholdNano=800_000_000*yuan)


def _shape(target, body):
    # Reuse strict model/route, schema, Unicode and content length checks; not its full-context cost.
    q = strict._price(target, body)
    obj = json.loads(body)
    if q.kind == "text":
        if obj["model"] != "qwen-flash" or sum(len(m["content"].encode("utf8")) for m in obj["messages"]) > 4096:
            raise ValueError("unsupported_short_text")
        return "text", INPUT_PLAN, q.output_upper, INPUT_PLAN*150 + q.output_upper*1500
    return "tts", q.input_upper, 0, q.input_upper*80_000


def _usage(kind, raw, cap_in, cap_out):
    if type(raw) is not dict:
        return None
    if kind == "text":
        a, b, total = (raw.get(k) for k in ("prompt_tokens", "completion_tokens", "total_tokens"))
        extra = raw.get("completion_tokens_details")
        if extra is None: extra = {}
        if (type(extra) is dict and _int(extra.get("reasoning_tokens",0),0) and
                _int(a, cap_in) and a > 0 and _int(b, cap_out) and b > 0 and
                _int(total) and total == a + b):
            return a, b, a*150+b*1500
    else:
        n = raw.get("characters")
        if (_int(n, cap_in) and n > 0 and
                all(_int(raw.get(k, 0), 0) for k in ("input_tokens", "output_tokens"))):
            return n, 0, n*80_000
    return None


def _today():
    return strict._today()


def _scope(p):
    if not p.is_absolute() or p.resolve() != p or not p.parent.is_dir():
        raise ValueError("private_ledger_path_required")


class SoftBudget:
    """One dedicated trusted local store/clock. Only an operator creates it after actual informed consent."""
    def __init__(self, path):
        self.path = Path(path)
        _scope(self.path)
        with self._db() as db:
            self._current(db)

    @classmethod
    def create(cls, path, *, yuan, origin, consent, opening_nano, previous_text, previous_tts):
        p = Path(path)
        _scope(p)
        pol = plan(yuan)
        now = _today()
        strict._window(now)
        mark = _origin(origin)
        if consent != CONSENT or not all(_int(x) for x in (opening_nano, previous_text, previous_tts)):
            raise ValueError("explicit_consent_and_reconciled_opening_required")
        fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        os.close(fd)
        with closing(cls._connect(p)) as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute(f"PRAGMA application_id={APP}")
            db.execute("PRAGMA user_version=1")
            db.execute("CREATE TABLE policy(origin TEXT, card TEXT, tier INTEGER, consent TEXT, ledger_id TEXT NOT NULL, revision INTEGER NOT NULL CHECK(revision>=1))")
            db.execute("INSERT INTO policy VALUES(?,?,?,?,?,1)", (mark, strict.CARD, pol["yuan"], CONSENT, uuid4().hex))
            db.execute("CREATE TABLE periods(m TEXT PRIMARY KEY, opening INTEGER NOT NULL CHECK(opening>=0),"
                       "base_text INTEGER NOT NULL CHECK(base_text>=0), base_tts INTEGER NOT NULL CHECK(base_tts>=0),"
                       " lastday TEXT NOT NULL, reviewed TEXT NOT NULL, checkpoint INTEGER CHECK(checkpoint>=0),"
                       " bill INTEGER CHECK(bill>=0), hold INTEGER NOT NULL CHECK(hold IN (0,1)))")
            db.execute("CREATE TABLE attempts(id INTEGER PRIMARY KEY, m TEXT NOT NULL, d TEXT NOT NULL, "
                       "kind TEXT NOT NULL CHECK(kind IN ('text','tts')), capin INTEGER NOT NULL CHECK(capin>0),"
                       "capout INTEGER NOT NULL CHECK(capout>=0),reserve INTEGER NOT NULL CHECK(reserve>0), "
                       "state TEXT NOT NULL CHECK(state IN ('pending','settled','disputed','reviewed')),"
                       "actualin INTEGER,actualout INTEGER,actual INTEGER,counted INTEGER NOT NULL DEFAULT 1 CHECK(counted IN (0,1)))")
            db.execute("CREATE INDEX period_kind ON attempts(m,kind,d)")
            cls._open(db, now, opening_nano, previous_text, previous_tts)
            db.commit()
        return cls(p)

    @staticmethod
    def _open(db, today, opening, base_text, base_tts):
        checkpoint = db.execute("SELECT COALESCE(MAX(id),0) FROM attempts").fetchone()[0]
        db.execute("INSERT INTO periods VALUES(?,?,?,?,?,?,?,?,0)",
                   (today.isoformat()[:7], opening, base_text, base_tts, today.isoformat(),
                    today.isoformat(), checkpoint, 0))

    @staticmethod
    def _connect(p):
        db = sqlite3.connect(p.as_uri()+"?mode=rw", uri=True, timeout=3, isolation_level=None)
        try:
            db.execute("PRAGMA trusted_schema=OFF")
            db.execute("PRAGMA synchronous=FULL")
            db.row_factory = sqlite3.Row
            return db
        except BaseException:
            db.close()
            raise

    @contextmanager
    def _db(self):
        _scope(self.path)
        with closing(self._connect(self.path)) as db:
            db.execute("BEGIN IMMEDIATE")
            yield db
            # State generation for backup monotonicity. Never advances on read or rolled-back writes.
            if db.total_changes:
                db.execute("UPDATE policy SET revision=revision+1")
            db.commit()

    @staticmethod
    def _current(db):
        if db.execute("PRAGMA application_id").fetchone()[0] != APP or db.execute("PRAGMA user_version").fetchone()[0] != 1:
            raise ValueError("foreign_ledger")
        policy = db.execute("SELECT * FROM policy").fetchall()
        if len(policy) != 1 or policy[0]["card"] != strict.CARD or policy[0]["consent"] != CONSENT:
            raise ValueError("policy_mismatch")
        plan(policy[0]["tier"])
        id_ = policy[0]["ledger_id"]
        if (type(id_) is not str or len(id_)!=32 or any(c not in "0123456789abcdef" for c in id_) or
                not _int(policy[0]["revision"]) or policy[0]["revision"] < 1):
            raise ValueError("invalid_ledger_identity")
        r = db.execute("SELECT * FROM periods ORDER BY m DESC LIMIT 1").fetchone()
        if not r:
            raise ValueError("missing_period")
        return policy[0], r

    @staticmethod
    def _stats(db, r):
        a = db.execute("SELECT COALESCE(SUM(reserve),0),COALESCE(SUM(actual),0),"
                       "COUNT(CASE WHEN kind='text' THEN 1 END),COUNT(CASE WHEN kind='tts' THEN 1 END),"
                       "COUNT(CASE WHEN state NOT IN ('settled','reviewed') THEN 1 END),"
                       "COUNT(CASE WHEN id>? THEN 1 END) FROM attempts WHERE m=?",
                       (r["checkpoint"], r["m"])).fetchone()
        return a

    @staticmethod
    def _totals(db, r):
        return tuple(db.execute("SELECT COALESCE(SUM(CASE WHEN kind='text' THEN actualin END),0),"
                                "COALESCE(SUM(CASE WHEN kind='text' THEN actualout END),0),"
                                "COALESCE(SUM(CASE WHEN kind='tts' THEN actualin END),0) FROM attempts WHERE m=?",
                                (r["m"],)).fetchone())

    def check_policy(self, *, yuan, origin):
        expected = plan(yuan)
        with self._db() as db:
            p, _ = self._current(db)
            if p["tier"] != expected["yuan"] or p["origin"] != _origin(origin):
                raise ValueError("soft_policy_mismatch")

    def status(self):
        with self._db() as db:
            p, r = self._current(db)
            s = self._stats(db, r)
            inp, out, chars = self._totals(db,r)
            return {**plan(p["tier"]), "meteredInputTokens":inp, "meteredOutputTokens":out, "meteredTtsChars":chars,
                    "ledgerId":p["ledger_id"], "revision":p["revision"], "period":r["m"], "textAttempts":s[2], "ttsAttempts":s[3],
                    "unresolved":s[4], "sinceReview":s[5], "estimatedReserveNano":s[0],
                    "reportedUsageListPriceNano":s[1], "openingNano":r["opening"],
                    "lastBillNano":r["bill"], "auditHold":bool(r["hold"]), "lastReview":r["reviewed"],
                    "priorTextCount":r["base_text"], "priorTtsCount":r["base_tts"],
                    "latestTicket":db.execute("SELECT COALESCE(MAX(id),0) FROM attempts").fetchone()[0]}

    def admit(self, target, body):
        kind, cin, cout, reserve = _shape(target, body)
        orig = _origin(target.rsplit(strict.TEXT_ROUTE if kind=="text" else strict.TTS_ROUTE,1)[0])
        now = _today()
        strict._window(now)
        with self._db() as db:
            p,r = self._current(db)
            if p["origin"] != orig: raise ValueError("wrong_workspace")
            if now.isoformat() < r["lastday"] or now.isoformat()[:7] != r["m"]: raise ValueError("review_period")
            pol = plan(p["tier"])
            used, _, text, tts, pending, recent = self._stats(db,r)
            if pending or r["hold"]: raise ValueError("unreconciled")
            if recent >= AUDIT_CALLS or (now-date.fromisoformat(r["reviewed"])).days >= AUDIT_DAYS:
                raise ValueError("bill_review_due")
            daily = db.execute("SELECT COUNT(*) FROM attempts WHERE kind=? AND d=?", (kind,now.isoformat())).fetchone()[0]
            if daily >= pol[kind+"Day"] or (text if kind=="text" else tts) >= pol[kind+"Month"]:
                raise ValueError("hard_request_limit")
            if max(r["bill"], r["opening"]+used) + reserve > pol["thresholdNano"]:
                raise ValueError("soft_threshold_stop")
            cur = db.execute("INSERT INTO attempts(m,d,kind,capin,capout,reserve,state) VALUES(?,?,?,?,?,?,'pending')",
                             (r["m"],now.isoformat(),kind,cin,cout,reserve))
            db.execute("UPDATE periods SET lastday=? WHERE m=?", (now.isoformat(),r["m"]))
            return cur.lastrowid  # context commits before caller can send

    def _finish(self, ticket, usage, action):
        if not _int(ticket) or not ticket: raise ValueError("invalid_ticket")
        with self._db() as db:
            _,r = self._current(db)
            a = db.execute("SELECT * FROM attempts WHERE id=? AND m=?", (ticket,r["m"])).fetchone()
            allowed = ("pending","disputed") if action == "operator" else ("pending",)
            if a and action == "fail" and a["state"] == "disputed": return  # safe after settle refused usage
            if not a or a["state"] not in allowed: raise ValueError("not_open")
            measured = _usage(a["kind"],usage,a["capin"],a["capout"]) if action != "fail" else None
            state = "settled" if measured else "disputed"
            # Missing/invalid usage cannot be accepted as zero. Keep full original reservation even after failure.
            db.execute("UPDATE attempts SET state=?,actualin=?,actualout=?,actual=? WHERE id=?",
                       (state,*(measured or (None,None,None)),ticket))
            if action == "operator":
                db.execute("UPDATE periods SET hold=1 WHERE m=?", (r["m"],))
        if not measured and action != "fail": raise ValueError("usage_mismatch")

    def settle(self, ticket, usage):
        self._finish(ticket, usage, "normal")

    def fail(self, ticket):
        self._finish(ticket, None, "fail")

    def recover_receipt(self, ticket, usage, *, operator_verified):
        if operator_verified is not True: raise ValueError("verified_provider_receipt_required")
        self._finish(ticket, usage, "operator")  # bill review required before resuming

    def recover_no_charge(self, ticket, *, provider_counted, operator_verified):
        """Operator has independently verified this specific final zero-charge outcome, not just a missing bill."""
        if not _int(ticket) or not ticket or type(provider_counted) is not bool or operator_verified is not True:
            raise ValueError("verified_no_charge_required")
        with self._db() as db:
            _,r = self._current(db)
            cur = db.execute("UPDATE attempts SET state='reviewed',counted=?,actual=0 WHERE id=? AND m=? "
                             "AND state IN ('pending','disputed')", (int(provider_counted),ticket,r["m"]))
            if cur.rowcount != 1: raise ValueError("not_open")
            db.execute("UPDATE periods SET hold=1 WHERE m=?", (r["m"],))

    def guarded_call(self, target, body, *, send):
        """Trusted one-shot transport supplies (validated_result, final_provider_usage); no default transport."""
        if not callable(send): raise ValueError("single_attempt_transport_required")
        ticket = self.admit(target,body)
        try:
            result, usage = send(target,body)
            self.settle(ticket,usage)
        except BaseException:
            self.fail(ticket)
            raise
        return result

    def review_bill(self, *, period, through_ticket, total_nano, text_count, tts_count, complete,
                    window_input_tokens, window_output_tokens, window_tts_chars):
        """Operator-only authoritative completed window, exact dedicated-key counters, including baseline."""
        usage = (window_input_tokens,window_output_tokens,window_tts_chars)
        if complete is not True or not all(_int(v) for v in (through_ticket,total_nano,text_count,tts_count,*usage)):
            raise ValueError("complete_statement_required")
        with self._db() as db:
            _,r = self._current(db)
            latest=db.execute("SELECT COALESCE(MAX(id),0) FROM attempts").fetchone()[0]
            if period != r["m"] or through_ticket != latest:
                raise ValueError("stale_review")
            now = _today().isoformat()
            if now < r["lastday"]:
                raise ValueError("clock_rollback")
            reserved, _, text, tts, pending, _ = self._stats(db,r)
            uncounted = dict(db.execute("SELECT kind,COUNT(*) FROM attempts WHERE m=? AND counted=0 GROUP BY kind",
                                        (period,)).fetchall())
            ok = (not pending and usage == self._totals(db,r) and text_count == text+r["base_text"]-uncounted.get("text",0)
                  and tts_count == tts+r["base_tts"]-uncounted.get("tts",0)
                  and r["bill"] <= total_nano <= r["opening"]+reserved)
            # A genuine mismatch latches; a later complete consistent statement can release it.
            db.execute("UPDATE periods SET hold=?,bill=?,reviewed=?,checkpoint=?,lastday=? WHERE m=?",
                       (int(not ok), max(r["bill"],total_nano), now if ok else r["reviewed"],
                        latest if ok else r["checkpoint"], max(now,r["lastday"]), period))
        if not ok: raise ValueError("bill_mismatch")

    def begin_month(self, *, consent, opening_nano, previous_text, previous_tts, previous_closed):
        if consent != CONSENT or previous_closed is not True or not all(_int(x) for x in (opening_nano,previous_text,previous_tts)):
            raise ValueError("new_month_consent_and_review_required")
        now = _today()
        strict._window(now)
        with self._db() as db:
            _,r = self._current(db)
            s = self._stats(db,r)
            if (now.isoformat()[:7] <= r["m"] or now.isoformat() < r["lastday"] or
                    r["reviewed"][:7] <= r["m"] or r["hold"] or s[4] or s[5]):
                raise ValueError("previous_month_not_closed")
            self._open(db, now, opening_nano, previous_text, previous_tts)


def main():
    rows=[]
    for y in PLANS:
        p=plan(y)
        p["fullCountEstimatedNano"]=p["textMonth"]*(INPUT_PLAN*150+128*1500)+p["ttsMonth"]*(240*80_000)
        p["shortScenarioNano"]=p["textMonth"]*(1000*150+96*1500)+p["ttsMonth"]*(120*80_000)
        rows.append(p)
    print(json.dumps({"mode":"offline-estimates-only","requestsSent":0,"card":strict.CARD,"plans":rows}))


if __name__=="__main__":
    main()
