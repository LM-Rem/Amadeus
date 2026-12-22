"""TEST FIXTURE ONLY. Empty, private, temporary directory; creates synthetic AMS1 then exercises migration."""
from hashlib import sha256
from pathlib import Path
from amadeus import web_successor_budget as budget
from amadeus import web_soft_budget as legacy

def make_ledger(directory,workspace="ws-fixture",yuan=1):
    folder=Path(directory).resolve()
    old=folder/"cost-soft.sqlite3"
    origin="https://"+workspace+".cn-beijing.maas.aliyuncs.com"
    if not folder.is_dir() or any((folder/n).exists() for n in
                                  (budget.NAME,"cost-soft.sqlite3","cost-strict.sqlite3","budget.sqlite3")):
        raise ValueError("isolated_empty_fixture_required")
    l=legacy.SoftBudget.create(old,yuan=yuan,origin=origin,consent=legacy.CONSENT,
                                opening_nano=0,previous_text=0,previous_tts=0)
    l.review_bill(period=l.status()["period"],through_ticket=0,total_nano=0,text_count=0,tts_count=0,
                  complete=True,window_input_tokens=0,window_output_tokens=0,window_tts_chars=0)
    # Test only. Real migration must obtain the digest from the independent trusted latest checkpoint.
    return budget.SuccessorLedger.migrate(folder/budget.NAME,origin=origin,yuan=yuan,consent=budget.CONSENT,
           anchors={old.name:sha256(old.read_bytes()).hexdigest()},old_routes_disabled=True,provider_reconciled=True,
           supplier_month_nano=0,known_unbilled_nano=0,previous_month_text=0,previous_month_tts=0,
           previous_day_text=0,previous_day_tts=0)
