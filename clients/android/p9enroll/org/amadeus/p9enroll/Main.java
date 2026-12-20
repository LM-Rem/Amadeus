package org.amadeus.p9enroll;

import android.app.Activity;
import android.app.AlertDialog;
import android.content.Intent;
import android.net.Uri;
import android.os.Bundle;
import android.provider.DocumentsContract;
import android.security.keystore.KeyGenParameterSpec;
import android.security.keystore.KeyProperties;
import android.util.AtomicFile;
import android.view.WindowManager;
import android.widget.Button;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;

import java.io.ByteArrayInputStream;
import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.nio.charset.StandardCharsets;
import java.security.KeyPairGenerator;
import java.security.KeyStore;
import java.security.MessageDigest;
import java.security.PrivateKey;
import java.security.Signature;
import java.security.cert.CertPathValidator;
import java.security.cert.CertificateFactory;
import java.security.cert.PKIXParameters;
import java.security.cert.TrustAnchor;
import java.security.cert.X509Certificate;
import java.security.spec.ECGenParameterSpec;
import java.util.Arrays;
import java.util.Collection;
import java.util.Date;
import java.util.List;
import java.util.Locale;
import java.util.Set;
import javax.security.auth.x500.X500Principal;

/** Offline synthetic enrollment only. Standard X.509; no TLS transport or private-key exports. */
public final class Main extends Activity {
    static final String ALIAS = "amadeus.p9.synthetic.device.1";
    static final X500Principal DEVICE = new X500Principal("CN=Amadeus P9 Synthetic Device");
    static final X500Principal ROOT = new X500Principal("CN=Amadeus P9 Synthetic Device CA");
    private static final int SAVE = 71, OPEN = 72, MAX = 8192;
    private static final long DAY = 86_400_000L;
    private AtomicFile approved;
    private TextView status, fingerprint;
    private Button make, export, importCert, revoke;
    private int pending;
    private final java.util.concurrent.ExecutorService worker = java.util.concurrent.Executors.newSingleThreadExecutor();
    private boolean busy;
    private boolean visible;
    private int viewTicket;
    private AlertDialog approvalPreview;

    @Override public void onCreate(Bundle state) {
        super.onCreate(state);
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_SECURE);
        approved = new AtomicFile(new File(getNoBackupFilesDir(), BundleBuild.ENABLED ? ApprovalIntake.FILE : "approved-public-chain.pem"));
        ScrollView scroll = new ScrollView(this);
        LinearLayout panel = new LinearLayout(this);
        panel.setOrientation(LinearLayout.VERTICAL);
        int pad = Math.round(18 * getResources().getDisplayMetrics().density);
        panel.setPadding(pad,pad,pad,pad);
        scroll.addView(panel);
        label(panel,"P9 设备证书试点").setTextSize(23);
        label(panel,BundleBuild.ENABLED ? "仅合成 · 单文件公开回包 · 连接须手动" :
                "仅合成 · 设备密钥留在本机，不使用 P12 或身份密码");
        make = button(panel,"生成设备申请", () -> runLocal(() -> {
            KeyStore ks=store();
            if (ks.containsAlias(ALIAS)) return "已有申请，请先删除旧身份再重新生成";
            KeyPairGenerator generator=KeyPairGenerator.getInstance(KeyProperties.KEY_ALGORITHM_EC,"AndroidKeyStore");
            Date first=new Date(System.currentTimeMillis()-60_000L);
            Date last=new Date(System.currentTimeMillis()+2*DAY);
            generator.initialize(new KeyGenParameterSpec.Builder(ALIAS,KeyProperties.PURPOSE_SIGN | KeyProperties.PURPOSE_VERIFY)
                .setAlgorithmParameterSpec(new ECGenParameterSpec("secp256r1"))
                // Conscrypt delegates TLS's pre-hashed input to the platform EC key.
                // Generate a new, TLS-only app-scoped key policy; never modify a previously issued key.
                .setDigests(loopbackBuild() ? new String[]{KeyProperties.DIGEST_SHA256,KeyProperties.DIGEST_NONE}
                                            : new String[]{KeyProperties.DIGEST_SHA256})
                .setCertificateSubject(DEVICE)
                .setCertificateNotBefore(first).setCertificateNotAfter(last).build());
            generator.generateKeyPair();
            X509Certificate request=request();
            request.verify(request.getPublicKey()); // A real platform-generated self-signature, never DER assembly.
            verifyPossession(request);
            return "已生成本机设备申请";
        }));
        export = button(panel,"导出公开申请", () -> pick(SAVE));
        importCert = button(panel,BundleBuild.ENABLED ? "选择批准回包" : "导入签发证书", () -> pick(OPEN));
        revoke = button(panel,"删除本机试点身份", () -> new AlertDialog.Builder(this)
            .setTitle("删除本机试点身份？").setMessage("只删除此试点的设备密钥和公开证书；不会改其他 App、服务器或账本。")
            .setNegativeButton("取消",null).setPositiveButton("确认删除",(d,w) -> runLocal(() -> {
                approved.delete();
                if (BundleBuild.ENABLED)
                    new AtomicFile(new File(getNoBackupFilesDir(),"approved-public-chain.pem")).delete();
                store().deleteEntry(ALIAS);
                if (approved.getBaseFile().exists() || store().containsAlias(ALIAS)) throw new IOException();
                return "已删除本机试点身份";
            })).show());
        if (loopbackBuild()) {
            button(panel,BundleBuild.PRIVATE ? "私域合成预约" : "回环合成预约", () -> {
                if (busy || pending != 0) return;
                startActivity(new Intent().setClassName(getPackageName(),"org.amadeus.p9tls.Main"));
            });
        }
        status=label(panel,"未操作");
        fingerprint=label(panel,"");
        setContentView(scroll);
        if (state != null) {
            int value=state.getInt("document_action");
            pending=(value==SAVE || value==OPEN) ? value : 0;
        }
        refresh();
    }

    private TextView label(LinearLayout panel,String text) {
        TextView v=new TextView(this); v.setText(text); v.setSaveEnabled(false); panel.addView(v); return v;
    }
    private Button button(LinearLayout panel,String text,Runnable action) {
        Button b=new Button(this); b.setText(text); b.setAllCaps(false); b.setSaveEnabled(false);
        b.setOnClickListener(v -> action.run()); panel.addView(b); return b;
    }
    private void refresh() {
        boolean has=false, ready=false;
        String result="";
        try {
            X509Certificate req=request();
            has=true;
            result="申请指纹 SHA‑256：\n"+digest(req);
            if (approved.getBaseFile().exists()) {
                try (InputStream input=approved.openRead()) {
                    X509Certificate[] chain=BundleBuild.ENABLED
                            ? ApprovalIntake.check(read(input,ApprovalIntake.LIMIT)).identity : validate(read(input));
                    ready=true;
                    result+="\n签发 CA 指纹：\n"+digest(chain[1]);
                    if (loopbackBuild() && !supportsTls((PrivateKey)store().getKey(ALIAS,null)))
                        result+="\n旧离线密钥无法用于 TLS；请手动删除旧身份并重新登记。";
                } catch (Exception error) {
                    result+="\n批准证书无效或已过期，不能使用";
                }
            }
        } catch (Exception ignored) {}
        fingerprint.setText(result+(ready ? "\n已配对 · 密钥仍在本机" : ""));
        boolean free=!busy && pending==0;
        make.setEnabled(free && !has);
        export.setEnabled(free && has);
        importCert.setEnabled(free && has);
        revoke.setEnabled(free && (has || approved.getBaseFile().exists()));
    }
    private interface Task { String run() throws Exception; }
    private void runLocal(Task task) {
        if (busy) return;
        busy=true;
        refresh();
        worker.execute(() -> {
            String info;
            try { info=task.run(); }
            catch (Exception error) { info="操作未完成：请检查所选文件和本机试点身份"; }
            String result=info;
            runOnUiThread(() -> {
                if (isDestroyed()) return;
                busy=false;
                status.setText(result);
                refresh();
            });
        });
    }

    private void pick(int action) {
        if (pending!=0 || busy) return;
        Intent i=new Intent(action==SAVE ? Intent.ACTION_CREATE_DOCUMENT : Intent.ACTION_OPEN_DOCUMENT);
        i.addCategory(Intent.CATEGORY_OPENABLE);
        i.putExtra(Intent.EXTRA_LOCAL_ONLY,true);
        i.setType(action==SAVE ? "application/x-pem-file" : "*/*");
        if (action==SAVE) {
            i.putExtra(Intent.EXTRA_TITLE,"amadeus-device-request.pem");
            i.addFlags(Intent.FLAG_GRANT_WRITE_URI_PERMISSION);
        } else i.addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION);
        pending=action;
        refresh();
        try { startActivityForResult(i,action); }
        catch (android.content.ActivityNotFoundException error) { pending=0; status.setText("系统文件选择器不可用"); refresh(); }
    }
    @Override protected void onSaveInstanceState(Bundle out) {
        super.onSaveInstanceState(out);
        if (pending != 0) out.putInt("document_action",pending);
    }
    @Override protected void onActivityResult(int action,int result,Intent data) {
        super.onActivityResult(action,result,data);
        if (pending==0 || action!=pending) return;
        pending=0;
        Uri uri=result==RESULT_OK && data!=null ? data.getData() : null;
        if (uri==null || !local(uri)) { refresh(); return; }
        if (action==SAVE) {
            runLocal(() -> {
                X509Certificate request=request();
                request.verify(request.getPublicKey());
                String pem="-----BEGIN CERTIFICATE-----\n"+java.util.Base64.getMimeEncoder(64,new byte[]{10})
                    .encodeToString(request.getEncoded())+"\n-----END CERTIFICATE-----\n";
                try (OutputStream out=getContentResolver().openOutputStream(uri,"wt")) {
                    if (out==null) throw new IOException();
                    out.write(pem.getBytes(StandardCharsets.US_ASCII));
                }
                return "已导出公开申请（不含私钥）";
            });
        } else if (BundleBuild.ENABLED) {
            reviewBundle(uri);
        } else {
            busy=true;
            refresh();
            worker.execute(() -> {
                try (InputStream in=getContentResolver().openInputStream(uri)) {
                    byte[] bytes=read(in);
                    X509Certificate[] chain=validate(bytes);
                    verifyPossession(chain[0]);
                    String ca=digest(chain[1]);
                    runOnUiThread(() -> {
                        if (isDestroyed()) return;
                        new AlertDialog.Builder(this).setTitle("核对 Windows 批准的 CA 指纹")
                            .setMessage(ca+"\n仅在与 Windows 显示一致时确认。不会加入 Android 系统信任。")
                            .setNegativeButton("取消",(dlg,w) -> endImport("未导入证书"))
                            .setOnCancelListener(dlg -> endImport("未导入证书"))
                            .setPositiveButton("确认导入",(dlg,w) -> {
                                busy=false;
                                runLocal(() -> {
                                    verifyPossession(validate(bytes)[0]);
                                    FileOutputStream out=approved.startWrite();
                                    try {out.write(bytes); approved.finishWrite(out);}
                                    catch (IOException error) {approved.failWrite(out); throw error;}
                                    return "已导入匹配的短期设备证书";
                                });
                            }).show();
                    });
                } catch (Exception error) {
                    runOnUiThread(() -> {if(!isDestroyed()) endImport("证书无效、过期或不属于此设备");});
                }
            });
        }
    }
    private void reviewBundle(Uri uri) {
        int active=++viewTicket;
        busy=true;
        refresh();
        worker.execute(() -> {
            try (InputStream in=getContentResolver().openInputStream(uri)) {
                byte[] raw=read(in,ApprovalIntake.LIMIT);
                ApprovalIntake.Checked checked=ApprovalIntake.check(raw);
                runOnUiThread(() -> {
                    if (isDestroyed() || active!=viewTicket || !visible) return;
                    approvalPreview=new AlertDialog.Builder(this).setTitle("核对本次公开批准回包")
                        .setMessage(checked.preview+"\n请与可信 Windows 显示逐项核对，再确认。不会自动连接。")
                        .setNegativeButton("取消",(d,w) -> endImport("未保存批准回包"))
                        .setOnCancelListener(d -> endImport("未保存批准回包"))
                        .setPositiveButton("确认批准回包",(d,w) -> {
                            if(active!=viewTicket || !visible) return;
                            busy=false;
                            runLocal(() -> {
                                ApprovalIntake.check(raw);
                                FileOutputStream out=approved.startWrite();
                                try {out.write(raw); approved.finishWrite(out);}
                                catch(IOException e) {approved.failWrite(out); throw e;}
                                return "已保存一个批准回包 · 尚未连接";
                            });
                        }).show();
                });
            } catch (Exception error) {
                runOnUiThread(() -> {
                    if (!isDestroyed() && active==viewTicket)
                        endImport("回包无效、过期或不符合本机申请/试点，未保存");
                });
            }
        });
    }

    @Override protected void onStart() { super.onStart(); visible=true; }
    @Override protected void onStop() {
        visible=false;
        if (BundleBuild.ENABLED) {
            ++viewTicket;
            if (approvalPreview!=null) {
                approvalPreview.dismiss();
                approvalPreview=null;
                if (busy) endImport("已清除暂存的回包预览");
            } else if (busy) {
                // An import waiting to preview must not retain a UI ticket across background.
                busy=false;
                refresh();
            }
        }
        super.onStop();
    }

    private void endImport(String title) { busy=false; status.setText(title); refresh(); }
    private boolean local(Uri uri) {
        if (!"content".equals(uri.getScheme()) || !DocumentsContract.isDocumentUri(this,uri)) return false;
        return java.util.Arrays.asList("com.android.externalstorage.documents","com.android.providers.downloads.documents",
                      "com.android.providers.media.documents").contains(uri.getAuthority());
    }
    private boolean loopbackBuild() {
        return getPackageManager().checkPermission("android.permission.INTERNET",getPackageName())
                == android.content.pm.PackageManager.PERMISSION_GRANTED;
    }
    static boolean supportsTls(PrivateKey key) throws Exception {
        if (key == null || key.getFormat() != null || key.getEncoded() != null || !"EC".equals(key.getAlgorithm()))
            return false;
        android.security.keystore.KeyInfo info=java.security.KeyFactory.getInstance("EC","AndroidKeyStore")
                .getKeySpec(key,android.security.keystore.KeyInfo.class);
        if (info.getOrigin()!=KeyProperties.ORIGIN_GENERATED || info.getKeySize()!=256
                || (info.getPurposes() & KeyProperties.PURPOSE_SIGN)==0) return false;
        return Arrays.asList(info.getDigests()).contains(KeyProperties.DIGEST_NONE);
    }
    static KeyStore store() throws Exception {
        KeyStore ks=KeyStore.getInstance("AndroidKeyStore"); ks.load(null); return ks;
    }
    static X509Certificate request() throws Exception {
        java.security.cert.Certificate cert=store().getCertificate(ALIAS);
        if (!(cert instanceof X509Certificate) || !DEVICE.equals(((X509Certificate)cert).getSubjectX500Principal()))
            throw new IOException();
        return (X509Certificate)cert;
    }
    static byte[] read(InputStream in) throws Exception { return read(in,MAX); }
    static byte[] read(InputStream in,int limit) throws Exception {
        if (in==null) throw new IOException();
        ByteArrayOutputStream out=new ByteArrayOutputStream();
        byte[] b=new byte[1024];
        int n;
        while ((n=in.read(b))!=-1) {
            if(n<=0 || out.size()+n>limit) throw new IOException();
            out.write(b,0,n);
        }
        if (out.size()==0) throw new IOException();
        return out.toByteArray();
    }
    static X509Certificate[] validate(byte[] bytes) throws Exception {
        String ascii=new String(bytes,StandardCharsets.US_ASCII);
        if (!ascii.matches("(?s)\\s*(?:-----BEGIN CERTIFICATE-----[\\r\\n]+[A-Za-z0-9+/=\\r\\n]+-----END CERTIFICATE-----\\s*){2}"))
            throw new IOException();
        CertificateFactory f=CertificateFactory.getInstance("X.509");
        Collection<? extends java.security.cert.Certificate> entries=f.generateCertificates(new ByteArrayInputStream(bytes));
        if (entries.size()!=2) throw new IOException();
        java.security.cert.Certificate[] c=entries.toArray(new java.security.cert.Certificate[0]);
        X509Certificate leaf=(X509Certificate)c[0], ca=(X509Certificate)c[1];
        leaf.checkValidity(); ca.checkValidity();
        if (!DEVICE.equals(leaf.getSubjectX500Principal()) || !ROOT.equals(ca.getSubjectX500Principal())
            || !ROOT.equals(ca.getIssuerX500Principal()) || !ROOT.equals(leaf.getIssuerX500Principal())
            || ca.getBasicConstraints()<0 || leaf.getBasicConstraints()!=-1 || leaf.getKeyUsage()==null
            || !leaf.getKeyUsage()[0] || !java.util.Collections.singletonList("1.3.6.1.5.5.7.3.2").equals(leaf.getExtendedKeyUsage())
            || leaf.getNotAfter().getTime()-leaf.getNotBefore().getTime()>DAY
            || !MessageDigest.isEqual(leaf.getPublicKey().getEncoded(),request().getPublicKey().getEncoded()))
            throw new IOException();
        ca.verify(ca.getPublicKey());
        PKIXParameters policy=new PKIXParameters(java.util.Collections.singleton(new TrustAnchor(ca,null)));
        policy.setRevocationEnabled(false); // Synthetic offline approval only, not an online or production trust store.
        CertPathValidator.getInstance("PKIX").validate(f.generateCertPath(java.util.Collections.singletonList(leaf)),policy);
        return new X509Certificate[]{leaf,ca};
    }
    static void verifyPossession(X509Certificate cert) throws Exception {
        PrivateKey key=(PrivateKey)store().getKey(ALIAS,null);
        if (key==null || key.getEncoded()!=null || key.getFormat()!=null) throw new IOException();
        // Standard JCA sign/verify on a local non-secret test string. No proof is exported or trusted over a network.
        byte[] check="Amadeus synthetic offline key self-check".getBytes(StandardCharsets.US_ASCII);
        Signature signer=Signature.getInstance("SHA256withECDSA");
        signer.initSign(key); signer.update(check); byte[] proof=signer.sign();
        try {
            Signature verifier=Signature.getInstance("SHA256withECDSA");
            verifier.initVerify(cert.getPublicKey()); verifier.update(check);
            if (!verifier.verify(proof)) throw new IOException();
        } finally {Arrays.fill(proof,(byte)0);}
    }
    static String digest(X509Certificate certificate) throws Exception {
        return hex(MessageDigest.getInstance("SHA-256").digest(certificate.getEncoded()));
    }
    static String hex(byte[] bytes) {
        StringBuilder result=new StringBuilder();
        for (byte b:bytes) result.append(String.format(Locale.ROOT,"%02x",b & 255));
        return result.toString();
    }
    @Override protected void onDestroy() { worker.shutdown(); super.onDestroy(); }
}
