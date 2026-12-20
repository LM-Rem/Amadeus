"""Only the isolated named Android candidate and reviewed local #64 zipapp."""
import argparse
from uuid import uuid4

from research.clients.p9_android_tls_smoke import run

VERIFIED_NAMED_APK = "8f2ea63c17307ae1213d836ef5bde69cab1af79817b9d79c897d4e9caad05f89"


def story(*, desk, service, press, login, wait_for, sees, snapshot, log, input_field,
          port, fixture_ca_sha, **_):
    subject = "sample-appointment"

    def profile(lineage):
        return {"schema":1,"mode":"named-loopback-editor-fixture-v1","server_name":"amadeus-editor.test",
                "port":port,"lineage":lineage,"ca_sha256":fixture_ca_sha}

    with service(wrong_name=True):
        lineage = desk("health")["epoch"]
        assert not sees("D+",login("server-ca","连接失败",profile=profile(lineage)))
        log("Correct numeric loopback identity and CA, but the Android candidate rejects wrong DNS SAN")

    with service():
        epoch = desk("health")["epoch"]
        assert epoch == lineage
        desk("checkpoint","--epoch",epoch)
        desk("put","--epoch",epoch,"--event-id",str(uuid4()),"--sequence",1,
             "--revision",0,"--subject",subject,"--day",2,"--phase","planned")

        def day(which):
            rows=desk("sync","--epoch",epoch)["records"]
            return [row["payload"]["day_offset"] for row in rows if row["subject"]==subject][-1] == which

        assert not sees("D+",login("server-ca","连接失败",profile=profile(uuid4().hex)))
        assert day(2)
        log("Actual Android candidate refuses wrong configured ledger before exposing projection")

        connected = login("server-ca","已连接",profile=profile(epoch))
        assert not sees("D+",connected)
        press("同步")
        wait_for("当前 D+2")
        input_field("新日期（0–31）","7")
        press("暂存改期")
        wait_for("待确认")
        assert day(2), "staging changed the appointment before confirmation"
        press("确认改期")
        wait_for("改期已确认")
        assert day(7)
        press("同步")
        wait_for("当前 D+7")
        press("断开")
        assert not sees("D+",wait_for("未连接"))
        log("SAF profile + standard mTLS + independent identity: explicit edit D+2 to D+7, desktop readback and disconnect")


if __name__ == "__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port",type=int,required=True)
    parser.add_argument("--serial",required=True)
    parser.add_argument("--adb",default=r"D:/Code/AndroidSDK/platform-tools/adb.exe")
    parser.add_argument("--openssl",default=r"D:/Code/Git/mingw64/bin/openssl.exe")
    options=parser.parse_args()
    run(options.adb,options.openssl,options.port,options.serial,scenario=story,editor=True,
        packaged_editor=True,named_apk_sha256=VERIFIED_NAMED_APK)
