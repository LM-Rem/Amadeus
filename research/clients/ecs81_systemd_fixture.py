"""WSL-only: transient real systemd with synthetic private keys, separate mount+net namespaces, no install."""
import contextlib
import hashlib
import json
import os
from pathlib import Path
import pwd
import secrets
import shutil
import ssl
import subprocess
import sys
import tempfile
import time
import zipfile
from io import BytesIO

from tools import build_daily_credential81 as build,daily_bundle79 as bundle

NAME="amadeus-daily79.service"
FIXED="/opt/amadeus-daily79"
STATE="/var/lib/amadeus-daily79"
PY="/usr/bin/python3"
BASE=[PY,"-I","-S","-B"]


def sh(args,*,expect=0,timeout=20):
    p=subprocess.run(args,capture_output=True,text=True,timeout=timeout)
    if p.returncode!=expect: raise RuntimeError("fixture command failed: "+str(args[0])+" rc="+str(p.returncode)+" "+p.stderr[-500:])
    return p.stdout.strip()


def field(name):return sh(["systemctl","show",NAME,"--property="+name,"--value"])


def main():
    if os.geteuid()!=0 or "microsoft" not in os.uname().release.lower() or field("LoadState")!="not-found":
        raise RuntimeError("empty named transient slot on WSL only")
    test="Amadeus81 isolated WSL fixture "+secrets.token_hex(7)
    target=pwd.getpwnam("nobody")
    archived=build.package();new=hashlib.sha256(archived).hexdigest()
    with tempfile.TemporaryDirectory(prefix="amadeus81-local-",dir="/run") as td:
        root=Path(td);root.chmod(0o711)
        app=root/"app";state=root/"state";creds=root/"local-only";anchor=root/"anchor"
        for p in (app,state,creds,anchor):p.mkdir(mode=0o700)
        app.chmod(0o755);os.chown(state,target.pw_uid,target.pw_gid)
        with zipfile.ZipFile(build.SOURCE) as z:z.extractall(app)
        for p in app.rglob("*"):p.chmod(0o755 if p.is_dir() else 0o644)
        (app/"releases").mkdir(mode=0o755);(app/"maintenance.lock").touch(mode=0o644)
        sys.path.insert(0,str(app));from ops79 import ops
        # Use the old verifier, stage the original runtime then stage and activate its compatible successor.
        old=app/bundle.BUNDLE;candidate=root/"new.zip";candidate.write_bytes(archived)
        ops.stage(app,old,build.RUNTIME);ops.switch(app,build.RUNTIME,"none")
        ops.stage(app,candidate,new);ops.switch(app,new,build.RUNTIME)
        with zipfile.ZipFile(old) as a,zipfile.ZipFile(candidate) as b:
            assert [x for x in a.namelist() if a.read(x)!=b.read(x)]==[bundle.MANIFEST,build.GATE]
        floor=anchor/"latest.json";ops.publish_json(floor,ops.EMPTY_FLOOR,0o600)
        pem=creds/"cert.pem";key=creds/"key.pem";passwd="F81-"+secrets.token_hex(16)
        sh(["openssl","req","-x509","-newkey","rsa:2048","-nodes","-days","1","-subj","/CN=127.0.0.1","-addext","subjectAltName=IP:127.0.0.1","-keyout",str(key),"-out",str(pem)])
        (creds/"password").write_text(passwd)
        for p in creds.iterdir():p.chmod(0o600)
        out=root/"report";out.touch();out.chmod(0o600)
        props=["User=nobody","Group="+str(target.pw_gid),"WorkingDirectory="+FIXED,"UMask=0077",
               "TemporaryFileSystem=/opt:ro","TemporaryFileSystem=/var/lib:ro","BindReadOnlyPaths="+str(app)+":"+FIXED,
               "BindPaths="+str(state)+":"+STATE,"Environment=STATE_DIRECTORY="+STATE,
               "ReadWritePaths="+STATE,"StandardInput=file:"+str(floor),"StandardOutput=append:"+str(out),
               "ProtectSystem=strict","PrivateNetwork=yes","PrivateTmp=yes","PrivateDevices=yes","ProtectHome=yes",
               "NoNewPrivileges=yes","RestrictAddressFamilies=AF_INET AF_UNIX","IPAddressDeny=any",
               "IPAddressAllow=127.0.0.1/32","SocketBindDeny=any","SocketBindAllow=ipv4:tcp:18779","CapabilityBoundingSet="]
        props+=["LoadCredential="+n+":"+str(creds/n) for n in ("cert.pem","key.pem","password")]
        unit=["systemd-run","--unit="+NAME,"--quiet","--collect","--property=Description="+test,"--service-type=exec",
              *[y for x in props for y in ("-p",x)]]
        def wait_unload():
            deadline=time.monotonic()+5
            while field("LoadState")!="not-found" and time.monotonic()<deadline:time.sleep(.1)
            assert field("LoadState")=="not-found"
        def run(action,expected=0):
            sh([*unit,"--wait",*BASE,FIXED+"/service79.py",action],expect=expected)
            wait_unload()
        run("init")
        op_copy=ops.backup(app,state,root/"backups",anchor)
        ops.inspect(root/"backups",anchor,op_copy)
        # Old code used the same data and cannot interpret systemd's named-user ACL.
        ops.switch(app,build.RUNTIME,new,undo=True)
        run("check",expected=1)
        ops.switch(app,new,build.RUNTIME)
        run("check")
        assert any(json.loads(line).get("readyToServe") is True for line in out.read_text().splitlines() if line.startswith("{"))
        try:
            sh([*unit,*BASE,FIXED+"/service79.py","serve"])
            deadline=time.monotonic()+8
            while "https://127.0.0.1:18779/" not in out.read_text() and time.monotonic()<deadline: time.sleep(.1)
            assert "https://127.0.0.1:18779/" in out.read_text()
            assert field("Description")==test and field("Transient")=="yes"
            pid=int(field("MainPID")); assert pid>1
            # No host/LAN port: join only this transient service's private network namespace.
            client="""import http.client,json,ssl,sys
from pathlib import Path
root=Path(sys.argv[1]);ctx=ssl.create_default_context(cafile=str(root/"cert.pem"))
c=http.client.HTTPSConnection("127.0.0.1",18779,context=ctx,timeout=3)
data={"password":(root/"password").read_text(),"device_name":"Synthetic systemd 81"}
c.request("POST","/api/login",body=json.dumps(data),headers={"Origin":"https://127.0.0.1:18779","Content-Type":"application/json"})
r=c.getresponse(); assert r.status==200; assert "; Secure" in r.headers["Set-Cookie"]; assert json.loads(r.read())["csrf"]; c.close()"""
            sh(["nsenter","-t",str(pid),"-n",*BASE,"-c",client,str(creds)])
        finally:
            if field("LoadState")!="not-found" and field("Description")==test and field("Transient")=="yes":
                sh(["systemctl","stop",NAME]);wait_unload()
        print(json.dumps({"oldRefused":True,"oldStageAcceptedNew":True,"unchangedBusinessStore":True,
                          "verifiedCheckpoint":True,"systemdCheckPassed":True,"realHttpsLogin":True,
                          "privateNetwork":True,"syntheticCredentialsOnly":True,"unitCollected":True,"sha256":new}))


if __name__=="__main__":main()
