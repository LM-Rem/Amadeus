"""Offline Nginx renderer for the already-approved high-port IPv4 edge (#306).

No file installation, service control, network, key access or route grant. The
caller must independently verify the existing public authority. The new
loopback #282 backend proves account/session, signed scope and worker identity.
"""
import argparse
import ipaddress
from pathlib import Path
import re
import sys


BASE_GET=("/","/live.css","/live.js","/visual128.js","/reflection127.js",
          "/api/session","/api/state","/api/live/settings","/api/live/status","/api/devices")
BASE_POST=("/api/login","/api/logout","/api/agenda","/api/delete","/api/history","/api/live/memory/query")
SHARED_POST=("/api/current76/new","/api/current76/show","/api/current76/stop","/api/current76/speak","/api/live/settings")
FORMAL_GET=("/formal-web","/formal-web.js")
FORMAL_POST=tuple("/api/formal-web/"+v for v in ("open","close","text","speech","stop"))
PAID_POST=("/api/formal-web/paid/review","/api/formal-web/paid/send")
SHARED_PAID_POST=("/api/formal-web/open","/api/formal-web/close",*PAID_POST)
ASR="/api/live/asr"
ASR_MAX_BYTES=960000  # exact #309 MAX_PCM_BYTES, 30 s of 16 kHz mono PCM16
AVATAR_GET=("/api/live-avatar-pack","/live-stage-frame")
AVATAR_POST=tuple("/api/live/avatar/"+v for v in ("authorize","check","release"))
WORKER="/api/live/pc-bridge/exchange"
PROFILES=("internal","shared-pc","formal-web")
LONG=("/api/current76/new","/api/formal-web/text")
VOICE=("/api/current76/speak","/api/formal-web/speech")


def _need(ok,code):
    if not ok:raise ValueError(code)


def routes(profile,bridge=False,paid_web=False,avatar=False,asr=False):
    _need(profile in PROFILES and type(bridge) is bool and type(paid_web) is bool and type(avatar) is bool and type(asr) is bool,"edge_profile")
    _need(not bridge or profile in ("shared-pc","formal-web"),"edge_worker_scope")
    _need(not paid_web or profile in ("shared-pc","formal-web"),"edge_paid_scope")
    _need(not asr or profile=="shared-pc","edge_asr_scope")
    get=BASE_GET+(FORMAL_GET if profile=="formal-web" or paid_web else ())
    post=BASE_POST+(SHARED_POST if profile=="shared-pc" else FORMAL_POST if profile=="formal-web" else ())
    if paid_web:post+=SHARED_PAID_POST if profile=="shared-pc" else PAID_POST
    if asr:post+=(ASR,)
    if avatar:get+=AVATAR_GET;post+=AVATAR_POST
    if bridge:post+=(WORKER,)
    return get,post


def _port(value):_need(type(value) is int and 1024<=value<=65535,"edge_high_port_required")


def _tls(up,timeout):
    return f'''            proxy_next_upstream off;
            proxy_http_version 1.1;
            proxy_pass_request_headers off;
            proxy_set_header Host 127.0.0.1:{up};
            proxy_set_header Connection close;
            proxy_set_header Content-Length $content_length;
            proxy_set_header Content-Type $http_content_type;
            proxy_connect_timeout 3s;
            proxy_read_timeout {timeout}s;
            proxy_send_timeout 15s;
            proxy_buffering off;
            proxy_redirect off;
            proxy_ssl_protocols TLSv1.2 TLSv1.3;
            proxy_ssl_trusted_certificate upstream-ca.pem;
            proxy_ssl_name 127.0.0.1;
            proxy_ssl_server_name on;
            proxy_ssl_verify on;
            proxy_ssl_verify_depth 2;
            proxy_pass https://127.0.0.1:{up};
'''


def _browser(location,up,timeout,*,avatar_pack=False,asr=False):
    asr_policy=(f'''            default_type application/json;
            if ($http_content_type != "application/octet-stream") {{ return 415 '{{"error":"invalid_media_type"}}'; }}
            if ($http_x_amadeus_asr_consent != "recognize-current-pcm-draft-only") {{ return 403 '{{"error":"confirmation_required"}}'; }}
            if ($edge_cookie = "") {{ return 401 '{{"error":"unauthorized"}}'; }}
            if ($http_x_csrf_token = "") {{ return 403 '{{"error":"csrf_required"}}'; }}
            client_max_body_size {ASR_MAX_BYTES};
            client_body_buffer_size 960k;
            client_body_in_file_only off;
            proxy_set_header X-Amadeus-ASR-Consent $http_x_amadeus_asr_consent;
''' if asr else "")
    return f'''        location {location} {{
            if ($http_authorization != "") {{ return 403; }}
            limit_req zone=browser_ip burst=24 nodelay;
            limit_req zone=login_ip burst=2 nodelay;
            limit_req_status 429;
            limit_conn browser_conns {2 if asr else 12};
            limit_conn_status 429;
            proxy_set_header Origin $upstream_origin;
            proxy_set_header Cookie $edge_cookie;
            proxy_set_header X-CSRF-Token $http_x_csrf_token;
            proxy_set_header Sec-Fetch-Site $http_sec_fetch_site;
            proxy_set_header Sec-Fetch-Mode $http_sec_fetch_mode;
            proxy_set_header Sec-Fetch-Dest $http_sec_fetch_dest;
'''+("            proxy_set_header X-Amadeus-Avatar-Lease $http_x_amadeus_avatar_lease;\n" if avatar_pack else "")+asr_policy+_tls(up,timeout)+'''        }
'''


def _worker(up):
    return f'''        location = {WORKER} {{
            if ($worker_bearer = 0) {{ return 403; }}
            if ($browserless = 0) {{ return 403; }}
            client_max_body_size 4m;
            limit_req zone=worker_ip burst=12 nodelay;
            limit_req_status 429;
            limit_conn worker_conns 4;
            limit_conn_status 429;
            proxy_request_buffering off;
            proxy_set_header Authorization $http_authorization;
'''+_tls(up,25)+'''        }
'''


def render(public_ip, port, upstream, *, profile="internal", bridge=False, paid_web=False, avatar=False, asr=False,
           loopback_rehearsal=False, reuse_existing=False):
    """Render only. Public configs require an existing authority acknowledgement;
    it never verifies a live listener or grants any backend capability.
    """
    _port(port);_port(upstream);_need(port!=upstream,"edge_distinct_ports")
    _need(type(loopback_rehearsal) is bool and type(reuse_existing) is bool and type(public_ip) is str,"edge_inputs")
    if loopback_rehearsal:
        _need(public_ip=="127.0.0.1" and not reuse_existing,"edge_loopback_scope");bind=public_ip
    else:
        _need(reuse_existing,"edge_existing_listener_confirmation_required")
        addr=ipaddress.IPv4Address(public_ip)
        _need(str(addr)==public_ip and addr.is_global and not addr.is_multicast and not addr.is_unspecified,"edge_global_ipv4_required")
        bind="0.0.0.0"
    get,post=routes(profile,bridge,paid_web,avatar,asr)
    # Raw request line, not the normalized $uri. Reject query arguments, percent
    # encoded aliases, absolute-form URLs, repeated slashes and extra methods.
    exact=[f'        "~^{method} {path.replace(".","[.]")} HTTP/1[.][01]$" 1;'
           for method,paths in (("GET",get),("POST",post)) for path in paths]
    browser=[_browser("= "+p,upstream,130 if p in LONG else 50) for p in (*LONG,*VOICE) if p in post]
    if avatar:browser.append(_browser("= /api/live-avatar-pack",upstream,30,avatar_pack=True))
    if paid_web:browser.append(_browser("= /api/formal-web/paid/send",upstream,45))
    if asr:browser.append(_browser("= "+ASR,upstream,45,asr=True))
    browser.append(_browser("/",upstream,30))
    template=Path(__file__).with_name("nginx-formal-ip306.conf.in").read_text(encoding="utf8")
    # No user-provided config directives/file names. Only canonical literal
    # IPv4, bounded ports and fixed path groups enter the reviewed template.
    out=(template.replace("@BIND@",bind).replace("@HOST@",public_ip).replace("@HOST_PATTERN@",public_ip.replace(".","[.]")).replace("@PORT@",str(port)).replace("@UP@",str(upstream))
         .replace("@ROUTES@","\n".join(exact))
         .replace("@ASR_CONTENT@",'        "POST:/api/live/asr:application/octet-stream" 1;' if asr else "")
         .replace("@ASR_PERMISSIONS@",'        "/:camera=(), microphone=(self), geolocation=()" "camera=(), microphone=(self), geolocation=()";' if asr else "")
         .replace("@WORKER_ORIGIN@",'        "POST:0:'+WORKER+'" 1;' if bridge else "")
         .replace("@LOCATIONS@",(_worker(upstream) if bridge else "")+"".join(browser)))
    _need(not re.search(r"@[A-Z_]+@",out),"edge_unresolved_template")
    return out


def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__);sub=p.add_subparsers(dest="action",required=True)
    for name in ("render-existing","render-loopback"):
        child=sub.add_parser(name);child.add_argument("--port",type=int,required=True);child.add_argument("--upstream-port",type=int,required=True)
        child.add_argument("--profile",choices=PROFILES,required=True)
        child.add_argument("--allow-existing-pc-bridge",action="store_true")
        child.add_argument("--allow-reviewed-paid-web",action="store_true")
        child.add_argument("--allow-reviewed-avatar",action="store_true")
        child.add_argument("--allow-reviewed-asr",action="store_true")
        if name=="render-existing":
            child.add_argument("--public-ip",required=True);child.add_argument("--reuse-exact-existing-listener",action="store_true",required=True)
    a=p.parse_args(argv)
    try:
        local=a.action=="render-loopback"
        text=render("127.0.0.1" if local else a.public_ip,a.port,a.upstream_port,profile=a.profile,
                    bridge=a.allow_existing_pc_bridge,paid_web=a.allow_reviewed_paid_web,avatar=a.allow_reviewed_avatar,asr=a.allow_reviewed_asr,
                    loopback_rehearsal=local,reuse_existing=False if local else a.reuse_exact_existing_listener)
    except (OSError,ValueError,TypeError):p.exit(2,"Invalid formal edge inputs. Nothing installed or opened.\n")
    sys.stdout.write(text);return 0


if __name__=="__main__":raise SystemExit(main())
