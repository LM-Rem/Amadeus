"""Single-machine, operator-only AMS1 -> AMS97 cutover. Never invoked by service startup."""
import hashlib
import os
from pathlib import Path
import sqlite3
from contextlib import closing
from uuid import uuid4

from . import web_successor_budget as b
from . import web_successor_pricing as price
from .web_soft_budget import CONSENT as LEGACY_SCOPE
from .web_cost_reservation import CARD as LEGACY_CARD

def _sha(p):
    with p.open("rb") as f: return hashlib.file_digest(f,"sha256").hexdigest()
def _row(db,sql,params=()):
    a=db.execute(sql,params).fetchmany(2);b._need(len(a)==1,"incomplete_donor_metadata")
    return a[0]
def _nums(seq): b._need(all(b._n(x) for x in seq),"invalid_legacy_counts")
def migrate(cls,path,*,origin,yuan,consent,anchors,old_routes_disabled,provider_reconciled,
            supplier_month_nano,known_unbilled_nano,previous_month_text,previous_month_tts,
            previous_day_text,previous_day_tts):
    """The independent latest operator checkpoint is mandatory, NOT a digest learned from the input directory here."""
    _ok=b._need; now=b._today(); b._card(now); d=now.isoformat(); month=d[:7]
    origin_hash=b._origin(origin); price.scenarios(yuan)
    _ok(path.name==b.NAME and path.is_absolute() and path.resolve()==path and path.parent.is_dir(),"canonical_destination_required")
    _ok(not os.path.lexists(path.parent/"INSPECTION_ONLY"),"inspection_copy_cannot_be_migrated")
    _ok(consent==b.CONSENT and old_routes_disabled is True and provider_reconciled is True,"explicit_cutover_required")
    _nums((supplier_month_nano,known_unbilled_nano,previous_month_text,previous_month_tts,previous_day_text,previous_day_tts))
    _ok(previous_day_text<=previous_month_text and previous_day_tts<=previous_month_tts,"invalid_prior_day_counts")
    sources={}
    for name,(filename,_) in b.DONORS.items():
        p=path.parent/filename
        for suffix in ("-wal","-shm"):
            _ok(not os.path.lexists(str(p)+suffix),"wal_journal_not_supported")
        journal=Path(str(p)+"-journal")
        if os.path.lexists(journal):
            # SQLite alone decides whether its rollback journal is hot. Never delete/truncate it ourselves.
            _ok(os.path.lexists(p),"orphan_rollback_journal")
            b._private(journal,empty=True)
        if os.path.lexists(p):
            b._private(p);sources[name]=p
    _ok("soft" in sources and type(anchors) is dict and set(anchors)=={p.name for p in sources.values()}
        and all(b._hex(v,64) for v in anchors.values()),"latest_exact_legacy_checkpoint_required")
    # A crash before first commit can leave an inert zero-byte destination; never replace a real or foreign DB.
    try:
        fd=os.open(path,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600);os.close(fd)
    except FileExistsError: pass
    b._private(path,empty=True)
    _ok(all(path.stat().st_dev==p.stat().st_dev for p in sources.values()),"same_local_filesystem_required")
    with closing(b._connection(path)) as db:
        for name,p in sources.items():
            db.execute("ATTACH DATABASE ? AS "+name,(p.as_uri()+"?mode=rw",))
            _ok(b._one(db,f"PRAGMA {name}.journal_mode")=="delete","all_donors_must_use_delete_journal")
            db.execute(f"PRAGMA {name}.synchronous=EXTRA")
            _ok(b._one(db,f"PRAGMA {name}.synchronous")>=2,"durable_sync_required")
        _ok(b._one(db,"PRAGMA main.synchronous")>=2,"durable_sync_required")
        db.execute("BEGIN IMMEDIATE")
        _ok(b._one(db,"PRAGMA main.application_id")==0 and b._one(db,"PRAGMA main.user_version")==0 and
            b._one(db,"SELECT count(*) FROM main.sqlite_schema")==0,"existing_or_foreign_destination")
        for name,p in sources.items():
            _ok(b._one(db,f"PRAGMA {name}.application_id")==b.DONORS[name][1] and
                b._one(db,f"PRAGMA {name}.user_version")==1,"donor_already_retired_or_foreign")
            _ok(b._one(db,f"PRAGMA {name}.quick_check(1)")=="ok" and
                not b._one(db,f"SELECT count(*) FROM {name}.sqlite_schema WHERE type IN ('trigger','view')"),
                "invalid_donor")
            _ok(_sha(p)==anchors[p.name],"stale_or_substituted_legacy_checkpoint")
        pol=_row(db,"SELECT * FROM soft.policy")
        _ok(pol["origin"]==origin_hash and pol["card"]==LEGACY_CARD and pol["consent"]==LEGACY_SCOPE
            and pol["tier"]==yuan and b._hex(pol["ledger_id"],32),"legacy_policy_mismatch")
        r=_row(db,"SELECT * FROM soft.periods ORDER BY m DESC LIMIT 1")
        _ok(r["m"]==month and r["lastday"]==d and r["reviewed"]==d and not r["hold"] and
            r["checkpoint"]==b._one(db,"SELECT coalesce(max(id),0) FROM soft.attempts") and
            not b._one(db,"SELECT count(*) FROM soft.attempts WHERE state NOT IN ('reviewed','settled')"),
            "legacy_month_requires_final_review")
        agg=_row(db,"SELECT coalesce(sum(reserve),0),count(CASE WHEN kind='text' THEN 1 END),"
                    "count(CASE WHEN kind='tts' THEN 1 END),count(CASE WHEN kind='text' AND d=? THEN 1 END),"
                    "count(CASE WHEN kind='tts' AND d=? THEN 1 END) FROM soft.attempts WHERE m=?",(d,d,month))
        _nums((*agg,r["opening"],r["bill"],r["base_text"],r["base_tts"]))
        opening=r["opening"]; reserved=agg[0]; old_bill=r["bill"]
        # AMS1 has no dated detail for pre-AMS1 totals. Conservatively carry them into the cutover day as well.
        mt=r["base_text"]+agg[1]; mv=r["base_tts"]+agg[2]; dt=r["base_text"]+agg[3]; dv=r["base_tts"]+agg[4]
        if "strict" in sources:
            sp=_row(db,"SELECT card,monthly,safety FROM strict.policy")
            _ok(tuple(sp)==(LEGACY_CARD,100,10),"wrong_strict_policy")
            st=_row(db,"SELECT * FROM strict.months ORDER BY m DESC LIMIT 1")
            _ok(st["m"]<=month and st["last_day"]<=d,"strict_clock_rollback")
            if st["m"]==month:
                _nums(tuple(st)[2:])
                # Both stores can describe overlapping spend. Never omit their retained reservations.
                opening=max(opening,st["opening"]*10_000_000)
                reserved+=(st["text_fen"]+st["tts_fen"])*10_000_000
                mt+=st["text_calls"];mv+=st["tts_calls"]
                if st["last_day"]==d: dt+=st["text_calls"];dv+=st["tts_calls"]
        pool_day=pool_month=10**12
        if "count" in sources:
            pool_day,pool_month=tuple(_row(db,"SELECT daily,monthly FROM count.policy WHERE id=1"))
            _nums((pool_day,pool_month));_ok(0<pool_day<=pool_month,"invalid_pooled_policy")
            _ok(not b._one(db,"SELECT count(*) FROM count.usage WHERE day>?",(d,)),"pooled_clock_rollback")
            row=_row(db,"SELECT coalesce(sum(text_calls),0),coalesce(sum(tts_calls),0),"
                         "coalesce(sum(CASE WHEN day=? THEN text_calls ELSE 0 END),0),"
                         "coalesce(sum(CASE WHEN day=? THEN tts_calls ELSE 0 END),0) "
                         "FROM count.usage WHERE substr(day,1,7)=?",(d,d,month))
            _nums(tuple(row));mt=max(mt,row[0]);mv=max(mv,row[1]);dt=max(dt,row[2]);dv=max(dv,row[3])
        carry=max(opening+reserved,old_bill,supplier_month_nano+known_unbilled_nano)
        mt=max(mt,previous_month_text);mv=max(mv,previous_month_tts)
        dt=max(dt,previous_day_text);dv=max(dv,previous_day_tts)
        b._schema(db);lid=uuid4().hex;marks={k:anchors[p.name] for k,p in sources.items()}
        db.execute("INSERT INTO main.policy VALUES(?,?,?,?,?,?,?,?)",
                   (lid,origin_hash,yuan,price.CARD,b.CONSENT,b._json(marks),pool_day,pool_month))
        db.execute("INSERT INTO main.periods VALUES(?,?,?,?,?,?,?,?,?,?,0,0)",
                   (month,d,d,carry,mt,mv,dt,dv,supplier_month_nano,d))
        b._fault("successor_written")
        for name in sources:
            db.execute(f"CREATE TABLE {name}.successor97_retirement(lid TEXT,source_digest TEXT)")
            db.execute(f"INSERT INTO {name}.successor97_retirement VALUES(?,?)",(lid,marks[name]))
            db.execute(f"PRAGMA {name}.user_version={b.RETIRED}")
        b._append(db)
        b._fault("donors_retired_before_commit")
        db.commit()
        b._fault("committed")
    return cls(path)
