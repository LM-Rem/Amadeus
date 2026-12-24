"""Single offline recovery passphrase; independently scoped existing keys/signatures.

No login password handling, node runtime credential storage, trust install, migration,
network, model/provider call, or automatic approval. Old directories are never reused.
"""
import argparse
import base64
from contextlib import contextmanager
from pathlib import Path
from threading import Lock
import os,re,subprocess
from . import component_identity_workflow295 as wf
from . import component_owner_identity280 as ids
from . import component_tls_workflow304 as tls
from amadeus import web_component_formal_activation as a
from amadeus import web_component_formal_dual as dual

FORMAT="amadeus-personal-offline-recovery-v1"
BATCH="amadeus-personal-reviewed-offline-batch-v1"
MARK="recovery-public.json"
ROLES=("root","owner")
def need(x,c):
    if not x:raise ValueError(c)
def _save(path,value):
    ids._write_new(path,tls.json_raw(value))
def _explicit_new(path):
    p=wf.outside(path);need(p.parent.is_dir() and not os.path.lexists(p),"recovery315_new_file_required");return p
def _public(role,doc):
    return {k:doc[k] for k in ("role","authority","domain","spki_sha256")}
def _receipt(root,docs):
    return {"format":FORMAT,"identity_roles":{r:_public(r,docs[r]) for r in ROLES},
            "same_recovery_passphrase":True,"runtime_node_keys":False}
def _inspect_control(folder,root_pin):
    p=wf.outside(folder);wf.protect(p,p/"root",p/"owner",p/MARK)
    mark=ids._read(p/MARK);docs={r:ids.identity(p/r/"public.json",r) for r in ROLES}
    need(mark==_receipt(p,docs) and docs["root"]["spki_sha256"]==a._hex(root_pin)
        and docs["root"]["spki_sha256"]!=docs["owner"]["spki_sha256"]
        and docs["root"]["authority"]!=docs["owner"]["authority"],"recovery315_control_binding")
    return p,docs
def _unlock_key(crypto,folder,expected,secret):
    key=folder/"private.pk8";wf.protect(folder,key)
    der=ids._run(crypto,("pkey","-in",key,"-passin","stdin","-pubout","-outform","DER"),folder=folder,secret=secret)
    need(base64.b64encode(der).decode("ascii")==expected,"recovery315_private_public_mismatch")
def open_control(folder,root_pin,crypto,secret,*,roles=ROLES):
    """Verify exact protected local files and unlock only explicitly chosen role(s).
    Returns public identity info, never retains/returns passphrase.
    """
    p,docs=_inspect_control(folder,root_pin);ids._pw(secret)
    need(type(roles) is tuple and len(roles)>0 and len(set(roles))==len(roles) and set(roles)<=set(ROLES),"recovery315_unlock_role")
    for r in roles:_unlock_key(crypto,p/r,docs[r]["public_key"],secret)
    return p,docs
def _new_control(folder,crypto,confirm,ask,announce,after=None):
    p=wf.preflight_new(folder,crypto)
    announce({"action":"create NEW offline control identities","private_directory":str(p),"roles":list(ROLES),
              "one_recovery_passphrase":True,"independent_keys":True,"existing_identities_untouched":True,"installs_trust":False})
    need(confirm("CREATE RECOVERY")=="CREATE RECOVERY","recovery315_not_confirmed")
    secret=ask()
    try:
        ids._pw(secret);wf.preflight_new(p,crypto);p.mkdir(mode=0o700,exist_ok=False);wf.protect(p)
        docs={}
        for r in ROLES:
            docs[r]=ids.generate(p/r,r,crypto,secret);wf.protect(p/r,p/r/"private.pk8",p/r/"public.json")
        need(docs["root"]["spki_sha256"]!=docs["owner"]["spki_sha256"],"recovery315_duplicate_key")
        _save(p/MARK,_receipt(p,docs))
        root=docs["root"]["spki_sha256"];open_control(p,root,crypto,secret)
        result={"created":True,"root_pin":root,"owner_pin":docs["owner"]["spki_sha256"],
                "root_public":str(p/"root"/"public.json"),"owner_public":str(p/"owner"/"public.json"),
                "installs_trust":False,"starts_service":False}
        announce(result)
        if after is not None:result["tls"]=after(p,root,secret)
        return result
    finally:secret=None
def new_control(folder,crypto,confirm,ask,announce):
    return _new_control(folder,crypto,confirm,ask,announce)
def _ca_dir(control,path):
    p=wf.outside(path)
    need(p.parent==control and (p.name=="tls-ca" or re.fullmatch(r"tls-ca-[a-zA-Z0-9_-]{1,64}",p.name)),
         "recovery315_ca_separate_subdirectory")
    need(not os.path.lexists(p),"recovery315_new_ca_directory")
    return p
def _issue(p,root_pin,ca_dir,out,pc,pcpin,cloud,cloudpin,days,crypto,confirm,secret,announce):
    open_control(p,root_pin,crypto,secret,roles=("owner",))
    ca=_ca_dir(p,ca_dir);export=_explicit_new(out)
    need(p!=export and p not in export.parents,"recovery315_public_export_separate")
    result=tls.issue(ca,export,pc,pcpin,cloud,cloudpin,days,crypto,confirm,lambda:secret,announce)
    # Verify all 5 independently encrypted CA files with the same recovery
    # phrase, compare actual public keys to the issued public certs.
    check_ca(p,ca,crypto,secret)
    return result
def new_with_tls(folder,out,pc,pcpin,cloud,cloudpin,days,crypto,confirm,ask,announce):
    p=wf.preflight_new(folder,crypto);export=_explicit_new(out)
    need(p!=export and p not in export.parents and type(days) is int and 1<=days<=365,"recovery315_public_export_separate_or_days")
    # Check transferred immutable public bundle hashes before any new key.
    tls.public_bytes(pc,pcpin);tls.public_bytes(cloud,cloudpin)
    return _new_control(p,crypto,confirm,ask,announce,
             after=lambda path,pin,secret:_issue(path,pin,path/"tls-ca",export,pc,pcpin,cloud,cloudpin,days,crypto,confirm,secret,announce))
def issue_tls(folder,root_pin,ca_dir,out,pc,pcpin,cloud,cloudpin,days,crypto,confirm,ask,announce):
    p,_=_inspect_control(folder,root_pin);_ca_dir(p,ca_dir);export=_explicit_new(out)
    need(p!=export and p not in export.parents and type(days) is int and 1<=days<=365,"recovery315_public_export_separate_or_days")
    tls.public_bytes(pc,pcpin);tls.public_bytes(cloud,cloudpin)
    secret=ask()
    try:return _issue(p,root_pin,ca_dir,out,pc,pcpin,cloud,cloudpin,days,crypto,confirm,secret,announce)
    finally:secret=None
def check_ca(control,ca_dir,crypto,secret):
    p=wf.outside(ca_dir)
    need(p.parent==control and (p.name=="tls-ca" or re.fullmatch(r"tls-ca-[a-zA-Z0-9_-]{1,64}",p.name)),"recovery315_ca_separate_subdirectory")
    wf.protect(p);certkeys=set();summary={}
    for lane in tls.LANES:
        q=p/lane;k=q/"ca-private.pk8";cert=q/"ca.pem";wf.protect(q,k,cert)
        der=ids._run(crypto,("pkey","-in",k,"-passin","stdin","-pubout","-outform","DER"),folder=q,secret=secret)
        pub=tls._run(crypto,q,"x509","-in",cert,"-pubkey","-noout")
        need(tls.pem(pub,b"PUBLIC KEY")==der and tls.sha(der) not in certkeys,"recovery315_ca_key_mismatch");certkeys.add(tls.sha(der))
        summary[lane]={"ca_pin":tls.certificate_id(cert),"spki_sha256":tls.sha(der)}
    return summary
def verify_recovery(folder,root_pin,crypto,ask,ca_dir=None):
    secret=ask()
    try:
        p,docs=open_control(folder,root_pin,crypto,secret)
        result={"verified":True,"root_pin":docs["root"]["spki_sha256"],"owner_pin":docs["owner"]["spki_sha256"],"ca":None,
                "starts_service":False,"installs_trust":False}
        if ca_dir is not None:result["ca"]=check_ca(p,ca_dir,crypto,secret)
        return result
    finally:secret=None
def _evidence(folder,output_dir):
    p=wf.outside(output_dir);wf.protect(p)
    need(folder!=p and folder not in p.parents and p not in folder.parents,"recovery315_separate_evidence");return p
def _metadata(pc,cloud):
    return {n:ids._read(wf._read_public_file(path)) for n,path in (("pc",pc),("cloud",cloud))}
def _confirm(d,p,kind,announce,confirm):
    view=ids.preview(kind,p)
    # Always review each exact existing signature domain individually.
    announce({**view,"review_scope":"separate-"+kind,"starts_service":False})
    need(confirm(view["confirm_sha256"])==view["confirm_sha256"],"recovery315_exact_review")
    need(ids.preview(kind,ids._read(d))==view,"recovery315_proposal_changed")
    return view["confirm_sha256"]
def _sign_boot(p,root_pin,meta,enrolled,enrolled_path,from_ms,until_ms,ev,crypto,confirm,secret,announce):
    draft=ev/"boot-grant-draft.json";out=ev/"boot-grant-signed.json";_explicit_new(out)
    # Prepare verifies existing root signature and exact initial/lanes/pair.
    prepared=ids.prepare("boot-grant",root_public=p/"root"/"public.json",root_pin=root_pin,metadata=meta,
               from_ms=from_ms,until_ms=until_ms,signed_enrollment=enrolled,crypto=crypto)
    if draft.exists():
        # Explicit resume only: exact same existing scope with its original
        # approval UUID, no regeneration or overwriting unsigned draft.
        old=ids._read(wf._read_public_file(draft));ids.preview("boot-grant",old)
        need({k:v for k,v in old.items() if k!="approval"}=={k:v for k,v in prepared.items() if k!="approval"},"recovery315_boot_draft_changed")
        prepared=old
    else:_save(draft,prepared)
    checked=_confirm(draft,prepared,"boot-grant",announce,confirm)
    env=ids.sign_proposal("boot-grant",prepared,p/"owner",crypto,lambda:secret,checked,
                          trusted_root=p/"root"/"public.json",root_pin=root_pin,enrollment=enrolled)
    _save(out,env);return {"enrollment":str(enrolled_path),"boot_grant":str(out),"boot_grant_sha256":a.digest(env),
                         "starts_service":False,"channels":[],"migration":False}
def sign_pair(folder,root_pin,pc_public,cloud_public,pc_meta,cloud_meta,from_ms,until_ms,output_dir,crypto,confirm,ask,announce):
    p,docs=_inspect_control(folder,root_pin);ev=_evidence(p,output_dir)
    draft=ev/"enrollment-draft.json";out=ev/"enrollment-signed.json"
    for f in (draft,out,ev/"boot-grant-draft.json",ev/"boot-grant-signed.json"):_explicit_new(f)
    meta=_metadata(pc_meta,cloud_meta)
    public={"owner":p/"owner"/"public.json","pc":wf._read_public_file(pc_public),"cloud":wf._read_public_file(cloud_public)}
    prepared=ids.prepare("enrollment",root_public=p/"root"/"public.json",root_pin=root_pin,metadata=meta,
               from_ms=from_ms,until_ms=until_ms,role_public=public)
    _save(draft,prepared);checked=_confirm(draft,prepared,"enrollment",announce,confirm)
    secret=ask()
    try:
        open_control(p,root_pin,crypto,secret)
        enrolled=ids.sign_proposal("enrollment",prepared,p/"root",crypto,lambda:secret,checked,
                    trusted_root=p/"root"/"public.json",root_pin=root_pin)
        _save(out,enrolled);announce({"signed":"enrollment","sha256":a.digest(enrolled),"starts_service":False})
        return _sign_boot(p,root_pin,meta,enrolled,out,from_ms,until_ms,ev,crypto,confirm,secret,announce)
    finally:secret=None
def resume_boot(folder,root_pin,enrollment,pc_meta,cloud_meta,from_ms,until_ms,output_dir,crypto,confirm,ask,announce):
    p,_=_inspect_control(folder,root_pin);ev=_evidence(p,output_dir);_explicit_new(ev/"boot-grant-signed.json")
    path=wf._read_public_file(enrollment);enrolled=ids._read(path);meta=_metadata(pc_meta,cloud_meta)
    secret=ask()
    try:
        open_control(p,root_pin,crypto,secret,roles=("owner",))
        return _sign_boot(p,root_pin,meta,enrolled,path,from_ms,until_ms,ev,crypto,confirm,secret,announce)
    finally:secret=None

# Fixed existing, independently reviewed signing functions; never plugin/exec,
# user supplied functions or arbitrary bytes, and never a new aggregate grant.
KINDS=("web-route","qq-text","qq-feature","pc-memory","peer-semantic")
def _grant(profile,kind,doc,qq_grant):
    if kind=="web-route":
        from . import component_routes_grant286 as tool
        r=tool.routes;v=r.shape(doc);digest=r.review(v)
        return digest,(v["scope"]==r.CLOUD),lambda folder,checked,secret:tool.sign(profile,v,folder,checked,secret)
    if kind=="pc-memory":
        from . import component_memory_grant307 as tool
        v=tool.memory.shape(doc);tool.memory.profile_match(profile,v)
        return tool.memory.review(v),False,lambda folder,checked,secret:tool.sign(profile,v,folder,checked,secret)
    if kind=="peer-semantic":
        from amadeus import web_component_peer_semantic308 as sem
        sem.reviewed(profile,doc)
        return a.digest(doc),False,lambda folder,checked,secret:sem.sign_enrolled_owner(profile,doc,folder,secret,confirmed_digest=checked)
    if kind=="qq-text":
        from amadeus import web_component_formal_qq as q
        q._payload(profile,doc);need(doc["route"]=="pc-bridge" and "live_config_sha256" in doc,"recovery315_qq_live_required")
        return a.digest(doc),False,lambda folder,checked,secret:q.sign_enrolled_owner(profile,doc,folder,secret,confirmed_digest=checked)
    need(kind=="qq-feature" and type(qq_grant) is dict,"recovery315_qq_parent_required")
    from amadeus import web_component_formal_qq_features as feat
    scope=doc.get("scope");feat._payload(profile,qq_grant,doc,scope)
    need(scope!=feat.CLOUD or "credential_file" in doc,"recovery315_paid_key_scope")
    return a.digest(doc),scope==feat.CLOUD,lambda folder,checked,secret:feat.sign_enrolled_owner(profile,qq_grant,doc,folder,secret,confirmed_digest=checked)
def batch_sign(folder,root_pin,enrollment,boot_grant,manifest,manifest_sha256,crypto,confirm,ask,announce):
    p,docs=_inspect_control(folder,root_pin)
    en=ids._read(wf._read_public_file(enrollment));boot=ids._read(wf._read_public_file(boot_grant))
    profile=dual.FormalDualProfile(ids.installed_anchor(p/"root"/"public.json",root_pin),en,boot,crypto)
    e,g,b=profile.validate();need(e["roles"]["owner"]["key"]==docs["owner"]["public_key"],"recovery315_wrong_enrolled_owner")
    raw=tls.public_bytes(manifest,manifest_sha256);m=tls.decode_json(raw)
    a._obj(m,("format","requests"));need(m["format"]==BATCH and type(m["requests"]) is list and 1<=len(m["requests"])<=32,"recovery315_batch_shape")
    rows=[];outputs=set()
    for row in m["requests"]:
        a._obj(row,("kind","proposal","proposal_sha256","out_new","qq_owner_grant"))
        kind=row["kind"];need(kind in KINDS and ((kind=="qq-feature")==bool(row["qq_owner_grant"])),"recovery315_batch_kind")
        out=_explicit_new(row["out_new"]);need(p!=out and p not in out.parents and out not in outputs,"recovery315_batch_output")
        wf.protect(out.parent);outputs.add(out);doc=tls.decode_json(tls.public_bytes(row["proposal"],row["proposal_sha256"]))
        parent=wf.canonical(row["qq_owner_grant"]) if row["qq_owner_grant"] else None
        rows.append((kind,doc,out,parent))
    announce({"action":"independent signatures in one offline session","batch_sha256":manifest_sha256,"count":len(rows),
              "kinds":[r[0] for r in rows],"automatic_approval":False,"provider_calls":0})
    signed=[];secret=None
    try:
        for kind,doc,out,parent in rows:
            q=ids._read(wf._read_public_file(parent)) if parent else None
            digest,paid,sign=_grant(profile,kind,doc,q)
            announce({"kind":kind,"proposal":doc,"confirm_sha256":digest,"paid_scope":paid,"enabled":False})
            need(confirm(digest)==digest,"recovery315_exact_review")
            if secret is None:
                secret=ask();open_control(p,root_pin,crypto,secret,roles=("owner",))
            _explicit_new(out);env=sign(p/"owner",digest,lambda:secret);_save(out,env)
            result={"kind":kind,"file":str(out),"sha256":a.digest(env),"enabled":False};signed.append(result);announce(result)
        return {"signed":signed,"provider_calls":0,"starts_service":False}
    finally:secret=None

def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__);sub=parser.add_subparsers(dest="action",required=True)
    def add(name,fields):
        p=sub.add_parser(name)
        for k in ("directory","openssl","openssl-sha256",*fields):p.add_argument("--"+k,required=True)
        return p
    add("new-control",())
    common=("pc-requests","pc-requests-sha256","cloud-requests","cloud-requests-sha256","out-new")
    for name,fields in (("new-with-tls",common),("issue-tls",("root-pin","ca-directory",*common))):
        s=add(name,fields);s.add_argument("--days",type=int,default=365)
    s=add("verify-recovery",("root-pin",));s.add_argument("--ca-directory")
    common=("root-pin","pc-metadata","cloud-metadata","output-directory")
    for name,fields in (("sign-pair",(*common,"pc-public","cloud-public")),("resume-boot",(*common,"signed-enrollment"))):
        s=add(name,fields);s.add_argument("--from-ms",type=int,required=True);s.add_argument("--until-ms",type=int,required=True)
    add("batch-sign",("root-pin","enrollment","boot-grant","manifest","manifest-sha256"))
    x=parser.parse_args(argv)
    try:
        wf.terminal();crypto=a.OpenSSLVerifier(wf.canonical(x.openssl),x.openssl_sha256)
        ask=lambda:wf.ask("one offline recovery passphrase")
        new=lambda:wf.ask_new("one new independent offline recovery passphrase")
        review=wf.confirmation;show=wf.emit
        if x.action=="new-control":result=new_control(x.directory,crypto,review,new,show)
        elif x.action=="new-with-tls":result=new_with_tls(x.directory,x.out_new,x.pc_requests,x.pc_requests_sha256,x.cloud_requests,x.cloud_requests_sha256,x.days,crypto,review,new,show)
        elif x.action=="issue-tls":result=issue_tls(x.directory,x.root_pin,x.ca_directory,x.out_new,x.pc_requests,x.pc_requests_sha256,
                      x.cloud_requests,x.cloud_requests_sha256,x.days,crypto,review,ask,show)
        elif x.action=="verify-recovery":result=verify_recovery(x.directory,x.root_pin,crypto,ask,x.ca_directory)
        elif x.action=="sign-pair":result=sign_pair(x.directory,x.root_pin,x.pc_public,x.cloud_public,x.pc_metadata,x.cloud_metadata,
                                  x.from_ms,x.until_ms,x.output_directory,crypto,review,ask,show)
        elif x.action=="resume-boot":result=resume_boot(x.directory,x.root_pin,x.signed_enrollment,x.pc_metadata,x.cloud_metadata,
                                  x.from_ms,x.until_ms,x.output_directory,crypto,review,ask,show)
        else:result=batch_sign(x.directory,x.root_pin,x.enrollment,x.boot_grant,x.manifest,x.manifest_sha256,crypto,review,ask,show)
        wf.emit(result);return 0
    except (ValueError,TypeError,KeyError,IndexError,AttributeError,OSError,EOFError,KeyboardInterrupt,subprocess.SubprocessError) as e:
        code=str(e);safe=code.startswith(("recovery315_","identity","activation","tls304_","enrolled","dual_")) and code.isascii() and code.replace("_","").isalnum() and len(code)<100
        wf.emit({"ok":False,"code":code if safe else "recovery315_stopped","preserve_all_existing_files":True,"starts_service":False});return 1
if __name__=="__main__":raise SystemExit(main())
