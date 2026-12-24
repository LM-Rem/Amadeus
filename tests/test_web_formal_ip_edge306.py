"""#306 actual Nginx→loopback TLS; only temporary certs/state and synthetic workers."""
import base64,importlib.util,json,os,re,shutil,socket,ssl,subprocess,sys,time,unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing,contextmanager,ExitStack
from hashlib import sha256
from http.client import HTTPSConnection
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace as NS
from unittest import mock
from uuid import uuid4

ROOT=Path(__file__).resolve().parents[1]
RENDERER=ROOT/"deploy/https-edge/formal_ip_edge306.py"
loader=importlib.util.spec_from_file_location("formal_edge306_test",RENDERER)
edge=importlib.util.module_from_spec(loader);loader.loader.exec_module(edge)
LOOPBACK="127.0.0.1"
PASSWORD="disposable-edge-user-306"


class Render306(unittest.TestCase):
    def assert_routes(self,conf,get,post):
        block=conf.split("map $request $approved_route {",1)[1].split("}",1)[0]
        entries=re.findall(r'"~\^(GET|POST) ([^ ]+) HTTP/1\[\.\]\[01\]\$" 1;',block)
        actual=[(m,p.replace("[.]",".")) for m,p in entries]
        self.assertEqual(len(actual),len(set(actual)),"duplicate approved methods")
        self.assertEqual(set(actual),{*( ("GET",p) for p in get),*( ("POST",p) for p in post)})
    def test_default_exact_routes_and_no_unconsented_channels(self):
        conf=edge.render("47.92.0.1",18443,19444,reuse_existing=True)
        self.assertIn("listen 0.0.0.0:18443 ssl default_server;",conf)
        self.assertIn("47.92.0.1:18443 1;",conf)
        self.assertIn('"~^https://47[.]92[.]0[.]1:18443$" "https://127.0.0.1:19444";',conf)
        self.assertIn("__Host-amadeus_pc_19444",conf);self.assertNotIn("__Host-amadeus_daily85",conf)
        self.assert_routes(conf,edge.BASE_GET,edge.BASE_POST)
        for p in ("/api/admin/","/api/live/vision","/api/live/asr","/api/qq/","/api/sync/"):
            self.assertNotIn(p,conf)
        self.assertIn("proxy_pass_request_headers off;",conf)
        self.assertIn("proxy_ssl_verify on;",conf);self.assertIn("proxy_ssl_name 127.0.0.1;",conf)
        self.assertIn("proxy_next_upstream off;",conf)
        self.assertNotIn("proxy_set_header X-Forwarded",conf)
        self.assertNotIn("proxy_set_header Authorization",conf)
        self.assertNotIn("proxy_hide_header Content-Security-Policy",conf)
        self.assertNotIn("proxy_hide_header X-Frame-Options",conf)
    def test_profiles_are_separate_and_media_worker_opt_ins_exact(self):
        conf=edge.render(LOOPBACK,18443,19444,profile="shared-pc",bridge=True,avatar=True,loopback_rehearsal=True)
        self.assertIn("listen 127.0.0.1:18443",conf)
        self.assert_routes(conf,(*edge.BASE_GET,*edge.AVATAR_GET),(*edge.BASE_POST,*edge.SHARED_POST,*edge.AVATAR_POST,edge.WORKER))
        self.assertNotIn("/formal-web",conf);self.assertNotIn("/api/live/asr",conf);self.assertNotIn("/api/live/vision",conf)
        self.assertEqual(conf.count("proxy_set_header X-Amadeus-Avatar-Lease"),1)
        worker=conf.split("location = "+edge.WORKER,1)[1].split("proxy_pass https://",1)[0]
        self.assertIn("proxy_set_header Authorization $http_authorization;",worker)
        self.assertIn("client_max_body_size 4m;",worker);self.assertNotIn("proxy_set_header Cookie",worker)
        self.assertIn("if ($browserless = 0) { return 403; }",worker)
        formal=edge.render(LOOPBACK,18443,19444,profile="formal-web",loopback_rehearsal=True)
        self.assert_routes(formal,(*edge.BASE_GET,*edge.FORMAL_GET),(*edge.BASE_POST,*edge.FORMAL_POST))
        paid=edge.render(LOOPBACK,18443,19444,profile="formal-web",paid_web=True,loopback_rehearsal=True)
        self.assert_routes(paid,(*edge.BASE_GET,*edge.FORMAL_GET),(*edge.BASE_POST,*edge.FORMAL_POST,*edge.PAID_POST))
    def test_wrong_existing_address_port_and_inappropriate_scope_fail_closed(self):
        for ip in ("127.0.0.1","192.168.1.3","example.com","47.92.0.1;","224.0.0.1","::1"):
            with self.assertRaises(ValueError):edge.render(ip,18443,19444,reuse_existing=True)
        for p in (443,1023,65536,19444,"18443"):
            with self.assertRaises(ValueError):edge.render("47.92.0.1",p,19444,reuse_existing=True)
        with self.assertRaises(ValueError):edge.render("47.92.0.1",18443,19444)
        with self.assertRaises(ValueError):edge.render(LOOPBACK,18443,19444,bridge=True,loopback_rehearsal=True)
        with self.assertRaises(ValueError):edge.render(LOOPBACK,18443,19444,profile="internal",paid_web=True,loopback_rehearsal=True)
        cmd=[sys.executable,"-B",str(RENDERER),"render-existing","--public-ip","47.92.0.1","--port","18443","--upstream-port","19444","--profile","internal"]
        r=subprocess.run(cmd,capture_output=True);self.assertNotEqual(r.returncode,0);self.assertEqual(r.stdout,b"")


@contextmanager
def nginx_binary(case):
    exe=shutil.which("nginx")
    if exe:yield exe;return
    # #51 retained a previously verified Ubuntu distribution package. No apt,
    # download, system install or unrelated executable lookup is performed.
    cache=ROOT/"build/https-edge-tools51/nginx_1.28.3-2ubuntu1_amd64.deb"
    if not cache.is_file() or not shutil.which("dpkg-deb"):case.skipTest("existing local nginx executable/package unavailable")
    case.assertEqual(sha256(cache.read_bytes()).hexdigest(),"2e3aa6266ddb327feebc7e32e2e9c2c02fab7f9d5ca4cd34f5bf7f044568bb80")
    with TemporaryDirectory(prefix="amadeus-306-nginx-") as tmp:
        p=Path(tmp);subprocess.run(["dpkg-deb","-x",str(cache),str(p)],capture_output=True,check=True,timeout=20)
        exe=p/"usr/sbin/nginx";case.assertTrue(exe.is_file());yield str(exe)


def freeport():
    with socket.socket() as s:s.bind((LOOPBACK,0));return s.getsockname()[1]


@contextmanager
def running_edge(case,nginx,upstream,ca,*,wrong_ca=False,**opts):
    from tests.test_web_ip_edge import _make_ip_cert
    with TemporaryDirectory(prefix="amadeus-306-proxy-") as tmp:
        work=Path(tmp).resolve();port=freeport()
        for name in ("client-temp","proxy-temp","fastcgi-temp","uwsgi-temp","scgi-temp"):(work/name).mkdir(mode=0o700)
        _make_ip_cert(work,"edge")
        shutil.copy2(work/"edge.crt" if wrong_ca else ca,work/"upstream-ca.pem")
        (work/"nginx.conf").write_text(edge.render(LOOPBACK,port,upstream,loopback_rehearsal=True,**opts),encoding="utf8")
        args=[nginx,"-p",str(work)+"/","-c","nginx.conf"]
        t=subprocess.run([*args,"-t"],capture_output=True,text=True,timeout=10)
        case.assertEqual(t.returncode,0,t.stdout+t.stderr)
        proc=subprocess.Popen([*args,"-g","daemon off;"],stdout=subprocess.DEVNULL,stderr=subprocess.PIPE)
        try:
            until=time.monotonic()+6
            while time.monotonic()<until:
                if proc.poll() is not None:raise AssertionError(proc.stderr.read().decode(errors="replace"))
                try:
                    with socket.create_connection((LOOPBACK,port),timeout=.2):break
                except OSError:time.sleep(.05)
            else:case.fail("isolated edge never bound loopback")
            yield NS(port=port,origin="https://127.0.0.1:"+str(port),ca=work/"edge.crt",ssl=ssl.create_default_context(cafile=str(work/"edge.crt")))
        finally:
            if proc.poll() is None:proc.terminate()
            try:proc.wait(timeout=5)
            except subprocess.TimeoutExpired:proc.kill();proc.wait(timeout=5)
            proc.stderr.close()


class Client:
    def __init__(self,server):self.s=server;self.cookie=None;self.csrf=None
    def req(self,method,path,data=None,*,headers=None,session=True,origin=True,raw=None):
        h={}
        if method=="POST":
            h["Content-Type"]="application/json"
            if origin:h["Origin"]=self.s.origin
            if session and self.csrf:h["X-CSRF-Token"]=self.csrf
        if session and self.cookie:h["Cookie"]=self.cookie
        if headers:h.update(headers)
        body=raw if raw is not None else json.dumps(data if data is not None else {}).encode() if method=="POST" else None
        with closing(HTTPSConnection(LOOPBACK,self.s.port,context=self.s.ssl,timeout=50)) as conn:
            conn.request(method,path,body=body,headers=h)
            with conn.getresponse() as r:return r.status,dict(r.getheaders()),r.read()
    def post(self,path,data,**kw):
        status,headers,raw=self.req("POST",path,data,**kw)
        return status,json.loads(raw) if headers.get("Content-Type","").startswith("application/json") else raw
    def login(self,pw=PASSWORD):
        status,h,raw=self.req("POST","/api/login",{"password":pw,"device_name":"synthetic edge 306"},session=False)
        if status==200:self.cookie=h["Set-Cookie"].split(";")[0];self.csrf=json.loads(raw)["csrf"]
        return status,h,raw


@unittest.skipUnless(sys.platform.startswith("linux") and os.geteuid()!=0 and shutil.which("openssl"),"real nginx TLS requires nonroot Linux")
class TLS306(unittest.TestCase):
    def route_fixture(self):
        from tests.test_web_component_formal_web_routes286 import Routes
        Routes.setUpClass();self.addCleanup(Routes.doClassCleanups)
        h=Routes();self.addCleanup(h.doCleanups);h.setUp();return h
    @contextmanager
    def formal_backend(self):
        from amadeus.web_component_operator_entry import internal_browser,Unavailable
        from amadeus.web_component_formal_web_routes import FormalRouteMount,PC
        from amadeus.web_memory_component_index import ComponentMemoryIndex
        from research.clients.web_tls_fixture import make_test_pair
        h=self.route_fixture();d=h.t/"edge306-upstream";d.mkdir(mode=0o700);sc,_=make_test_pair(d)
        idx=ComponentMemoryIndex.initialize(h.t/"idx306",h.cl.store);self.addCleanup(idx.close)
        mount=FormalRouteMount(h.cl,pc_grant=h.route_grant(PC,h.pcroute()))
        cfg=NS(port=0,cert=sc["cert"],key=sc["key"])
        with internal_browser(cfg,PASSWORD,h.cl.store,idx,h.cl.witness,h.cl,Unavailable(),allow_text=False,optional_web_routes=mount) as server:
            yield h,mount,server,sc["ca"]
    def test_existing_browser_real_login_agenda_history_logout_and_deny_unmounted_routes(self):
        with nginx_binary(self) as nginx,self.formal_backend() as (_,mount,server,ca):
            # Test even a live optional mount blocked by default edge profile.
            with running_edge(self,nginx,server.server_port,ca,profile="internal") as endpoint:
                q=Client(endpoint);self.assertEqual(q.req("GET","/")[0],200)
                self.assertEqual(q.req("GET","/api/state")[0],401)
                self.assertEqual(q.req("GET","/",headers={"Host":"example.invalid"})[0],421)
                status,h,_=q.login();self.assertEqual(status,200)
                self.assertTrue(q.cookie.startswith("__Host-amadeus_pc_"+str(server.server_port)+"="))
                for flag in ("Secure","HttpOnly","SameSite=Strict","Path=/"):self.assertIn(flag,h["Set-Cookie"])
                self.assertEqual(h["Cache-Control"],"no-store");self.assertEqual(h["X-Frame-Options"],"DENY")
                self.assertEqual(q.req("GET","/api/state",headers={"Cookie":"unrelated=ignored; "+q.cookie})[0],200)
                self.assertEqual(q.req("GET","/api/state",headers={"Cookie":q.cookie+"; "+q.cookie})[0],401)
                self.assertEqual(q.req("GET","/api/state",headers={"Cookie":q.cookie+";\t"+q.cookie})[0],401)
                with closing(HTTPSConnection(LOOPBACK,endpoint.port,context=endpoint.ssl,timeout=10)) as c:
                    c.putrequest("GET","/api/state");c.putheader("Cookie",q.cookie);c.putheader("Cookie",q.cookie)
                    c.endheaders();r=c.getresponse();self.assertIn(r.status,(400,401));r.read()
                self.assertEqual(q.req("GET","/api/state",headers={"Cookie":"__Host-amadeus_daily85_18779="+"x"*43})[0],401)
                op=str(uuid4());agenda={"op_id":op,"title":"synthetic-edge-agenda","date":"2032-04-12"}
                for name,value,expected in (("Origin","https://evil.invalid",403),("Origin",endpoint.origin.replace("https","HTTPS"),403),("X-Forwarded-For","127.0.0.1",400),
                                            ("X-Forwarded-Host","localhost",400),("Forwarded","for=127.0.0.1",400),
                                            ("X-Original-URL","/api/admin",400),("Authorization","Bearer forbidden",403),
                                            ("X-CSRF-Token","bad",403)):
                    self.assertEqual(q.req("POST","/api/agenda",agenda,headers={name:value})[0],expected,(name,value))
                self.assertEqual(q.req("POST","/api/agenda",agenda,origin=False)[0],403)
                # Actual duplicate Origin is rejected; cannot be hidden by rewriting the first value.
                with closing(HTTPSConnection(LOOPBACK,endpoint.port,context=endpoint.ssl,timeout=10)) as c:
                    body=json.dumps(agenda).encode();c.putrequest("POST","/api/agenda")
                    for k,v in (("Origin",endpoint.origin),("Origin","https://evil.invalid"),("Cookie",q.cookie),("X-CSRF-Token",q.csrf),
                                ("Content-Type","application/json"),("Content-Length",str(len(body)))):c.putheader(k,v)
                    c.endheaders(body);r=c.getresponse();self.assertIn(r.status,(400,403));r.read()
                for path in ("/api/admin/status","/api/sync","/api/qq/send",edge.WORKER,"/api/live/asr","/api/live/vision/frame","/api/formal-web/open"):
                    self.assertEqual(q.req("POST",path,{})[0],404,path)
                for path in ("/admin","/formal-web","/live-stage-frame","/api/live-avatar-pack","/api/state?x=1","/api/%73tate","//api/state","/api/state/"):
                    self.assertEqual(q.req("GET",path)[0],404,path)
                self.assertEqual(q.req("GET","/api/agenda")[0],404)
                self.assertEqual(q.req("POST","/api/agenda",raw=b"x"*40000)[0],413)
                self.assertEqual(q.post("/api/agenda",agenda)[0],200)
                self.assertIn(b"synthetic-edge-agenda",q.req("GET","/api/state")[2])
                self.assertEqual(q.post("/api/history",{"id":op})[0],200)
                self.assertEqual(q.post("/api/live/memory/query",{"query":"synthetic-edge"})[0],200)
                self.assertEqual(q.post("/api/delete",{"op_id":str(uuid4()),"id":op})[0],200)
                self.assertNotIn(b"synthetic-edge-agenda",q.req("GET","/api/state")[2])
                self.assertEqual(q.post("/api/logout",{})[0],200);self.assertEqual(q.req("GET","/api/state")[0],401)
            self.assertEqual(len(server.sessions),0)
            with running_edge(self,nginx,server.server_port,ca,wrong_ca=True,profile="internal") as endpoint:
                self.assertEqual(Client(endpoint).login()[0],502)
            self.assertEqual(len(server.sessions),0,"wrong CA must not reach login")
    def test_signed_formal_web_exact_worker_and_ordinary_voice_through_edge(self):
        from amadeus.web_component_speech import CONSENT
        from tests.test_web_component_daily_compute241 import WAV
        with nginx_binary(self) as nginx,self.formal_backend() as (h,mount,server,ca),running_edge(self,nginx,server.server_port,ca,profile="formal-web",bridge=True) as endpoint:
            q=Client(endpoint);self.assertNotEqual(q.req("GET","/formal-web")[0],200)
            self.assertEqual(q.login()[0],200)
            code,headers,page=q.req("GET","/formal-web");self.assertEqual(code,200)
            self.assertIn("media-src blob:",headers["Content-Security-Policy"])
            self.assertIn("frame-ancestors 'none'",headers["Content-Security-Policy"])
            self.assertEqual(q.req("GET","/formal-web.js")[0],200);self.assertEqual(q.req("POST","/api/formal-web/paid/review",{})[0],404)
            self.assertEqual(q.post("/api/formal-web/open",{},headers={"X-CSRF-Token":"bad"})[0],403)
            self.assertEqual(q.post("/api/formal-web/open",{})[0],200)
            token="Bearer "+h.token
            def worker(packet,**kw):return q.post(edge.WORKER,packet,session=False,origin=False,headers={"Authorization":token,**kw})
            self.assertEqual(q.post(edge.WORKER,h.packet(1),session=False,origin=False)[0],403)
            for hdr in ({"Origin":endpoint.origin},{"Cookie":q.cookie},{"X-CSRF-Token":q.csrf},{"Sec-Fetch-Site":"same-origin"},{"Referer":endpoint.origin+"/"}):
                self.assertEqual(worker(h.packet(1),**hdr)[0],403,hdr)
            self.assertNotEqual(worker(h.packet(1),Authorization="Bearer "+"z"*43)[0],200)
            with closing(HTTPSConnection(LOOPBACK,endpoint.port,context=endpoint.ssl,timeout=10)) as c:
                data=json.dumps(h.packet(1)).encode();c.putrequest("POST",edge.WORKER)
                for k,v in (("Content-Type","application/json"),("Content-Length",str(len(data))),("Authorization",token),("Authorization","Bearer "+"z"*43)):c.putheader(k,v)
                c.endheaders(data);r=c.getresponse();self.assertIn(r.status,(400,403));r.read()
            self.assertEqual(worker(h.packet(1))[0],200)
            def job(future,seq,kind,result):
                for _ in range(400):
                    if future.done():self.fail(str(future.result()))
                    with mount._pc._hub._lock:
                        if mount._pc._hub._jobs:break
                    time.sleep(.02)
                status,reply=worker(h.packet(seq,pull=True));self.assertEqual(status,200,reply);j=reply["job"];self.assertEqual(j["kind"],kind)
                self.assertEqual(worker(h.packet(seq+1,active={"id":j["id"],"claim":j["claim"]},finish={"result":result}))[0],200)
            with ThreadPoolExecutor(1) as pool:
                f=pool.submit(q.post,"/api/formal-web/text",{"op_id":str(uuid4()),"text":"合成 edge 文本。"})
                job(f,2,"local_history_llm",{"answer":"そうね。｜是啊。","face":"surprise","motion":"random3"})
                status,out=f.result(10);self.assertEqual(status,200);self.assertEqual(out["pose"],["surprise","random3"])
                f=pool.submit(q.req,"POST","/api/formal-web/speech",{"turn":out["turn"],"index":0,"consent":CONSENT})
                job(f,4,"tts",{"wav_b64":base64.b64encode(WAV).decode()})
                status,headers,data=f.result(10);self.assertEqual(status,200);self.assertEqual(data,WAV);self.assertEqual(headers["Cache-Control"],"no-store")
            self.assertEqual(q.post("/api/logout",{})[0],200);self.assertNotEqual(worker(h.packet(6))[0],200)
    def test_avatar_opt_in_exact_lease_and_unchanged_stage_policy(self):
        from amadeus.web_component_avatar import ComponentAvatar,FIXTURE,CONSENT
        from amadeus.web_component_daily import preview
        from research.clients.web_tls_fixture import make_test_pair
        with nginx_binary(self) as nginx,TemporaryDirectory(prefix="amadeus-306-avatar-") as tmp:
            p=Path(tmp);d=p/"tls";d.mkdir(mode=0o700);sc,_=make_test_pair(d)
            file=p/"fixture.av86";file.write_bytes(FIXTURE);a=ComponentAvatar(file,sha256(FIXTURE).hexdigest(),fixture=True)
            with preview(PASSWORD,sc["cert"],sc["key"],avatar_backend=a) as server, running_edge(self,nginx,server.server_port,sc["ca"],profile="internal",avatar=True) as endpoint:
                q=Client(endpoint);self.assertEqual(q.req("GET","/api/live-avatar-pack")[0],401);self.assertEqual(q.login()[0],200)
                code,head,_=q.req("GET","/");self.assertEqual(code,200);self.assertIn("frame-src 'self'",head["Content-Security-Policy"])
                self.assertEqual(q.req("GET","/live-stage-frame")[0],409)
                status,grant=q.post("/api/live/avatar/authorize",{"consent":CONSENT});self.assertEqual(status,200)
                self.assertEqual(q.req("GET","/api/live-avatar-pack")[0],409)
                with closing(HTTPSConnection(LOOPBACK,endpoint.port,context=endpoint.ssl,timeout=10)) as c:
                    c.putrequest("GET","/api/live-avatar-pack");c.putheader("Cookie",q.cookie)
                    c.putheader("X-Amadeus-Avatar-Lease",grant["lease"]);c.putheader("X-Amadeus-Avatar-Lease","z"*32)
                    c.endheaders();r=c.getresponse();self.assertIn(r.status,(400,409));r.read()
                code,head,pack=q.req("GET","/api/live-avatar-pack",headers={"X-Amadeus-Avatar-Lease":grant["lease"]})
                self.assertEqual((code,pack),(200,FIXTURE));self.assertEqual(head["ETag"],grant["etag"]);self.assertEqual(head["Cache-Control"],"no-store")
                code,head,_=q.req("GET","/live-stage-frame");self.assertEqual(code,200)
                self.assertEqual(head["X-Frame-Options"],"SAMEORIGIN");self.assertIn("frame-ancestors 'self'",head["Content-Security-Policy"])
                self.assertIn("sandbox allow-scripts",head["Content-Security-Policy"]);self.assertIn("connect-src 'none'",head["Content-Security-Policy"])
                self.assertEqual(q.post("/api/live/avatar/check",{"lease":grant["lease"],"turn":None})[0],200)
                self.assertEqual(q.post("/api/live/avatar/release",{"lease":grant["lease"]})[0],200)
                self.assertEqual(q.req("GET","/api/live-avatar-pack",headers={"X-Amadeus-Avatar-Lease":grant["lease"]})[0],409)
                self.assertEqual(q.req("GET","/live-stage-frame")[0],409)
                self.assertEqual(q.post("/api/logout",{})[0],200)
    def test_shared_293_single_browser_qq_worker_original_protocol_over_edge(self):
        # Reuse the already reviewed native #293 journey. Its synthetic signed
        # QQ/PC fixtures remain unchanged; only browser and outgoing worker
        # sockets in that fixture now reach the actual Nginx boundary.
        from tests import test_web_component_shared_pc293 as shared
        from research.clients.web_amf2_runtime213 import Browser as OriginalBrowser
        H=shared.Shared293;H.setUpClass();self.addCleanup(H.doClassCleanups)
        h=H();h.setUp();self.addCleanup(h.doCleanups)
        with nginx_binary(self) as nginx,ExitStack() as st:
            urls={}
            def browser(server,ca):
                endpoint=st.enter_context(running_edge(self,nginx,server.server_port,ca,profile="shared-pc",bridge=True))
                urls.update(old=server.server_port,edge=endpoint)
                return OriginalBrowser(NS(origin=endpoint.origin,server_port=endpoint.port),endpoint.ca)
            def connection(host,port,**kw):
                self.assertEqual(host,LOOPBACK);self.assertEqual(port,urls["old"])
                return HTTPSConnection(host,urls["edge"].port,**kw)
            with mock.patch.object(shared,"Browser",side_effect=browser),mock.patch.object(shared,"HTTPSConnection",side_effect=connection):
                h.exercise("qq")
            self.assertIn("edge",urls)


if __name__=="__main__":unittest.main()
