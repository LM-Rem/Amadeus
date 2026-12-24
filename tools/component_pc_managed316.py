"""Windows CurrentUser-managed PC node key, not an offline recovery key.

All actual operations require an explicit new private directory. A random
password never appears on output, command line, environment, or disk in clear.
The existing authorized #282 binder calls bind_managed_runtime ONLY after
validating the installed owner enrollment and boot grant. This module does
not accept an arbitrary CLI grant/scope to bind credentials.
"""
from pathlib import Path
from hashlib import sha256
from uuid import UUID
import base64,json,os,re,secrets,subprocess,sys,argparse

from . import component_owner_identity280 as ids
from . import component_identity_workflow295 as paths
from amadeus import web_component_formal_activation as a
from amadeus.web_pc_bridge import _dpapi_protect,_dpapi_unprotect
from amadeus.web_component_operator_binding import canonical,_read
from amadeus.web_component_operator_services import _valid_secrets

FMT="amadeus-managed-pc-316-v1"
WRAPPED="managed-node.dpapi"
# Public PEM envelope type label, not a key or secret.
HDR=b"-----BEGIN "+b"ENCRYPTED PRIVATE KEY-----"
def need(x,c):
    if not x:raise ValueError(c)
def _require_windows():
    need(os.name=="nt","managed_pc_windows_only")
def _machine_pin():
    # Independent local machine binding complements Windows CurrentUser
    # DPAPI. No identifier is printed or exported in the public summary.
    _require_windows()
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,r"SOFTWARE\Microsoft\Cryptography",0,
                            winreg.KEY_READ|getattr(winreg,"KEY_WOW64_64KEY",0)) as k:
            value,typ=winreg.QueryValueEx(k,"MachineGuid")
        need(typ==winreg.REG_SZ and type(value) is str,"managed_pc_machine_identity")
        raw=str(UUID(value)).encode("ascii")
        return sha256(b"Amadeus/managed-pc-machine/v1\0"+raw).hexdigest()
    except (OSError,ValueError):raise ValueError("managed_pc_machine_identity") from None

def _file(path,cap):
    data,_=_read(path,cap);return data
def _identity(folder):
    folder=paths.outside(folder)
    public=folder/"public.json";key=folder/"private.pk8"
    paths.protect(folder,public,key)
    doc=ids.identity(public,"pc")
    pub=_file(public,16384);enc=_file(key,8192)
    need(enc.startswith(HDR+b"\n") or enc.startswith(HDR+b"\r\n"),"managed_pc_encrypted_pkcs8_required")
    b={"path":str(folder),"role":"pc","authority":doc["authority"],"domain":doc["domain"],
       "spki_sha256":doc["spki_sha256"],"key_sha256":sha256(enc).hexdigest(),"public_sha256":sha256(pub).hexdigest()}
    return folder,doc,b,pub,enc

def _verify_key(folder,doc,crypto,secret):
    # Validate actual encrypted key unlock and Ed25519 SPKI, then prove the
    # exact existing runtime signer can produce a verified offline signature.
    der=ids._run(crypto,("pkey","-in",folder/"private.pk8","-passin","stdin","-pubout","-outform","DER"),folder=folder,secret=secret)
    need(base64.b64encode(der).decode("ascii")==doc["public_key"],"managed_pc_key_mismatch")
    signer=ids.EncryptedIdentitySigner(folder,"pc",doc["public_key"],crypto,lambda:secret)
    probe=b"Amadeus/s5/enrolled-dual-runtime/v1\0formal-production\0hello\0"+b"managed-pc-offline-probe-"+secrets.token_bytes(32)
    sig=signer(probe);crypto.verify(doc["public_key"],probe,sig)

def _seal(folder,doc,b,secret,crypto):
    _require_windows();ids._pw(secret)
    _verify_key(folder,doc,crypto,secret)
    obj={"format":FMT,"machine":_machine_pin(),"identity":b,"secret":secret}
    wrapped=_dpapi_protect(canonical(obj))
    need(type(wrapped) is bytes and 0<len(wrapped)<=32768 and secret.encode("ascii") not in wrapped,"managed_pc_wrap_failed")
    # Prove a CurrentUser decrypt round trip before publishing this binding.
    need(_dpapi_unprotect(wrapped)==canonical(obj),"managed_pc_wrap_failed")
    need(_identity(folder)[2]==b,"managed_pc_identity_drift")
    target=folder/WRAPPED
    ids._write_new(target,wrapped);paths.protect(target)
    return _summary(doc)

def _summary(doc):
    return {"managed":True,"role":"pc","authority":doc["authority"],"domain":doc["domain"],
            "spki_sha256":doc["spki_sha256"],"private_key_exported":False,"secret_displayed":False,"service_started":False}

def _preflight(folder,crypto):
    _require_windows()
    folder=paths.preflight_new(folder,crypto)
    # Before producing an identity, verify Windows local account and DPAPI
    # support with disposable nonidentity random bytes.
    _machine_pin();probe=secrets.token_bytes(32)
    need(_dpapi_unprotect(_dpapi_protect(probe))==probe,"managed_pc_dpapi_preflight")
    return folder

def create_managed(identity_dir,crypto):
    """New unregistered PC role; never replaces an already made identity."""
    folder=_preflight(identity_dir,crypto);secret=secrets.token_urlsafe(48)
    doc=ids.generate(folder,"pc",crypto,secret)
    p,actual,b,_,_=_identity(folder);need(doc==actual,"managed_pc_new_identity_drift")
    return _seal(p,actual,b,secret,crypto)

def _rekey(crypto,old_key,new_cwd,old_secret,new_secret):
    # OpenSSL passin/passout share stdin: first line decrypts the old key and
    # second line encrypts the new PKCS8. Stdout is encrypted PKCS8 only.
    need(type(crypto) is a.OpenSSLVerifier and a._file_sha(crypto.path)==crypto.sha,"managed_pc_untrusted_openssl")
    env={k:v for k,v in os.environ.items() if k.upper() in ("SYSTEMROOT","WINDIR","COMSPEC","PATH","PATHEXT","TMP","TEMP","TMPDIR")}
    env["PATH"]=str(crypto.path.parent)+os.pathsep+env.get("PATH","")
    args=[str(crypto.path),"pkcs8","-topk8","-in",str(old_key),"-v2","aes-256-cbc","-iter","200000","-passin","stdin","-passout","stdin"]
    try:
        r=subprocess.run(args,input=ids._pw(old_secret)+ids._pw(new_secret),stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,
                         cwd=new_cwd,env=env,timeout=20,creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
    except (OSError,subprocess.TimeoutExpired):raise ValueError("managed_pc_rekey_failed") from None
    need(r.returncode==0 and r.stdout.startswith(HDR) and 0<len(r.stdout)<8192
         and old_secret.encode("ascii") not in r.stdout and new_secret.encode("ascii") not in r.stdout,"managed_pc_rekey_failed")
    return r.stdout

def migrate_managed(old_dir,new_dir,crypto,old_secret_callable):
    """Optional exact-identity migration. Old encrypted key/public manifest
    remain untouched, even if any later step fails. Not needed for a newly
    unregistered node; deliberately not an implicit default."""
    target=_preflight(new_dir,crypto);old,old_doc,b,pub,enc=_identity(old_dir)
    need(old!=target and old not in target.parents and target not in old.parents and callable(old_secret_callable),"managed_pc_distinct_migration")
    before=old_secret_callable();ids._pw(before);_verify_key(old,old_doc,crypto,before)
    secret=secrets.token_urlsafe(48);cipher=_rekey(crypto,old/"private.pk8",target.parent,before,secret)
    need(cipher!=enc and _identity(old)[2]==b,"managed_pc_old_identity_changed")
    target.mkdir(mode=0o700,exist_ok=False);paths.protect(target)
    ids._write_new(target/"private.pk8",cipher);ids._write_new(target/"public.json",pub)
    p,doc,new_binding,_,_=_identity(target);need(doc==old_doc,"managed_pc_migration_identity_changed")
    result=_seal(p,doc,new_binding,secret,crypto)
    need(_identity(old)[2]==b,"managed_pc_old_identity_changed")
    return dict(result,original_modified=False,migrated_same_identity=True)

def _load_managed(folder,expected_public_key,crypto):
    _require_windows()
    p,doc,b,_,_=_identity(folder);need(doc["public_key"]==expected_public_key,"managed_pc_enrollment_key_mismatch")
    wrapped=p/WRAPPED;paths.protect(wrapped)
    try:
        from tools.component_control_boot282 import json_bytes
        obj=json_bytes(_dpapi_unprotect(_file(wrapped,32768)))
    except (OSError,ValueError,TypeError,UnicodeError):raise ValueError("managed_pc_unprotect_refused") from None
    need(type(obj) is dict and set(obj)=={"format","machine","identity","secret"} and
         obj["format"]==FMT and obj["machine"]==_machine_pin() and obj["identity"]==b,"managed_pc_binding_mismatch")
    secret=obj["secret"];ids._pw(secret);_verify_key(p,doc,crypto,secret)
    need(_identity(p)[2]==b,"managed_pc_identity_drift");return secret

def _scope(s):
    need(type(s) is dict and set(s)=={"node","pair","epoch","root_pin"} and s["node"]=="pc","managed_pc_runtime_scope")
    need(all(type(s[k]) is str and str(UUID(s[k]))==s[k] for k in ("pair","epoch")) and s["pair"]!=s["epoch"]
         and type(s["root_pin"]) is str and re.fullmatch("[a-f0-9]{64}",s["root_pin"]),"managed_pc_runtime_scope")
    return s

def _credentials_folder():
    home=Path.home().resolve()/"AppData"/"Local"
    paths.canonical(home);need(home.is_dir(),"managed_pc_user_local_required")
    return home/"Amadeus-Control282"

def bind_managed_runtime(scope,device_identity,expected_public_key,crypto,login_secret_callable):
    """Trusted already-authorized #282 binder hook. No scope/approval is
    inferred here. The ordinary launcher recognizes an explicit extension of its original
    DPAPI credential schema; only the existing PC signer sees the random
    unlock. The offline owner/root/recovery passphrase is never requested.
    """
    _require_windows();s=_scope(scope)
    need(callable(login_secret_callable),"managed_pc_login_required")
    folder=paths.canonical(_credentials_folder())
    target=folder/("credentials-"+s["epoch"]+".dpapi")
    if folder.exists():paths.protect(folder)
    need(not os.path.lexists(target),"managed_pc_runtime_credentials_exist")
    secret=_load_managed(device_identity,expected_public_key,crypto)
    login=login_secret_callable()
    vals=list(_valid_secrets([secret,login]))
    obj={"scope":s,"secrets":vals,"managed":FMT};raw=canonical(obj);enc=_dpapi_protect(raw)
    need(type(enc) is bytes and 0<len(enc)<=32768 and secret.encode("ascii") not in enc and
         login.encode("utf8") not in enc and _dpapi_unprotect(enc)==raw,"managed_pc_runtime_wrap_failed")
    if not folder.exists():folder.mkdir(mode=0o700,exist_ok=False)
    paths.protect(folder);ids._write_new(target,enc);paths.protect(target)
    return {"saved":True,"node_managed":True,"runtime_schema_versioned":True,"service_started":False}

def validate_managed_runtime(scope,device_identity,expected_public_key,crypto,plain_package):
    """Mandatory for the explicit managed DPAPI version at every cold start.
    Never a shell/environment credential; verify the signed identity and
    local machine-bound inner record AGAIN, then return normal signer/login.
    """
    _require_windows();s=_scope(scope)
    need(type(plain_package) is dict and set(plain_package)=={"scope","secrets","managed"} and
         plain_package["scope"]==s and plain_package["managed"]==FMT,"managed_pc_runtime_binding")
    vals=_valid_secrets(plain_package["secrets"]);ids._pw(vals[0])
    stored=_load_managed(device_identity,expected_public_key,crypto)
    from hmac import compare_digest
    need(compare_digest(stored,vals[0]),"managed_pc_runtime_unlock_mismatch")
    return vals

def main(argv=None):
    cli=argparse.ArgumentParser(description=__doc__);sub=cli.add_subparsers(dest="act",required=True)
    for n in ("create","migrate"):
        p=sub.add_parser(n);p.add_argument("--new-identity",required=True)
        p.add_argument("--openssl",required=True);p.add_argument("--openssl-sha256",required=True)
        p.add_argument("--confirm-private-managed-pc",action="store_true",required=True)
        if n=="migrate":p.add_argument("--old-identity",required=True)
    q=cli.parse_args(argv)
    try:
        _require_windows()
        crypto=a.OpenSSLVerifier(q.openssl,q.openssl_sha256)
        if q.act=="create":r=create_managed(q.new_identity,crypto)
        else:
            paths.terminal()
            r=migrate_managed(q.old_identity,q.new_identity,crypto,lambda:paths.ask("existing PC node (once)"))
        print(json.dumps(r));return 0
    except (ValueError,OSError,TypeError,KeyError,AttributeError,subprocess.TimeoutExpired):
        print('{"managed":false,"error":"managed_pc_refused","service_started":false}')
        return 1
if __name__=="__main__":raise SystemExit(main())

