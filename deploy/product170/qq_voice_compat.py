"""Bounded #170 compatibility/diagnostics for QQ media acceptance, no content logs."""
from amadeus import qq_channel_service as service


def media_compatible_request(request, emit=print):
    def call(method,path,headers,body):
        kind = None
        if method == "POST" and path.startswith("/v2/users/") and isinstance(body,dict):
            if path.endswith("/messages") and body.get("msg_type") == 7:
                body = dict(body)
                body.setdefault("content", " ")
                kind = "send"
            elif path.endswith("/files") and body.get("srv_send_msg") is False:
                kind = "upload"
        try:
            r = request(method,path,headers,body)
        except Exception as exc:
            if kind: emit("Amadeus QQ media " + kind + " transport_error " + type(exc).__name__)
            raise
        if kind:
            obj=r[2]
            code=obj.get("code") if isinstance(obj,dict) else None
            emit(f"Amadeus QQ media {kind} HTTP {r[0]} biz {code if type(code) is int else 0}")
        return r
    return call


def install_media_diagnostics(server, emit=print):
    original_plan=service.plan_reply
    original_build=service.build_media
    original_composer=service.MediaComposer
    original_tts=server.current76.speech.synthesize
    def plan(reply, **kwargs):
        voice=bool(isinstance(reply.get("qq"),dict) and reply["qq"].get("voice") is True)
        try: result=original_plan(reply,**kwargs)
        except Exception as exc:
            if voice:emit("Amadeus QQ media plan_error " + type(exc).__name__)
            raise
        if voice:emit("Amadeus QQ media plan " + ("voice" if result.voice_text else "no_voice"))
        return result
    def build(pl, **kwargs):
        if pl.voice_text:
            emit("Amadeus QQ media synthesis " + ("wav" if type(kwargs.get("wav")) is bytes else "missing") + " codec " + ("present" if kwargs.get("silk_encoder") is not None else "missing"))
        result=original_build(pl,**kwargs)
        if pl.voice_text:emit("Amadeus QQ media encode " + ("voice" if any(i.kind=="voice" for i in result.items) else "missing"))
        return result
    def tts(ja,cancel_event,*,pc_only=False):
        try: return original_tts(ja,cancel_event,pc_only=pc_only)
        except Exception as exc:
            if pc_only:
                code=str(exc) if type(exc) is ValueError and str(exc) in {"local_route_required","pc_offline","pc_invalid_tts_result","pc_timeout","voice_failed","cancelled","voice_unavailable"} else type(exc).__name__
                emit("Amadeus QQ media tts_error " + code)
            raise
    class ObservedComposer(original_composer):
        def __call__(self,answer,want_voice=False):
            if want_voice:emit("Amadeus QQ media voice_requested")
            result=super().__call__(answer,want_voice)
            if want_voice:emit("Amadeus QQ media composed " + ("voice" if any(i.kind=="voice" for i in result) else "missing"))
            return result
    service.plan_reply=plan;service.build_media=build;service.MediaComposer=ObservedComposer
    server.current76.speech.synthesize=tts
