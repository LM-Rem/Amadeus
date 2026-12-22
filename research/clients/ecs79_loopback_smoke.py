"""ECS79 only: local mock acceptance; no start/stop, provider credentials, outbound requests or audio files."""
import argparse
import contextlib
import http.client
from http.cookies import SimpleCookie
import json
import os
from pathlib import Path
import sqlite3
import ssl
import stat
import sys
import time
import uuid

CFG=Path("/etc/amadeus-daily79")
DB=Path("/var/lib/amadeus-daily79/budget.sqlite3")
RECEIPT=Path("/root/amadeus-daily79-smoke.receipt.json")
PORT=18779
DATE="2039-06-03"
LIMIT=2_100_000


def need(ok,reason):
    if not ok: raise ValueError(reason)


def read_private(p,limit):
    st=p.lstat()
    need(stat.S_ISREG(st.st_mode) and st.st_uid==os.geteuid() and not st.st_mode & 0o077 and
         st.st_nlink==1 and 0<st.st_size<=limit,"private_file_refused")
    with os.fdopen(os.open(p,os.O_RDONLY|os.O_NOFOLLOW),"rb") as f:
        need(os.path.samestat(st,os.fstat(f.fileno())),"private_file_changed")
        return f.read(limit+1)


def totals():
    # Only aggregate two counts, not chat, voice recordings, credentials or any other service's DB.
    need(DB.is_file() and not DB.is_symlink() and DB.resolve(strict=True)==DB,"budget_path_refused")
    with contextlib.closing(sqlite3.connect(DB.as_uri()+"?mode=ro",uri=True,timeout=2)) as db:
        db.execute("PRAGMA query_only=ON");db.execute("PRAGMA trusted_schema=OFF")
        need(db.execute("PRAGMA application_id").fetchone()==(0x414D4231,),"wrong_ledger")
        need(db.execute("SELECT daily,monthly FROM policy WHERE id=1").fetchall()==[(2,5)],"wrong_budget_policy")
        return list(db.execute("SELECT coalesce(sum(text_calls),0),coalesce(sum(tts_calls),0) FROM usage").fetchone())


class Browser:
    def __init__(self):
        self.origin=f"https://127.0.0.1:{PORT}"
        self.ctx=ssl.create_default_context(cafile=str(CFG/"cert.pem"));self.jar="";self.csrf=""
    def call(self,path,body=None,status=200):
        origin=self.origin; hdr={"Accept":"application/json"}
        if self.jar:hdr["Cookie"]=self.jar
        raw=None
        if body is not None:
            raw=json.dumps(body).encode()
            hdr.update({"Content-Type":"application/json","Origin":origin})
            if self.csrf:hdr["X-CSRF-Token"]=self.csrf
        with contextlib.closing(http.client.HTTPSConnection("127.0.0.1",PORT,context=self.ctx,timeout=5)) as conn:
            conn.request("POST" if raw is not None else "GET",path,body=raw,headers=hdr)
            r=conn.getresponse();content=r.read(LIMIT+1)
            need(r.status==status and len(content)<=LIMIT,"unexpected_http_result")
            if path=="/api/login" and status==200:
                j=SimpleCookie();j.load(r.getheader("Set-Cookie",""))
                need(len(j)==1,"login_cookie_missing")
                v=next(iter(j.values()));need(v["secure"] and v["httponly"] and v.key=="__Host-amadeus_provider73_"+str(PORT),"wrong_service_cookie")
                self.jar=v.key+"="+v.value;self.csrf=json.loads(content)["csrf"]
            return json.loads(content) if "application/json" in r.getheader("Content-Type","") else content


def run(after):
    need(not os.path.lexists(CFG/"provider-policy.json") and not os.path.lexists(CFG/"dashscope.key"),"provider_profile_present_do_not_test")
    # No secret sent until private TLS verifies the pinned service certificate or its operator-selected CA.
    public=CFG/"cert.pem";need(public.resolve(strict=True)==public,"certificate_refused")
    client=Browser();client.call("/current76",status=401)
    password=read_private(CFG/"password",260).removesuffix(b"\n").decode("ascii")
    client.call("/api/login",{"password":password,"device_name":"ECS79 synthetic acceptance"})
    del password
    try:
        compute=client.call("/api/compute");voice=client.call("/api/voice")
        need(compute.get("backend")=="mock" and "fixture-b" in compute.get("models",[]) and
             voice.get("backend")=="mock" and not voice.get("avatar"),"not_offline_fixture")
        client.call("/provider73",status=404)
        need("离线模拟".encode() in client.call("/current76"),"not_offline_current_turn")
        if after:
            info=json.loads(read_private(RECEIPT,8192))
            need(info.get("status")=="complete","incomplete_or_unknown_receipt")
            history=client.call("/api/history",{"id":info["item"]})["history"]
            need(any(row.get("current") and row.get("date")==DATE and row.get("title")==info["label"] for row in history),"synthetic_agenda_missing")
            need(totals()==info["expectedCounts"],"post_restart_counts_changed")
            result={"phase":"after-restart","syntheticAgendaPersisted":True,"actualCountsUnchanged":True}
        else:
            before=totals(); op=str(uuid.uuid4()); label="ECS79 synthetic "+op[:8]
            # Reserve the receipt before any content write. Never replay a partial/unknown first run.
            fd=os.open(RECEIPT,os.O_CREAT|os.O_WRONLY|os.O_EXCL|os.O_NOFOLLOW,0o600)
            with os.fdopen(fd,"w",encoding="ascii") as out:
                out.write('{"status":"started"}\n');out.flush();os.fsync(out.fileno())
            result=client.call("/api/agenda",{"op_id":op,"title":label,"date":DATE})
            item=next(i["id"] for i in result["agenda"] if i["title"]==label and i["date"]==DATE)
            turn=client.call("/api/current76/new",{"op_id":str(uuid.uuid4()),"text":"Paper test","confirm_current_text":True})["turn"]
            end=time.monotonic()+12
            while time.monotonic()<end:
                view=client.call("/api/current76/show",{"turn":turn})
                if view.get("status")=="done":break
                need(view.get("status") in ("queued","running"),"synthetic_reply_failed");time.sleep(.1)
            else:raise ValueError("synthetic_reply_timeout")
            need(view.get("mode")=="mock" and view.get("parts") and view["parts"][0].get("ja"),"not_mock_speech")
            part={"turn":turn,"index":0}
            client.call("/api/current76/speak",part,status=403)
            part["consent"]="send-reviewed-japanese-segment-once"
            wav=client.call("/api/current76/speak",part)
            need(isinstance(wav,bytes) and wav[:4]==b"RIFF" and wav[8:12]==b"WAVE","mock_wav_missing")
            del wav
            client.call("/api/current76/speak",part,status=409)
            client.call("/api/current76/stop",{"turn":turn})
            counts=totals();need(counts==[before[0],before[1]+1],"unexpected_mock_count_delta")
            with RECEIPT.open("r+",encoding="ascii") as out:
                json.dump({"status":"complete","item":item,"label":label,"expectedCounts":counts},out)
                out.truncate();out.flush();os.fsync(out.fileno())
            result={"phase":"initial","syntheticAgenda":True,"segmentWithoutConsentDenied":True,
                    "oneMockWav":True,"duplicateDenied":True,"textCountDelta":0,"ttsCountDelta":1}
    finally:
        client.call("/api/logout",{})
        client.call("/current76",status=401)
    return dict(result,ok=True,logoutDenied=True,paidRequests=0)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--after-restart",action="store_true");a=p.parse_args()
    need(sys.platform.startswith("linux") and os.geteuid()==0,"expected_local_ecs_operator")
    os.environ.pop("SSLKEYLOGFILE",None)
    print(json.dumps(run(a.after_restart),separators=(",",":")))


if __name__=="__main__":
    try:main()
    except (Exception,KeyboardInterrupt) as e:
        # Never print arbitrary response bodies, addresses, exceptions, cookie or certificate contents.
        reason=e.args[0] if type(e) is ValueError and e.args and e.args[0] in {
            "not_offline_fixture","not_offline_current_turn","provider_profile_present_do_not_test","not_mock_speech",
            "post_restart_counts_changed","synthetic_agenda_missing","incomplete_or_unknown_receipt",
            "unexpected_mock_count_delta","synthetic_reply_failed","synthetic_reply_timeout","wrong_service_cookie",
            "wrong_ledger","wrong_budget_policy","mock_wav_missing","unexpected_http_result"} else "local_test_refused"
        if isinstance(e,FileExistsError):reason="receipt_exists_do_not_repeat"
        sys.exit("ECS79_SMOKE_REFUSED "+reason)
