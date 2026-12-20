"""Ship only reviewed public synthetic device enrollment material in one bounded JSON response."""
import argparse
import hashlib
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

ROOT=Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0,str(ROOT))
from amadeus.p9_named_trial import LIMIT as PROFILE_LIMIT, NAME, parse as parse_profile, fixed_hex
from amadeus.p9_private_editor import PROFILE_MODE as PRIVATE_PROFILE_MODE, private_ip
from amadeus.p9_lab import _unique, _reject_constant
from tools import p9_device_certificate as enrollment

MODE="p9-approved-loopback-device-v1"
PRIVATE_MODE="p9-approved-private-device-v1"

def resolve_profile(raw, private_trial):
    if not private_trial: return parse_profile(raw)
    if not 0<len(raw)<=PROFILE_LIMIT: raise ValueError("Invalid private profile size")
    data=json.loads(raw.decode("utf-8"),object_pairs_hook=_unique,parse_constant=_reject_constant)
    if (type(data) is not dict or set(data)!={"schema","mode","server_name","address","port","lineage","ca_sha256"}
        or type(data["schema"]) is not int or data["schema"]!=1 or data["mode"]!=PRIVATE_PROFILE_MODE
        or data["server_name"]!=NAME or type(data["port"]) is not int or not 1024<=data["port"]<=65535
        or not fixed_hex(data["lineage"],32) or not fixed_hex(data["ca_sha256"],64)
        or private_ip(data["address"])!=data["address"]):
        raise ValueError("Invalid explicit private trial profile")
    return data
LIMIT=24576


def bundle(openssl, workspace, request, profile, ca, *, request_pin=None, ca_pin=None, out=None, private_trial=False):
    enrollment.is_plain(profile)
    with profile.open("rb") as f:
        endpoint=resolve_profile(f.read(PROFILE_LIMIT+1),private_trial)
    server=enrollment.material(ca)
    server_pin=enrollment.fingerprint(server)
    if server_pin!=endpoint["ca_sha256"]:
        raise ValueError("Selected service CA does not match the reviewed profile")
    review=enrollment.approve(openssl,workspace,request)
    if review["authority_sha256"]==server_pin:
        raise ValueError("Use independent enrollment and service trust anchors")
    purpose=enrollment.tool(openssl,"x509","-noout","-in",ca,"-ext","basicConstraints")
    if b"CA:TRUE" not in purpose:
        raise ValueError("Expected explicit service CA trust anchor")
    enrollment.tool(openssl,"verify","-check_ss_sig","-no-CApath","-no-CAstore","-CAfile",ca,ca)
    info={"scope":"synthetic-explicit-private" if private_trial else "synthetic-loopback-only","request_sha256":review["request_sha256"],
          "issuer_sha256":review["authority_sha256"],"server_ca_sha256":server_pin,
          "endpoint":endpoint.get("address","127.0.0.1")+":"+str(endpoint["port"]),"expected_name":endpoint["server_name"],
          "expected_lineage":endpoint["lineage"]}
    if out is None:
        return {**info,"issued":False}
    if ca_pin!=server_pin or request_pin!=review["request_sha256"] or out.suffix.lower()!=".json":
        raise ValueError("Confirm independently checked request and service CA fingerprints")
    if out.exists() or out.is_symlink():
        raise FileExistsError("Choose a new response filename")
    # No child command uses a path or option read from the request/profile.
    with TemporaryDirectory(prefix="p9-public-response-") as temporary:
        chain=Path(temporary)/"approved.pem"
        issued=enrollment.approve(openssl,workspace,request,request_pin,chain)
        if issued["authority_sha256"]!=info["issuer_sha256"]:
            raise ValueError("Enrollment authority changed after review")
        public_chain=chain.read_bytes()
        if len(public_chain)>8192 or b"PRIVATE KEY" in public_chain:
            raise ValueError("Expected only the approved public chain")
        data={"schema":1,"mode":PRIVATE_MODE if private_trial else MODE,
              "request_sha256":issued["request_sha256"],
              "endpoint_profile":json.dumps(endpoint,sort_keys=True,separators=(",",":")),
              "client_chain_pem":public_chain.decode("ascii"),"server_ca_pem":server.decode("ascii")}
        raw=json.dumps(data,ensure_ascii=True,sort_keys=True,separators=(",",":")).encode("ascii")+b"\n"
        if len(raw)>LIMIT:
            raise ValueError("Public response is too large")
        with out.open("xb") as stream:
            stream.write(raw)
        return {**info,"issued":True,"ttl_hours":24,"bundle_sha256":hashlib.sha256(raw).hexdigest()}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--openssl",type=Path,default=Path("D:/Code/Git/mingw64/bin/openssl.exe"))
    sub=parser.add_subparsers(dest="op",required=True)
    for name in ("review","issue"):
        group=sub.add_parser(name)
        group.add_argument("--private-trial",action="store_true",help="explicit RFC1918 synthetic trial only")
        for key in ("workspace","request","profile","server-ca"):
            group.add_argument("--"+key,type=Path,required=True)
        if name=="issue":
            group.add_argument("--confirm-request-sha256",required=True)
            group.add_argument("--confirm-server-ca-sha256",required=True)
            group.add_argument("--out",type=Path,required=True)
    args=parser.parse_args()
    try:
        print(json.dumps(bundle(args.openssl,args.workspace,args.request,args.profile,args.server_ca,
            request_pin=getattr(args,"confirm_request_sha256",None),ca_pin=getattr(args,"confirm_server_ca_sha256",None),
            out=getattr(args,"out",None),private_trial=args.private_trial)))
        return 0
    except (OSError,ValueError,UnicodeError,RecursionError):
        print('{"error":"synthetic_public_response_refused"}')
        return 3


if __name__=="__main__":
    raise SystemExit(main())
