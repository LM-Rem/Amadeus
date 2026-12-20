package org.amadeus.p9tls;

import android.content.Context;
import org.amadeus.p9enroll.ApprovedIdentity;
import org.amadeus.p9enroll.ApprovalIntake;
import java.net.Socket;
import java.security.Principal;
import java.security.PrivateKey;
import java.security.cert.X509Certificate;
import javax.net.ssl.KeyManager;
import javax.net.ssl.SSLEngine;
import javax.net.ssl.X509ExtendedKeyManager;

/** Supplies a single checked AndroidKeyStore handle to platform JSSE, not a key export. */
final class DeviceLink {
    private static final String ALIAS = "approved-synthetic-client";

    static boolean available(Context context) { return ApprovedIdentity.available(context); }

    static TrialProfile approvedProfile(Context context) {
        try { return ApprovalIntake.load(context).profile; }
        catch (Exception invalid) { return null; }
    }

    static TlsPilot openApproved(Context context,TrialProfile expected) throws Exception {
        ApprovalIntake.Checked loaded=ApprovalIntake.load(context);
        if (expected==null || !loaded.profile.address.equals(expected.address) || loaded.profile.port!=expected.port
                || !loaded.profile.lineage.equals(expected.lineage) || !loaded.profile.caSha256.equals(expected.caSha256))
            throw new java.io.IOException("approved response changed");
        try (java.io.InputStream ca=new java.io.ByteArrayInputStream(loaded.ca)) {
            return TlsPilot.openDevice(loaded.profile,ca,managers(ApprovedIdentity.fromChain(loaded.identity)));
        }
    }

    static KeyManager[] managers(Context context) throws Exception {
        return managers(ApprovedIdentity.load(context));
    }
    private static KeyManager[] managers(ApprovedIdentity local) {
        final PrivateKey key = local.key;
        final X509Certificate[] chain = local.chain;
        return new KeyManager[]{new X509ExtendedKeyManager() {
            @Override public String[] getClientAliases(String keyType, Principal[] issuers) {
                if (!"EC".equals(keyType) && !"EC_EC".equals(keyType)) return null;
                if (issuers != null && issuers.length > 0) {
                    boolean matches = false;
                    for (Principal issuer : issuers)
                        if (chain[0].getIssuerX500Principal().equals(issuer)) matches = true;
                    if (!matches) return null;
                }
                return new String[]{ALIAS};
            }
            @Override public String chooseClientAlias(String[] keyTypes, Principal[] issuers, Socket socket) {
                if (keyTypes != null)
                    for (String type : keyTypes) if (getClientAliases(type,issuers) != null) return ALIAS;
                return null;
            }
            @Override public String chooseEngineClientAlias(String[] types, Principal[] issuers, SSLEngine engine) {
                return chooseClientAlias(types,issuers,null);
            }
            @Override public X509Certificate[] getCertificateChain(String alias) {
                return ALIAS.equals(alias) ? chain.clone() : null;
            }
            @Override public PrivateKey getPrivateKey(String alias) { return ALIAS.equals(alias) ? key : null; }
            @Override public String[] getServerAliases(String keyType, Principal[] issuers) { return null; }
            @Override public String chooseServerAlias(String keyType, Principal[] issuers, Socket socket) { return null; }
            @Override public String chooseEngineServerAlias(String type, Principal[] issuers, SSLEngine engine) { return null; }
        }};
    }
}
