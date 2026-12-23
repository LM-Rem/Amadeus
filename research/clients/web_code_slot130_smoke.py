"""Non-root Linux, fixed #123/#129 slots. Synthetic and loopback only; never a deploy tool."""
from contextlib import closing, contextmanager
from http.client import HTTPSConnection
from http.cookies import SimpleCookie
import json
import os
from pathlib import Path
import selectors
import sqlite3
import ssl
import subprocess
import sys
import tempfile
import time
from uuid import uuid4

OLD = "fd23f7c118da8f7af9a6f48efc7d5030621ce8f714aa3153222be5deb839bb62"
NEW = "0da0e102f930634b74173a769c45cd63516e1365262f9fe8717a2d709e5dee50"
ROOT = Path(__file__).resolve().parents[2]

# Exactly one verified code root per fresh Python interpreter. No user site or checkout fallback.
_CHILD = r"""
import json,os,shutil,socket,sys,threading
from pathlib import Path
from uuid import uuid4
slot,scratch=map(Path,sys.argv[1:3]);action=sys.argv[3];port=int(sys.argv[4])
os.umask(0o077)
def need(x,c):
    if not x:raise ValueError(c)
def say(v):print(json.dumps(v),flush=True)
def run():
    need(sys.platform.startswith("linux") and os.geteuid()!=0,"linux_nonroot_required")
    need(slot.is_dir() and scratch.is_dir() and slot.parent==scratch.parent,"isolated_slots_only")
    ports=set()
    bind=socket.socket.bind
    def owned_bind(s,a):
        need(isinstance(a,tuple) and a[0]=="127.0.0.1","loopback_bind_only")
        bind(s,a);ports.add(s.getsockname()[1])
    socket.socket.bind=owned_bind
    def audit(e,a):
        if e=="socket.connect":
            ad=a[1];need(isinstance(ad,tuple) and ad[0]=="127.0.0.1" and ad[1] in ports,"nonfixture_connection_blocked")
        if e=="socket.getaddrinfo":need(a[0] in (None,"127.0.0.1"),"external_resolution_blocked")
    sys.addaudithook(audit)
    sys.path.insert(0,str(slot))
    from amadeus import web_daily_live as live,web_provider_service as gate,web_live_preview as preview
    def origins():
        for n,m in list(sys.modules.items()):
            if n=="amadeus" or n.startswith("amadeus."):
                need(Path(m.__file__).resolve().is_relative_to(slot),"mixed_code_origins")
    state=scratch/"state";creds=scratch/"creds";certs=scratch/"tls"
    if action=="init":
        for d in (state,creds,certs):d.mkdir(mode=0o700)   # refuse to initialize existing directories
        pw=sys.stdin.readline().strip();need(len(pw)>24,"invalid_fixture")
        gate.init(state)
        ca,cert,key=preview._make_ca_and_leaf(certs)
        for n,v in {"password":pw,"dashscope.key":"sk-synthetic-"+uuid4().hex,
                     "provider-policy.json":json.dumps({"workspace":"llm-fixture-slot130","approvedIPv4":"47.94.20.201"})}.items():
            (creds/n).write_text(v,encoding="utf8")
        for src,dst in [(cert,"cert.pem"),(key,"key.pem")]:shutil.copyfile(src,creds/dst)
        for p in creds.iterdir():p.chmod(0o600)
        origins();say({"initialized":True});return
    if action=="contend":
        try:
            with live.open_live_service(state,creds,port=0,verify_dns=False,text_transport=lambda *a:None,
                                        speech_transport=lambda *a:None):raise ValueError("second_slot_started")
        except BlockingIOError:
            origins();say({"directoryLockDenied":True});return
    need(action=="serve","invalid_mode")
    calls=0
    def text(host,path,data,token,guard):
        nonlocal calls
        calls+=1
        return json.dumps({"model":"qwen-flash","choices":[{"finish_reason":"stop","message":{"role":"assistant",
            "content":json.dumps({"ja":"合成の確認よ。","zh":"这是一条合成确认。","face":"neutral"},ensure_ascii=False)}}]},ensure_ascii=False).encode()
    def no_speech(*args):raise ValueError("speech_not_in_test")
    with live.open_live_service(state,creds,port=port,text_transport=text,speech_transport=no_speech,verify_dns=False) as srv:
        origins();need(srv.server_address[0]=="127.0.0.1","wrong_address")
        worker=threading.Thread(target=srv.serve_forever,kwargs={"poll_interval":0.05},daemon=True)
        worker.start()
        try:
            say({"port":srv.server_port,"pid":os.getpid(),"uid":os.geteuid(),"moduleOrigins":"oneSlot"})
            need(sys.stdin.readline().rstrip()=="STOP","unexpected_control")
        finally:
            srv.shutdown();worker.join(4);need(not worker.is_alive(),"listener_not_stopped")
    origins();say({"stopped":True,"fixtureModelCalls":calls})
try:run()
except Exception as e:
    # No request, secret, provider response or certificate paths in diagnostics.
    import traceback
    last=traceback.extract_tb(e.__traceback__)[-2:]
    say({"error":type(e).__name__+"_"+"_".join(i.name+":"+str(i.lineno) for i in last)});sys.exit(1)
"""

def need(ok,code):
    if not ok: raise RuntimeError(code)

def invoke(slot,scratch,action,port=0):
    env={"PATH":"/usr/bin:/bin","HOME":str(scratch),"TMPDIR":str(scratch),"LC_ALL":"C.UTF-8"}
    return subprocess.Popen([sys.executable,"-I","-S","-B","-X","utf8","-c",_CHILD,
                             str(slot),str(scratch),action,str(port)],cwd=scratch,env=env,
                            stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,encoding="utf8")

def line(proc,timeout=15):
    with selectors.DefaultSelector() as sel:
        sel.register(proc.stdout,selectors.EVENT_READ)
        need(bool(sel.select(timeout)),"child_response_timeout")
        raw=proc.stdout.readline(1024)
        need(raw.endswith("\n"),"missing_child_response")
        doc=json.loads(raw)
        need("error" not in doc,"child_error_"+str(doc.get("error","")))
        return doc

def finish(proc):
    if proc.poll() is None:
        proc.terminate()
        try:proc.wait(3)
        except subprocess.TimeoutExpired:proc.kill();proc.wait(3)
    proc.stdin.close();proc.stdout.close()

def oneshot(slot,scratch,action,payload=""):
    p=invoke(slot,scratch,action)
    try:
        p.stdin.write(payload+"\n");p.stdin.flush();info=line(p,35)
        need(p.wait(8)==0,"oneshot_failed");return info
    finally:finish(p)

@contextmanager
def service(slot,scratch,metrics,port=0):
    p=invoke(slot,scratch,"serve",port)
    try:
        info=line(p,18)
        need(info["moduleOrigins"]=="oneSlot" and info["uid"]==os.geteuid() and info["pid"]==p.pid,"wrong_service_process")
        try:yield info["port"]
        finally:
            p.stdin.write("STOP\n");p.stdin.flush();res=line(p,12)
            need(res["stopped"] is True and p.wait(8)==0,"service_did_not_stop")
            metrics.append(res["fixtureModelCalls"])
    finally:finish(p)

class Browser:
    def __init__(self,port,ca):
        self.port=port;self.ctx=ssl.create_default_context(cafile=str(ca));self.cookie="";self.csrf=""
    def request(self,path,data=None):
        headers={"Connection":"close"}
        if self.cookie:headers["Cookie"]=self.cookie
        if data is not None:
            headers.update({"Origin":"https://127.0.0.1:"+str(self.port),"Content-Type":"application/json"})
            if self.csrf:headers["X-CSRF-Token"]=self.csrf
        with closing(HTTPSConnection("127.0.0.1",self.port,context=self.ctx,timeout=6)) as c:
            c.request("GET" if data is None else "POST",path,None if data is None else json.dumps(data).encode(),headers)
            with c.getresponse() as r:
                raw=r.read(1500000);need(len(raw)<1500000,"unbounded_http_response")
                if path=="/api/login" and r.status==200:
                    jar=SimpleCookie();jar.load(r.getheader("Set-Cookie"));item,=jar.values()
                    self.cookie=item.key+"="+item.value;self.csrf=json.loads(raw)["csrf"]
                return r.status,raw
    def api(self,path,data=None):
        st,body=self.request("/api/"+path,data);need(st==200,"http_"+path.replace("/","_")+"_"+str(st));return json.loads(body)
    def verify_slot(self,slot):
        st,data=self.request("/live.js");need(st==200 and data==(slot/"clients/live_ui/live.js").read_bytes(),"wrong_served_slot")
    def turn(self,msg):
        t=self.api("current76/new",{"op_id":str(uuid4()),"text":msg,"confirm_current_text":True})["turn"]
        until=time.monotonic()+8
        while time.monotonic()<until:
            item=self.api("current76/show",{"turn":t})
            if item["status"]=="done":return
            need(item["status"] in ("queued","running","pending"),"fixture_turn_not_done")
            time.sleep(.05)
        raise RuntimeError("fixture_turn_timeout")

def file_identities(s):
    r=[]
    for name,appid in (("cloud.db",0x414D4631),("cloud.db.sync.sqlite3",0x41575331)):
        p=s/name;st=p.stat()
        with closing(sqlite3.connect(p.as_uri()+"?mode=ro",uri=True)) as db:
            need(db.execute("PRAGMA application_id").fetchone()==(appid,),"foreign_store")
        r.append((st.st_dev,st.st_ino))
    return tuple(r)

def test_run():
    need(sys.platform.startswith("linux") and os.geteuid()!=0,"requires_nonroot_linux")
    from tools.build_live_update123 import verify as v_old
    from tools.build_live_update129 import verify as v_new
    evidence=[];revs=[]
    with tempfile.TemporaryDirectory(dir="/tmp",prefix="amadeus-slot130-") as td:
        base=Path(td);scratch=base/"owned";scratch.mkdir(mode=0o700);a,b=base/"A",base/"B"
        va=v_old(ROOT/"build/live-update123"/OLD[:16]/"Amadeus-Live123-Code.zip",OLD,extract=a)
        vb=v_new(ROOT/"build/product129"/NEW[:16]/"Amadeus-Product129-Code.zip",NEW,extract=b)
        need(va["archive_sha256"]==OLD and vb["archive_sha256"]==NEW,"wrong_archive")
        password="simulation-"+uuid4().hex
        need(oneshot(a,scratch,"init",password)["initialized"],"failed_to_initialize")
        identities=file_identities(scratch/"state")
        def stable():need(file_identities(scratch/"state")==identities,"state_files_replaced")
        def agenda(st):return {v["id"]:(v["title"],v["date"]) for v in st["agenda"]}
        def msg(st,prompt):return any(m.get("role")=="user" and m.get("text")==prompt for m in st["messages"])
        first="旧槽合成对话130";second="新槽合成对话130";third="回退后合成对话130"
        oldop=str(uuid4());old_req={"op_id":oldop,"title":"撤回样例130","date":"2033-12-24"}
        with service(a,scratch,evidence) as port:
            br=Browser(port,scratch/"tls/ca.pem");br.verify_slot(a)
            need(br.request("/api/session")[0]==401,"anonymous_login")
            sess=br.api("login",{"password":password,"device_name":"synthetic-code-slot-130"})
            who=sess["device_id"]
            old_id=br.api("agenda",old_req)["agenda"][0]["id"]
            br.turn(first);st=br.api("state");need(msg(st,first) and old_id in agenda(st),"old_seed_missing")
            revs.append(st["revision"]);need(oneshot(b,scratch,"contend")["directoryLockDenied"],"concurrent_slot_not_refused")
        stable()
        with service(b,scratch,evidence,port):
            br.verify_slot(b);need(br.api("session")["device_id"]==who,"session_lost_on_upgrade")
            st=br.api("state");need(st["revision"]==revs[-1] and msg(st,first) and old_id in agenda(st),"old_state_lost")
            br.api("delete",{"op_id":str(uuid4()),"id":old_id})
            n=br.api("agenda",{"op_id":str(uuid4()),"title":"保留样例130","date":"2033-12-26"})
            keep=n["agenda"][0]["id"];br.turn(second);st=br.api("state")
            need(old_id not in agenda(st) and keep in agenda(st) and msg(st,second),"new_state_incomplete");revs.append(st["revision"])
        stable()
        with service(a,scratch,evidence,port):
            br.verify_slot(a);need(br.api("session")["device_id"]==who,"session_lost_on_rollback")
            st=br.api("state");need(st["revision"]==revs[-1] and keep in agenda(st) and old_id not in agenda(st),"rollback_restored_stale_data")
            replay=br.api("agenda",old_req);need(old_id not in agenda(replay) and replay["revision"]==revs[-1],"replayed_deleted_op")
            need(msg(st,first) and msg(st,second),"rollback_lost_history")
            br.turn(third);st=br.api("state");need(msg(st,third),"rollback_cannot_write");revs.append(st["revision"])
            br.api("logout",{});need(br.request("/api/session")[0]==401,"revocation_not_applied")
        stable()
        with service(b,scratch,evidence,port):
            br.verify_slot(b);need(br.request("/api/session")[0]==401,"revoked_session_resurrected")
            br.api("login",{"password":password,"device_name":"synthetic-fresh-browser-130"})
            st=br.api("state");need(st["revision"]==revs[-1] and old_id not in agenda(st) and keep in agenda(st)
                                  and all(msg(st,x) for x in [first,second,third]),"latest_state_not_preserved")
            br.api("logout",{})
        stable();need(evidence==[1,1,1,0] and revs[0]<revs[1]<revs[2],"unexpected_history_or_calls")
    return {"ok":True,"oldSha256":OLD,"newSha256":NEW,"slots":["123","129","123","129"],"nonRoot":True,
            "AMF1AndLedgerInodesStable":True,"sessionSurvivesUpgradeAndRollback":True,"concurrentSlotRefused":True,
            "sameOpCannotResurrectDeletedItem":True,"newHistoryRetained":True,"revokedSessionStill401":True,
            "revisions":revs,"syntheticModelCalls":sum(evidence),"realProviderCalls":0,"externalConnections":0}

if __name__=="__main__":
    print(json.dumps(test_run(),ensure_ascii=False))

