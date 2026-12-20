"""No-network enrollment boundary and the offline Windows OpenSSL approval path."""
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from xml.etree import ElementTree as ET

from tools import p9_device_certificate as enrollment

ROOT=Path(__file__).resolve().parents[1]
OPENSSL=Path("D:/Code/Git/mingw64/bin/openssl.exe")


class OfflineEnrollmentTest(unittest.TestCase):
    def test_manifest_is_separate_and_without_any_permission(self):
        root=ET.parse(ROOT/"clients/android/p9enroll/AndroidManifest.xml").getroot()
        ns="{http://schemas.android.com/apk/res/android}"
        self.assertEqual(root.attrib,{"package":"org.amadeus.p9enroll"})
        self.assertEqual([e.tag for e in root],["application"])
        app=root[0]
        self.assertEqual(app.get(ns+"allowBackup"),"false")
        self.assertEqual(app.get(ns+"usesCleartextTraffic"),"false")
        self.assertEqual([e.tag for e in app],["activity"])

    @unittest.skipUnless(OPENSSL.is_file(), "Requires the existing Windows OpenSSL executable")
    def test_public_request_review_approval_boundaries_and_client_chain(self):
        with TemporaryDirectory() as temp:
            root=Path(temp)
            work=root/"dedicated-ca"
            ca=enrollment.new_workspace(OPENSSL,work)
            request=root/"request.pem"
            enrollment.tool(OPENSSL,"req","-x509","-newkey","ec","-pkeyopt","ec_paramgen_curve:prime256v1",
                            "-nodes","-days","1","-sha256","-subj","/"+enrollment.DEVICE,
                            "-keyout",root/"only-test.key","-out",request)
            reviewed=enrollment.approve(OPENSSL,work,request)
            self.assertFalse(reviewed["issued"])
            self.assertEqual(ca["authority_sha256"],reviewed["authority_sha256"])
            output=root/"approved.pem"
            before=reviewed["request_sha256"]
            wrong=("0" if before[0]!="0" else "1")+before[1:]
            with self.assertRaises(ValueError):
                enrollment.approve(OPENSSL,work,request,wrong,output)
            self.assertFalse(output.exists())
            issued=enrollment.approve(OPENSSL,work,request,before,output)
            self.assertEqual(issued["ttl_hours"],24)
            self.assertEqual(output.read_bytes().count(b"-----BEGIN CERTIFICATE-----"),2)
            self.assertNotIn(b"PRIVATE KEY",output.read_bytes())
            with self.assertRaises(FileExistsError):
                enrollment.approve(OPENSSL,work,request,before,output)
            with self.assertRaises(ValueError):
                enrollment.approve(OPENSSL,work,output)
