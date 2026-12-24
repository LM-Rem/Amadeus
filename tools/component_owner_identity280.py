"""Offline operator identity ceremony. No network; never outputs private keys.

Run --help for explicit commands. Production roots must be installed/pinned
independently by the owner, never sourced from a plan being evaluated.
"""
import argparse
import base64
import getpass
import json
import os
import subprocess
import sys
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from amadeus import web_component_formal_activation as a, web_component_formal_dual as d
from amadeus.web_component_persistent_host import _regular, _directory

ID_FORMAT="amadeus-owner-controlled-identity-v1"
ROLES=("root","owner","pc","cloud")
def need(cond,reason):
    if not cond: raise ValueError(reason)
def _read(path):
    path=_regular(Path(path));need(path.stat().st_size<=2*1024*1024,"identity_document_too_large")
    def unique(pairs):
        out={}
        for k,v in pairs:
            need(k not in out,"identity_duplicate_field");out[k]=v
        return out
    return json.loads(path.read_bytes().decode("utf8"),object_pairs_hook=unique,parse_constant=lambda _: (_ for _ in ()).throw(ValueError("identity_invalid_json")))
def _write_new(path,raw):
    p=Path(path);need(p.is_absolute() and p.resolve()==p and p.parent.is_dir(),"identity_output_path")
    fd=os.open(p,os.O_EXCL|os.O_CREAT|os.O_WRONLY,0o600)
    with os.fdopen(fd,"wb") as f:f.write(raw);f.flush();os.fsync(f.fileno())
def _pw(secret):
    need(type(secret) is str and 16<=len(secret)<=512 and secret.isascii() and secret.isprintable(),"identity_passphrase_16_to_512_printable_ascii")
    return secret.encode("ascii")+b"\n"
def _run(crypto,args,*,folder,secret):
    need(type(crypto) is a.OpenSSLVerifier and a._file_sha(crypto.path)==crypto.sha,"identity_untrusted_openssl")
    env={k:v for k,v in os.environ.items() if k.upper() in ("SYSTEMROOT","WINDIR","COMSPEC","PATH","PATHEXT","TMP","TEMP","TMPDIR")}
    env["PATH"]=str(crypto.path.parent)+os.pathsep+env.get("PATH","")
    p=subprocess.run([str(crypto.path),*map(str,args)],input=_pw(secret),stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,
                     cwd=folder,env=env,timeout=15,creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
    need(p.returncode==0,"identity_openssl_failed");return p.stdout
def generate(folder,role,crypto,secret):
    p=Path(folder);need(role in ROLES and p.is_absolute() and p.resolve()==p and p.parent.is_dir(),"identity_new_directory")
    _pw(secret);p.mkdir(mode=0o700,exist_ok=False)
    # Output is encrypted PKCS8 before any disk write; no plaintext temp key.
    pem=_run(crypto,("genpkey","-algorithm","ED25519","-aes-256-cbc","-pass","stdin"),folder=p,secret=secret)
    need(pem.startswith(b"-----BEGIN " + b"ENCRYPTED PRIVATE KEY" + b"-----") and len(pem)<8192,"identity_encryption_required")
    key=p/"private.pk8";_write_new(key,pem)
    der=_run(crypto,("pkey","-in",key,"-passin","stdin","-pubout","-outform","DER"),folder=p,secret=secret)
    pk=base64.b64encode(der).decode("ascii"); obj={"format":ID_FORMAT,"role":role,"authority":str(uuid4()),
          "domain":str(uuid4()),"public_key":pk,"spki_sha256":a._pin(pk)}
    _write_new(p/"public.json",(a._json(obj)+"\n").encode("ascii"));return obj
def identity(path,role):
    i=a._obj(_read(path),("format","role","authority","domain","public_key","spki_sha256"))
    need(i["format"]==ID_FORMAT and i["role"]==role and a._pin(i["public_key"])==a._hex(i["spki_sha256"]),"identity_invalid_public")
    a._uuid(i["authority"]);a._uuid(i["domain"]);return i
def installed_anchor(public,expected_pin):
    r=identity(public,"root")
    need(r["spki_sha256"]==a._hex(expected_pin),"identity_independent_pin_mismatch")
    return a.TrustAnchor(d.PURPOSE,r["authority"],r["public_key"],expected_pin)
class EncryptedIdentitySigner:
    """Caller supplies a protected secret callback; never reads env/argv/home."""
    def __init__(self,folder,role,expected_public_key,crypto,secret):
        self.folder=_directory(Path(folder),protected=True);self.identity=identity(self.folder/"public.json",role)
        self.key=_regular(self.folder/"private.pk8",protected=True)
        need(self.identity["public_key"]==expected_public_key and callable(secret) and type(crypto) is a.OpenSSLVerifier,"identity_mismatch")
        self.pk=expected_public_key;self.crypto=crypto;self.secret=secret
    def __call__(self,data):
        need(type(data) is bytes and data.startswith(b"Amadeus/s5/enrolled-dual-runtime/v1\0formal-production\0") and len(data)<1024*1024,"identity_domain")
        role=self.identity["role"];kind=data.split(b"\0",3)[2]
        need(kind in ({"root":(b"enrollment",),"owner":(b"boot-grant",)}.get(role) or (b"hello",b"hello-reply",b"confirm",b"confirmed")),"identity_role_scope")
        with TemporaryDirectory(prefix="amadeus-public-sign-input-") as t:
            t=Path(t);m=t/"public-input";m.write_bytes(data)
            sig=_run(self.crypto,("pkeyutl","-sign","-inkey",self.key,"-passin","stdin","-rawin","-in",m),folder=t,secret=self.secret()).hex()
        self.crypto.verify(self.pk,data,sig);return sig
def _metadata(x,node):
    a._obj(x,("node","pair","epoch","initial","server_lane","config_sha256","evidence_sha256"))
    need(x["node"]==node and a._uuid(x["pair"])!=a._uuid(x["epoch"]),"identity_metadata_node")
    d.dual._state(x["initial"]);lane=a._obj(x["server_lane"],("ca_pin","server_pin","client_pin"))
    for v in lane.values():a._hex(v)
    for k in ("config_sha256","evidence_sha256"):a._hex(x[k])
    return x
def prepare(kind,*,root_public,root_pin,metadata,from_ms,until_ms,role_public=None,signed_enrollment=None,crypto=None):
    anchor=installed_anchor(root_public,root_pin)
    m={n:_metadata(metadata[n],n) for n in a.NODES}
    pc,cl=m["pc"],m["cloud"]
    need((pc["pair"],pc["epoch"])==(cl["pair"],cl["epoch"]),"identity_metadata_disagrees")
    now=d._now()
    need(a._n(from_ms)<=now<a._n(until_ms),"identity_inactive_proposal")
    if kind=="enrollment":
        a._obj(role_public,("owner","cloud","pc"));roles={}
        for n,path in role_public.items():
            i=identity(path,n);roles[n]={"authority":i["authority"],"domain":i["domain"],"key":i["public_key"]}
        p={"format":d.FORMAT,"purpose":d.PURPOSE,"root":anchor.authority,"pair":pc["pair"],"epoch":pc["epoch"],
           "roles":roles,"lanes":{n:m[n]["server_lane"] for n in a.NODES},"initial":{n:m[n]["initial"] for n in a.NODES},
           "from_ms":from_ms,"until_ms":until_ms}
        d.enrollment_shape(anchor,p,now);return p
    need(kind=="boot-grant" and type(crypto) is a.OpenSSLVerifier,"identity_signed_enrollment_required")
    e=a._envelope(signed_enrollment);d.enrollment_shape(anchor,e,now)
    crypto.verify(anchor.public_key,d.message("enrollment",e),signed_enrollment["signature"])
    need((e["pair"],e["epoch"])==(pc["pair"],pc["epoch"]) and from_ms>=e["from_ms"] and until_ms<=e["until_ms"] and
         all(a._same(e["initial"][n],m[n]["initial"]) and a._same(e["lanes"][n],m[n]["server_lane"]) for n in a.NODES),"identity_metadata_disagrees")
    return {"format":d.FORMAT,"purpose":d.PURPOSE,"enrollment":a.digest(signed_enrollment),"pair":pc["pair"],"epoch":pc["epoch"],
            "approval":str(uuid4()),"scope":d.SCOPE,"risk_text":d.dual.RISK_STATEMENT,
            "config_sha256":{n:m[n]["config_sha256"] for n in a.NODES},"evidence_sha256":{n:m[n]["evidence_sha256"] for n in a.NODES},
            "from_ms":from_ms,"until_ms":until_ms,"channels":[],"migration":False}

def preview(kind,p):
    if kind=="enrollment":
        a._obj(p,("format","purpose","root","pair","epoch","roles","lanes","initial","from_ms","until_ms"))
        rows={k:{"authority":v["authority"],"domain":v["domain"],"spki_sha256":a._pin(v["key"])} for k,v in a._obj(p["roles"],("owner","pc","cloud")).items()}
        lanes=a._obj(p["lanes"],a.NODES)
        for lane in lanes.values():
            for value in a._obj(lane,("server_pin","client_pin","ca_pin")).values():a._hex(value)
        for state in a._obj(p["initial"],a.NODES).values():d.dual._state(state)
        short={"roles":rows,"lanes":lanes,"initial_states_sha256":a.digest(p["initial"]),"root_authority":p["root"]}
    else:
        need(kind=="boot-grant","identity_kind"); a._obj(p,d.GRANT_KEYS)
        need(p["risk_text"]==d.dual.RISK_STATEMENT and p["scope"]==d.SCOPE and p["channels"]==[] and p["migration"] is False,"identity_scope")
        d._field_digests(p["config_sha256"]);d._field_digests(p["evidence_sha256"]);a._uuid(p["approval"]);a._hex(p["enrollment"])
        short={k:p[k] for k in ("enrollment","approval","scope","risk_text","config_sha256","evidence_sha256","channels","migration")}
    need(p["format"]==d.FORMAT and p["purpose"]==d.PURPOSE,"identity_purpose")
    return {"kind":kind,"pair":a._uuid(p["pair"]),"epoch":a._uuid(p["epoch"]),
            "from_ms":a._n(p["from_ms"]),"until_ms":a._n(p["until_ms"]),
            **short,"confirm_sha256":sha256(d.message(kind,p)).hexdigest()}
def sign_proposal(kind,p,folder,crypto,secret,confirm,*,trusted_root,root_pin,enrollment=None):
    view=preview(kind,p)
    need(view["confirm_sha256"]==a._hex(confirm),"identity_exact_confirmation_required")
    anchor=installed_anchor(trusted_root,root_pin);now=d._now()
    if kind=="enrollment":
        d.enrollment_shape(anchor,p,now);pk=anchor.public_key
    else:
        e=a._envelope(enrollment);d.enrollment_shape(anchor,e,now)
        crypto.verify(anchor.public_key,d.message("enrollment",e),enrollment["signature"])
        pk=e["roles"]["owner"]["key"]
    signer=EncryptedIdentitySigner(folder,"root" if kind=="enrollment" else "owner",pk,crypto,secret)
    if kind=="boot-grant":need(signer.identity["authority"]==e["roles"]["owner"]["authority"],"identity_owner_authority")
    env={"payload":p,"signature":signer(d.message(kind,p))}
    if kind=="boot-grant":d.FormalDualProfile(anchor,enrollment,env,crypto).validate(now)
    return env
def _ask(new=False):
    # getpass fallback may echo a passphrase when stdin isn't a terminal.
    # Refuse such invocation instead of prompting or consuming ordinary pipes.
    need(sys.stdin.isatty() and sys.stderr.isatty(),"identity_interactive_terminal_required")
    s=getpass.getpass("Private-key passphrase (16+ printable ASCII, hidden): ")
    if new:need(s==getpass.getpass("Repeat passphrase: "),"identity_passphrase_mismatch")
    _pw(s);return s
def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__);sub=p.add_subparsers(dest="action",required=True)
    gen=sub.add_parser("keygen");gen.add_argument("--role",choices=ROLES,required=True);gen.add_argument("--new-directory",required=True)
    prep=sub.add_parser("prepare")
    prep.add_argument("--kind",choices=("enrollment","boot-grant"),required=True)
    for arg in ("root-public","root-pin","pc-metadata","cloud-metadata","out-new"):
        prep.add_argument("--"+arg,required=True)
    for arg in ("owner-public","pc-public","cloud-public","signed-enrollment","openssl","openssl-sha256"):
        prep.add_argument("--"+arg)
    prep.add_argument("--from-ms",type=int,required=True);prep.add_argument("--until-ms",type=int,required=True)
    show=sub.add_parser("inspect")
    sign=sub.add_parser("sign")
    for s in (show,sign):
        s.add_argument("--kind",choices=("enrollment","boot-grant"),required=True);s.add_argument("--proposal",required=True)
    for s in (gen,sign):
        s.add_argument("--openssl",required=True);s.add_argument("--openssl-sha256",required=True)
    for arg in ("key-directory","root-public","root-pin","confirm-sha256","out-new"):sign.add_argument("--"+arg,required=True)
    sign.add_argument("--signed-enrollment")
    x=p.parse_args(argv)
    try:
        if x.action=="inspect": result=preview(x.kind,_read(x.proposal))
        elif x.action=="prepare":
            role_docs={n:getattr(x,n+"_public") for n in ("owner","pc","cloud")}
            need((all(role_docs.values()) and x.signed_enrollment is None and x.openssl is None and x.openssl_sha256 is None) if x.kind=="enrollment"
                 else (not any(role_docs.values()) and x.signed_enrollment and x.openssl and x.openssl_sha256),"identity_prepare_arguments")
            payload=prepare(x.kind,root_public=x.root_public,root_pin=x.root_pin,metadata={n:_read(getattr(x,n+"_metadata")) for n in a.NODES},
                from_ms=x.from_ms,until_ms=x.until_ms,role_public=role_docs,
                signed_enrollment=_read(x.signed_enrollment) if x.signed_enrollment else None,
                crypto=a.OpenSSLVerifier(Path(x.openssl),x.openssl_sha256) if x.openssl else None)
            _write_new(x.out_new,(a._json(payload)+"\n").encode("ascii"));result=preview(x.kind,payload)
        else:
            crypto=a.OpenSSLVerifier(Path(x.openssl),x.openssl_sha256)
            if x.action=="keygen":result=generate(x.new_directory,x.role,crypto,_ask(new=True))
            else:
                obj=_read(x.proposal)
                need(x.confirm_sha256==preview(x.kind,obj)["confirm_sha256"],"identity_exact_confirmation_required")
                en=_read(x.signed_enrollment) if x.signed_enrollment else None
                need((x.kind=="boot-grant")==bool(en),"identity_signed_enrollment_required")
                env=sign_proposal(x.kind,obj,x.key_directory,crypto,_ask,x.confirm_sha256,trusted_root=x.root_public,root_pin=x.root_pin,enrollment=en)
                _write_new(x.out_new,(a._json(env)+"\n").encode("ascii"))
                result={"signed":x.kind,"public_envelope_sha256":a.digest(env),"external_channels_authorized":False}
        print(json.dumps(result,ensure_ascii=True));return 0
    except (ValueError,TypeError,KeyError,AttributeError,OSError,subprocess.SubprocessError) as error:
        v=str(error);print(json.dumps({"ok":False,"code":v if v.isascii() and v.replace("_","").isalnum() and len(v)<90 else "identity_command_refused"}))
        return 1
if __name__=="__main__":raise SystemExit(main())
