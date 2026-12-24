"""Offline review and sign metadata-only forward renewal; never open a DB."""
import argparse
from pathlib import Path
from . import component_owner_identity280 as ids,component_personal_recovery315 as recovery
from amadeus import web_component_formal_activation as a,web_component_formal_dual as f
from amadeus import web_component_formal_renewal320 as renewal

def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__);sub=p.add_subparsers(dest="action",required=True)
    for cmd in ("inspect","sign"):
        x=sub.add_parser(cmd)
        for k in ("root-public","root-pin","openssl","openssl-sha256","old-enrollment","old-boot-grant","new-enrollment","new-boot-grant",
                  "pc-receipt","cloud-receipt","request"):x.add_argument("--"+k,required=True)
        if cmd=="sign":
            for k in ("recovery-control","confirm-sha256","out-new"):x.add_argument("--"+k,required=True)
    x=p.parse_args(argv)
    try:
        anchor=ids.installed_anchor(Path(x.root_public),x.root_pin);crypto=a.OpenSSLVerifier(x.openssl,x.openssl_sha256)
        old=f.FormalDualProfile(anchor,ids._read(x.old_enrollment),ids._read(x.old_boot_grant),crypto)
        new=f.FormalDualProfile(anchor,ids._read(x.new_enrollment),ids._read(x.new_boot_grant),crypto)
        receipts={n:ids._read(getattr(x,n+"_receipt")) for n in ("pc","cloud")}
        proposal=renewal.review(old,new,receipts,x.request);digest=a.digest(proposal)
        if x.action=="inspect":
            oe,og,_=renewal.historical(old);ne,ng,_=new.validate()
            state={}
            for n in ("pc","cloud"):
                m=receipts[n]["payload"];s=m["native"]
                state[n]={"head":s["head"],"received":s["received"],"revision":s["revision"],
                          "withdrawn":len(s["dead"]),"denied":len(s["denied"]),
                          "old_peer_sequence":m["ledger"]["sequence"],"next_peer_sequence":m["ledger"]["sequence"]+1}
            print(a._json({"proposal":proposal,"confirm_sha256":digest,"root_pin":anchor.pinned_sha256,
                          "old_grant_until_ms":og["until_ms"],"new_grant_until_ms":ng["until_ms"],
                          "tls_rotated":oe["lanes"]!=ne["lanes"],"nodes":state,
                          "startup_allowed":False,"external_channels_authorized":False}));return 0
        renewal.need(x.confirm_sha256==digest,"renewal_owner_confirmation_required")
        secret=ids._ask() # one existing independent recovery password, hidden.
        try:
            root,docs=recovery.open_control(Path(x.recovery_control),x.root_pin,crypto,secret,roles=("owner",))
            signer=ids.EncryptedIdentitySigner(root/"owner","owner",docs["owner"]["public_key"],crypto,lambda:secret)
            env=renewal.sign_owner(old,new,receipts,x.request,signer,confirmed_digest=digest)
            ids._write_new(x.out_new,(a._json(env)+"\n").encode("ascii"))
        finally:secret=None
        print(a._json({"signed":True,"startup_allowed":False,"external_channels_authorized":False}));return 0
    except (ValueError,OSError,TypeError,KeyError):print(a._json({"signed":False,"startup_allowed":False}));return 1

if __name__=="__main__":raise SystemExit(main())