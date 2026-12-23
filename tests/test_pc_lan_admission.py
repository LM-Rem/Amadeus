"""LAN-mode HTTPS at virtual RFC1918 endpoints; every real socket is 127.0.0.1.

Only map the test accept tuple and bind system call. Real server auth, TLS, Host, Origin,
CSRF, session-source binding, ordinary/private business logic and ASR opt-in are unchanged.
"""
from contextlib import closing,contextmanager,redirect_stdout
from io import StringIO
from http.client import HTTPSConnection
from http.cookies import SimpleCookie
import json
import os
from pathlib import Path
import socket
from socketserver import TCPServer
import ssl
import subprocess
import tempfile
import unittest
from unittest.mock import patch
from uuid import uuid4

from amadeus import web_lan as admission,web_live_replication as pc,web_voice,web_pc_bridge
from research.clients.web_host_smoke import waiting
from research.clients.web_tls_fixture import _openssl_bin
from tests.test_pc_offline_dialogue import fake, MODEL
from tests.test_web_transport import _serve

HOST,PHONE,OTHER="192.168.237.40","192.168.237.41","192.168.237.42"
PASS="sample-lan-password-138"


class Policy(unittest.TestCase):
    def test_defaults_and_rejects_incomplete_broad_or_ambiguous_config(self):
        self.assertTrue(admission.replica_admission().admits("127.0.0.1"))
        self.assertFalse(admission.replica_admission().admits(PHONE))
        cases=[(HOST,False,()),("127.0.0.1",False,[PHONE]),(HOST,True,()),(HOST,True,[HOST]),
               (HOST,True,[PHONE,PHONE]),(HOST,True,PHONE),(HOST,True,["*"]),(HOST,True,["10.2.0.1/16"]),
               (HOST,True,["8.8.8.8"]),(HOST,True,["127.0.0.1"]),(HOST,True,["::1"]),
               ("0.0.0.0",True,[PHONE]),("localhost",True,[PHONE]),("::",True,[PHONE]),
               ("192.168.237.255",True,[PHONE]),(HOST,True,["10.1.2.0"]),(HOST,True,["10.0.0."+str(i+1) for i in range(9)])]
        for bind,yes,allow in cases:
            with self.subTest(bind=bind,yes=yes,allow=allow),self.assertRaises(ValueError):
                admission.replica_admission(bind,allow_lan=yes,allowed_clients=allow)
        a=admission.replica_admission(HOST,allow_lan=True,allowed_clients=[PHONE])
        self.assertTrue(a.admits(PHONE));self.assertFalse(a.admits(OTHER));self.assertFalse(a.admits(HOST))


class Browser:
    def __init__(self,server,ctx):
        self.server,self.ctx=server,ctx;self.cookie=self.csrf=""
    def call(self,path,data=None,*,headers=None,method=None):
        s=self.server;h={"Host":s.authority};encoded=data
        if self.cookie:h["Cookie"]=self.cookie
        if data is not None:
            h.update({"Origin":s.origin,"Content-Type":"application/json","X-CSRF-Token":self.csrf})
            if not isinstance(data,bytes):encoded=json.dumps(data).encode()
        h.update(headers or {})
        with closing(HTTPSConnection(HOST,s.server_port,context=self.ctx,timeout=4)) as c:
            # TLS checks the real configured LAN identity even though the virtual adapter is on loopback.
            raw=socket.create_connection(("127.0.0.1",s.server_port),timeout=4)
            try:c.sock=self.ctx.wrap_socket(raw,server_hostname=HOST)
            except BaseException:raw.close();raise
            c.request(method or ("GET" if data is None else "POST"),path,encoded,h)
            with c.getresponse() as r:
                body=r.read()
                if r.getheader("Content-Type","").startswith("application/json"):body=json.loads(body)
                return r.status,body,dict(r.getheaders())
    def api(self,path,data=None):
        st,v,_=self.call("/api/"+path,data)
        if st!=200:raise AssertionError((path,st,v))
        return v
    def login(self):
        st,v,h=self.call("/api/login",{"password":PASS,"device_name":"synthetic phone"})
        if st!=200:raise AssertionError(("login",st))
        jar=SimpleCookie();jar.load(h["Set-Cookie"]);k,=jar.values()
        self.cookie=k.key+"="+k.value;self.csrf=v["csrf"];return v


class LAN(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:exe=_openssl_bin()
        except FileNotFoundError as exc: raise unittest.SkipTest(str(exc)) from None
        root=tempfile.TemporaryDirectory(prefix="amadeus138-certs-");cls.addClassCleanup(root.cleanup)
        cls.root=Path(root.name).resolve()
        def cert(name,san):
            crt,key=cls.root/(name+".pem"),cls.root/(name+".key")
            subprocess.run([exe,"req","-x509","-newkey","rsa:2048","-nodes","-days","2","-subj","/CN="+HOST,
                "-addext","subjectAltName="+san,"-keyout",str(key),"-out",str(crt)],
                cwd=cls.root,check=True,timeout=20,capture_output=True,creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
            return crt,key
        cls.cert,cls.key=cert("ip","IP:"+HOST);cls.wrong,cls.wkey=cert("dns","DNS:"+HOST)
        cls.ctx=ssl.create_default_context(cafile=str(cls.cert))

    def setUp(self):
        self.state=Path(self.enterContext(tempfile.TemporaryDirectory(prefix="amadeus138-data-"))).resolve()/"pc"
        pc.init_pc(self.state)
        self.source=PHONE
    @contextmanager
    def serve(self,**kw):
        def virtual_bind(server):
            self.assertEqual(server.selected,HOST)
            server.server_address=("127.0.0.1",0);TCPServer.server_bind(server)
            server.server_name,server.server_port=server.server_address[:2]
        def virtual_accept(server):
            conn,(real_ip,port)=TCPServer.get_request(server)
            self.assertEqual(real_ip,"127.0.0.1");return conn,(self.source,port)
        with patch.object(pc._Server,"server_bind",virtual_bind),patch.object(pc._Server,"get_request",virtual_accept):
            with pc.open_pc(self.state,PASS,self.cert,self.key,port=18786,bind=HOST,allow_lan=True,
                            allowed_clients=[PHONE,OTHER],**kw) as s,_serve(s):
                self.assertEqual(s.socket.getsockname()[0],"127.0.0.1")
                yield s

    def test_bad_identity_or_ambiguous_port_refused_before_bind(self):
        for cert,key,port in ((self.wrong,self.wkey,18786),(self.cert,self.key,0)):
            with self.subTest(port=port),patch.object(pc._Server,"server_bind",side_effect=AssertionError("bound")):
                with self.assertRaises(ValueError),pc.open_pc(self.state,PASS,cert,key,port=port,bind=HOST,
                                                              allow_lan=True,allowed_clients=[PHONE]):pass
        ctx=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER);ctx.load_cert_chain(self.cert,self.key)
        admission.verify_replica_identity(ctx,self.cert,HOST)
        with self.assertRaisesRegex(ValueError,"tls_identity_not_valid"):admission.verify_replica_identity(ctx,self.cert,OTHER)

    def test_primary_cli_with_local_ca_kit_without_binding_lan_or_trusting_ca_systemwide(self):
        from amadeus.web_pc_tls_setup import prepare
        kit=prepare(self.state.parent/"independent-tls-kit",address=HOST,openssl=_openssl_bin())
        observed=[]
        def local_bind(server):
            self.assertEqual(server.selected,HOST);server.server_address=("127.0.0.1",0);TCPServer.server_bind(server)
            server.server_name,server.server_port=server.server_address[:2]
        def inspect(server,**unused):
            observed.append(server.admission)
            self.assertEqual(server.socket.getsockname()[0],"127.0.0.1")
        with patch.object(pc._Server,"server_bind",local_bind),patch.object(pc._Server,"serve_forever",inspect),patch.object(
                pc.getpass,"getpass",return_value=PASS),redirect_stdout(StringIO()):
            pc.main(["serve-pc","--state",str(self.state),"--cert",kit["cert"],"--key",kit["key"],
                     "--port","18786","--allow-lan","--bind",HOST,"--allow-client",PHONE,"--allow-client",OTHER])
        self.assertEqual(len(observed),1)
        self.assertEqual(observed[0].clients,frozenset((PHONE,OTHER)))
        self.assertFalse(kit["trustInstalled"])

    def test_two_distinct_admitted_clients_have_distinct_sessions_and_unlisted_never_logs_in(self):
        with self.serve() as s:
            a,b=Browser(s,self.ctx),Browser(s,self.ctx);a.login()
            self.source=OTHER
            self.assertEqual(a.call("/api/session")[0],401)
            b.login()
            self.assertEqual(b.api("session")["device_name"],"synthetic phone")
            self.source=PHONE
            self.assertEqual(b.call("/api/session")[0],401)
            self.assertEqual(a.call("/api/session")[0],200)
            for ip in ("192.168.237.43","127.0.0.1",HOST):
                self.source=ip
                with self.subTest(ip=ip),self.assertRaises((OSError,ssl.SSLError)):a.call("/")
            self.assertEqual(len(s.sessions),2)

    def test_origin_credentials_proxy_independent_of_admission(self):
        with self.serve() as s:
            a=Browser(s,self.ctx)
            self.assertEqual(a.call("/pc-stage-frame")[0],401)
            self.assertEqual(a.call("/api/login",{"password":PASS,"device_name":"fixture"},headers={"Origin":"https://unrelated.invalid"})[0],403)
            opts=a.login();self.assertFalse(opts["pc_asr"])
            for h in ({"Host":"unrelated.invalid"},{"X-Real-IP":PHONE},{"Forwarded":"ignored"},{"Via":"ignored"}):
                self.assertEqual(a.call("/api/session",headers=h)[0],403)
            name={"title":"approved","date":"2038-02-06","op_id":str(uuid4())}
            for h in ({"Origin":"null"},{"X-CSRF-Token":"wrong"}):
                self.assertEqual(a.call("/api/agenda",name,headers=h)[0],403)
            self.assertEqual(a.api("state")["agenda"],[])
            self.assertEqual(a.call("/asr134.js")[0],404)
            self.assertEqual(a.call("/api/pc-dialogue/asr/reserve",{})[0],404)
            self.assertNotIn("microphone=(self)",a.call("/")[2]["Permissions-Policy"])
            for path in ("/api/live-avatar-pack","/_private/replica/exchange","/_sync/exchange"):
                self.assertEqual(a.call(path)[0],404)

    def test_http_business_path_synthetic_llm_voice_local_role_and_explicit_asr(self):
        wav=web_voice._wav(16000,bytes(960))
        with fake(),patch.object(web_pc_bridge.LocalPCExecutor,"run_tts",return_value=wav) as tts,patch.object(
                web_pc_bridge.LocalPCExecutor,"run_asr",return_value="合成草稿") as asr,self.serve(
                    ollama_models=[MODEL],tts_voices=["F1"],local_asr=True) as s:
            a=Browser(s,self.ctx);opt=a.login();self.assertTrue(opt["pc_asr"])
            self.assertEqual(a.call("/pc-stage-frame")[0],200)
            self.assertIn("sandbox allow-scripts",a.call("/pc-stage-frame")[2]["Content-Security-Policy"])
            self.assertIn("microphone=(self)",a.call("/")[2]["Permissions-Policy"])
            self.assertEqual(a.call("/asr134.js")[0],200);self.assertEqual(a.api("pc-dialogue/models")["models"],[MODEL])
            a.api("agenda",{"op_id":str(uuid4()),"title":"virtual phone appointment","date":"2037-02-13"})
            a.api("pc-dialogue/mode",{"mode":"private"})
            op={"op_id":str(uuid4()),"mode":"private"}
            a.api("pc-dialogue/start",{**op,"model":MODEL,"text":"LAN_PRIVATE_138"})
            waiting(lambda:a.api("pc-dialogue/show",op)["status"]=="done","virtual LAN generation")
            self.assertEqual(a.call("/api/pc-dialogue/speak",{**op,"index":0,"voice":"F1"})[:2],(200,wav))
            aid=str(uuid4())
            reserve={"capture":aid,"mode":"private","consent":"transcribe-reviewed-pcm-only"}
            self.assertEqual(a.call("/api/pc-dialogue/asr/reserve",reserve,headers={"Origin":"null"})[0],403)
            self.assertEqual(a.call("/api/pc-dialogue/asr/reserve",reserve,headers={"X-CSRF-Token":"wrong"})[0],403)
            self.source=OTHER
            self.assertEqual(a.call("/api/pc-dialogue/asr/reserve",reserve)[0],401)
            self.source=PHONE
            ticket=a.api("pc-dialogue/asr/reserve",{"capture":aid,"mode":"private","consent":"transcribe-reviewed-pcm-only"})["ticket"]
            st,body,_=a.call("/api/pc-dialogue/asr/transcribe",bytes(3200),headers={
                "Content-Type":"application/octet-stream","X-Amadeus-Capture":aid,"X-Amadeus-ASR-Ticket":ticket,"X-Amadeus-Mode":"private"})
            self.assertEqual((st,body["draft"]),(200,"合成草稿"));self.assertEqual((tts.call_count,asr.call_count),(1,1))
            a.api("pc-dialogue/mode",{"mode":"ordinary"});state=a.api("state")
            self.assertFalse(state["messages"]);self.assertEqual(len(state["agenda"]),1)
            a.api("logout",{});self.assertEqual(a.call("/api/session")[0],401)

