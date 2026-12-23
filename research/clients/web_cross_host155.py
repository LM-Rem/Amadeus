"""Opt-in field rehearsal: Windows to owner-approved ECS via SSH loopback only.
Synthetic, new directories, no production state/credentials/provider or public route.
"""
import argparse
from contextlib import contextmanager, closing
from http.client import HTTPSConnection
from http.cookies import SimpleCookie
import ipaddress
import json
import os
from pathlib import Path
import queue
import re
import shutil
import socket
import ssl
import subprocess
import sys
import tempfile
import threading
import time
from uuid import uuid4

SHA="1aa4dd21f2be66954c2ff55e8fc4c50633e7d16590c49d056861d52aac7e1344"
BUNDLE=f"build/product149/{SHA[:16]}/Amadeus-Product149-Code.zip"
REMOTE_SLOT=f"/opt/amadeus-daily79/product149-{SHA[:16]}"
PREFIX="/var/tmp/amadeus-cross155."
HOST="127.0.0.1"

def need(ok,code):
    if not ok:raise RuntimeError(code)

def op(**kw):return {"op_id":str(uuid4()),**kw}

def emit(obj):print(json.dumps(obj,ensure_ascii=True),flush=True)

def wait_for(f,code,timeout=35):
    end=time.monotonic()+timeout
    while time.monotonic()<end:
        if f():return
        time.sleep(.25)
    raise RuntimeError(code)

@contextmanager
def serving(s):
    need(s.server_address[0]==HOST,"not_loopback")
    t=threading.Thread(target=s.serve_forever,kwargs={"poll_interval":.05},daemon=True);t.start()
    try:yield s
    finally:s.shutdown();t.join(5);need(not t.is_alive(),"owned_listener_not_stopped")

class Browser:
    def __init__(self,server,ca,pw):
        self.s=server;self.ctx=ssl.create_default_context(cafile=str(ca));self.cookie="";self.csrf=""
        need(self.call("/api/session")[0]==401,"anonymous_login")
        self.api("login",{"password":pw,"device_name":"Synthetic Field 155"})
    def call(self,path,data=None):
        headers={"Connection":"close"}
        if self.cookie:headers["Cookie"]=self.cookie
        if data is not None:
            headers.update({"Origin":self.s.origin,"Content-Type":"application/json"})
            if self.csrf:headers["X-CSRF-Token"]=self.csrf
        with closing(HTTPSConnection(HOST,self.s.server_port,context=self.ctx,timeout=5)) as c:
            c.request("GET" if data is None else "POST",path,None if data is None else json.dumps(data).encode(),headers)
            with c.getresponse() as r:
                body=r.read(2_000_000)
                if path=="/api/login" and r.status==200:
                    jar=SimpleCookie();jar.load(r.getheader("Set-Cookie"));item,=jar.values()
                    self.cookie=item.key+"="+item.value;self.csrf=json.loads(body)["csrf"]
                return r.status,body
    def api(self,path,data=None):
        code,body=self.call("/api/"+path,data);need(code==200,"api_"+path.replace("/","_")+"_"+str(code));return json.loads(body)
    def turn(self,group,text):
        tok=self.api(group+"/new",op(text=text,confirm_current_text=True))["turn"]
        wait_for(lambda:self.api(group+"/show",{"turn":tok})["status"]=="done","synthetic_generation")

def restrict_loopback():
    original=socket.socket.bind
    def bind(s,addr):
        need(isinstance(addr,tuple) and addr[0]==HOST,"nonloopback_bind")
        return original(s,addr)
    socket.socket.bind=bind
    def audit(event,args):
        if event=="socket.connect":
            a=args[1];need(isinstance(a,tuple) and a[0]==HOST,"nonloopback_connect")
        if event=="socket.getaddrinfo":need(args[0] in (None,HOST),"external_resolution")
    sys.addaudithook(audit)

def check_state(st):
    need(sorted(v["title"] for v in st["agenda"])==["cloud-later155","survive155"],"agenda_convergence")
    msg=str(st["messages"])
    need("cloud-memory155" in msg and "pc-memory155" in msg and "private-only155" not in msg,"ordinary_memory_both_ways")
    need(len(st["messages"])==4,"duplicate_memory")

def cloud(args):
    need(sys.platform.startswith("linux") and os.geteuid()!=0,"linux_nonroot")
    root=Path(args.root).resolve();need(str(root).startswith(PREFIX) and root.parent==Path("/var/tmp"),"owned_remote_root")
    slot=Path(REMOTE_SLOT);sys.path.insert(0,str(slot));restrict_loopback()
    from amadeus import web_live_replication as r,web_live_preview as preview
    need(Path(r.__file__).resolve().is_relative_to(slot),"wrong_cloud_slot")
    cfg={"ca":root/"ca.pem","cert":root/"server.pem","key":root/"server.key","peer_sha256":args.pin}
    with tempfile.TemporaryDirectory(prefix="cross155-cloud-") as d:
        p=Path(d).resolve();ca,cert,key=preview._make_ca_and_leaf(p);pw="cloud-fixture-"+uuid4().hex; state=p/"state"
        opts={"avatar_pack":p/"absent","synthetic_asr":False}
        with preview.open_preview(state,pw,cert,key,**opts) as (s,_),serving(s):
            c=Browser(s,ca,pw)
            a=c.api("agenda",op(title="seed155",date="2034-05-01"))["agenda"][0]["id"]
            b=next(v["id"] for v in c.api("agenda",op(title="revoke155",date="2034-05-03"))["agenda"] if v["id"]!=a)
            c.turn("current76","cloud-memory155");c.turn("live/private","private-only155")
            need(c.call("/_private/replica/exchange",{})[0]==404,"node_route_on_browser")
            with r.mount_cloud(s.replica,port=args.port,tls=cfg,browser_cert=cert,browser_key=key) as port:
                emit({"ready":True,"port":port,"a":a,"b":b,"platform":sys.platform,"epoch":time.time()})
                for line in sys.stdin:
                    command=json.loads(line)["action"]
                    if command=="offline":
                        c.api("agenda",op(id=a,title="cloud-later155",date="2034-05-10"));c.api("delete",op(id=b));emit({"ok":True})
                    elif command=="check":
                        st=c.api("state");check_state(st)
                        need([v["date"] for v in c.api("history",{"id":a})["history"]]==["2034-05-01","2034-05-08","2034-05-10"],"cloud_history")
                        need(c.api("history",{"id":b})["history"]==[],"cloud_deleted_history")
                        need("late-offline155" not in str(s.replica.store.export(0)),"cloud_erased_body")
                        emit({"ok":True,"cloudRevision":st["revision"],"ordinaryMessages":len(st["messages"])})
                    elif command=="cold":break
                    else:raise RuntimeError("unknown_control")
                else:return
        with preview.open_preview(state,pw,cert,key,**opts) as (s,_):
            check_state(s.replica.state());need(s.replica.history(b)==[],"cloud_cold_tombstone")
        emit({"cold":True})

class LineProc:
    def __init__(self,cmd,err):
        self.err=err;self.p=subprocess.Popen(cmd,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=err,encoding="utf-8",creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0));self.q=queue.Queue()
        self.t=threading.Thread(target=self._read,daemon=True);self.t.start()
    def _read(self):
        for line in self.p.stdout:self.q.put(line)
        self.q.put(None)
    def read(self,timeout=40):
        line=self.q.get(timeout=timeout);need(line is not None,"cloud_runner_exited")
        return json.loads(line)
    def rpc(self,action):
        self.p.stdin.write(json.dumps({"action":action})+"\n");self.p.stdin.flush();return self.read()
    def stop(self):
        if self.p.poll() is None:
            self.p.stdin.close()
            try:self.p.wait(7)
            except subprocess.TimeoutExpired:self.p.terminate();self.p.wait(5)
        self.p.stdout.close()

def controller(args):
    need(os.name=="nt","windows_controller_required")
    addr=str(ipaddress.IPv4Address(args.host));target="root@"+addr
    need(1024<=args.port<=65535,"port")
    root=Path(__file__).resolve().parents[2]
    from tools.build_live_update149 import verify
    from research.clients.web_tls_fixture import make_test_pair,_openssl_bin
    opts=["-o","BatchMode=yes","-o","StrictHostKeyChecking=yes","-o","UpdateHostKeys=no","-o","ConnectTimeout=8","-o","ConnectionAttempts=1"]
    def ssh(cmd):return subprocess.run(["ssh",*opts,target,cmd],check=True,capture_output=True,text=True,timeout=20).stdout.strip()
    before=ssh("systemctl show amadeus-daily79.service amadeus-ip-edge.service -p MainPID -p ActiveState")
    need(before.count("ActiveState=active")==2,"production_not_ready")
    with socket.socket() as probe:probe.bind((HOST,args.port))
    remote=ssh("mktemp -d /var/tmp/amadeus-cross155.XXXXXXXX")
    need(re.fullmatch(r"/var/tmp/amadeus-cross155\.[A-Za-z0-9]{8}",remote) is not None,"remote_dir")
    cloudproc=tunnel=None
    def stop_tunnel():
        nonlocal tunnel
        if tunnel is not None:
            if tunnel.poll() is None:tunnel.terminate();tunnel.wait(8)
            tunnel=None
    try:
        with tempfile.TemporaryDirectory(prefix="amadeus-cross155-") as work:
            w=Path(work).resolve();node=w/"node";node.mkdir();slot=w/"slot"
            verify(root/BUNDLE,SHA,extract=slot)
            cloud_tls,pc_tls=make_test_pair(node,_openssl_bin());sys.path.insert(0,str(slot))
            from amadeus import web_live_replication as r,web_live_preview as preview
            need(Path(r.__file__).resolve().is_relative_to(slot),"wrong_pc_slot");restrict_loopback()
            shutil.copyfile(Path(__file__),w/"runner.py")
            subprocess.run(["scp",*opts,"runner.py","node/ca.pem","node/server.pem","node/server.key",target+":"+remote+"/"],cwd=w,check=True,timeout=30)
            ssh(f"chmod 700 {remote} && chmod 600 {remote}/* && chown -R nobody:nogroup {remote}")
            cmd=f"runuser -u nobody -- env -i PATH=/usr/bin:/bin HOME={remote} TMPDIR=/tmp timeout 180 python3 -I -S -B {remote}/runner.py cloud --root {remote} --port {args.port} --pin {cloud_tls['peer_sha256']}"
            with (w/"cloud.stderr").open("wb") as err,(w/"tunnel.stderr").open("wb") as terr:
                cloudproc=LineProc(["ssh",*opts,target,cmd],err);info=cloudproc.read();need(info.get("ready") and info["port"]==args.port and info["platform"].startswith("linux"),"remote_ready")
                need(abs(time.time()-info["epoch"])<8,"clock_difference")
                a,b=info["a"],info["b"]
                def start_tunnel():
                    nonlocal tunnel
                    tunnel=subprocess.Popen(["ssh",*opts,"-o","ExitOnForwardFailure=yes","-N","-T","-L",f"127.0.0.1:{args.port}:127.0.0.1:{args.port}",target],stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=terr,creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
                    def ready():
                        need(tunnel.poll() is None,"ssh_forward_failed")
                        try:
                            with socket.create_connection((HOST,args.port),timeout=.5):return True
                        except OSError:return False
                    wait_for(ready,"forward_timeout",10)
                start_tunnel()
                ctx=ssl.create_default_context(cafile=str(pc_tls["ca"]))
                try:
                    with closing(HTTPSConnection(HOST,args.port,context=ctx,timeout=3)) as c:
                        c.request("POST","/_private/replica/exchange",b"{}",{"Content-Type":"application/json"});res=c.getresponse();need(res.status!=200,"untrusted_client_accepted")
                except (ssl.SSLError,OSError):pass
                ca,cert,key=preview._make_ca_and_leaf(w);pc=w/"pc";r.init_pc(pc);pw="pc-fixture-"+uuid4().hex
                cfg={"peer_port":args.port,"tls":pc_tls}
                with r.open_pc(pc,pw,cert,key,**cfg) as ps,serving(ps):
                    p=Browser(ps,ca,pw)
                    wait_for(lambda:len(p.api("state")["agenda"])==2 and "cloud-memory155" in str(p.api("state")["messages"]),"initial_transfer")
                    need("private-only155" not in str(p.api("state")["messages"]),"private_leak")
                    emit({"phase":"initial_sync", "mtls":True,"windows":True,"linux":True})
                    stop_tunnel()
                    p.api("agenda",op(id=a,title="pc-offline155",date="2034-05-08"));p.api("agenda",op(id=b,title="late-offline155",date="2034-05-15"));payload=op(title="survive155",date="2034-06-01");p.api("agenda",payload);p.api("agenda",payload)
                    ps.replica.state("_computed_chat",("fixture155",op(text="pc-memory155"),"synthetic pc answer155"))
                    wait_for(lambda:p.api("state")["sync"]["status"]=="offline","real_disconnect")
                    time.sleep(8);need(cloudproc.rpc("offline")["ok"],"cloud_offline_edit")
                    start_tunnel();ps.replica.control("now")
                    wait_for(lambda:p.api("state")["sync"]["status"]=="synced","reconnect")
                    st=p.api("state");check_state(st)
                    need([v["date"] for v in p.api("history",{"id":a})["history"]]==["2034-05-01","2034-05-08","2034-05-10"],"pc_history")
                    need(p.api("history",{"id":b})["history"]==[],"pc_deleted_history")
                    need("late-offline155" not in str(ps.replica.store.export(0)),"pc_erased_body")
                    emit(cloudproc.rpc("check"));emit({"phase":"real_partition_reconciled","pcRevision":st["revision"]})
                stop_tunnel()
                with r._pc_pair(pc) as pair:check_state(pair.state());need(pair.history(b)==[],"pc_cold_tombstone")
                need(cloudproc.rpc("cold")["cold"],"cloud_cold")
                cloudproc.stop();cloudproc=None
                emit({"ok":True,"windowsECS":True,"privateOmitted":True,"bothOrdinaryMemory":True,"realSSHTunnelStoppedAndRejoined":True,"deleteWins":True,"idempotent":True,"bothCold":True,"providerCalls":0})
    finally:
        stop_tunnel()
        if cloudproc:cloudproc.stop()
        # Remove only the newly created rehearsal directory and no production files.
        ssh(f"python3 -I -S -B -c 'import shutil,pathlib; p=pathlib.Path(\"{remote}\"); assert p.parent==pathlib.Path(\"/var/tmp\") and p.name.startswith(\"amadeus-cross155.\") and p.resolve()==p; shutil.rmtree(p)' ")
        after=ssh("systemctl show amadeus-daily79.service amadeus-ip-edge.service -p MainPID -p ActiveState")
        need(before==after,"production_changed")
        emit({"cleanup":True,"productionUnchanged":True})

def main():
    p=argparse.ArgumentParser(description=__doc__);sub=p.add_subparsers(dest="role",required=True)
    c=sub.add_parser("cloud");c.add_argument("--root",required=True);c.add_argument("--port",required=True,type=int);c.add_argument("--pin",required=True)
    w=sub.add_parser("controller");w.add_argument("--host",required=True);w.add_argument("--port",default=19855,type=int)
    args=p.parse_args();(cloud if args.role=="cloud" else controller)(args)
if __name__=="__main__":main()
