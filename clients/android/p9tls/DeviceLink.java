package org.amadeus.p9tls;

import android.content.Context;
import javax.net.ssl.KeyManager;

// Ordinary and legacy candidates never receive device identity capability.
final class DeviceLink {
    static boolean available(Context context) { return false; }
    static TrialProfile approvedProfile(Context context) { return null; }
    static TlsPilot openApproved(Context context,TrialProfile expected) throws java.io.IOException {
        throw new java.io.IOException("Approved bundle not supported in this build");
    }
    static KeyManager[] managers(Context context) throws java.security.GeneralSecurityException {
        throw new java.security.GeneralSecurityException("Device identity not available in this build");
    }
}
