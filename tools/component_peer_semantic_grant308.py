"""Offline inspect/sign the independent PC semantic-recall grant; never run it."""
import argparse
from pathlib import Path
from . import component_owner_identity280 as ids
from amadeus import web_component_formal_activation as a,web_component_formal_dual as d
from amadeus import web_component_peer_semantic308 as sem

def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__);sub=p.add_subparsers(dest="action",required=True)
    for n in ("inspect","sign"):
        x=sub.add_parser(n)
        for k in ("proposal","root-public","root-pin","enrollment","boot-grant","openssl","openssl-sha256"):x.add_argument("--"+k,required=True)
        if n=="sign":
            for k in ("owner-directory","confirm-sha256","out-new"):x.add_argument("--"+k,required=True)
    x=p.parse_args(argv)
    try:
        profile=d.FormalDualProfile(ids.installed_anchor(Path(x.root_public),x.root_pin),ids._read(x.enrollment),ids._read(x.boot_grant),
                                  a.OpenSSLVerifier(x.openssl,x.openssl_sha256))
        doc=ids._read(x.proposal);sem.reviewed(profile,doc)
        if x.action=="inspect":
            print(a._json({"proposal":doc,"confirm_sha256":a.digest(doc),"ordinary_current_query_only":True,
                           "history_text_transfer":False,"paid_scope":False,"enabled":False}));return 0
        env=sem.sign_enrolled_owner(profile,doc,x.owner_directory,ids._ask,confirmed_digest=x.confirm_sha256)
        ids._write_new(x.out_new,(a._json(env)+"\n").encode("ascii"))
        print(a._json({"signed":True,"enabled":False,"provider_calls":0}));return 0
    except (ValueError,OSError,TypeError,KeyError):print(a._json({"signed":False,"enabled":False}));return 1
if __name__=="__main__":raise SystemExit(main())