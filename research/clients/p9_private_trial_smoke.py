"""Non-loopback synthetic editor rehearsal; refuses a normal host network."""
import argparse
from contextlib import contextmanager
from hashlib import sha256
import http.client
import ipaddress
import json
import os
from pathlib import Path
import selectors
import shutil
import signal
import ssl
import subprocess
import sys
from tempfile import TemporaryDirectory
from uuid import uuid4

ADDRESS = "10.77.69.2"
DESKTOP = "10.77.69.3"
EDITOR = "10.77.69.4"
PORT = 46969
DNS = "amadeus-editor.test"
MODE = "p9-synthetic-tls-private"
SCOPE = "reschedule-appointment-v1"
PREFIX = "/pilot/p9/v0"
SUBJECT = "sample-appointment"


def check(condition, why):
    if not condition:
        raise RuntimeError(why)


def require_isolation(outer):
    check(sys.platform=="linux" and os.geteuid() != 0, "use nested ordinary Linux uid")
    check(outer and outer != os.readlink("/proc/self/ns/net"), "a distinct disposable network namespace is required")
    def ip(*args):
        return json.loads(subprocess.check_output(["ip","-j",*args],timeout=4))
    link = ip("link","show")
    check({row["ifname"] for row in link} == {"lo","p9test0"}, "unexpected interface in rehearsal namespace")
    v4 = ip("-4","addr","show","dev","p9test0")
    check({a["local"] for a in v4[0]["addr_info"] if a["family"]=="inet"} == {ADDRESS,DESKTOP,EDITOR},
          "unexpected rehearsal addresses")
    check(ip("-4","route","show","table","main")==[] and ip("-6","route","show","default")==[],
          "rehearsal namespace must have no external routes")


def exercise(root, package):
    staged=root/"Amadeus-P9-Private-Editor.pyz"
    shutil.copyfile(package,staged)
    env={k:v for k,v in os.environ.items() if k not in (
        "SSLKEYLOGFILE","OPENSSL_CONF","OPENSSL_MODULES","SSL_CERT_FILE","SSL_CERT_DIR","PYTHONPATH","PYTHONHOME")}
    base=[sys.executable,"-I","-B",str(staged)]
    def invoke_args(args, code=0):
        p=subprocess.run(list(map(str,args)),cwd=root,env=env,capture_output=True,text=True,timeout=18)
        check(p.returncode==code,"unexpected status for owned fixture command")
        return p.stdout
    def invoke(op,*opts,code=0):
        data=json.loads(invoke_args([*base,op,*opts],code))
        check(data.get("production_ready") is False,"fixture command claimed production")
        return data
    def opens(*args):
        invoke_args(["openssl",*args])

    workspace=root/"workspace"
    invoke("init","--workspace",workspace)
    server=workspace/"server"
    ca=root/"temporary-ca.pem"
    ca_key=root/"temporary-ca.key"
    opens("req","-x509","-newkey","rsa:2048","-noenc","-days","1","-subj","/CN=P9 isolated temporary CA",
          "-keyout",ca_key,"-out",ca,"-addext","basicConstraints=critical,CA:TRUE",
          "-addext","keyUsage=critical,keyCertSign,cRLSign")

    def leaf(place,name,is_server=False):
        place.mkdir(exist_ok=True)
        cert=place/("server.pem" if is_server else "client.pem")
        key=place/("server.key" if is_server else "client.key")
        csr=root/(name+".csr")
        ext=root/(name+".ext")
        ext.write_text("basicConstraints=critical,CA:FALSE\nkeyUsage=critical,digitalSignature,keyEncipherment\n"
                       +("extendedKeyUsage=serverAuth\nsubjectAltName=IP:"+ADDRESS+",DNS:"+DNS+"\n"
                         if is_server else "extendedKeyUsage=clientAuth\n"),encoding="ascii")
        opens("req","-new","-newkey","rsa:2048","-noenc","-subj","/CN=synthetic-"+name,
              "-keyout",key,"-out",csr)
        opens("x509","-req","-in",csr,"-CA",ca,"-CAkey",ca_key,"-CAcreateserial","-days","1",
              "-out",cert,"-extfile",ext)
        return key,cert
    leaf(server,"private-server",True)
    shutil.copyfile(ca,server/"client-ca.pem")
    roles={name:leaf(root/name,name) for name in ("desktop","editor")}
    w=("--workspace",workspace)
    # Invalid bind inputs are refused, without binding anything or writing config.
    def config(address):
        return (*w,"--address",address,"--port",PORT,"--desktop-ip",DESKTOP,"--editor-ip",EDITOR,
                "--desktop-cert",roles["desktop"][1],"--editor-cert",roles["editor"][1])
    invoke("make-config",*config("0.0.0.0"),code=3)
    invoke("make-config",*config("127.0.0.1"),code=3)
    invoke("make-config",*config(ADDRESS))
    report=invoke("preflight",*w)
    check(report.get("preflight")=="passed" and report.get("network_checked") is False,"offline preflight")
    invoke("serve",*w,code=3)  # Separate explicit enable required before any socket.
    public_profile=root/"mobile-profile.json"
    invoke("export-profile",*w,"--server-ca",ca,"--output",public_profile)
    profile=json.loads(public_profile.read_text(encoding="utf-8"))
    lineage=profile["lineage"]
    der=ssl.PEM_cert_to_DER_cert(ca.read_text(encoding="ascii"))
    check(profile=={"schema":1,"mode":"private-editor-synthetic-v1","server_name":DNS,"address":ADDRESS,
                    "port":PORT,"lineage":lineage,"ca_sha256":sha256(der).hexdigest()},
          "wrong independent Android profile")
    check(ipaddress.ip_address(profile["address"])==ipaddress.ip_address(ADDRESS),"unexpected target")
    invoke("export-profile",*w,"--server-ca",ca,"--output",public_profile,code=3)

    @contextmanager
    def service():
        with subprocess.Popen([*base,"serve",*map(str,w),"--enable-private-fixture"],
                              cwd=root,env=env,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,text=True) as child:
            announced=False
            try:
                with selectors.DefaultSelector() as sel:
                    sel.register(child.stdout,selectors.EVENT_READ)
                    check(sel.select(15),"isolated private fixture readiness timed out")
                    ready=json.loads(child.stdout.readline())
                check(ready.get("ready")=="private-tls-editor-fixture" and ready.get("host")==ADDRESS
                      and ready.get("port")==PORT and ready.get("scope")==SCOPE and ready.get("mode")==MODE
                      and ready.get("production_ready") is False,"unexpected private listener readiness")
                announced=True
                yield
            finally:
                if child.poll() is None:
                    child.send_signal(signal.SIGINT)
                    try:
                        child.wait(8)
                    except subprocess.TimeoutExpired:
                        child.kill()
                        child.wait(5)
                        raise RuntimeError("owned fixture needed forced shutdown")
                    if announced:
                        check(child.returncode==0,"owned fixture shutdown failed")

    def client(role,method,path,body=None,*,expected=200,source=None):
        key,cert=roles[role]
        ctx=ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        ctx.minimum_version=ssl.TLSVersion.TLSv1_2
        ctx.hostname_checks_common_name=False
        ctx.load_verify_locations(cafile=str(ca))
        ctx.load_cert_chain(certfile=str(cert),keyfile=str(key))
        source=source or {"desktop":DESKTOP,"editor":EDITOR}[role]
        connection=http.client.HTTPSConnection(ADDRESS,PORT,timeout=4,context=ctx,source_address=(source,0))
        try:
            connection.connect()  # Verified RFC1918 IP SAN, standard TLS. Confirm the explicit DNS SAN too.
            check(("DNS",DNS) in connection.sock.getpeercert()["subjectAltName"],"missing explicit synthetic SAN")
            check(connection.sock.getsockname()[0]==source,"unexpected source address")
            headers={"X-Amadeus-Record-Class":"synthetic-fixture","Connection":"close"}
            if body is not None:
                headers["Content-Type"]="application/json"
                body=json.dumps(body,separators=(",",":")).encode("ascii")
            connection.request(method,PREFIX+path,body,headers)
            response=connection.getresponse()
            check(response.status==expected,f"unexpected status for {role} {path.split('?')[0]}: {response.status}")
            payload=response.read(8193)
            check(0<len(payload)<=8192,"bad synthetic response length")
            return json.loads(payload.decode("ascii"))
        finally:
            connection.close()

    def cp(who):
        response=client(who,"POST","/checkpoint",{"epoch":lineage})
        check(response["lineage"]==lineage,"wrong ledger during checkpoint")
        if who=="editor":
            check(response.get("device")=="mobile-fixture" and response.get("scope")==SCOPE,"editor role mismatch")
        return response
    def sync(who):
        return client(who,"GET",f"/sync?epoch={lineage}&after=0&limit=16")
    def event(seq,rev,op,day=None):
        value={"epoch":lineage,"event_id":str(uuid4()),"client_seq":seq,"subject":SUBJECT,
               "expected_revision":rev,"op":op}
        if day is not None:
            value["payload"]={"day_offset":day,"phase":"planned" if rev==0 else "rescheduled"}
        return value

    with service():
        health=client("desktop","GET","/health")
        check(health["epoch"]==lineage and health["mode"]==MODE,"service mode/ledger mismatch")
        client("editor","GET","/health",expected=403,source=DESKTOP)
        cp("desktop")
        cp("editor")
        client("desktop","POST","/events",event(1,0,"put",2),expected=201)
        check(sync("editor")["records"][-1]["payload"]["day_offset"]==2,"initial editor projection")
        fixed=event(1,1,"put",7)
        result=client("editor","POST","/events",fixed,expected=201)
        check(client("editor","POST","/events",fixed)=={**result,"replayed":True},"same edit should be idempotent")
        check(sync("desktop")["records"][-1]["payload"]["day_offset"]==7,"desktop never saw the edit")
    old=root/"before-withdrawal"
    invoke("backup",*w,"--output",old)
    invoke("verify-backup",*w,"--backup",old)
    with service():
        cp("desktop")
        cp("editor")
        client("desktop","POST","/events",event(2,2,"revoke"),expected=201)
        tombstone=sync("editor")
        check(tombstone["kind"]=="revocations" and len(tombstone["records"])==1
              and "payload" not in tombstone["records"][0],"withdrawal must arrive first")
        accepted=client("editor","POST","/sync/ack",{"epoch":lineage,"through":tombstone["records"][0]["seq"]})
        check(accepted["acknowledged"]==tombstone["records"][0]["seq"],"withdrawal not acknowledged")
    reject=root/"rejected"
    invoke("verify-backup",*w,"--backup",old,code=3)
    invoke("rebuild",*w,"--backup",old,"--output",reject,code=3)
    check(not reject.exists(),"stale backup unexpectedly wrote a destination")
    snapshot=root/"current"
    inspection=root/"inspection"
    invoke("backup",*w,"--output",snapshot)
    persisted=invoke("rebuild",*w,"--backup",snapshot,"--output",inspection)
    check(persisted.get("rebuild",{}).get("inspection_only") is True,"fresh copy must remain inspection only")
    with service():
        cp("editor")
        check(sync("editor")["records"]==[],"withdrawn record reappeared after restart")


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundle",type=Path,required=True)
    parser.add_argument("--sha256",required=True)
    args=parser.parse_args()
    require_isolation(os.environ.get("AMADEUS_PARENT_NETNS"))
    package=args.bundle.resolve(strict=True)
    check(sha256(package.read_bytes()).hexdigest()==args.sha256,"wrong reviewed private bundle digest")
    os.umask(0o077)
    with TemporaryDirectory(prefix="amadeus-p9-private-rehearsal-",dir="/tmp") as scratch:
        exercise(Path(scratch),package)
    check(not Path(scratch).exists(),"owned fixture retained")
    print(json.dumps({"isolated_rfc1918":True,"synthetic":True,"actual_mtls":True,
                      "wrong_role_source_denied":True,"idempotent_edit":True,"restart_withdrawal_persisted":True,
                      "stale_backup_denied":True,"owned_services_stopped":True,"production_ready":False}))


if __name__=="__main__":
    main()
