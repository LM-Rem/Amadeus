"""AMF2 source-bound daily chat fixture: real loopback HTTPS login/chat, synthetic generator only.

python -B -X utf8 -m research.clients.web_amf2_runtime213
No existing DB, credential, public listener, model, or QQ connectivity is required/used.
"""
from contextlib import closing, contextmanager
from http.client import HTTPSConnection
from http.server import ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from uuid import uuid4
import hmac
import json
import secrets
import ssl
import time

from amadeus import web, web_lan
from amadeus.web_amf2_runtime import AMF2LocalRuntime, LocalAccess
from amadeus.web_chat_withdrawal import init_candidate
from .web_tls_fixture import make_test_pair


class SyntheticLocal:
    model = "local-fixture"
    def ready(self):
        return True
    def generate(self,ctx,prompt,cancel):
        if cancel.is_set():
            raise ValueError("memory_turn_cancelled")
        if '"user_quote"' in ctx.system_prompt and "第四格" in ctx.system_prompt:
            return "四段目です。｜在第四格。"
        return "記録は見ていない。｜没有引用该记录。"


class _Handler(web._Handler):
    def _headers_ok(self):
        super()._headers_ok()
        if self.command == "POST" and self.headers.get_all("Origin",[]) != [self.server.origin]:
            raise web._Problem(403,"invalid_origin")
        allowed = (("/api/login","/api/logout","/api/chat","/api/withdraw")
                   if self.command == "POST" else ("/api/session",))
        if self.path not in allowed:
            raise web._Problem(404,"not_found")

    def _post(self):
        s = self.server
        if self.path in ("/api/login","/api/logout"):
            super()._post()
            return
        with s.gate:
            s.prune(time.monotonic())
            token,session = self._session()
            csrf = self.headers.get_all("X-CSRF-Token",[])
            if len(csrf)!=1 or not web._TOKEN.fullmatch(csrf[0]) or not hmac.compare_digest(csrf[0],session.csrf):
                raise web._Problem(403,"invalid_csrf")
        @contextmanager
        def guard():
            with s.gate:
                s.prune(time.monotonic())
                if s.sessions.get(token) is not session:
                    raise web._Problem(401,"unauthorized")
                yield
        access = LocalAccess(s.preview_channel,guard)
        data = self._body()
        try:
            if self.path == "/api/withdraw" and set(data)=={"op_id","target"}:
                answer = s.runtime.withdraw(access,data["op_id"],data["target"])
            elif self.path == "/api/chat" and data.keys() in ({"text","op_id"},{"text","op_id","queries"}):
                receipt = s.runtime.chat(access,op_id=data["op_id"],prompt=data["text"],queries=data.get("queries",()))
                with guard():
                    answer = {**receipt,"answer":s.runtime.answer(access,receipt["op_id"])}
            else:
                raise web._Problem(400,"invalid_payload")
        except KeyError:
            raise web._Problem(404,"source_unavailable") from None
        except ValueError as exc:
            code = exc.args[0] if exc.args and type(exc.args[0]) is str else ""
            raise web._Problem(409,code if web._CODE.fullmatch(code) else "memory_unavailable") from None
        self._json(200,answer)


class _Server(web_lan._LanServer):
    # Delegate HTTP lifetime only, no automatic peer poller/registry or old store.
    def serve_forever(self,poll_interval=.1):
        try:
            ThreadingHTTPServer.serve_forever(self,poll_interval=poll_interval)
        finally:
            self.runtime.clear()

    def prune(self,now):
        before=len(self.sessions)
        super().prune(now)
        if before!=len(self.sessions):
            self.runtime.clear()


def make_preview(pair,password,cert,key,*,channel,backend=None,index=None,planner=None,cognition=None):
    # Channel is fixed in the trusted test host; even the synthetic QQ lane only binds HTTPS loopback.
    if channel not in ("web","pc","qq") or type(password) is not str or not 16<=len(password)<=256:
        raise ValueError("isolated_preview_required")
    tls=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    tls.minimum_version=ssl.TLSVersion.TLSv1_2
    tls.load_cert_chain(cert,key,password=web_lan._reject_encrypted_key)
    runtime=AMF2LocalRuntime(pair,backend or SyntheticLocal(),index=index,planner=planner,cognition=cognition)
    s=_Server(0,password.encode("utf8"),address="127.0.0.1",tls=tls)
    s.RequestHandlerClass=_Handler
    s.runtime,s.preview_channel=runtime,channel
    return s


@contextmanager
def serving(server):
    with server:
        thread=Thread(target=server.serve_forever,kwargs={"poll_interval":.02},daemon=True)
        thread.start()
        try:
            yield server
        finally:
            server.shutdown()
            thread.join(3)


class Browser:
    def __init__(self,server,ca):
        self.server=server
        self.ssl=ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        self.ssl.load_verify_locations(cafile=ca)
        self.headers={"Origin":server.origin,"Content-Type":"application/json"}

    def post(self,path,data):
        with closing(HTTPSConnection("127.0.0.1",self.server.server_port,context=self.ssl,timeout=10)) as c:
            c.request("POST","/api/"+path,json.dumps(data).encode(),self.headers)
            resp=c.getresponse()
            result=json.loads(resp.read())
            if path=="login" and resp.status==200:
                self.headers.update({"Cookie":resp.getheader("Set-Cookie").split(";")[0],"X-CSRF-Token":result["csrf"]})
            return resp.status,result


def smoke():
    with TemporaryDirectory(prefix="amadeus-synthetic-213-") as tmp:
        root=Path(tmp);(root/"tls").mkdir()
        sc,_=make_test_pair(root/"tls")
        pair=init_candidate(root/"trial","cloud")
        password=secrets.token_urlsafe(26)
        try:
            with serving(make_preview(pair,password,sc["cert"],sc["key"],channel="web")) as server:
                browser=Browser(server,sc["ca"])
                def post(action,data):
                    status,body=browser.post(action,data)
                    if status!=200:
                        raise ValueError("fixture_http_failed:"+str(status)+":"+str(body.get("error")))
                    return body
                post("login",{"password":password,"device_name":"synthetic-213"})
                x,y,z=(str(uuid4()) for _ in range(3))
                post("chat",{"op_id":x,"text":"云纹扳手放在第四格。"})
                hit=post("chat",{"op_id":y,"text":"之前提过的位置在哪？","queries":["云纹扳手"]})
                if hit["inputs"]!=1 or "第四格" not in hit["answer"]:
                    raise ValueError("missing_synthetic_grounding")
                post("withdraw",{"op_id":str(uuid4()),"target":x})
                plain=post("chat",{"op_id":z,"text":"还能找到吗？","queries":["云纹扳手"]})
                if plain["inputs"] or "第四格" in plain["answer"]:
                    raise ValueError("withdrawn_grounding")
                post("logout",{})
        finally:
            pair.stop()
    return {"ok":True,"https":True,"sourceBound":True,"withdrawn":True,"realModels":0,"realQQ":0}


if __name__=="__main__":
    import sys
    if len(sys.argv)!=1:
        raise SystemExit("no data path or configuration accepted; synthetic only")
    print(json.dumps(smoke()))

