"""Strict digest, prior UI paths and same-store QQ synthetic slot acceptance."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

from tools.build_live_update181 import verify
from tools.accept_live_update170 import _PROBE as _PRIOR

_QQ = r"""
    # Same source slot: one model call produces automatic voice+approved image.
    import struct,zlib
    from amadeus import qq_media,web_voice,qq_runtime
    from types import SimpleNamespace
    root=qstate/"qq-stickers";root.mkdir()
    def chunk(tag,data):return struct.pack(">I",len(data))+tag+data+struct.pack(">I",zlib.crc32(tag+data))
    (root/"smile.png").write_bytes(b"\x89PNG\r\n\x1a\n"+chunk(b"IHDR",struct.pack(">IIBBBBB",1,1,8,2,0,0,0))+chunk(b"IDAT",zlib.compress(b"\x00\xff\xc0\x00"))+chunk(b"IEND",b""))
    catalog=qq_media.StickerCatalog(root,{"smile":"smile.png"})
    calls=[];media_posts=[];speech_calls=[];media_states=[]
    class AutoLocal:
        def run_llm_qq(self,model,messages,cancel,*,qq_options,image_b64=None):
            need(model=="fixture170-local" and qq_options=={"allow_voice":True,"sticker_ids":["smile"]},"qq_auto_scope")
            need("fixture170-QQ ordinary" in repr(messages),"qq_auto_same_memory")
            calls.append(1);return "こんにちは。今日も研究を続けよう。｜你好。今天也继续研究。","smile","none",{"voice":True,"sticker_id":"smile"}
    class TTS:
        def synthesize(self,ja,cancel,*,pc_only=False):
            need(pc_only and len(ja)<=32,"qq_short_pc_voice")
            speech_calls.append(1);return web_voice._wav(24000,b"\x01\x00"*2400)
    s.live_text._local_pc_executor=AutoLocal();s.current76.speech=TTS()
    def fake_media(method,path,headers,body):
        if path=="/app/getAppAccessToken":return 200,{},{"access_token":"synthetic-qq-token","expires_in":120}
        if path=="/v2/users/fixture-owner/files":
            need(body["srv_send_msg"] is False and body["file_type"] in (1,3),"qq_upload_scope")
            media_posts.append(body["file_type"]);return 200,{},{"file_info":"synthetic-info","ttl":120}
        need(path=="/v2/users/fixture-owner/messages","qq_send_scope")
        need(body["msg_type"]==0 or body["msg_type"]==7 and body["content"]==" ","qq_c2c_compat")
        media_posts.append("text" if body["msg_type"]==0 else "media");return 200,{},{"id":"synthetic-receipt"}
    q2,_=qq_channel_service.build_channel(s,qstate,owner_id="fixture-owner",app_id="synthetic-app",secret_source=lambda:"synthetic-only",enabled=True,request=fake_media,auto_media=True,allow_voice=True,stickers=catalog,silk_encoder=lambda pcm,rate:b"\x02#!SILK_V3\x04\x00abcd",media_observer=media_states.append)
    raw2={"op":0,"t":"C2C_MESSAGE_CREATE","d":{"author":{"user_openid":"fixture-owner"},"id":"fixture-qq-id-auto","content":"fixture181-auto media","timestamp":datetime.now(timezone.utc).isoformat()}}
    need(q2.on_message(q2.transport.accept(raw2))=="accepted","qq_auto_accept")
    need(q2.process_once()=="sent" and len(calls)==1 and len(speech_calls)>=1,"qq_auto_single_model")
    need(media_posts==["text",3,"media",1,"media"] and "voice_sent" in media_states and "image_sent" in media_states,"qq_auto_media_receipts")
    need("fixture181-auto media" in str(b.api("state")["messages"]) and "sticker_id" not in str(b.api("state")["messages"]),"qq_intent_no_memory")
    from amadeus.qq_proactive_daily import QQDailySources
    source=QQDailySources(s.live_proactive,memory_enabled=False)
    need(all(c.kind=="agenda" for c in source.candidates()),"qq_memory_default_off")
    from amadeus.qq_pinned_egress import make_pinned_transport
    try:make_pinned_transport({"api.bot.qq.com":["127.0.0.1"],"api.sgroup.qq.com":["119.147.3.206"]})
    except ValueError:pass
    else:raise AssertionError("qq_bad_pins")
"""
_ANCHOR='    b.logout()\n\nclass Model'
if _PRIOR.count(_ANCHOR)!=1:raise RuntimeError("previous_probe_changed")
_PROBE=_PRIOR.replace(_ANCHOR,_QQ+"\n"+_ANCHOR,1).replace("qqDisabledByDefault=True)))","qqDisabledByDefault=True,qqAutoMedia=True,qqOneLocalCall=True,qqFollowupDefaultOff=True)))")


def accept(path,expected):
    with tempfile.TemporaryDirectory(prefix="amadeus-slot181-") as folder:
        root=Path(folder).resolve();slot=root/"slot";scratch=root/"scratch";scratch.mkdir(mode=0o700)
        verified=verify(path,expected,extract=slot)
        env={k:v for k,v in os.environ.items() if k.upper() in {
            "PATH","PATHEXT","SYSTEMROOT","WINDIR","COMSPEC","PROGRAMFILES","PROGRAMFILES(X86)","NUMBER_OF_PROCESSORS"}}
        env.update({k:str(scratch) for k in ("TMP","TEMP","TMPDIR","HOME","USERPROFILE","LOCALAPPDATA")})
        run=subprocess.run([sys.executable,"-I","-S","-B","-X","utf8","-c",_PROBE,str(slot),str(scratch)],
            cwd=scratch,env=env,capture_output=True,timeout=90,creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
        if run.returncode:
            code=run.stderr.decode(errors="replace").splitlines()[-1:] or ["probe_failed"]
            raise RuntimeError("isolated product candidate: "+code[0][:180])
        return {**verified,**json.loads(run.stdout.decode("utf-8").splitlines()[-1])}


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("zip");p.add_argument("--sha256",required=True)
    args=p.parse_args();print(json.dumps(accept(args.zip,args.sha256),ensure_ascii=False))
if __name__=="__main__":main()

