"""Offline daily service kit entry; no listener except a direct HTTPS loopback and no implicit providers."""
import json
import os
from pathlib import Path
import sqlite3
import stat
import sys

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
from ops79 import ops


def floor(local):
    # systemd opens stdin from the root-owned checkpoint before dropping privileges.
    # No floor in the directory of runtime/provider credentials; no secret file copies.
    f=sys.stdin.buffer
    st=os.fstat(f.fileno())
    if (not stat.S_ISREG(st.st_mode) or st.st_nlink!=1 or st.st_uid!=(os.geteuid() if local else 0)
            or stat.S_IMODE(st.st_mode)!=0o600 or not 0<st.st_size<=ops.base.MAX_MEMBER):
        raise ValueError("private_floor_file_required")
    f.seek(0)
    result=json.loads(f.read(st.st_size+1))
    if result!=ops.EMPTY_FLOOR and (not isinstance(result,dict) or set(result)!={"id","state"}):
        raise ValueError("invalid_checkpoint")
    return result


def main():
    args=sys.argv[1:]
    local=args[:1]==["--rehearsal"];args=args[1:] if local else args
    if args not in (["init"],["check"],["serve"]) or not sys.platform.startswith("linux") or os.geteuid()==0:
        raise ValueError("nonroot_linux_named_mode_required")
    if local:
        # WSL/integration tests cannot use the production fixed tree, port, or static credentials.
        home=Path(os.environ["DAILY79_TEST_ROOT"])
        ops.owner_dir(home)
        if HERE!=home/"app": raise ValueError("private_rehearsal_required")
    elif HERE!=ops.APP: raise ValueError("fixed_service_directory_required")
    os.umask(0o077)
    for name in tuple(os.environ):
        if name.upper().startswith("AMADEUS_") or name.upper() in {"HTTP_PROXY","HTTPS_PROXY","ALL_PROXY","SSL_CERT_FILE","SSL_CERT_DIR","SSLKEYLOGFILE"}:
            del os.environ[name]
    with ops.lock(HERE,exclusive=(args==["init"])):
        tree=ops.verify_slot(HERE,ops.active(HERE)["active"]);sys.path.insert(0,str(tree))
        from amadeus import web_provider_service as gate,web_current_speech as current
        state=gate.protected_dir(os.environ.get("STATE_DIRECTORY"),state=True)
        if (local and state!=home/"state") or (not local and state!=ops.STATE):
            raise ValueError("wrong_state")
        baseline=floor(local)
        if args==["init"]:
            if baseline!=ops.EMPTY_FLOOR: raise ValueError("existing_checkpoint")
            gate.init(state);ops.snapshot(state)
            print("Private AMF1 initialized without a listener.");return
        usage=gate.startup_state(state);now=ops.snapshot(state)
        if baseline==ops.EMPTY_FLOOR:
            # Do not serve or accept a first paid call until an independent first backup has established identity.
            raise ValueError("make_first_stopped_backup_before_start")
        ops.compare_previous(baseline["state"],now)
        cred=gate.protected_dir(os.environ.get("CREDENTIALS_DIRECTORY"))
        if local and cred!=home/"creds": raise ValueError("wrong_rehearsal_credentials")
        paid=gate.policy(cred) is not None
        if args==["check"]:
            print(json.dumps({**gate.public_status(paid),"service":"daily79","tts":"reviewed-segment-mock","readyToServe":True}))
            return
        with gate.open_service(state,cred,port=0 if local else 18779) as server:
            with current.mount(server,usage):
                print(server.origin+"/",flush=True)
                try:server.serve_forever()
                except KeyboardInterrupt:pass


if __name__=="__main__":
    try:main()
    except (OSError,ValueError,TypeError,KeyError,RuntimeError,sqlite3.Error):
        sys.exit("Daily79 refused; check approved code, isolated state, credentials and independent stopped checkpoint.")
