"""Explicit offline signing of a separate route grant. Does not provision a ledger or send data."""
from pathlib import Path
from tempfile import TemporaryDirectory
import argparse
from . import component_owner_identity280 as ids
from amadeus import web_component_formal_activation as a,web_component_formal_dual as d,web_component_formal_web_routes as routes

def sign(profile,p,folder,confirm,secret):
    e,g,b=profile.validate();p=routes.shape(p)
    ids.need((p["boot_binding"],p["pair"],p["epoch"],p["owner"])==(b,e["pair"],e["epoch"],e["roles"]["owner"]["authority"])
             and g["from_ms"]<=p["from_ms"]<p["until_ms"]<=g["until_ms"],"route_enrollment_mismatch")
    d._window(p,d._now());ids.need(routes.review(p)==confirm,"route_exact_confirmation_required")
    ident=ids.EncryptedIdentitySigner(folder,"owner",e["roles"]["owner"]["key"],profile.crypto,secret)
    ids.need(ident.identity["authority"]==p["owner"],"route_wrong_owner")
    # This fixed input type is separate from boot/hello/proof signatures.
    with TemporaryDirectory(prefix="amadeus-approval286-") as t:
        m=Path(t)/"public-proposal";m.write_bytes(routes.raw(p))
        sig=ids._run(profile.crypto,("pkeyutl","-sign","-inkey",ident.key,"-passin","stdin","-rawin","-in",m),
                     folder=Path(t),secret=secret()).hex()
    profile.crypto.verify(ident.pk,routes.raw(p),sig);return {"payload":p,"signature":sig}

def main(argv=None):
    cli=argparse.ArgumentParser(description=__doc__);s=cli.add_subparsers(dest="action",required=True)
    show=s.add_parser("inspect");sg=s.add_parser("sign");prep=s.add_parser("prepare")
    prep.add_argument("--scope",choices=(routes.PC,routes.CLOUD),required=True);prep.add_argument("--route-file",required=True)
    prep.add_argument("--from-ms",type=int,required=True);prep.add_argument("--until-ms",type=int,required=True)
    for c in (show,sg):c.add_argument("--proposal",required=True)
    budget=s.add_parser("provision-budget");budget.add_argument("--signed-route",required=True);budget.add_argument("--new-budget-path",required=True)
    budget.add_argument("--confirm-sha256",required=True)
    for c in (prep,sg,budget):
        for k in ("root-public","root-pin","enrollment","boot-grant","openssl","openssl-sha256"):c.add_argument("--"+k,required=True)
    for c in (prep,sg):c.add_argument("--out-new",required=True)
    for k in ("owner-directory","confirm-sha256"):sg.add_argument("--"+k,required=True)
    x=cli.parse_args(argv)
    try:
        if x.action=="inspect":
            p=routes.shape(ids._read(x.proposal));print(a._json(dict(proposal=p,confirm_sha256=routes.review(p))));return 0
        profile=d.FormalDualProfile(ids.installed_anchor(Path(x.root_public),x.root_pin),ids._read(x.enrollment),ids._read(x.boot_grant),
                                     a.OpenSSLVerifier(x.openssl,x.openssl_sha256))
        if x.action=="provision-budget":
            routes.WebTextLedger.provision_offline(Path(x.new_budget_path),profile,ids._read(x.signed_route),x.confirm_sha256)
            print(a._json({"new_budget":True,"provider_calls":0,"enabled":False}));return 0
        if x.action=="prepare":
            e,g,b=profile.validate()
            ids.need(g["from_ms"]<=x.from_ms<x.until_ms<=g["until_ms"],"route_window")
            p=routes.shape(dict(format=routes.FMT,boot_binding=b,pair=e["pair"],epoch=e["epoch"],owner=e["roles"]["owner"]["authority"],
                                scope=x.scope,route=ids._read(x.route_file),from_ms=x.from_ms,until_ms=x.until_ms))
            ids._write_new(x.out_new,(a._json(p)+"\n").encode("ascii"));print(a._json({"prepared":True,"enabled":False}));return 0
        p=routes.shape(ids._read(x.proposal))
        env=sign(profile,p,x.owner_directory,x.confirm_sha256,ids._ask)
        ids._write_new(x.out_new,(a._json(env)+"\n").encode("ascii"));print(a._json({"signed":True,"enabled":False}));return 0
    except (OSError,ValueError,TypeError,KeyError):print(a._json({"signed":False,"enabled":False}));return 1
if __name__=="__main__":raise SystemExit(main())
