"""The independent TLS APK cannot silently acquire another Android boundary."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from tools.build_p9_android_tls import _manifest


BASE=Path(__file__).resolve().parents[1]/"clients/android/p9tls/AndroidManifest.xml"


class AndroidPilotManifestTest(TestCase):
    def test_delivered_manifest_is_independent_and_closed(self):
        _manifest(BASE)

    def test_cleartext_backup_broadened_permission_and_exports_refused(self):
        source=BASE.read_text(encoding="utf-8")
        variants={
            "cleartext": source.replace('usesCleartextTraffic="false"','usesCleartextTraffic="true"'),
            "backup": source.replace('allowBackup="false"','allowBackup="true"'),
            "permission": source.replace('android.permission.INTERNET','android.permission.RECORD_AUDIO'),
            "component": source.replace('</application>','<service android:name=".Extra" android:exported="true"/></application>'),
            "old app": source.replace('org.amadeus.p9tls','org.amadeus.pocket'),
        }
        with TemporaryDirectory() as temporary:
            for key,variant in variants.items():
                with self.subTest(key=key):
                    self.assertNotEqual(source,variant)
                    target=Path(temporary)/"AndroidManifest.xml"
                    target.write_text(variant,encoding="utf-8")
                    with self.assertRaises(ValueError):
                        _manifest(target)
