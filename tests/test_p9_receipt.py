"""Run the exact Android receipt comparison without a network or emulator."""
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
from unittest import TestCase


SOURCE = Path(__file__).resolve().parents[1] / "clients/android/p9tls/PendingReceipt.java"
JBR = Path(r"D:/Code/Android Studio/jbr/bin")
HARNESS = """
package org.amadeus.p9tls;

class ReceiptTest {
    static final String epoch = "a".repeat(32);
    static final String id = "14cd8962-7d04-460f-8127-f4408224a80d";
    static final String other = "28e42000-625b-42b4-aac9-b95b47034831";

    static void expect(String message, String token, String ledger, int sequence, String event, boolean retired) {
        String actual = PendingReceipt.check(token, ledger, sequence, event, retired);
        if (!actual.contains(message)) throw new AssertionError(actual);
    }

    public static void main(String[] args) {
        String token = PendingReceipt.encode(epoch, 2, id);
        if (!token.equals(epoch + "/2/" + id)) throw new AssertionError();
        expect("已写入", token, epoch, 2, id, false);
        expect("尚未查到", token, epoch, 1, other, false);
        expect("无法判定", token, epoch, 0, "", false);
        expect("无法判定", token, epoch, 2, other, false);
        expect("无法判定", token, epoch, 3, other, false);
        if (PendingReceipt.target(token, "b".repeat(32)) != -1) throw new AssertionError();
        if (!PendingReceipt.check(token, epoch, 3, other, false, id).contains("之后还有新修订"))
            throw new AssertionError();
        if (!PendingReceipt.check(token, epoch, 3, other, false, other).contains("无法判定"))
            throw new AssertionError();
        if (!PendingReceipt.check(token, epoch, 3, other, true, id).contains("撤回"))
            throw new AssertionError();
        expect("账本不同", token, "b".repeat(32), 2, id, true);
        expect("已撤回", token, epoch, 2, id, true);
        expect("异常", token + "/", epoch, 2, id, false);
        expect("异常", "bad", epoch, 2, id, false);
        if (!PendingReceipt.check(null, epoch, 2, id, false).isEmpty()) throw new AssertionError();
        try {
            PendingReceipt.encode(epoch, 1, "not-an-id");
            throw new AssertionError();
        } catch (IllegalArgumentException expected) {}
    }
}
"""


class ReceiptTest(TestCase):
    def test_reconcile_android_token(self):
        javac = JBR / "javac.exe" if (JBR / "javac.exe").is_file() else shutil.which("javac")
        if not javac:
            self.skipTest("Requires the Android build JDK")
        java = Path(javac).with_name("java" + Path(javac).suffix)
        with TemporaryDirectory() as temp:
            harness = Path(temp) / "ReceiptTest.java"
            harness.write_text(HARNESS, encoding="utf-8")
            subprocess.run([javac, "-encoding", "UTF-8", "-d", temp, SOURCE, harness],
                           check=True, timeout=30)
            subprocess.run([java, "-cp", temp, "org.amadeus.p9tls.ReceiptTest"],
                           check=True, timeout=30)
