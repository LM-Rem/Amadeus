"""Phone-generated AndroidKeystore request -> offline Windows approval -> same-device import."""
import argparse
from hashlib import file_digest
import json
from pathlib import Path
import re
import subprocess
import sys
import time
import xml.etree.ElementTree as ET

from research.clients.p9_private_selection_smoke import run

ROOT=Path(__file__).resolve().parents[2]
APP="org.amadeus.p9enroll"
APK=ROOT/"build/p9-device-enrollment/Amadeus-P9-Device-Enrollment.apk"
REVIEWED_INDEPENDENT_V2="1fde57384d0f5b6eddaeb1bdbc7763882041d4cbed527ae4eeb52d020c1579ac"
DOCS={"com.android.documentsui","com.google.android.documentsui"}
REQ="amadeus-device-request.pem"
ISSUED="amadeus-device-approved.pem"


def story(device,log,root,after_approval=None,apk=APK,after_request=None,*,app=APP,component='.Main'):
    assert "Success" in device("install",str(apk),timeout=30)
    def start():
        device("shell","am","start","-n",app+"/"+component)
    def view():
        dump="/data/local/tmp/p9-device-pairing-ui.xml"
        device("shell","uiautomator","dump",dump,timeout=14)
        return [e.attrib for e in ET.fromstring(device("shell","cat",dump)).iter("node")]
    def text(nodes, value):
        return any(value.casefold() in n.get("text","").casefold() for n in nodes)
    def wait(value, seconds=24):
        end=time.monotonic()+seconds
        while time.monotonic()<end:
            nodes=view()
            if text(nodes,value): return nodes
        raise RuntimeError("Expected synthetic UI: "+value)
    def tap(nodes, value, desc=False):
        key="content-desc" if desc else "text"
        for n in nodes:
            if n.get(key,"").casefold()==value.casefold() and n.get("enabled")=="true":
                left,top,right,bottom=map(int,re.findall(r"\d+",n["bounds"]))
                device("shell","input","tap",str((left+right)//2),str((top+bottom)//2))
                return True
        return False
    def press(value):
        assert tap(wait(value),value), "Expected enabled button: "+value
    def picker(file=None):
        end=time.monotonic()+31
        while time.monotonic()<end:
            nodes=[n for n in view() if n.get("package") in DOCS]
            if file and tap(nodes,file): return
            if file is None and (tap(nodes,"Save") or tap(nodes,"保存")): return
            if tap(nodes,"Downloads") or tap(nodes,"下载"):
                continue
            for name in ("Show roots","Open navigation drawer","显示根目录","打开导航抽屉"):
                if tap(nodes,name,desc=True): break
        raise RuntimeError("Expected DocumentsUI action unavailable")
    def cert_ui():
        nodes=wait("申请指纹 SHA")
        match=next((re.search(r"[a-f0-9]{64}",n.get("text","")) for n in nodes if "申请指纹" in n.get("text","")),None)
        assert match
        return match.group(0)
    def platform_tool(*args,code=0):
        proc=subprocess.run([sys.executable,"-B","-X","utf8",str(ROOT/"tools/p9_device_certificate.py"),*map(str,args)],
                            cwd=root,capture_output=True,encoding="utf-8",timeout=25)
        assert proc.returncode==code,"Unexpected Windows consent tool refusal or approval: "+proc.stdout
        return json.loads(proc.stdout)
    start()
    wait("P9 设备证书试点")
    press("生成设备申请")
    phone_pin=cert_ui()
    press("导出公开申请")
    picker()
    wait("已导出公开申请")
    request=root/REQ
    # DocumentsUI create defaults to Downloads on the dedicated fresh AVD; no other device or directory is read.
    device("pull","/sdcard/Download/"+REQ,str(request))
    assert request.read_bytes().count(b"-----BEGIN CERTIFICATE-----")==1 and b"PRIVATE KEY" not in request.read_bytes()
    if after_request is not None:
        return after_request(device=device,log=log,root=root,request=request,phone_pin=phone_pin,
                             press=press,wait=wait,ui=view,text=text,picker=picker)
    workstation=root/"workstation-synthetic-authority"
    ca=platform_tool("init","--workspace",workstation)
    review=platform_tool("review","--workspace",workstation,"--request",request)
    assert review["issued"] is False and review["request_sha256"]==phone_pin and review["authority_sha256"]==ca["authority_sha256"]
    out=root/ISSUED
    if after_approval is None:
        wrong=("1" if phone_pin[0]=="0" else "0")+phone_pin[1:]
        platform_tool("issue","--workspace",workstation,"--request",request,"--confirm-sha256",wrong,"--out",out,code=3)
        assert not out.exists()
    result=platform_tool("issue","--workspace",workstation,"--request",request,"--confirm-sha256",phone_pin,"--out",out)
    assert result["issued"] is True and result["ttl_hours"]==24
    bundle=out.read_bytes()
    assert bundle.count(b"-----BEGIN CERTIFICATE-----")==2 and b"PRIVATE KEY" not in bundle
    if after_approval is None:
        platform_tool("issue","--workspace",workstation,"--request",request,"--confirm-sha256",phone_pin,"--out",out,code=3)
        assert out.read_bytes()==bundle
    log("Real phone-side Keystore request; Windows matched the visible fingerprint and issued a 24-hour client-only certificate"
        + ("; wrong approval was refused" if after_approval is None else ""))
    device("push",str(out),"/sdcard/Download/"+ISSUED)
    press("导入签发证书")
    picker(ISSUED)
    nodes=wait("核对 Windows 批准的 CA 指纹")
    assert text(nodes,ca["authority_sha256"])
    if after_approval is None:
        press("取消")
        nodes=wait("未导入证书")
        assert not text(nodes,"已配对")
        press("导入签发证书")
        picker(ISSUED)
        wait("核对 Windows 批准的 CA 指纹")
    press("确认导入")
    nodes=wait("已导入匹配的短期设备证书")
    assert text(nodes,"已配对") and text(nodes,phone_pin)
    if after_approval is not None:
        return after_approval(device=device,log=log,root=root,workstation=workstation,approved=out,
                    phone_pin=phone_pin,press=press,wait=wait,ui=view,text=text,tap=tap,picker=picker)
    pid=device("shell","pidof",app).strip()
    device("shell","am","force-stop",app)
    start()
    assert text(wait("已配对"),phone_pin) and device("shell","pidof",app).strip()!=pid
    log("Same phone key proved possession using Android Keystore; Windows CA confirmation cancel was harmless; import and process restart retained matching public certificate")
    press("删除本机试点身份")
    press("确认删除")
    nodes=wait("已删除本机试点身份")
    assert not text(nodes,"已配对") and not text(nodes,phone_pin)
    press("生成设备申请")
    second=cert_ui()
    assert second!=phone_pin
    press("导入签发证书")
    picker(ISSUED)
    nodes=wait("证书无效、过期或不属于此设备")
    assert text(nodes,second) and not text(nodes,"已配对")
    assert not device("reverse","--list").strip()
    log("The old public chain did not match the regenerated non-exportable Android key; removal and incorrect-device refusal passed")
    log("P9 DEVICE KEY ENROLLMENT OFFLINE SMOKE PASSED")


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--broker",type=int,required=True)
    cli.add_argument("--console",type=int,required=True)
    cli.add_argument("--sha256",required=True)
    a=cli.parse_args()
    with APK.open("rb") as stream: assert file_digest(stream,"sha256").hexdigest()==a.sha256
    run(a.broker,a.console,REVIEWED_INDEPENDENT_V2,scenario=story)
