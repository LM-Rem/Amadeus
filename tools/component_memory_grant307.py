"""Offline explicit owner signature for the #307 memory scope. No model I/O."""
from pathlib import Path
from tempfile import TemporaryDirectory
import argparse

from . import component_owner_identity280 as ids
from amadeus import web_component_formal_activation as a
from amadeus import web_component_formal_dual as dual
from amadeus import web_component_formal_memory307 as memory
from amadeus import web_component_operator_host as op

def sign(profile,p,folder,confirm,secret):
    e=memory.profile_match(profile,p)
    ids.need(memory.review(p)==confirm,"memory307_exact_owner_confirmation")
    ident=ids.EncryptedIdentitySigner(folder,"owner",e["roles"]["owner"]["key"],profile.crypto,secret)
    ids.need(ident.identity["authority"]==p["owner"],"memory307_wrong_owner")
    with TemporaryDirectory(prefix="amadeus-approval307-") as t:
        f=Path(t)/"public-proposal";f.write_bytes(memory.raw(p))
        sig=ids._run(profile.crypto,("pkeyutl","-sign","-inkey",ident.key,"-passin","stdin","-rawin","-in",f),
                     folder=Path(t),secret=secret()).hex()
    profile.crypto.verify(ident.pk,memory.raw(p),sig)
    return {"payload":p,"signature":sig}

def prepare(profile,config,choice):
    e,g,b=profile.validate();cfg=op.parse_config(config);c=cfg.obj
    ids.need(memory.validate_flags(c) and cfg.digest==g["config_sha256"]["pc"],"memory307_config_binding")
    a._obj(choice,("weights","embedding","from_ms","until_ms"))
    p=memory.shape(dict(format=memory.FMT,scope="local-pc-ordinary-source-memory",pair=e["pair"],epoch=e["epoch"],
                        owner=e["roles"]["owner"]["authority"],boot_binding=b,config_sha256=cfg.digest,
                        model=memory.MODEL,weights=choice["weights"],embedding=choice["embedding"],from_ms=choice["from_ms"],
                        until_ms=choice["until_ms"],features=c["capabilities"]["memory"]))
    memory.profile_match(profile,p);return p

def main(argv=None):
    cli=argparse.ArgumentParser(description=__doc__)
    sub=cli.add_subparsers(dest="action",required=True)
    prep=sub.add_parser("prepare");ins=sub.add_parser("inspect");sg=sub.add_parser("sign")
    for k in ("config","choice","out-new"):prep.add_argument("--"+k,required=True)
    for k in ("proposal","owner-directory","confirm-sha256","out-new"):sg.add_argument("--"+k,required=True)
    ins.add_argument("--proposal",required=True)
    for x in (prep,sg):
        for k in ("root-public","root-pin","enrollment","boot-grant","openssl","openssl-sha256"):x.add_argument("--"+k,required=True)
    args=cli.parse_args(argv)
    try:
        if args.action=="inspect":
            p=memory.shape(ids._read(args.proposal))
            print(a._json({"confirm_sha256":memory.review(p),"proposal":p,"enabled":False}));return 0
        profile=dual.FormalDualProfile(ids.installed_anchor(args.root_public,args.root_pin),ids._read(args.enrollment),
                                      ids._read(args.boot_grant),a.OpenSSLVerifier(args.openssl,args.openssl_sha256))
        if args.action=="prepare":
            p=prepare(profile,ids._read(args.config),ids._read(args.choice))
            ids._write_new(args.out_new,(a._json(p)+"\n").encode("ascii"))
            print(a._json({"prepared":True,"confirm_sha256":memory.review(p),"enabled":False}));return 0
        p=memory.shape(ids._read(args.proposal))
        result=sign(profile,p,args.owner_directory,args.confirm_sha256,ids._ask)
        ids._write_new(args.out_new,(a._json(result)+"\n").encode("ascii"))
        print(a._json({"signed":True,"enabled":False}));return 0
    except (ValueError,OSError,KeyError,TypeError):
        print('{"enabled":false,"ok":false,"error":"memory307_refused"}');return 1
if __name__=="__main__":raise SystemExit(main())
