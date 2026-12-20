package org.amadeus.p9tls;

import java.io.ByteArrayInputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.Proxy;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.security.KeyStore;
import java.security.MessageDigest;
import java.security.cert.Certificate;
import java.security.cert.CertificateFactory;
import java.security.cert.CertificateException;
import java.security.cert.X509Certificate;
import java.util.Arrays;
import java.util.Collection;
import java.util.Enumeration;
import java.util.List;
import javax.net.ssl.HttpsURLConnection;
import javax.net.ssl.KeyManagerFactory;
import javax.net.ssl.SSLContext;
import javax.net.ssl.SSLSocketFactory;
import javax.net.ssl.TrustManagerFactory;
import javax.net.ssl.TrustManager;
import javax.net.ssl.X509TrustManager;
import org.json.JSONObject;

/** Fixed synthetic client with standard Android TLS and numeric-host verification. */
final class TlsPilot {
    private static final String LOOPBACK = "127.0.0.1";
    private static final String PREFIX = "/pilot/p9/v0";
    private static final String EPOCH = "[0-9a-f]{32}";
    private final String address;
    private final int port;
    private SSLSocketFactory factory;
    private HttpsURLConnection active;

    static final class Rejected extends IOException {
        final int status;
        Rejected(int status) { super("TLS pilot request refused"); this.status=status; }
    }

    private TlsPilot(String address,int port,SSLSocketFactory factory) {
        this.address=address;
        this.port=port;
        this.factory=factory;
    }

    private static int readLimit(InputStream source, byte[] bytes) throws IOException {
        int count=0;
        while (count<bytes.length) {
            int amount=source.read(bytes,count,bytes.length-count);
            if (amount<0) break;
            // ContentResolver streams normally block or return data; reject a
            // provider violating that contract rather than spinning the worker.
            if (amount==0) throw new IOException("empty read");
            count+=amount;
        }
        if (count==0 || count==bytes.length) throw new IOException("fixture size");
        return count;
    }

    private static X509TrustManager namedVerifier(TrustManager[] managers) throws IOException {
        if (managers.length != 1 || !(managers[0] instanceof X509TrustManager))
            throw new IOException("fixture TLS trust unavailable");
        final X509TrustManager platform = (X509TrustManager) managers[0];
        return new X509TrustManager() {
            @Override public X509Certificate[] getAcceptedIssuers() {
                return platform.getAcceptedIssuers();
            }

            @Override public void checkClientTrusted(X509Certificate[] chain, String auth)
                    throws CertificateException {
                platform.checkClientTrusted(chain, auth);
            }

            @Override public void checkServerTrusted(X509Certificate[] chain, String auth)
                    throws CertificateException {
                platform.checkServerTrusted(chain, auth);
                if (chain == null || chain.length == 0 || chain[0] == null)
                    throw new CertificateException("fixture certificate missing");
                Collection<List<?>> names = chain[0].getSubjectAlternativeNames();
                if (names != null) {
                    for (List<?> san : names) {
                        // GeneralName type 2 is dNSName; no wildcard or common-name fallback.
                        if (san.size() == 2 && Integer.valueOf(2).equals(san.get(0))
                                && TrialProfile.NAME.equals(san.get(1))) return;
                    }
                }
                throw new CertificateException("fixture DNS SAN missing");
            }
        };
    }

    static TlsPilot openNamed(TrialProfile profile, InputStream ca, InputStream p12, char[] password)
            throws Exception {
        try {
            if (profile == null || profile.caSha256 == null
                    || !profile.caSha256.matches("[0-9a-f]{64}"))
                throw new IOException("fixture profile required");
            String address = profile.address;
            if (Variant.PRIVATE ? !TrialProfile.privateAddress(address) : !LOOPBACK.equals(address))
                throw new IOException("fixture numeric endpoint required");
            return open(address, profile.port, ca, p12, password, profile.caSha256);
        } finally {
            if (password != null) Arrays.fill(password, '\0');
        }
    }

    static TlsPilot open(int port,InputStream ca,InputStream p12,char[] password) throws Exception {
        if (Variant.PRIVATE) {
            if (password != null) Arrays.fill(password, '\0');
            throw new IOException("selected private profile required");
        }
        return open(LOOPBACK, port, ca, p12, password, null);
    }

    private static TlsPilot open(String address, int port, InputStream ca, InputStream p12, char[] password,
                                 String caSha256) throws Exception {
        if (port<1024 || port>65535 || ca==null || p12==null || password==null
            || password.length==0 || password.length>128) throw new IOException("fixture configuration");
        byte[] keyBytes=new byte[65537];
        try {
            TrustManager[] managers = serverTrust(ca,caSha256);

            int m=readLimit(p12,keyBytes);
            KeyStore identity=KeyStore.getInstance("PKCS12");
            identity.load(new ByteArrayInputStream(keyBytes,0,m),password);
            Enumeration<String> entries=identity.aliases();
            int keys=0;
            while (entries.hasMoreElements()) {
                String alias=entries.nextElement();
                if (identity.isKeyEntry(alias)) {
                    Certificate leaf=identity.getCertificate(alias);
                    if (!(leaf instanceof X509Certificate)) throw new IOException("missing leaf");
                    ((X509Certificate)leaf).checkValidity();
                    keys++;
                }
            }
            if (keys!=1) throw new IOException("choose one mobile identity");
            KeyManagerFactory keysForTls=KeyManagerFactory.getInstance(KeyManagerFactory.getDefaultAlgorithm());
            keysForTls.init(identity,password);
            SSLContext context=SSLContext.getInstance("TLS");
            context.init(keysForTls.getKeyManagers(),managers,null);
            return new TlsPilot(address,port,context.getSocketFactory());
        } finally {
            Arrays.fill(keyBytes,(byte)0);
            Arrays.fill(password,'\0');
        }
    }

    static TlsPilot openDevice(TrialProfile profile, InputStream ca, javax.net.ssl.KeyManager[] localManagers)
            throws Exception {
        if (!Variant.DEVICE || profile == null
                || (Variant.PRIVATE ? !TrialProfile.privateAddress(profile.address) : !LOOPBACK.equals(profile.address))
                || profile.port<1024 || profile.port>65535 || profile.caSha256==null
                || !profile.caSha256.matches("[0-9a-f]{64}") || ca==null || localManagers==null
                || localManagers.length!=1 || !(localManagers[0] instanceof javax.net.ssl.X509ExtendedKeyManager))
            throw new IOException("approved synthetic device endpoint required");
        SSLContext context=SSLContext.getInstance("TLS");
        context.init(localManagers,serverTrust(ca,profile.caSha256),null);
        return new TlsPilot(profile.address,profile.port,context.getSocketFactory());
    }

    private static TrustManager[] serverTrust(InputStream ca,String caSha256) throws Exception {
        byte[] trustBytes=new byte[16385];
        try {
            int n=readLimit(ca,trustBytes);
            CertificateFactory certificates=CertificateFactory.getInstance("X.509");
            Collection<? extends Certificate> roots=certificates.generateCertificates(
                new ByteArrayInputStream(trustBytes,0,n));
            if (roots.size()!=1 || !(roots.iterator().next() instanceof X509Certificate))
                throw new IOException("choose one CA");
            X509Certificate root=(X509Certificate)roots.iterator().next();
            root.checkValidity();
            if (root.getBasicConstraints()<0) throw new IOException("not a CA");
            if (caSha256 != null) {
                byte[] expected = new byte[32];
                for (int i=0; i<expected.length; i++) {
                    expected[i] = (byte)Integer.parseInt(caSha256.substring(2*i,2*i+2),16);
                }
                byte[] digest = MessageDigest.getInstance("SHA-256").digest(root.getEncoded());
                if (!MessageDigest.isEqual(expected,digest)) throw new IOException("fixture CA mismatch");
            }
            KeyStore trust=KeyStore.getInstance(KeyStore.getDefaultType());
            trust.load(null,null);
            trust.setCertificateEntry("selected-loopback-ca",root);
            TrustManagerFactory verifier=TrustManagerFactory.getInstance(TrustManagerFactory.getDefaultAlgorithm());
            verifier.init(trust);

            TrustManager[] managers=verifier.getTrustManagers();
            return caSha256==null ? managers : new TrustManager[]{namedVerifier(managers)};
        } finally {
            Arrays.fill(trustBytes,(byte)0);
        }
    }

    private static void validateRequest(String route,JSONObject body) throws Exception {
        java.util.regex.Matcher sync = java.util.regex.Pattern
            .compile("/sync\\?epoch="+EPOCH+"&after=(0|[1-9][0-9]{0,3})&limit=16").matcher(route);
        if ("/health".equals(route) || (sync.matches() && Integer.parseInt(sync.group(1))<=2000)) {
            if (body==null) return;
        } else if (body!=null && body.opt("epoch") instanceof String
                   && body.getString("epoch").matches(EPOCH)) {
            if (Variant.EDITOR && "/events".equals(route) && body.length()==7
                    && "sample-appointment".equals(body.opt("subject")) && "put".equals(body.opt("op"))
                    && body.getString("event_id").matches("[a-f0-9-]{36}")
                    && body.getInt("expected_revision") > 0 && body.getInt("client_seq") > 0) {
                JSONObject data = body.getJSONObject("payload");
                int day = data.getInt("day_offset");
                if (data.length()==2 && "rescheduled".equals(data.opt("phase")) && day>=0 && day<=31) return;
            }
            if ("/checkpoint".equals(route) && body.length()==1) return;
            if (Variant.EDITOR && "/checkpoint".equals(route) && body.length()==2
                    && body.opt("receipt_seq") instanceof Integer && body.getInt("receipt_seq")>0
                    && body.getInt("receipt_seq")<=2000) return;
            if ("/sync/ack".equals(route) && body.length()==2 && body.opt("through") instanceof Integer
                && body.getInt("through")>0 && body.getInt("through")<=2000) return;
        }
        throw new IOException("operation not available on the mobile fixture");
    }

    JSONObject call(String route,JSONObject body) throws Exception {
        validateRequest(route,body);
        HttpsURLConnection connection=(HttpsURLConnection)new URL("https",address,port,PREFIX+route)
            .openConnection(Proxy.NO_PROXY);
        synchronized (this) {
            if (factory==null || active!=null) {
                connection.disconnect();
                throw new IOException("no current consent");
            }
            active=connection;
            connection.setSSLSocketFactory(factory);
        }
        try {
            connection.setConnectTimeout(2000);
            connection.setReadTimeout(3000);
            connection.setUseCaches(false);
            connection.setInstanceFollowRedirects(false);
            connection.setRequestProperty("X-Amadeus-Record-Class","synthetic-fixture");
            connection.setRequestProperty("Connection","close");
            if (body!=null) {
                byte[] payload=body.toString().getBytes(StandardCharsets.UTF_8);
                connection.setRequestMethod("POST");
                connection.setDoOutput(true);
                connection.setFixedLengthStreamingMode(payload.length);
                connection.setRequestProperty("Content-Type","application/json");
                try (OutputStream output=connection.getOutputStream()) { output.write(payload); }
            }
            int status=connection.getResponseCode();
            if (status!=200 && !(Variant.EDITOR && "/events".equals(route) && status==201)) throw new Rejected(status);
            String mime=connection.getContentType();
            if (!"application/json".equals(mime)) throw new IOException("unexpected response format");
            byte[] bytes=new byte[65537];
            try (InputStream input=connection.getInputStream()) {
                int n=readLimit(input,bytes);
                return new JSONObject(new String(bytes,0,n,StandardCharsets.UTF_8));
            }
        } finally {
            connection.disconnect();
            synchronized (this) {
                if (active==connection) active=null;
            }
        }
    }

    void close() {
        HttpsURLConnection connection;
        synchronized (this) {
            connection=active;
            active=null;
            factory=null;
        }
        if (connection!=null) connection.disconnect();
    }
}
