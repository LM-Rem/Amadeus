"""Linux root, explicitly WSL-only: actual nonroot process in a fresh offline mount/network namespace. Never installs rules."""
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from amadeus import web_provider_profile85 as profile


def main():
    if not (sys.platform.startswith("linux") and os.geteuid()==0 and "microsoft" in os.uname().release.lower()):
        raise ValueError("explicit_root_wsl_fixture_only")
    from tests.test_daily_provider85 import doc
    cfg=json.dumps(doc(profile.SOFT));plan=profile.egress_plan(profile.parse(cfg))
    with TemporaryDirectory(dir="/run",prefix="amadeus85-resolver-") as t:
        root=Path(t);root.chmod(0o755)
        for name in ("hosts85","nsswitch85.conf"):
            p=root/name;p.write_text(plan[name]);p.chmod(0o444)
        code="import json,sys;from amadeus import web_provider_profile85 as p;p.verify_resolver(p.parse(sys.argv[1]));print('fixed_files_only')"
        def check(correct):
            script="""set -eu
mount --make-rprivate /
mount --bind "$1/hosts85" /etc/hosts
mount -o remount,bind,ro /etc/hosts
mount --bind "$1/nsswitch85.conf" /etc/nsswitch.conf
mount -o remount,bind,ro /etc/nsswitch.conf
exec setpriv --reuid nobody --regid nogroup --clear-groups --no-new-privs python3 -B -c "$2" "$3"
"""
            run=subprocess.run(["unshare","--mount","--net","--","sh","-c",script,"fixture",str(root),code,cfg],
                      env={"PATH":os.defpath},capture_output=True,text=True,timeout=10)
            if (run.returncode==0)!=correct:raise ValueError("namespace_check_unexpected")
        check(True);(root/"nsswitch85.conf").write_text(plan["nsswitch85.conf"].replace("hosts: files","hosts: files dns"))
        check(False)
    print("WSL private network and mount namespaces: correct readonly files-only resolver passed; DNS fallback refused.")


if __name__=="__main__":main()
