"""Offline renderer/reviewer for a single Amadeus HTTPS browser edge. Never deploys."""
import argparse
import json
from pathlib import Path
import re
import sys


GET = ("/", "/style.css", "/app.js", "/api/session", "/api/devices", "/api/state", "/api/compute", "/api/voice")
POST = tuple("/api/" + path for path in (
    "login", "logout", "revoke", "agenda", "delete", "history", "chat",
    "compute/start", "compute/status", "compute/cancel", "voice/start", "voice/next", "voice/ack", "voice/stop",
    "voice/handoff", "voice/claim", "voice/lease", "voice/handoff/cancel",
))
GATES = ("accounts_ready", "measured_restore", "unified_build_checked", "separate_certificates",
         "renewal_dry_run", "rollback_reviewed", "network_window_approved")


def domain_name(value):
    if not isinstance(value, str) or len(value) > 253 or not re.fullmatch(
        r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}", value
    ):
        raise ValueError("invalid_domain")
    return value


def readiness(plan):
    fields = {"domain", "filing", "approved_listener", *GATES}
    if not isinstance(plan, dict) or set(plan) != fields:
        raise ValueError("invalid_review_shape")
    domain = domain_name(plan["domain"])
    if (plan["filing"] not in ("identity_only", "pending", "accepted_for_aliyun") or
            not all(type(plan[k]) is bool for k in GATES) or not isinstance(plan["approved_listener"], str)):
        raise ValueError("invalid_review_values")
    missing = [k for k in GATES if not plan[k]]
    if domain.endswith((".test", ".invalid", ".localhost", ".local", ".example", ".internal")) or any(
        domain == h or domain.endswith("." + h) for h in ("example.com", "example.net", "example.org")
    ):
        missing.append("actual_domain")
    if plan["filing"] != "accepted_for_aliyun":
        missing.append("aliyun_filing")
    if plan["approved_listener"] != f"{domain}:443/tcp":
        missing.append("exact_https_listener_approval")
    return {"state": "blocked" if missing else "ready_for_operator_review", "missing": missing,
            "applied": False}


def render(port, upstream):
    if (any(type(p) is not int or not 1024 <= p <= 65535 for p in (port, upstream)) or port == upstream):
        raise ValueError("distinct_loopback_ports_required")
    template = Path(__file__).with_name("nginx.conf.in").read_text("utf-8")
    routes = []
    for method, paths in (("GET", GET), ("POST", POST)):
        for path in paths:
            # Validate exact *raw* method, path and HTTP version; not nginx's decoded $uri.
            routes.append(f'        "~^{method} {path.replace(".", "[.]")} HTTP/1[.][01]$" 1;')
    return template.replace("@PORT@", str(port)).replace("@UP@", str(upstream)).replace("@ROUTES@", "\n".join(routes))


def reviewed_candidate(plan, upstream):
    # Pure rendering only. With any unresolved prerequisite *no* binding config is returned.
    report = readiness(plan)
    if report["missing"]:
        raise ValueError("review_blocked")
    domain = domain_name(plan["domain"])
    internal_port = 18443 if upstream != 18443 else 18444
    conf = render(internal_port, upstream)
    return (conf.replace("STAGING ONLY.", "REVIEW ARTIFACT. No deployment/ACME automation.")
            .replace(f"listen 127.0.0.1:{internal_port} ssl", "listen 0.0.0.0:443 ssl")
            .replace(f"amadeus.test:{internal_port}", domain).replace("server_name amadeus.test;", f"server_name {domain};")
            .replace("add_header Cache-Control", 'add_header Strict-Transport-Security "max-age=300" always;\n        add_header Cache-Control'))


def unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate_review_field")
        result[key] = value
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    subs = parser.add_subparsers(dest="action", required=True)
    conf = subs.add_parser("render-loopback")
    conf.add_argument("--port", type=int, required=True)
    conf.add_argument("--upstream-port", type=int, required=True)
    subs.add_parser("review").add_argument("plan", type=Path)
    review_conf = subs.add_parser("render-reviewed", help="print a proposed config only; never install, start or reload")
    review_conf.add_argument("plan", type=Path)
    review_conf.add_argument("--upstream-port", type=int, required=True)
    args = parser.parse_args()
    try:
        if args.action == "render-loopback":
            sys.stdout.write(render(args.port, args.upstream_port))
        else:
            with args.plan.open("rb") as fp:
                raw = fp.read(8193)
            if len(raw) > 8192:
                raise ValueError("oversize")
            plan = json.loads(raw, object_pairs_hook=unique)
            result = readiness(plan)
            if args.action == "render-reviewed":
                if result["missing"]:
                    print(json.dumps(result), file=sys.stderr)
                    return 2
                sys.stdout.write(reviewed_candidate(plan, args.upstream_port))
                return 0
            print(json.dumps(result))
            return 0 if not result["missing"] else 2
    except (OSError, ValueError, TypeError):
        parser.exit(2, "Invalid or incomplete edge inputs. Nothing applied.\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
