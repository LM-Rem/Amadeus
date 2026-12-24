"""Offline stdout renderer for pre-filing IPv4 high-port Nginx HTTPS edge in front of #85/#88. Never deploys."""
import argparse
import importlib.util
import ipaddress
from pathlib import Path
import sys

def _load_edge():
    spec = importlib.util.spec_from_file_location("amadeus_edge_contract", Path(__file__).with_name("edge.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod

edge = _load_edge()


GET = (
    *edge.GET,
    "/live.css",
    "/live.js",
    "/visual128.js",
    "/reflection127.js",
    "/live-stage-frame",
    "/api/live-avatar-pack",
    "/api/live/status",
    "/api/live/settings",
    "/current76",
    "/current76.js",
    "/provider73",
    "/provider73.js",
)
POST = (
    *edge.POST,
    "/api/current76/new",
    "/api/current76/show",
    "/api/current76/speak",
    "/api/current76/stop",
    "/api/live/memory/query",
    "/api/live/reflection",
    "/api/live/proactive",
    "/api/live/private/new",
    "/api/live/private/show",
    "/api/live/private/speak",
    "/api/live/private/stop",
    "/api/live/settings",
    "/api/live/asr",
    "/api/live/vision/frame",
    "/api/live/vision/clear",
    "/api/live/pc-bridge/exchange",
)


ADMIN_GET=("/admin","/admin.css","/admin.js")
ADMIN_POST=(
    "/api/admin/status","/api/admin/unlock","/api/admin/persona","/api/admin/stickers",
    "/api/admin/memory/query","/api/admin/memory/source","/api/admin/memory/agendas",
    "/api/admin/memory/agenda/edit","/api/admin/memory/agenda/delete",
    "/api/admin/memory/rag","/api/admin/memory/proposals","/api/admin/memory/planner",
)


def _validate_port(value, name):
    if type(value) is not int or not 1024 <= value <= 65535:
        raise ValueError(f"invalid_{name}")


def render_ip(public_ip, port, upstream=18779, *, loopback_rehearsal=False, enable_admin=False):
    """Render an unprivileged Nginx config for literal IPv4 + high-port HTTPS."""
    _validate_port(port, "port")
    _validate_port(upstream, "upstream")
    if port == upstream:
        raise ValueError("distinct_ports_required")
    if type(public_ip) is not str:
        raise ValueError("invalid_ip")
    if loopback_rehearsal:
        if public_ip != "127.0.0.1":
            raise ValueError("loopback_rehearsal_requires_127_0_0_1")
        bind = "127.0.0.1"
        host = "127.0.0.1"
    else:
        try:
            addr = ipaddress.IPv4Address(public_ip)
        except ipaddress.AddressValueError as exc:
            raise ValueError("invalid_ipv4") from exc
        if not (addr.is_global and not addr.is_multicast and not addr.is_unspecified):
            raise ValueError("global_ipv4_required")
        bind = "0.0.0.0"
        host = str(addr)
    template = Path(__file__).with_name("nginx-ip.conf.in").read_text("utf-8")
    if type(enable_admin) is not bool:
        raise ValueError("invalid_admin_toggle")
    if enable_admin:
        # Reuse exact same upstream auth/headers; enlarge only the explicitly selected sticker body.
        a=template.index("        location / {")
        b=template.index("        proxy_hide_header Server;",a)
        block=template[a:b].replace("location / {","""location = /api/admin/stickers {
            client_max_body_size 3m;
            proxy_request_buffering off;""",1).replace("limit_conn browser_conns 12;","limit_conn browser_conns 2;",1)
        template=template[:a]+block+template[a:]
        template=template.replace("/api/login $binary_remote_addr;","""/api/login $binary_remote_addr;
        /api/admin/unlock $binary_remote_addr;""",1)
    routes = []
    for method, paths in (("GET", (*GET,*ADMIN_GET) if enable_admin else GET),
                          ("POST", (*POST,*ADMIN_POST) if enable_admin else POST)):
        for path in paths:
            routes.append(f'        "~^{method} {path.replace(".", "[.]")} HTTP/1[.][01]$" 1;')
    return (template
            .replace("@BIND@", bind)
            .replace("@HOST@", host)
            .replace("@PORT@", str(port))
            .replace("@UP@", str(upstream))
            .replace("@ROUTES@", "\n".join(routes)))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    subs = parser.add_subparsers(dest="action", required=True)
    pub = subs.add_parser("render-ip", help="print a pre-filing IPv4 high-port HTTPS config to stdout")
    pub.add_argument("--public-ip", required=True)
    pub.add_argument("--port", type=int, required=True)
    pub.add_argument("--upstream-port", type=int, default=18779)
    pub.add_argument("--enable-admin", action="store_true", help="explicitly allow exact authenticated admin routes")
    lo = subs.add_parser("render-loopback", help="print a loopback rehearsal config to stdout")
    lo.add_argument("--port", type=int, required=True)
    lo.add_argument("--upstream-port", type=int, default=18779)
    lo.add_argument("--enable-admin", action="store_true")
    args = parser.parse_args(argv)
    try:
        if args.action == "render-ip":
            sys.stdout.write(render_ip(args.public_ip, args.port, args.upstream_port, loopback_rehearsal=False, enable_admin=args.enable_admin))
        else:
            sys.stdout.write(render_ip("127.0.0.1", args.port, args.upstream_port, loopback_rehearsal=True, enable_admin=args.enable_admin))
    except (OSError, ValueError, TypeError):
        parser.exit(2, "Invalid IP edge inputs. Nothing applied.\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
