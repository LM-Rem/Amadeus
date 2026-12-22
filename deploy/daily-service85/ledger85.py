"""Offline-only operator. Never opens any key, fetches a bill, installs rules, starts a service or makes a connection."""
import argparse
import json
import os
from pathlib import Path
import sqlite3
import stat
import sys

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
from ops88 import ops,current,snapshot
from service88 import floor


def private_fd(path,uid):
    if not path.is_absolute() or path.resolve(strict=True)!=path:raise ValueError("named_regular_file_required")
    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    try:
        st=os.fstat(fd)
        if (not stat.S_ISREG(st.st_mode) or st.st_uid!=uid or st.st_nlink!=1
                or stat.S_IMODE(st.st_mode) not in (0o400,0o600) or not 0<st.st_size<=ops.base.MAX_MEMBER):
            raise ValueError("private_file_required")
        return fd
    except BaseException:os.close(fd);raise


def main():
    if not sys.platform.startswith("linux"):raise ValueError("linux_only")
    import pwd
    p=argparse.ArgumentParser(description="Review an inactive plan or create ONE reconciled cost store while stopped")
    p.add_argument("--rehearsal",action="store_true");p.add_argument("mode",choices=("render","init-ledger"))
    p.add_argument("--opening-fen",type=int);p.add_argument("--opening-nano",type=int)
    p.add_argument("--previous-text",type=int);p.add_argument("--previous-tts",type=int)
    a=p.parse_args();os.umask(0o077)
    supplied=(a.opening_fen,a.opening_nano,a.previous_text,a.previous_tts)
    if a.mode=="render" and any(v is not None for v in supplied):raise ValueError("unexpected_opening")
    if a.rehearsal:
        home=Path(os.environ["DAILY79_TEST_ROOT"]);ops.owner_dir(home)
        if os.geteuid()==0 or HERE!=home/"app":raise ValueError("private_rehearsal_required")
        state=home/"state";policy_fd=private_fd(home/"owner-policy.json",os.geteuid())
    else:
        # Only this tiny operator opens the two named non-key inputs as root. All slot imports,
        # SQL, budget updates and printing happen after a permanent drop to the service's account.
        if os.geteuid()!=0 or HERE!=ops.APP:raise ValueError("fixed_root_operator_required")
        account=pwd.getpwnam("amadeus-d79")
        if account.pw_uid==0 or account.pw_gid==0:raise ValueError("nonroot_account_required")
        policy_fd=private_fd(Path("/etc/amadeus-daily79/provider-policy.json"),0)
        fd=private_fd(ops.ANCHORS/"latest.json",0);os.dup2(fd,0);os.close(fd)
        os.setgroups([]);os.setgid(account.pw_gid);os.setuid(account.pw_uid)
        if os.getuid()!=account.pw_uid or os.geteuid()!=account.pw_uid:raise ValueError("identity_drop_failed")
        os.environ.clear()
        state=ops.STATE
    with os.fdopen(policy_fd,"rb") as f:
        data=f.read(2049)
        if not 0<len(data)<=2048:raise ValueError("bad_declaration")
    with ops.lock(HERE):
        tree=ops.verify_slot(HERE,ops.active(HERE)["active"]);sys.path.insert(0,str(tree))
        from amadeus import web_provider_profile85 as policy,web_provider_ledger85 as ledger
        approved=policy.parse(data)
        current(floor(a.rehearsal),snapshot(state))
        if a.mode=="render":
            print(json.dumps(policy.egress_plan(approved),ensure_ascii=True,allow_nan=False));return
        ledger.create(state,approved,opening_fen=a.opening_fen,opening_nano=a.opening_nano,
                      previous_text=a.previous_text,previous_tts=a.previous_tts)
        print("Independent cost store initialized. Make a stopped backup before any service start.")


if __name__=="__main__":
    try:main()
    except (OSError,ValueError,TypeError,KeyError,RuntimeError,sqlite3.Error):
        sys.exit("Daily85 operation refused; confirm fixed slot, stopped checkpoint and explicit reconciled opening.")
