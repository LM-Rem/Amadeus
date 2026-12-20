package org.amadeus.p9enroll;

import android.content.Context;
import android.util.AtomicFile;
import android.util.JsonReader;
import android.util.JsonToken;
import org.amadeus.p9tls.TrialProfile;
import java.io.ByteArrayInputStream;
import java.io.File;
import java.io.IOException;
import java.io.InputStream;
import java.io.StringReader;
import java.nio.ByteBuffer;
import java.nio.charset.CodingErrorAction;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.cert.CertificateFactory;
import java.security.cert.X509Certificate;

public final class ApprovalIntake {
    static final int LIMIT=24576;
    static final String FILE=BundleBuild.PRIVATE ? "approved-private-response.json" : "approved-loopback-response.json";
    private static final String MODE=BundleBuild.PRIVATE ? "p9-approved-private-device-v1" : "p9-approved-loopback-device-v1";

    public static final class Checked {
        public final TrialProfile profile;
        public final X509Certificate[] identity;
        public final byte[] ca;
        final String preview;
        Checked(TrialProfile profile, X509Certificate[] identity, byte[] ca, String preview) {
            this.profile=profile; this.identity=identity; this.ca=ca; this.preview=preview;
        }
    }

    public static Checked load(Context context) throws Exception {
        if (!BundleBuild.ENABLED || !BundleBuild.APP_PACKAGE.equals(context.getPackageName())) throw new IOException();
        AtomicFile file=new AtomicFile(new File(context.getNoBackupFilesDir(),FILE));
        try(InputStream stream=file.openRead()) { return check(Main.read(stream,LIMIT)); }
    }

    static Checked check(byte[] raw) throws Exception {
        if (raw==null || raw.length==0 || raw.length>LIMIT) throw new IOException();
        String source=StandardCharsets.UTF_8.newDecoder().onMalformedInput(CodingErrorAction.REPORT)
                .onUnmappableCharacter(CodingErrorAction.REPORT).decode(ByteBuffer.wrap(raw)).toString();
        java.util.HashMap<String,String> fields=new java.util.HashMap<>();
        java.util.Set<String> allowed=new java.util.HashSet<>(java.util.Arrays.asList("schema","mode","request_sha256","endpoint_profile","client_chain_pem","server_ca_pem"));
        try(JsonReader json=new JsonReader(new StringReader(source))) {
            json.setLenient(false);
            json.beginObject();
            while(json.hasNext()) {
                String name=json.nextName();
                if (!allowed.contains(name) || fields.containsKey(name)
                    || json.peek()!=("schema".equals(name) ? JsonToken.NUMBER : JsonToken.STRING))
                    throw new IOException();
                fields.put(name,json.nextString());
            }
            json.endObject();
            if (fields.size()!=allowed.size() || json.peek()!=JsonToken.END_DOCUMENT) throw new IOException();
        }
        String request=fields.get("request_sha256");
        if (!"1".equals(fields.get("schema")) || !MODE.equals(fields.get("mode"))
            || !request.matches("[a-f0-9]{64}") || !request.equals(Main.digest(Main.request())))
            throw new IOException();
        String endpoint=fields.get("endpoint_profile"), pem=fields.get("server_ca_pem"), chain=fields.get("client_chain_pem");
        if (endpoint.length()>4096 || pem.length()>8192 || chain.length()>8192
            || !pem.matches("-----BEGIN CERTIFICATE-----[\\r\\n]+[A-Za-z0-9+/=\\r\\n]+-----END CERTIFICATE-----[\\r\\n]*"))
            throw new IOException();
        TrialProfile profile=TrialProfile.read(new ByteArrayInputStream(endpoint.getBytes(StandardCharsets.UTF_8)),BundleBuild.PRIVATE);
        byte[] caBytes=pem.getBytes(StandardCharsets.US_ASCII);
        X509Certificate ca=(X509Certificate)CertificateFactory.getInstance("X.509")
                .generateCertificate(new ByteArrayInputStream(caBytes));
        ca.checkValidity();
        if (ca.getBasicConstraints()<0 || !ca.getSubjectX500Principal().equals(ca.getIssuerX500Principal()))
            throw new IOException();
        ca.verify(ca.getPublicKey());
        String serverPin=Main.digest(ca);
        if (!profile.caSha256.equals(serverPin)) throw new IOException();
        X509Certificate[] identity=Main.validate(chain.getBytes(StandardCharsets.US_ASCII));
        String issuer=Main.digest(identity[1]);
        if (serverPin.equals(issuer) || !Main.supportsTls((java.security.PrivateKey)Main.store().getKey(Main.ALIAS,null)))
            throw new IOException();
        Main.verifyPossession(identity[0]);
        String full=Main.hex(MessageDigest.getInstance("SHA-256").digest(raw));
        String preview="本机申请 SHA‑256：\n"+request+"\n服务：amadeus-editor.test / "+profile.address+":"+profile.port
            +"\n预期账本："+profile.lineage+"\n服务 CA SHA‑256：\n"+serverPin
            +"\n设备签发 CA SHA‑256：\n"+issuer+"\n完整回包 SHA‑256：\n"+full;
        return new Checked(profile,identity,caBytes,preview);
    }
}
