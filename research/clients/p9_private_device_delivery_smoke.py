"""Phone-side private delivery actual UI and exact returned namespace approval (no phone-to-host bridge)."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess
from research.clients.p9_device_enrollment_smoke import APP, REVIEWED_INDEPENDENT_V2, story as enroll
from research.clients.p9_private_selection_smoke import run

ROOT=Path(__file__).resolve().parents[2]
APK=ROOT/"build/p9-device-enrollment/Amadeus-P9-Private-Device.apk"
RECOVERY=ROOT/"build/p9-device-enrollment/Amadeus-P9-Private-Device-Recovery.apk"
PACKAGE=ROOT/"build/p9-private-device-delivery/Amadeus-P9-Private-Device-Delivery.zip"


def sha(file):
    with file.open("rb") as stream: return hashlib.file_digest(stream,"sha256").hexdigest()


def wsl(path):
    path=path.resolve()
    assert path.anchor.lower()=="d:\\"
    return "/mnt/d/"+path.as_posix()[3:]


def story(*,device,log,root,request,phone_pin,press,wait,ui,text,picker):
    response=root/"approved-private-device.json"
    exe=["wsl.exe","-d","Ubuntu-26.04","--","sh",wsl(ROOT/"research/clients/p9_private_setup_namespace_smoke.sh"),
         wsl(PACKAGE),sha(PACKAGE),wsl(request),wsl(response)]
    result=subprocess.run(exe,encoding="utf-8",errors="replace",capture_output=True,timeout=175)
    if result.stdout: log(result.stdout.strip())
    assert result.returncode==0,result.stderr
    output=json.loads(result.stdout.strip().splitlines()[-1])
    assert output["request"]==phone_pin
    reply=json.loads(response.read_bytes())
    assert output["ticket"]==sha(response)
    profile=json.loads(reply["endpoint_profile"])
    assert profile["address"]=="10.77.75.2" and profile["mode"]=="private-editor-synthetic-v1"
    rejected=root/"reject-address.json"
    rejected.write_text(json.dumps({**reply,"endpoint_profile":json.dumps({**profile,"address":"192.0.2.88"})}),
                        encoding="ascii")
    for file in (response,rejected): device("push",str(file),"/sdcard/Download/"+file.name)
    press("选择批准回包")
    picker(rejected.name)
    wait("回包无效、过期或不符合本机申请/试点")
    press("选择批准回包")
    picker(response.name)
    nodes=wait("核对本次公开批准回包")
    for found in ("10.77.75.2:46975",phone_pin,output["ticket"],output["epoch"],output["client_ca"],output["server_ca"]):
        assert text(nodes,found),"Missing independently verifiable private approval information"
    press("确认批准回包")
    wait("已保存一个批准回包 · 尚未连接")
    device("shell","am","force-stop",APP)
    device("shell","am","start","-n",APP+"/.Main")
    wait("已配对")
    press("私域合成预约")
    nodes=wait("批准端点 10.77.75.2:46975")
    assert text(nodes,"未连接") and not text(nodes,"D+")
    assert not any(text(nodes,label) for label in ("选择 CA","选择身份","选择试点配置","身份密码"))
    assert "default" not in device("shell","ip","route","show") and not device("reverse","--list").strip()
    log("Real private Android APK rejected non-RFC1918, approved one file returned by WSL from its own request, retained approval after process restart and did not auto-connect; no emulator-to-private-namespace network was attached")
    def uid():
        return re.search(r"(?:userId|appId)=(\d+)",device("shell","dumpsys","package",APP)).group(1)
    owner=uid()
    assert "Success" in device("install","-r",str(RECOVERY),timeout=30)
    assert uid()==owner and "versionCode=6" in device("shell","dumpsys","package",APP)
    device("shell","am","start","-n",APP+"/.Main")
    assert text(wait("回环合成预约"),phone_pin)
    press("回环合成预约")
    nodes=wait("回包未批准或已失效")
    assert text(nodes,"未连接") and not text(nodes,"10.77.75.2")
    log("Forward recovery v6 retained the phone Keystore identity and did not consume private authorization on the loopback page")
    log("P9 PRIVATE DEVICE DELIVERY LAYERED SMOKE PASSED")


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--broker",type=int,required=True)
    cli.add_argument("--console",type=int,required=True)
    cli.add_argument("--sha256",required=True)
    cli.add_argument("--delivery-sha256",required=True)
    cli.add_argument("--recovery-sha256",required=True)
    a=cli.parse_args()
    assert sha(APK)==a.sha256 and sha(PACKAGE)==a.delivery_sha256 and sha(RECOVERY)==a.recovery_sha256
    run(a.broker,a.console,REVIEWED_INDEPENDENT_V2,
        scenario=lambda device,log,root: enroll(device,log,root,apk=APK,after_request=story))
