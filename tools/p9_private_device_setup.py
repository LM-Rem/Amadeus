"""Offline preparation and manual approval for an isolated P9 private-device pilot."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import secrets
import shutil
import sqlite3
import subprocess
import sys
from contextlib import closing
from tempfile import TemporaryDirectory

ROOT=Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path: sys.path.insert(0,str(ROOT))
from amadeus.p9_private_editor import PROFILE_MODE, private_ip
from amadeus.p9_named_trial import NAME
from tools import p9_device_approval_bundle as approval
from tools import p9_device_certificate as cert

SERVICE_SHA="5514c6c1940f2b2e41e0a9261679f3d031896d7948267c4298109439e2dbc93a"
PROGRAM="Amadeus-P9-Private-Editor.pyz"
PLAN="private-device-plan.json"
MODE="p9-private-device-setup-v1"


def resolve_service(supplied):
    if supplied is None:
        sibling=Path(sys.argv[0]).resolve().parent/PROGRAM
        supplied=sibling if sibling.is_file() else ROOT/"build/p9-private-editor"/PROGRAM
    path=Path(supplied).absolute()
    cert.is_plain(path)
    with path.open("rb") as stream:
        if hashlib.file_digest(stream,"sha256").hexdigest()!=SERVICE_SHA:
            raise ValueError("Use the original reviewed #69 private service")
    return path


def call_service(service,*args):
    result=subprocess.run([sys.executable,"-I","-B",str(service),*map(str,args)],stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE,check=False,timeout=20)
    if result.returncode:
        raise ValueError("Packaged private service rejected offline preparation")
    return json.loads(result.stdout)


def valid_plan(plan):
    if (type(plan) is not dict or set(plan)!={"mode","address","port","desktop","mobile"}
        or plan["mode"]!=MODE or type(plan["port"]) is not int or not 1024<=plan["port"]<=65535):
        raise ValueError("Not a synthetic private-device plan")
    for label in ("address","desktop","mobile"):
        if private_ip(plan[label])!=plan[label]: raise ValueError("Use an exact RFC1918 address")
    if plan["desktop"]==plan["mobile"] or plan["address"]==plan["mobile"]:
        raise ValueError("Service and independent phone addresses must be exact and distinct")


def read_plan(work):
    cert.is_plain(work,directory=True)
    path=work/PLAN
    cert.is_plain(path)
    with path.open("rb") as stream:
        raw=stream.read(4097)
    if len(raw)>4096: raise ValueError("Unexpected plan length")
    data=json.loads(raw)
    valid_plan(data)
    return data


def issue_local(openssl,directory,name,ca,ca_key,common_name,server_address=None):
    key=directory/(name+".key")
    leaf=directory/(name+".pem")
    if key.exists() or leaf.exists():
        raise ValueError("Refuse to overwrite any existing key/certificate")
    with TemporaryDirectory() as temporary:
        transient=Path(temporary)
        csr=transient/"synthetic.csr"
        ext=transient/"extensions.cnf"
        ext.write_text("basicConstraints=critical,CA:FALSE\nkeyUsage=critical,digitalSignature\n"+
            (f"extendedKeyUsage=serverAuth\nsubjectAltName=IP:{server_address},DNS:{NAME}\n"
             if server_address is not None else "extendedKeyUsage=critical,clientAuth\n"),encoding="ascii")
        cert.tool(openssl,"req","-new","-newkey","ec","-pkeyopt","ec_paramgen_curve:prime256v1",
            "-nodes","-subj",f"/CN={common_name}","-keyout",key,"-out",csr)
        cert.tool(openssl,"x509","-req","-in",csr,"-days","1","-sha256","-CA",ca,"-CAkey",ca_key,
            "-set_serial","0x"+secrets.token_hex(16),"-extfile",ext,"-out",leaf)


def prepare(service,openssl,work,plan):
    valid_plan(plan)
    work.mkdir(mode=0o700,exist_ok=False)
    cert.is_plain(work,directory=True)
    backend=work/"service"
    call_service(service,"init","--workspace",backend)
    issuer=work/"device-issuer"
    cert.new_workspace(openssl,issuer)
    ca=work/"server-ca.pem"
    # The short-lived issuer's key is scoped to this local workdir and removed after the leaf is created.
    with TemporaryDirectory(dir=work,prefix="server-issuer-") as temp:
        ca_key=Path(temp)/"authority.key"
        cert.tool(openssl,"req","-x509","-newkey","ec","-pkeyopt","ec_paramgen_curve:prime256v1","-nodes","-days","2",
                 "-sha256","-subj","/CN=Amadeus P9 Synthetic Private Server Authority",
                 "-addext","basicConstraints=critical,CA:TRUE,pathlen:0","-addext","keyUsage=critical,keyCertSign,cRLSign",
                 "-keyout",ca_key,"-out",ca)
        issue_local(openssl,backend/"server","server",ca,ca_key,"Synthetic private trial server",plan["address"])
    (backend/"server/client-ca.pem").write_bytes(cert.material(issuer/cert.CA))
    desktop=work/"desktop"
    desktop.mkdir(mode=0o700)
    issue_local(openssl,desktop,"client",issuer/cert.CA,issuer/cert.KEY,"Synthetic private trial desktop")
    (desktop/"server-ca.pem").write_bytes(cert.material(ca))
    with (work/PLAN).open("x",encoding="ascii") as handle:
        json.dump(plan,handle,sort_keys=True)
    return {"scope":"synthetic-explicit-private","state":"awaiting-device-approval","listen_started":False,
            "endpoint":plan["address"]+":"+str(plan["port"]),"expected_name":NAME,"server_ca_sha256":cert.fingerprint(cert.material(ca))}


def planned_profile(work,plan):
    db=work/"service/state/p9-fixtures.sqlite3"
    cert.is_plain(db)
    uri=db.as_uri()+"?mode=ro"
    with closing(sqlite3.connect(uri,uri=True)) as conn:
        row=conn.execute("select epoch from metadata").fetchone()
    if not row: raise ValueError("Private ledger not initialized")
    return {"schema":1,"mode":PROFILE_MODE,"server_name":NAME,"address":plan["address"],
            "port":plan["port"],"lineage":row[0],"ca_sha256":cert.fingerprint(cert.material(work/"server-ca.pem"))}


def finish(service,openssl,work,request,confirm_request=None,confirm_ca=None,out=None):
    plan=read_plan(work)
    backend=work/"service"
    client_ca=work/"server-ca.pem"
    profile=planned_profile(work,plan)
    if out is not None and (out.suffix.lower()!=".json" or work.resolve() in out.resolve().parents
                            or out.exists() or out.is_symlink()):
        raise ValueError("Choose a new public JSON outside the private workdir")
    with TemporaryDirectory(dir=work,prefix="public-review-") as temporary:
        stage=Path(temporary)
        profile_input=stage/"proposed.json"
        profile_input.write_text(json.dumps(profile),encoding="ascii")
        payload=stage/"approved-response.json"
        result=approval.bundle(openssl,work/"device-issuer",request,profile_input,client_ca,
                               request_pin=confirm_request,ca_pin=confirm_ca,out=payload if out is not None else None,
                               private_trial=True)
        if out is None: return {**result,"listen_started":False}
        leaf=stage/"phone-public-leaf.pem"
        reply=json.loads(payload.read_bytes())
        leaf.write_bytes(reply["client_chain_pem"].split("-----END CERTIFICATE-----",1)[0].encode("ascii")+
                         b"-----END CERTIFICATE-----\n")
        call_service(service,"make-config","--workspace",backend,"--address",plan["address"],"--port",plan["port"],
            "--desktop-ip",plan["desktop"],"--editor-ip",plan["mobile"],"--desktop-cert",work/"desktop/client.pem",
            "--editor-cert",leaf)
        verified=call_service(service,"preflight","--workspace",backend)
        if verified.get("preflight")!="passed" or verified.get("network_checked") is not False:
            raise ValueError("Offline packaged preflight failed")
        final_profile=stage/"verified.json"
        call_service(service,"export-profile","--workspace",backend,"--server-ca",client_ca,"--output",final_profile)
        if json.loads(final_profile.read_bytes())!=profile:
            raise ValueError("Service profile differs from user-reviewed endpoint")
        with out.open("xb") as public:
            public.write(payload.read_bytes())
        return {**result,"preflight":"passed","listen_started":False}


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--service",type=Path)
    default=Path("D:/Code/Git/mingw64/bin/openssl.exe") if os.name=="nt" else Path("/usr/bin/openssl")
    parser.add_argument("--openssl",type=Path,default=default if default.is_file() else Path(shutil.which("openssl") or "openssl"))
    sub=parser.add_subparsers(dest="operation",required=True)
    for name in ("prepare","review","approve"):
        cmd=sub.add_parser(name)
        cmd.add_argument("--workspace",type=Path,required=True)
        if name=="prepare":
            cmd.add_argument("--address",required=True)
            cmd.add_argument("--port",type=int,required=True)
            cmd.add_argument("--desktop-ip",required=True)
            cmd.add_argument("--mobile-ip",required=True)
        else:
            cmd.add_argument("--request",type=Path,required=True)
        if name=="approve":
            cmd.add_argument("--confirm-request-sha256",required=True)
            cmd.add_argument("--confirm-server-ca-sha256",required=True)
            cmd.add_argument("--out",type=Path,required=True)
    arg=parser.parse_args(argv)
    if os.name!="nt": os.umask(0o077)
    try:
        service=resolve_service(arg.service)
        work=arg.workspace.absolute()
        if arg.operation=="prepare":
            result=prepare(service,arg.openssl,work,{"mode":MODE,"address":arg.address,"port":arg.port,
                                                    "desktop":arg.desktop_ip,"mobile":arg.mobile_ip})
        else:
            result=finish(service,arg.openssl,work,arg.request,
                getattr(arg,"confirm_request_sha256",None),getattr(arg,"confirm_server_ca_sha256",None),getattr(arg,"out",None))
        print(json.dumps(result))
        return 0
    except (OSError,ValueError,TypeError,sqlite3.Error,subprocess.SubprocessError):
        print('{"error":"offline_private_device_setup_refused","listen_started":false}')
        return 3


if __name__=="__main__":
    raise SystemExit(main())
