"""Run the selected, verified AMF1 code against a trusted stopped checkpoint. No implicit API."""
import json
import os
from pathlib import Path
import sqlite3
import stat
import sys

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
from ops88 import ops,current,snapshot


def floor(local):
    f=sys.stdin.buffer
    st=os.fstat(f.fileno())
    if not (stat.S_ISREG(st.st_mode) and st.st_uid==(os.geteuid() if local else 0) and
            st.st_nlink==1 and stat.S_IMODE(st.st_mode)==0o600 and 0<st.st_size<=ops.base.MAX_MEMBER):
        raise ValueError("private_floor_required")
    f.seek(0)
    return json.loads(f.read(st.st_size+1))


def main():
    args=sys.argv[1:]
    local=args[:1]==["--rehearsal"];args=args[1:] if local else args
    avatar=local and args==["serve","--local-avatar"]
    if avatar:args=args[:1]
    if not (sys.platform.startswith("linux") and os.geteuid()!=0 and args in (["init"],["check"],["serve"])):
        raise ValueError("nonroot_linux_only")
    if local:
        home=Path(os.environ["DAILY79_TEST_ROOT"]);ops.owner_dir(home)
        if HERE!=home/"app": raise ValueError("fixed_rehearsal_tree_required")
    elif HERE!=ops.APP:raise ValueError("fixed_service_path_required")
    os.umask(0o077)
    for name in tuple(os.environ):
        if name.upper().startswith("AMADEUS_") or name.upper() in {"HTTP_PROXY","HTTPS_PROXY","ALL_PROXY","SSL_CERT_FILE","SSL_CERT_DIR","SSLKEYLOGFILE"}:
            del os.environ[name]
    with ops.lock(HERE,exclusive=(args==["init"])):
        tree=ops.verify_slot(HERE,ops.active(HERE)["active"]);sys.path.insert(0,str(tree))
        from amadeus import web_daily_provider85 as daily,web_provider_service as gate
        state=gate.protected_dir(os.environ.get("STATE_DIRECTORY"),state=True)
        if state!=(home/"state" if local else ops.STATE):raise ValueError("wrong_state")
        expected=floor(local)
        if args==["init"]:
            if expected!=ops.EMPTY_FLOOR:raise ValueError("existing_floor")
            gate.init(state);snapshot(state)
            print("Daily88 initialized only the offline AMF1 and request-count store.");return
        # The constructor cannot create a missing cost store or serve from an inspection copy.
        gate.startup_state(state)
        current(expected,snapshot(state))
        creds=gate.protected_dir(os.environ.get("CREDENTIALS_DIRECTORY"))
        if local and creds!=home/"creds":raise ValueError("wrong_rehearsal_credentials")
        if args==["check"]:
            print(json.dumps(daily.status(state,creds),allow_nan=False));return
        with daily.open_service(state,creds,port=0 if local else 18779,local_avatar=avatar) as server:
            print(server.origin+"/",flush=True)
            try:server.serve_forever()
            except KeyboardInterrupt:pass


if __name__=="__main__":
    try:main()
    except (OSError,ValueError,KeyError,TypeError,RuntimeError,sqlite3.Error):
        sys.exit("Daily88 refused: verify slot, state, budget and independent stopped checkpoint.")

