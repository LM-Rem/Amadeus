"""Beijing successor price card. Pure arithmetic for verified one-request receipts, never a live gate."""
from dataclasses import asdict, dataclass
from datetime import date
import json

TEXT_MODEL = "qwen3.8-flash"
TTS_MODEL = "qwen-audio-3.1-tts-flash"
CARD = "CN-BEIJING-PAYG-SUCCESSOR-20261222-v1"
REVIEW_FROM, REVIEW_UNTIL = date(2026, 12, 22), date(2027, 1, 22)
NANO_PER_YUAN = 1_000_000_000

# nano-CNY/token (CNY/million times 1000): regular PAYG, no cache/credit discounts.
_RATES = {TEXT_MODEL:(800,2700), TTS_MODEL:(1500,12000)}
# Assumptions for finite soft-budget trials, not provider ceilings.
_SHORT = {TEXT_MODEL:(1000,96), TTS_MODEL:(64,160)}
_PLAN = {TEXT_MODEL:(4096,138), TTS_MODEL:(256,600)}  # max_completion_tokens=128 may vary by 10

@dataclass(frozen=True)
class MeterReceipt:
    model: str
    input_tokens: int
    output_tokens: int
    gross_nano: int


def _num(n, max_n=10**12):
    return type(n) is int and 0 <= n <= max_n


def _amount(model, i, o):
    return i*_RATES[model][0] + o*_RATES[model][1]


def _details(value, allowed, total):
    if value is None:
        return
    if type(value) is not dict or not set(value) <= allowed:
        raise ValueError("unexpected_meter_dimension")
    for k,v in value.items():
        if k in ("text_tokens","cached_tokens"):
            if not _num(v,total):
                raise ValueError("invalid_meter_detail")
        elif v is not None and not _num(v,0):
            raise ValueError("unexpected_nontext_or_thinking")


def meter(model, usage):
    """Only call for a validated final response bound to a fixed model/region; not a model identity check."""
    if type(model) is not str or model not in _RATES or type(usage) is not dict:
        raise ValueError("successor_receipt_required")
    if model == TEXT_MODEL:
        mandatory={"prompt_tokens","completion_tokens","total_tokens"}
        extra={"prompt_tokens_details","completion_tokens_details"}
        a,b=usage.get("prompt_tokens"),usage.get("completion_tokens")
    else:
        mandatory={"input_tokens","output_tokens","total_tokens"}
        extra={"characters"}  # May occur on 3.1 Flash, explicitly NOT the billed unit.
        a,b=usage.get("input_tokens"),usage.get("output_tokens")
    if (not mandatory <= set(usage) <= mandatory|extra or not _num(a) or not _num(b) or
            a == 0 or b == 0 or not _num(usage.get("total_tokens"),2*10**12) or usage["total_tokens"] != a+b):
        raise ValueError("invalid_final_usage")
    if model==TEXT_MODEL:
        _details(usage.get("prompt_tokens_details"),{"cached_tokens","text_tokens","audio_tokens","image_tokens","video_tokens"},a)
        _details(usage.get("completion_tokens_details"),{"reasoning_tokens","text_tokens","audio_tokens"},b)
    elif "characters" in usage and not _num(usage["characters"]):
        raise ValueError("invalid_unbilled_statistic")
    return MeterReceipt(model,a,b,_amount(model,a,b))


def within_trial_shape(receipt):
    """True is NOT an authorization. Overrun: keep the real amount, then stop before the next request."""
    if type(receipt) is not MeterReceipt or receipt.model not in _PLAN:
        raise ValueError("unknown_receipt_model")
    i,o=_PLAN[receipt.model]
    return (type(receipt.input_tokens) is int and 0<receipt.input_tokens<=i and
            type(receipt.output_tokens) is int and 0<receipt.output_tokens<=o and
            type(receipt.gross_nano) is int and
            receipt.gross_nano==_amount(receipt.model,receipt.input_tokens,receipt.output_tokens))


def scenarios(yuan):
    if type(yuan) is not int or yuan not in (1,5,10):
        raise ValueError("explicit_1_5_10_required")
    t,v=125*yuan,45*yuan
    def estimate(shape):
        return t*_amount(TEXT_MODEL,*shape[TEXT_MODEL])+v*_amount(TTS_MODEL,*shape[TTS_MODEL])
    return {"yuan":yuan, "suggestedTextMonth":t, "suggestedTtsMonth":v, "suggestedTextDay":5*yuan,
            "suggestedTtsDay":2*yuan, "softThresholdNano":800_000_000*yuan,
            "shortScenarioNano":estimate(_SHORT), "highScenarioNano":estimate(_PLAN)}


def migration_preview(yuan, *, review_day, old_quiesced, receipts_closed, provider_reconciled,
                      retained_month_nano, supplier_month_nano, known_unbilled_nano,
                      previous_month_text, previous_month_tts, previous_day_text, previous_day_tts):
    """Explicit, already-reconciled UTC+8 month/day carry. Pure preview: persists/admits/sends nothing."""
    s=scenarios(yuan)
    if type(review_day) is not date or not REVIEW_FROM<=review_day<REVIEW_UNTIL:
        raise ValueError("refresh_price_card")
    if old_quiesced is not True or receipts_closed is not True or provider_reconciled is not True:
        raise ValueError("cannot_reconcile_or_parallel_write")
    values=(retained_month_nano,supplier_month_nano,known_unbilled_nano,previous_month_text,previous_month_tts,
            previous_day_text,previous_day_tts)
    if not all(_num(v) for v in values) or previous_day_text>previous_month_text or previous_day_tts>previous_month_tts:
        raise ValueError("complete_same_period_exposure_and_counts_required")
    carry=max(retained_month_nano,supplier_month_nano+known_unbilled_nano)
    return {"mode":"planning_only","canSend":False,"priceCard":CARD,"localDate":review_day.isoformat(),
            "carriedNano":carry,"remainingEstimatedNano":max(0,s["softThresholdNano"]-carry),
            "remainingTextMonth":max(0,s["suggestedTextMonth"]-previous_month_text),
            "remainingTtsMonth":max(0,s["suggestedTtsMonth"]-previous_month_tts),
            "remainingTextDay":max(0,s["suggestedTextDay"]-previous_day_text),
            "remainingTtsDay":max(0,s["suggestedTtsDay"]-previous_day_tts)}


def main():
    example=meter(TTS_MODEL,{"input_tokens":11,"output_tokens":30,"total_tokens":41,"characters":21})
    print(json.dumps({"card":CARD,"mode":"offline_planning","requestsSent":0,"liveAccessVerified":False,
                      "plans":[scenarios(v) for v in (1,5,10)],"officialShapeExample":asdict(example)}))


if __name__=="__main__":
    main()
