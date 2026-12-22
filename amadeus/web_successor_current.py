"""Mount the explicit next-model fixture in the original authenticated current-answer UI, not a second app.

It binds HTTPS loopback only. Keeps AMF1 sessions/history and original UI/TTS controls. A new shared successor ledger alone
controls the new model's attempts/amount. A distinct mock-only counter is used only for mock audio. No credentials
for a provider, no automatic response retry or model switch. Production enablement is not available.
"""
from contextlib import contextmanager
from types import MethodType
import time
from . import web,web_unified as unified,web_current_speech as current,web_provider_service as original
from . import web_qwen38_text as codec
from .web_cloud_budget import RequestBudget
from .web_successor_text import SuccessorText

LABEL="本机回环演练：仅把本次文字交给北京 qwen3.8-flash 协议替身，不访问百炼、不产生费用。朗读仍是模拟"
_MOCK_LABEL="离线模拟：不会发送给供应商"


def _once(raw,before,after):
    if raw.count(before)!=1:raise web._Problem(500,"successor_static_contract_changed")
    return raw.replace(before,after)


def _new(c,owner,data):
    if (type(data) is not dict or set(data)!={"op_id","text","confirm_current_text","successor_text_consent"}
        or data["confirm_current_text"] is not True or data["successor_text_consent"]!=codec.CONSENT):
        raise web._Problem(403,"confirm_successor_current_text")
    op=current._uuid(data["op_id"],"invalid_op_id");words=current._text(data["text"],2000,"text")
    # Validate wire shape before any ordinary count, job, or money admission; no network here.
    try:codec.prepare(workspace="ws-fixture",region=codec.REGION,model=codec.MODEL,current_text=words,consent=codec.CONSENT)
    except ValueError:raise web._Problem(400,"invalid_current_text") from None
    try:known=c.server.store.compute_committed(op,c.server.store.compute_key(codec.MODEL,words))
    except (ValueError,FileExistsError):raise web._Problem(409,"previous_turn") from None
    if known or op in c.server.compute.turns:raise web._Problem(409,"previous_turn")
    c.drop(owner);c.server.compute.command("compute/start",{"op_id":op,"text":words,"model":codec.MODEL},owner)
    turn=c.by_owner[owner]=current.Turn(owner,op,time.monotonic()+current.TTL)
    return {"turn":turn.key}


@contextmanager
def profile(pair,password,cert,key,*,text,mock_voice_count,port=0):
    # Build, fully mount and only then return the server; no default or alternate paid listener.
    if (type(text) is not SuccessorText or type(mock_voice_count) is not RequestBudget or
            getattr(pair,"node",None)!="cloud"):raise ValueError("explicit_cloud_fixture_required")
    if (mock_voice_count.path.name!="mock-voice98.sqlite3" or mock_voice_count.path.parent==text.ledger.path.parent):
        raise ValueError("dedicated_separate_mock_voice_count_required")
    mock_voice_count.usage()
    # Use the original no-supplier-key login profile. The fixture cannot forward to a real API.
    with unified.make_browser(pair,password,cert,key,port=port,local_memory=False) as server:
        server.compute=unified._LocalRouting(server,text)  # The retired AMB1 donor must never receive new text attempts.
        # Deliberately do NOT expose legacy /provider73, its old consent header, or generic compute/start.
        server.provider_enabled=False;server.cookie_name="__Host-amadeus_successor98_"+str(server.server_port)
        server.RequestHandlerClass=original._Handler
        with current.mount(server,mock_voice_count):
            c=server.current76;c.new=MethodType(_new,c)
            prior=server.RequestHandlerClass
            class Handler(prior):
                def _headers_ok(self):
                    if self.path in ("/provider73","/provider73.js","/api/compute/start"):
                        raise web._Problem(403,"successor_must_use_current_answer")
                    super()._headers_ok()
                def _json(self,status,value,**kw):
                    if status==200 and self.path=="/api/compute" and type(value) is dict and "models" in value:
                        value={**value,"models":[]}
                    super()._json(status,value,**kw)
                def _reply(self,status,body,kind,**kw):
                    if status==200 and self.path=="/current76" and kind.startswith("text/html"):
                        body=_once(body,_MOCK_LABEL.encode(),LABEL.encode())
                    if status==200 and self.path=="/current76.js" and "javascript" in kind:
                        body=_once(body,b"confirm_current_text:true}",b'confirm_current_text:true,successor_text_consent:"'+codec.CONSENT.encode()+b'"}')
                    super()._reply(status,body,kind,**kw)
            server.RequestHandlerClass=Handler
            try:yield server
            finally:server.RequestHandlerClass=prior
