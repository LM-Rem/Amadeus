"""Offline TLS commissioning: host-local runtime keys, CSR transfer, dedicated CAs.
No connection, system trust, old certificate, service, identity key or port change.
"""
import argparse
import base64
from copy import deepcopy
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import ssl
import subprocess
import tempfile
import uuid
from . import component_identity_workflow295 as wf
from . import component_owner_identity280 as ids
from amadeus import web_component_formal_activation as auth
from amadeus.p9_pilot import certificate_id
HOSTS=("pc","cloud")
LANES={
 "browser-pc":(("browser-pc","pc","server"),),
 "browser-cloud":(("browser-cloud","cloud","server"),),
 "native-sync":(("native-cloud-server","cloud","server"),("native-pc-client","pc","client")),
 "admit-pc":(("admit-pc-server","pc","server"),("admit-pc-client","cloud","client")),
 "admit-cloud":(("admit-cloud-server","cloud","server"),("admit-cloud-client","pc","client")),
}
ROLE={r:(lane,node,use) for lane,rows in LANES.items() for r,node,use in rows}
REQ="amadeus-tls-csr-304-v1";ISS="amadeus-tls-issued-304-v1";CAP=512*1024
def need(x,c):
    if not x:raise ValueError(c)
def sha(b):return sha256(b).hexdigest()
def json_raw(x):return (auth._json(x)+"\n").encode("ascii")
def roles(node):return tuple(r for r,(_,n,_) in ROLE.items() if n==node)
def fresh(path):
    p=wf.canonical(path);need(p.parent.is_dir() and not os.path.lexists(p),"tls304_new_file_required");return p
def public_bytes(path,pin=None):
    p=wf.canonical(path);st=p.lstat()
    need(p.is_file() and 0<st.st_size<=CAP and st.st_nlink==1,"tls304_public_file")
    ident=lambda x:(x.st_dev,x.st_ino,x.st_mtime_ns,x.st_size)
    with p.open("rb") as f:
        need(ident(os.fstat(f.fileno()))==ident(st),"tls304_public_file_changed")
        raw=f.read(CAP+1)
        need(ident(os.fstat(f.fileno()))==ident(st)==ident(p.stat()) and len(raw)==st.st_size,"tls304_public_file_changed")
    if pin is not None:need(sha(raw)==auth._hex(pin),"tls304_public_digest_mismatch")
    return raw
def decode_json(raw):
    def unique(pairs):
        out={}
        for k,v in pairs:
            need(k not in out,"tls304_duplicate_field");out[k]=v
        return out
    return json.loads(raw.decode("ascii"),object_pairs_hook=unique,
                      parse_constant=lambda _:(_ for _ in ()).throw(ValueError("tls304_invalid_json")))
def _run(crypto,folder,*args,secret=None,stderr=False):
    need(type(crypto) is auth.OpenSSLVerifier and auth._file_sha(crypto.path)==crypto.sha,"tls304_untrusted_openssl")
    env={k:v for k,v in os.environ.items() if k.upper() in ("SYSTEMROOT","WINDIR","COMSPEC","PATH","PATHEXT","TMP","TEMP","TMPDIR")}
    env["PATH"]=str(crypto.path.parent)+os.pathsep+env.get("PATH","")
    p=subprocess.run([str(crypto.path),*map(str,args)],cwd=folder,env=env,
        input=ids._pw(secret) if secret is not None else b"",stdout=subprocess.PIPE,stderr=subprocess.PIPE,
        timeout=22,creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
    need(p.returncode==0 and len(p.stdout)<=CAP and len(p.stderr)<=CAP,"tls304_openssl_failed")
    return (p.stdout,p.stderr) if stderr else p.stdout
def pem(raw,kind,limit=32768):
    need(type(raw) is bytes and 0<len(raw)<=limit,"tls304_pem_size")
    st=b"-----BEGIN "+kind+b"-----";en=b"-----END "+kind+b"-----"
    need(raw.count(st)==1 and raw.count(en)==1 and raw.strip().startswith(st) and raw.strip().endswith(en),"tls304_pem_type")
    middle=raw.strip()[len(st):-len(en)]
    return base64.b64decode(b"".join(middle.split()),validate=True)
def csr_details(crypto,folder,path,role):
    raw=public_bytes(path);pem(raw,b"CERTIFICATE REQUEST")
    out,err=_run(crypto,folder,"req","-in",path,"-verify","-noout",stderr=True)
    need(b"self-signature verify OK" in out+err,"tls304_csr_self_signature")
    subject=_run(crypto,folder,"req","-in",path,"-subject","-noout","-nameopt","RFC2253").strip()
    need(subject==("subject=CN=Amadeus304-"+role).encode("ascii"),"tls304_wrong_csr_role")
    # Read the verified CSR's public key; only generated RSA-2048 accepted.
    pub=_run(crypto,folder,"req","-in",path,"-pubkey","-noout")
    der=pem(pub,b"PUBLIC KEY");p=folder/(uuid.uuid4().hex+".pub")
    try:
        ids._write_new(p,pub)
        text=_run(crypto,folder,"pkey","-pubin","-in",p,"-text","-noout")
        need(b"Public-Key: (2048 bit)" in text and b"Modulus:" in text and b"Exponent: 65537" in text,"tls304_csr_key_policy")
    finally:
        p.unlink(missing_ok=True) # only our generated public-key scratch file
    return {"csr":raw.decode("ascii"),"csr_sha256":sha(raw),"spki_sha256":sha(der)}
def create_requests(node,folder,out,crypto,confirm,announce):
    need(node in HOSTS,"tls304_node")
    target=wf.preflight_new(folder,crypto);output=fresh(out)
    need(target!=output and target not in output.parents,"tls304_public_export_separate")
    phrase="CREATE "+node.upper()+" TLS"
    announce({"node":node,"roles":roles(node),"target":str(target),"public_export":str(output),
              "runtime_private_keys_unencrypted":True,"protected_dir_required":True,"starts_service":False})
    need(confirm(phrase)==phrase,"tls304_creation_not_confirmed")
    wf.preflight_new(target,crypto);fresh(output);target.mkdir(mode=0o700,exist_ok=False);wf.protect(target)
    request={"format":REQ,"node":node,"roles":{}}
    for r in roles(node):
        q=target/r;q.mkdir(mode=0o700,exist_ok=False);wf.protect(q)
        # TLS runtime adapters load keyfiles without password by design.
        # Only node-local, owner-protected keys. Never stdout/log/export.
        raw=_run(crypto,q,"genpkey","-algorithm","RSA","-pkeyopt","rsa_keygen_bits:2048")
        pem(raw,b"PRIVATE KEY");ids._write_new(q/"private.key",raw);wf.protect(q/"private.key")
        cs=_run(crypto,q,"req","-new","-key",q/"private.key","-sha256","-subj","/CN=Amadeus304-"+r)
        ids._write_new(q/"request.csr",cs)
        request["roles"][r]=csr_details(crypto,q,q/"request.csr",r)
    keys={v["spki_sha256"] for v in request["roles"].values()}
    need(len(keys)==len(request["roles"]),"tls304_duplicate_key")
    ids._write_new(output,json_raw(request));return {"node":node,"csr_bundle":str(output),"sha256":sha(json_raw(request)),
        "roles":{r:{k:v[k] for k in ("csr_sha256","spki_sha256")} for r,v in request["roles"].items()},"starts_service":False}
def validated_requests(path,expected,node,crypto,work):
    blob=public_bytes(path,expected);doc=decode_json(blob)
    auth._obj(doc,("format","node","roles"))
    need((doc["format"],doc["node"])==(REQ,node),"tls304_csr_bundle_node")
    auth._obj(doc["roles"],roles(node));records={}
    for r,row in doc["roles"].items():
        auth._obj(row,("csr","csr_sha256","spki_sha256"));raw=row["csr"].encode("ascii")
        f=work/(r+".csr");ids._write_new(f,raw)
        x=csr_details(crypto,work,f,r);need(x==row,"tls304_csr_bundle_mismatch");records[r]=x
    return records
def _pin_bytes(raw):
    return sha(pem(raw,b"CERTIFICATE"))
def _ext(use):
    return ("basicConstraints=critical,CA:FALSE\nkeyUsage=critical,digitalSignature,keyEncipherment\n"
        +"extendedKeyUsage="+("serverAuth" if use=="server" else "clientAuth")+"\n"
        +"subjectAltName=DNS:localhost,IP:127.0.0.1\nsubjectKeyIdentifier=hash\nauthorityKeyIdentifier=keyid,issuer\n").encode("ascii")
def _ca(crypto,folder,lane,days,secret):
    k=folder/"ca-private.pk8";c=folder/"ca.pem"
    raw=_run(crypto,folder,"genpkey","-algorithm","RSA","-pkeyopt","rsa_keygen_bits:2048","-aes-256-cbc","-pass","stdin",secret=secret)
    pem(raw,b"ENCRYPTED PRIVATE KEY");ids._write_new(k,raw);wf.protect(k)
    cert=_run(crypto,folder,"req","-new","-x509","-key",k,"-passin","stdin","-sha256","-days",days+7,
        "-subj","/CN=Amadeus304-"+lane+"-CA","-addext","basicConstraints=critical,CA:TRUE,pathlen:0",
        "-addext","keyUsage=critical,keyCertSign,cRLSign","-addext","subjectKeyIdentifier=hash",secret=secret)
    ids._write_new(c,cert);return cert
def issue(folder,out,pc,pcpin,cloud,cloudpin,days,crypto,confirm,ask,announce):
    target=wf.preflight_new(folder,crypto);output=fresh(out);need(target!=output and target not in output.parents,"tls304_public_export_separate")
    need(type(days) is int and 1<=days<=365,"tls304_days")
    with tempfile.TemporaryDirectory(prefix="amadeus304-csr-") as tmp:
        work=Path(tmp).resolve()
        r=validated_requests(pc,pcpin,"pc",crypto,work);r.update(validated_requests(cloud,cloudpin,"cloud",crypto,work))
        need(set(r)==set(ROLE) and len({v["spki_sha256"] for v in r.values()})==len(ROLE),"tls304_duplicate_key")
        view={"scope":"issue fixed loopback TLS certificates only","days":days,"ca_days":days+7,
              "pc_requests_sha256":pcpin,"cloud_requests_sha256":cloudpin,"roles":{k:{z:v[z] for z in ("csr_sha256","spki_sha256")} for k,v in r.items()},
              "lanes":LANES,"starts_service":False}
        check=sha(json_raw(view));announce({**view,"confirm_sha256":check})
        need(confirm(check)==check,"tls304_review_required")
        wf.preflight_new(target,crypto);fresh(output);target.mkdir(mode=0o700,exist_ok=False);wf.protect(target)
        issued={"format":ISS,"days":days,"requests":{"pc":pcpin,"cloud":cloudpin},"lanes":{}}
        password=ask()
        try:
            ids._pw(password)
            for lane,entries in LANES.items():
                q=target/lane;q.mkdir(mode=0o700,exist_ok=False);wf.protect(q)
                ca=_ca(crypto,q,lane,days,password);certs={}
                for role,node,use in entries:
                    ext=q/(role+".ext");ids._write_new(ext,_ext(use))
                    cert=_run(crypto,q,"x509","-req","-in",work/(role+".csr"),"-CA",q/"ca.pem",
                       "-CAkey",q/"ca-private.pk8","-passin","stdin","-set_serial","0x"+uuid.uuid4().hex,
                       "-days",days,"-sha256","-copy_extensions","none","-extfile",ext,secret=password)
                    f=q/(role+".pem");ids._write_new(f,cert)
                    verify_leaf(crypto,q,q/"ca.pem",f,role,r[role]["spki_sha256"])
                    certs[role]={"certificate":cert.decode("ascii"),"cert_pin":_pin_bytes(cert),"node":node,"usage":use,
                                 "csr_sha256":r[role]["csr_sha256"],"spki_sha256":r[role]["spki_sha256"]}
                issued["lanes"][lane]={"ca":ca.decode("ascii"),"ca_pin":_pin_bytes(ca),"certs":certs}
        finally:password=None
        validate_issued(issued)
        ids._write_new(output,json_raw(issued));return {"certificate_bundle":str(output),"sha256":sha(json_raw(issued)),
                                                       "public_pins":pin_summary(issued),"starts_service":False}
def verify_leaf(crypto,folder,ca,cert,role,spki):
    lane,node,use=ROLE[role]
    subject=_run(crypto,folder,"x509","-in",cert,"-subject","-noout","-nameopt","RFC2253").strip()
    need(subject==("subject=CN=Amadeus304-"+role).encode("ascii"),"tls304_certificate_role")
    pub=_run(crypto,folder,"x509","-in",cert,"-pubkey","-noout");need(sha(pem(pub,b"PUBLIC KEY"))==auth._hex(spki),"tls304_certificate_key_mismatch")
    args=["verify","-CAfile",ca,"-no-CApath","-no-CAstore","-purpose","sslserver" if use=="server" else "sslclient"]
    if use=="server":args+=["-verify_ip","127.0.0.1","-verify_hostname","localhost"]
    _run(crypto,folder,*args,cert)
def validate_issued(doc):
    auth._obj(doc,("format","days","requests","lanes"));need(doc["format"]==ISS and type(doc["days"]) is int and 1<=doc["days"]<=365,"tls304_issued_shape")
    for val in auth._obj(doc["requests"],HOSTS).values():auth._hex(val)
    pins=set();keys=set()
    for lane,row in auth._obj(doc["lanes"],tuple(LANES)).items():
        auth._obj(row,("ca","ca_pin","certs"));pin=_pin_bytes(row["ca"].encode("ascii"))
        need(pin==row["ca_pin"] and pin not in pins,"tls304_issuer_pin");pins.add(pin)
        for role,rec in auth._obj(row["certs"],tuple(x[0] for x in LANES[lane])).items():
            auth._obj(rec,("certificate","cert_pin","node","usage","csr_sha256","spki_sha256"));auth._hex(rec["csr_sha256"]);spki=auth._hex(rec["spki_sha256"])
            pin=_pin_bytes(rec["certificate"].encode("ascii"))
            need((rec["node"],rec["usage"])==ROLE[role][1:] and pin==rec["cert_pin"] and pin not in pins and spki not in keys,"tls304_leaf_pin")
            pins.add(pin);keys.add(spki)
    return doc
def pin_summary(doc):
    return {n:{"ca_pin":v["ca_pin"],"leaf_pins":{r:k["cert_pin"] for r,k in v["certs"].items()}} for n,v in doc["lanes"].items()}
def _local_lane(folder,node,lane,doc):
    rows=LANES[lane];my=next(r for r,n,_ in rows if n==node);peer=next(r for r,n,_ in rows if n!=node)
    f=folder/my
    return {"ca":str(f/"ca.pem"),"cert":str(f/"certificate.pem"),"key":str(f/"private.key"),
            "peer_sha256":doc["lanes"][lane]["certs"][peer]["cert_pin"]}
def settings(folder,node,doc):
    br=folder/("browser-"+node);sync=_local_lane(folder,node,"native-sync",doc)
    sr=_local_lane(folder,node,"admit-"+node,doc);other="cloud" if node=="pc" else "pc";cl=_local_lane(folder,node,"admit-"+other,doc)
    sync["local_pin"]=doc["lanes"]["native-sync"]["certs"][next(r for r,n,_ in LANES["native-sync"] if n==node)]["cert_pin"]
    sync["peer_pin"]=sync.pop("peer_sha256")
    return {"node":node,"target":{"browser_cert":str(br/"certificate.pem"),"browser_key":str(br/"private.key")},"browser_ca":str(br/"ca.pem"),
            "sync":sync,"setup":{"server_lane":sr,"client_lane":cl},"qq":({"lane":sr} if node=="pc" else {"peer_lane":cl}),
            "pins":pin_summary(doc),"starts_service":False,"trust_installed":False}
def install_public(folder,node,request_path,request_pin,bundle,bundle_pin,out,crypto,confirm,announce):
    need(node in HOSTS,"tls304_node");p=wf.outside(folder);wf.protect(p);dest=fresh(out);need(p!=dest and p not in dest.parents,"tls304_config_export_separate")
    raw=public_bytes(bundle,bundle_pin);doc=validate_issued(decode_json(raw))
    need(doc["requests"][node]==request_pin,"tls304_local_csr_binding")
    with tempfile.TemporaryDirectory(prefix="amadeus304-pub-") as tmp:
        work=Path(tmp).resolve();rec=validated_requests(request_path,request_pin,node,crypto,work)
        for role in roles(node):
            lane,_,_=ROLE[role];row=doc["lanes"][lane];val=row["certs"][role];q=p/role
            wf.protect(q,q/"private.key");fresh(q/"ca.pem");fresh(q/"certificate.pem")
            actual=csr_details(crypto,work,q/"request.csr",role)
            need(actual==rec[role] and all(actual[k]==val[k] for k in ("csr_sha256","spki_sha256")),"tls304_local_key_request_binding")
            pub=_run(crypto,work,"pkey","-in",q/"private.key","-pubout");need(sha(pem(pub,b"PUBLIC KEY"))==val["spki_sha256"],"tls304_local_private_key_mismatch")
            ca=work/(role+".ca");c=work/(role+".pem");ids._write_new(ca,row["ca"].encode("ascii"));ids._write_new(c,val["certificate"].encode("ascii"))
            verify_leaf(crypto,work,ca,c,role,val["spki_sha256"])
            # Exact runtime SSL context check, before local writes.
            ctx=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER if ROLE[role][2]=="server" else ssl.PROTOCOL_TLS_CLIENT)
            ctx.load_verify_locations(cafile=str(ca));need(len(ctx.get_ca_certs())==1,"tls304_one_ca")
            ctx.load_cert_chain(str(c),str(q/"private.key"),password=lambda:"")
        report=settings(p,node,doc);announce({"action":"place public certificates only","node":node,"bundle_sha256":bundle_pin,"pins":report["pins"],"starts_service":False})
        need(confirm("INSTALL "+node.upper()+" TLS PUBLIC")=="INSTALL "+node.upper()+" TLS PUBLIC","tls304_public_install_not_confirmed")
        for role in roles(node):
            q=p/role;lane=ROLE[role][0];row=doc["lanes"][lane];wf.protect(q,q/"private.key")
            ids._write_new(q/"ca.pem",row["ca"].encode("ascii"));ids._write_new(q/"certificate.pem",row["certs"][role]["certificate"].encode("ascii"))
            need(certificate_id(q/"ca.pem")==row["ca_pin"] and certificate_id(q/"certificate.pem")==row["certs"][role]["cert_pin"],"tls304_local_install_mismatch")
        ids._write_new(dest,json_raw(report));return {"node":node,"config_fragment":str(dest),"fragment_sha256":sha(json_raw(report)),"starts_service":False,"trust_installed":False}
def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__);subs=p.add_subparsers(dest="action",required=True)
    for name in ("new-pc","new-cloud","issue","install-pc","install-cloud"):
        s=subs.add_parser(name)
        for arg in ("directory","openssl","openssl-sha256","out-new"):s.add_argument("--"+arg,required=True)
        if name=="issue":
            for arg in ("pc-requests","pc-requests-sha256","cloud-requests","cloud-requests-sha256"):s.add_argument("--"+arg,required=True)
            s.add_argument("--days",type=int,required=True)
        if name.startswith("install"):
            for arg in ("local-requests","local-requests-sha256","issued","issued-sha256"):s.add_argument("--"+arg,required=True)
    x=p.parse_args(argv)
    try:
        if x.action.endswith("cloud"):need(os.name=="posix" and not any(v in os.uname().release.lower() for v in ("wsl","microsoft")),"tls304_cloud_use_ecs_terminal")
        wf.terminal();crypto=auth.OpenSSLVerifier(wf.canonical(x.openssl),x.openssl_sha256)
        if x.action.startswith("new"):
            result=create_requests(x.action[4:],x.directory,x.out_new,crypto,wf.confirmation,wf.emit)
        elif x.action=="issue":
            result=issue(x.directory,x.out_new,x.pc_requests,x.pc_requests_sha256,x.cloud_requests,x.cloud_requests_sha256,x.days,crypto,
                    wf.confirmation,lambda:wf.ask_new("separate offline TLS CA bundle"),wf.emit)
        else:
            result=install_public(x.directory,x.action[8:],x.local_requests,x.local_requests_sha256,x.issued,x.issued_sha256,x.out_new,crypto,wf.confirmation,wf.emit)
        wf.emit(result);return 0
    except (ValueError,TypeError,KeyError,IndexError,AttributeError,OSError,EOFError,KeyboardInterrupt,subprocess.SubprocessError) as error:
        code=str(error)
        safe=(code.startswith(("tls304_","identity295_","activation_")) and code.isascii()
              and code.replace("_","").isalnum() and len(code)<100)
        wf.emit({"ok":False,"code":code if safe else "tls304_stopped","preserve_existing_files":True,"starts_service":False});return 1
if __name__=="__main__":raise SystemExit(main())
