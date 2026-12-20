package org.amadeus.p9enroll;

import android.content.Context;
import android.util.AtomicFile;
import java.io.File;
import java.io.IOException;
import java.io.InputStream;
import java.security.PrivateKey;
import java.security.cert.X509Certificate;

/** In-process carrier for the same UID; no Binder, Intent data, passwords or key bytes. */
public final class ApprovedIdentity {
    public final PrivateKey key;
    public final X509Certificate[] chain;
    private ApprovedIdentity(PrivateKey key, X509Certificate[] chain) { this.key=key; this.chain=chain; }
    public static ApprovedIdentity load(Context context) throws Exception {
        if (!BundleBuild.APP_PACKAGE.equals(context.getPackageName())) throw new IOException();
        AtomicFile approved = new AtomicFile(new File(context.getNoBackupFilesDir(), "approved-public-chain.pem"));
        if (BundleBuild.ENABLED) return fromChain(ApprovalIntake.load(context).identity);
        try (InputStream stream = approved.openRead()) {
            return fromChain(Main.validate(Main.read(stream)));
        }
    }
    public static ApprovedIdentity fromChain(X509Certificate[] checked) throws Exception {
        Main.verifyPossession(checked[0]);
        PrivateKey key=(PrivateKey)Main.store().getKey(Main.ALIAS,null);
        if (!Main.supportsTls(key)) throw new IOException("local device key must be enrolled for platform TLS");
        return new ApprovedIdentity(key,checked);
    }
    public static boolean available(Context context) {
        try { load(context); return true; }
        catch (Exception cannotUse) { return false; }
    }
}
