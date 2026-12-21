"""Compare two observers' notes for one isolated PC-off appointment. Never contacts devices."""
import argparse
import json
import sys


def options(*values):
    return ("not-run",) + values


ENUMS = {
    "source": options("rehearsal", "field"),
    "same_synthetic_run": options("yes", "no"),
    "independent_host": options("yes", "no"),
    "pc_off_during_reschedule": options("yes", "no"),
    "mobile_data_only_during_reschedule": options("yes", "no"),
    "reschedule_read": options("cold-online", "cached", "offline"),
    "withdrawal_read": options("cold-online", "cached", "offline"),
    "phone_target_after_withdrawal": options("absent", "visible"),
    "phone_control_after_withdrawal": options("visible", "absent"),
    "server_target_after_withdrawal": options("absent", "visible"),
    "server_control_after_withdrawal": options("visible", "absent"),
}
NUMBERS = {
    "server_original_day": 31, "phone_original_day": 31, "phone_current_day": 31,
    "server_current_day": 31, "server_revision_before": 2000, "server_revision_after_edit": 2000,
    "server_revision_after_withdrawal": 2000, "server_target_mobile_edit_count_delta": 2000,
}
LIMIT = 4096


def template():
    return {"schema": 1, **dict.fromkeys(ENUMS, "not-run"), **dict.fromkeys(NUMBERS)}


def review(data):
    if (type(data) is not dict or set(data) != set(template()) or
            type(data["schema"]) is not int or data["schema"] != 1):
        raise ValueError("invalid fields")
    for name, allowed in ENUMS.items():
        if data[name] not in allowed or type(data[name]) is not str:
            raise ValueError("invalid choice")
    for name, limit in NUMBERS.items():
        n = data[name]
        minimum = 1 if "revision" in name else 0
        if n is not None and (type(n) is not int or not minimum <= n <= limit):
            raise ValueError("invalid number")

    def compare(required, check):
        vs = [data[name] for name in required.split()]
        if any(v is None or v == "not-run" for v in vs):
            return "not-observed"
        return "consistent" if check(*vs) else "mismatch"

    def equals(*values):
        return lambda *observed: observed == values

    # Separate rows allow a rehearsal to diagnose a contradiction without becoming field evidence.
    checks = {
        k: compare(k, equals("yes")) for k in (
            "same_synthetic_run", "independent_host", "pc_off_during_reschedule",
            "mobile_data_only_during_reschedule")
    }
    checks.update({
        "reschedule_fresh": compare("reschedule_read", equals("cold-online")),
        "withdrawal_fresh": compare("withdrawal_read", equals("cold-online")),
        "original_date": compare("server_original_day phone_original_day", equals(2, 2)),
        "new_date": compare("phone_current_day server_current_day", equals(7, 7)),
        "one_mobile_edit": compare("server_target_mobile_edit_count_delta", equals(1)),
        "one_edit_revision": compare("server_revision_before server_revision_after_edit",
                                     lambda before, after: after == before + 1),
        "one_withdrawal_revision": compare("server_revision_after_edit server_revision_after_withdrawal",
                                           lambda before, after: after == before + 1),
        "phone_withdrawal": compare("phone_target_after_withdrawal phone_control_after_withdrawal",
                                    equals("absent", "visible")),
        "server_withdrawal": compare("server_target_after_withdrawal server_control_after_withdrawal",
                                     equals("absent", "visible")),
    })
    def classify(rows):
        if data["source"] == "not-run":
            return "not-run"
        if "mismatch" in rows:
            return "inconsistent"
        if "not-observed" in rows:
            return "incomplete"
        return "rehearsal-only" if data["source"] == "rehearsal" else "field-notes-consistent"

    withdrawal = ("same_synthetic_run", "withdrawal_fresh", "one_withdrawal_revision",
                  "phone_withdrawal", "server_withdrawal")
    return {
        "status": classify(checks.values()), "source": data["source"],
        "pc_off_reschedule": classify([v for k, v in checks.items()
                                       if k not in withdrawal or k == "same_synthetic_run"]),
        "subsequent_withdrawal": classify([checks[k] for k in withdrawal]),
        "checks": checks, "synthetic_counts_revisions_and_days": {k: data[k] for k in NUMBERS},
        "independently_verified": False, "production_ready": False,
    }


def no_duplicates(pairs):
    data = dict(pairs)
    if len(data) != len(pairs):
        raise ValueError("duplicate field")
    return data


def main(argv=None, source=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("template", "review"))
    args = parser.parse_args(argv)
    if args.action == "template":
        output = template()
    else:
        try:
            raw = (sys.stdin.buffer if source is None else source).read(LIMIT + 1)
            if len(raw) > LIMIT:
                raise ValueError("size")
            output = review(json.loads(raw.decode("utf-8-sig"), object_pairs_hook=no_duplicates))
        except (ValueError, RecursionError):
            print("Invalid worksheet. Use the blank UTF-8 template; no input values were printed.",
                  file=sys.stderr)
            return 2
    print(json.dumps(output, indent=2, ensure_ascii=True))
    return 0 if args.action == "template" or output["status"] == "field-notes-consistent" else 1


if __name__ == "__main__":
    raise SystemExit(main())
