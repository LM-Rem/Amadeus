package org.amadeus.p9tls;

import android.app.Activity;
import android.content.Intent;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.text.Editable;
import android.text.InputFilter;
import android.text.InputType;
import android.view.View;
import android.view.WindowManager;
import android.view.inputmethod.EditorInfo;
import android.widget.Button;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.IOException;
import java.io.InputStream;
import java.util.Arrays;
import java.util.LinkedHashMap;
import java.util.HashSet;
import java.util.Map;
import java.util.Set;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

/** Deliberately separate, volatile Android synthetic pilot. */
public final class Main extends Activity {
    private static final int CA = 11, IDENTITY = 12, PROFILE = 13, PAGE = 16, MAX_EVENTS = 2000;
    private static final String MODE = "p9-synthetic-tls-loopback";
    private static final String PRIVATE_MODE = "p9-synthetic-tls-private";
    private final ExecutorService worker = Executors.newSingleThreadExecutor();
    // Only the worker may access the live transport, epoch or retired set.
    private volatile TlsPilot transport;
    private String epoch;
    private final Set<String> retired = new HashSet<>();

    // Everything shown or edited is UI-thread only. Ticket guards late results.
    private int revision, oldDay, sequence;
    private EditText newDay;
    private Button stage, confirm, cancel;
    private JSONObject draft;
    private android.content.SharedPreferences receipts;
    private TextView receiptInfo;
    private Button dismissReceipt;
    private String verdict = "";
    private static final String PENDING = "pending";

    private Uri caUri, identityUri, profileUri;
    private android.content.SharedPreferences documentReferences;
    private Button forgetDocuments;
    private static final int READ = Intent.FLAG_GRANT_READ_URI_PERMISSION;
    private static final String BINDING = "profile_binding";
    private static final String PICKER_STATE = "trial_document_picker";
    private TrialProfile profile;
    private Button chooseProfile;
    private TextView profileState;
    private int picker, offered;
    private volatile int ticket;
    private boolean connected, busy;
    private TextView status, projection, caState, identityState;
    private EditText portBox, passwordBox;
    private Button chooseCa, chooseIdentity, connect, sync, ack, disconnect;

    @Override public void onCreate(Bundle saved) {
        super.onCreate((Variant.PRIVATE && !Variant.BUNDLE) ? saved : null);
        if (Variant.PRIVATE && !Variant.BUNDLE) {
            documentReferences = getSharedPreferences("trial_document_references", MODE_PRIVATE);
            if (saved != null) {
                int pending = saved.getInt(PICKER_STATE);
                if (isTrialFile(pending)) picker = pending;
            }
        }
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_SECURE);
        ScrollView scroll = new ScrollView(this);
        scroll.setSaveEnabled(false);
        LinearLayout panel = new LinearLayout(this);
        panel.setOrientation(LinearLayout.VERTICAL);
        int inset = Math.round(18 * getResources().getDisplayMetrics().density);
        panel.setPadding(inset, inset, inset, inset);
        scroll.addView(panel);
        label(panel, Variant.DEVICE ? (Variant.PRIVATE ? "P9 本机密钥私域试点" : "P9 本机密钥回环试点")
                : Variant.PRIVATE ? "P9 私域合成试点"
                : Variant.EDITOR ? "P9 合成预约改期" : "Amadeus P9 TLS 试点").setTextSize(22);
        label(panel, Variant.BUNDLE ? "仅合成样例 · 一份批准回包 · 手动连接" :
                Variant.DEVICE ? "仅合成样例 · 本机密钥 · 无 P12 或身份密码" :
                Variant.PRIVATE ? "仅合成样例 · 保留已选文件，不保存身份密码" :
                Variant.EDITOR ? "仅合成样例 · 本机仅保存待核对编号" :
                "仅合成样例 · 127.0.0.1 · 不保存凭据或数据");
        if (Variant.NAMED) {
            label(panel, "固定试点名称：" + TrialProfile.NAME + (Variant.PRIVATE
                    ? " · 仅私域地址，不访问公网" : " · 仅回环，不访问公网"));
            chooseProfile = button(panel, "选择试点配置", () -> pick(PROFILE));
            profileState = label(panel, "");
        }
        chooseCa = button(panel, "选择 CA", () -> pick(CA));
        caState = label(panel, "");
        chooseIdentity = button(panel, "选择身份", () -> pick(IDENTITY));
        identityState = label(panel, "");
        if (Variant.PRIVATE && !Variant.BUNDLE) forgetDocuments = button(panel, "清除已选文件", this::clearSelectedFiles);
        portBox = field(panel, "端口", InputType.TYPE_CLASS_NUMBER, 5);
        passwordBox = field(panel, "身份密码",
                InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_PASSWORD, 256);
        if (Build.VERSION.SDK_INT >= 26) {
            panel.setImportantForAutofill(View.IMPORTANT_FOR_AUTOFILL_NO_EXCLUDE_DESCENDANTS);
            passwordBox.setImeOptions(passwordBox.getImeOptions() | EditorInfo.IME_FLAG_NO_PERSONALIZED_LEARNING);
        }
        if (Build.VERSION.SDK_INT >= 30) {
            panel.setImportantForContentCapture(View.IMPORTANT_FOR_CONTENT_CAPTURE_NO_EXCLUDE_DESCENDANTS);
        } // FLAG_SECURE above protects this window on Android 10 as well.
        connect = button(panel, "连接", this::connect);
        sync = button(panel, "同步", this::synchronize);
        ack = button(panel, "确认撤销", this::acknowledge);
        disconnect = button(panel, "断开", () -> reset("未连接", true));
        status = label(panel, "未连接");
        status.setAccessibilityLiveRegion(View.ACCESSIBILITY_LIVE_REGION_POLITE);
        projection = label(panel, "");
        if (Variant.EDITOR) {
            receipts = getSharedPreferences((Variant.BUNDLE && Variant.PRIVATE) ? "private_bundle_receipt" : "receipt", MODE_PRIVATE);
            receiptInfo = label(panel, "");
            dismissReceipt = button(panel, "清除核对记录", this::forgetReceipt);
            newDay = field(panel, "新日期（0–31）", InputType.TYPE_CLASS_NUMBER, 2);
            stage = button(panel, "暂存改期", this::stage);
            confirm = button(panel, "确认改期", this::submit);
            cancel = button(panel, "放弃草稿", () -> {
                draft = null;
                status.setText("草稿已放弃");
                refresh();
            });
        }
        panel.setFocusableInTouchMode(true);
        panel.requestFocus();
        setContentView(scroll);
        if (Variant.PRIVATE && !Variant.BUNDLE) {
            boolean lost = false;
            for (int slot : new int[]{PROFILE, CA, IDENTITY}) {
                String key = referenceKey(slot);
                boolean savedReference = documentReferences.contains(key);
                Uri document = restoreReference(slot);
                setReference(slot, document);
                lost |= savedReference && document == null;
            }
            if (lost) status.setText("有文件授权已失效，请仅重选未选中的项目");
        }
        refresh();
    }

    private TextView label(LinearLayout panel, String title) {
        TextView view = new TextView(this);
        view.setSaveEnabled(false);
        view.setText(title);
        panel.addView(view);
        return view;
    }

    private Button button(LinearLayout panel, String title, Runnable action) {
        Button view = new Button(this);
        view.setSaveEnabled(false);
        view.setAllCaps(false);
        view.setText(title);
        view.setOnClickListener(v -> action.run());
        panel.addView(view);
        return view;
    }

    private EditText field(LinearLayout panel, String title, int inputType, int size) {
        EditText view = new EditText(this);
        view.setSaveEnabled(false);
        view.setFreezesText(false);
        view.setSingleLine(true);
        view.setInputType(inputType);
        view.setHint(title);
        view.setFilters(new InputFilter[]{new InputFilter.LengthFilter(size)});
        view.setImeOptions(EditorInfo.IME_FLAG_NO_EXTRACT_UI);
        panel.addView(view);
        return view;
    }

    private void refresh() {
        boolean editable = !connected && !busy;
        chooseCa.setEnabled(editable && (!Variant.PRIVATE || picker == 0));
        chooseIdentity.setEnabled(editable && (!Variant.PRIVATE || picker == 0));
        caState.setText(caUri == null ? "CA 未选择" : "CA 已选择" + referenceNote(caUri));
        boolean hasDevice = Variant.DEVICE && DeviceLink.available(this);
        identityState.setText(Variant.DEVICE ? hasDevice ? "本机设备证书已批准" : "未有已批准设备证书"
                : identityUri == null ? "身份未选择" : "身份已选择" + referenceNote(identityUri));
        if (Variant.PRIVATE && !Variant.BUNDLE) {
            forgetDocuments.setEnabled(editable && picker == 0 &&
                    (profileUri != null || caUri != null || identityUri != null || documentReferences.contains(BINDING)));
            forgetDocuments.setVisibility(connected ? View.GONE : View.VISIBLE);
        }
        TrialProfile bundled = Variant.BUNDLE ? DeviceLink.approvedProfile(this) : null;
        if (Variant.NAMED) {
            chooseProfile.setEnabled(!Variant.BUNDLE && editable && picker == 0);
            profileState.setText(profile == null ? "配置未选择" : Variant.PRIVATE
                    ? "配置已选择 · " + profile.address + ":" + profile.port + referenceNote(profileUri) : "配置已选择");
            chooseProfile.setVisibility(connected ? View.GONE : View.VISIBLE);
            profileState.setVisibility(chooseProfile.getVisibility());
            if (Variant.BUNDLE) {
                chooseProfile.setVisibility(View.GONE);
                profileState.setVisibility(connected ? View.GONE : View.VISIBLE);
                profileState.setText(bundled==null ? "回包未批准或已失效" : "批准端点 "+bundled.address+":"+bundled.port);
            }
        }
        portBox.setEnabled(editable);
        passwordBox.setEnabled(editable);
        connect.setEnabled(editable && (!Variant.PRIVATE || picker == 0)
                && (Variant.BUNDLE ? bundled!=null : caUri != null && (!Variant.NAMED || profile != null))
                && (Variant.DEVICE ? hasDevice : identityUri != null));
        sync.setEnabled(connected && !busy && offered == 0 && draft == null);
        if (Variant.EDITOR) {
            for (View view : new View[]{chooseCa, caState, chooseIdentity, identityState,
                                        portBox, passwordBox, connect})
                view.setVisibility(connected ? View.GONE : View.VISIBLE);
            if (Variant.NAMED) portBox.setVisibility(View.GONE);
            if (Variant.BUNDLE) {
                chooseCa.setVisibility(View.GONE);
                caState.setVisibility(View.GONE);
            }
            if (Variant.DEVICE) {
                chooseIdentity.setVisibility(View.GONE);
                passwordBox.setVisibility(View.GONE);
            }
            boolean pending = receipts.contains(PENDING);
            receiptInfo.setVisibility(pending && !busy ? View.VISIBLE : View.GONE);
            receiptInfo.setText(!pending || busy ? "" : verdict.isEmpty()
                    ? "有改期待核对，请连接原服务" : verdict);
            dismissReceipt.setVisibility(pending && !busy ? View.VISIBLE : View.GONE);
            boolean canEdit = connected && !busy && offered == 0 && revision > 0 && !pending;
            newDay.setVisibility(canEdit && draft == null ? View.VISIBLE : View.GONE);
            stage.setVisibility(newDay.getVisibility());
            confirm.setVisibility(canEdit && draft != null ? View.VISIBLE : View.GONE);
            cancel.setVisibility(confirm.getVisibility());
        }
        ack.setEnabled(connected && !busy && offered != 0);
        disconnect.setEnabled(connected || busy || (Variant.NAMED && !Variant.PRIVATE
                && (profile != null || caUri != null || identityUri != null)));
    }

    private void forgetReceipt() {
        if (busy || picker != 0) return;
        int current = ticket;
        String token = receipts.getString(PENDING, null);
        new android.app.AlertDialog.Builder(this)
                .setMessage("仅清除本机核对编号，不会撤销或重发改期。清除后无法再凭编号核对。")
                .setNegativeButton("取消", null)
                .setPositiveButton("确认清除", (dialog, which) -> {
                    if (current != ticket || busy || token == null) return;
                    if (clearReceipt(token)) {
                        verdict = "";
                        status.setText("已清除核对记录");
                        refresh();
                    } else reset("清除失败，请重连核对", true);
                }).show();
    }

    private boolean clearReceipt(String token) {
        synchronized (PendingReceipt.class) {
            return token.equals(receipts.getString(PENDING, null))
                    && receipts.edit().remove(PENDING).commit();
        }
    }

    private void pick(int request) {
        if (Variant.BUNDLE || connected || busy || picker != 0 || (Variant.DEVICE && request == IDENTITY)) return;
        passwordBox.getText().clear();
        if (request != CA && request != IDENTITY && (!Variant.NAMED || request != PROFILE)) return;
        if (!Variant.PRIVATE) {
            if (request == CA) caUri = null;
            else if (request == IDENTITY) identityUri = null;
            else profile = null;
        }
        Intent intent = new Intent(Intent.ACTION_OPEN_DOCUMENT);
        intent.addCategory(Intent.CATEGORY_OPENABLE);
        if (Variant.NAMED) intent.putExtra(Intent.EXTRA_LOCAL_ONLY, true);
        intent.setType("*/*"); // PEM and PKCS#12 have inconsistent provider MIME types; parser checks content.
        intent.addFlags(READ);
        if (Variant.PRIVATE) intent.addFlags(Intent.FLAG_GRANT_PERSISTABLE_URI_PERMISSION);
        picker = request;
        refresh();
        try {
            startActivityForResult(intent, request);
        } catch (android.content.ActivityNotFoundException e) {
            picker = 0;
            status.setText("文件选择不可用");
            refresh();
        }
    }

    @Override protected void onActivityResult(int request, int result, Intent data) {
        super.onActivityResult(request, result, data);
        if (request != picker || (request != CA && request != IDENTITY
                && (!Variant.NAMED || request != PROFILE))) return;
        picker = 0;
        Uri uri = result == RESULT_OK && data != null ? data.getData() : null;
        if (Variant.PRIVATE) {
            if (result == RESULT_OK && (uri == null || !localDocument(uri)
                    || (data.getFlags() & READ) == 0)) {
                status.setText("请选择系统文件选择器里的本机文件");
            } else if (uri != null) {
                for (int slot : new int[]{PROFILE, CA, IDENTITY}) {
                    if (slot != request && uri.equals(reference(slot))) {
                        status.setText("各项必须选择对应的不同文件");
                        refresh();
                        return;
                    }
                }
                if (request == PROFILE) {
                    readPrivateProfile(uri, data.getFlags(), false);
                    return;
                }
                rememberReference(request, uri, data.getFlags());
                status.setText(request == CA ? "CA 已选择" : "身份已选择");
            }
            refresh();
            return;
        }
        // Legacy variants never persist grants.
        if (uri != null && !"content".equals(uri.getScheme())) uri = null;
        if (Variant.NAMED && uri != null && !localDocument(uri)) uri = null;
        if (request == CA) caUri = uri;
        else if (request == IDENTITY) identityUri = uri;
        else if (uri != null) {
            readProfile(uri);
            return;
        }
        refresh();
    }

    private boolean localDocument(Uri uri) {
        if (!"content".equals(uri.getScheme())
                || !android.provider.DocumentsContract.isDocumentUri(this, uri)) return false;
        String authority = uri.getAuthority();
        return "com.android.externalstorage.documents".equals(authority)
                || "com.android.providers.downloads.documents".equals(authority)
                || "com.android.providers.media.documents".equals(authority);
    }

    private static boolean isTrialFile(int slot) { return slot == PROFILE || slot == CA || slot == IDENTITY; }

    private static String referenceKey(int slot) {
        if (slot == PROFILE) return "profile_uri";
        if (slot == CA) return "ca_uri";
        if (slot == IDENTITY) return "identity_uri";
        throw new IllegalArgumentException();
    }

    private Uri reference(int slot) {
        return slot == PROFILE ? profileUri : slot == CA ? caUri : identityUri;
    }

    private void setReference(int slot, Uri uri) {
        if (slot == PROFILE) profileUri = uri;
        else if (slot == CA) caUri = uri;
        else identityUri = uri;
    }

    private boolean hasPersistentGrant(Uri uri) {
        if (uri == null) return false;
        for (android.content.UriPermission permission : getContentResolver().getPersistedUriPermissions())
            if (permission.isReadPermission() && uri.equals(permission.getUri())) return true;
        return false;
    }

    private String referenceNote(Uri uri) {
        return Variant.PRIVATE && uri != null && !hasPersistentGrant(uri) ? "（仅本次）" : "";
    }

    private Uri restoreReference(int slot) {
        String key = referenceKey(slot);
        String raw = documentReferences.getString(key, null);
        if (raw == null) return null;
        Uri uri = Uri.parse(raw);
        if (localDocument(uri) && hasPersistentGrant(uri)) return uri;
        documentReferences.edit().remove(key).apply();
        releaseReference(uri);
        return null;
    }

    private void releaseReference(Uri uri) {
        if (uri == null || !localDocument(uri) || !hasPersistentGrant(uri)) return;
        for (int slot : new int[]{PROFILE, CA, IDENTITY})
            if (uri.toString().equals(documentReferences.getString(referenceKey(slot), ""))) return;
        try { getContentResolver().releasePersistableUriPermission(uri, READ); }
        catch (SecurityException ignored) { /* Provider already revoked it. */ }
    }

    private void rememberReference(int slot, Uri uri, int granted) {
        Uri previous = reference(slot);
        if (uri != null && (granted & Intent.FLAG_GRANT_PERSISTABLE_URI_PERMISSION) != 0) {
            try { getContentResolver().takePersistableUriPermission(uri, READ); }
            catch (SecurityException ignored) { /* Allow the temporary system grant, never broaden access. */ }
        }
        String key = referenceKey(slot);
        android.content.SharedPreferences.Editor editor = documentReferences.edit();
        boolean durable = hasPersistentGrant(uri);
        if (durable) editor.putString(key, uri.toString());
        else editor.remove(key);
        if (!editor.commit() && durable) {
            documentReferences.edit().remove(key).apply();
            releaseReference(uri);
        }
        setReference(slot, uri);
        if (previous != null && !previous.equals(uri)) releaseReference(previous);
    }

    private void clearSelectedFiles() {
        if (connected || busy || picker != 0) return;
        reset("已清除已选文件", true);
        for (int slot : new int[]{PROFILE, CA, IDENTITY}) rememberReference(slot, null, 0);
        documentReferences.edit().remove(BINDING).apply();
        profile = null;
        refresh();
    }

    private static String binding(TrialProfile value) throws java.security.NoSuchAlgorithmException {
        String normalized = value.address + ":" + value.port + ":" + value.lineage + ":" + value.caSha256;
        return android.util.Base64.encodeToString(
                java.security.MessageDigest.getInstance("SHA-256").digest(
                        normalized.getBytes(java.nio.charset.StandardCharsets.US_ASCII)), android.util.Base64.NO_WRAP);
    }

    private void readPrivateProfile(Uri uri, int flags, boolean restoring) {
        String priorStatus = status.getText().toString();
        int current = begin("正在核对试点配置");
        worker.execute(() -> {
            TrialProfile candidate = null;
            String candidateBinding = null;
            if (current == ticket) {
                try (InputStream input = getContentResolver().openInputStream(uri)) {
                    candidate = TrialProfile.read(input, true);
                    candidateBinding = binding(candidate);
                } catch (Exception ignored) { /* Bounded local input, never log URI or bytes. */ }
            }
            TrialProfile result = candidate;
            String pin = candidateBinding;
            runOnUiThread(() -> {
                if (current != ticket) return;
                busy = false;
                String previous = documentReferences.getString(BINDING, "");
                if (pin == null || (restoring && !pin.equals(previous))) {
                    if (restoring) {
                        rememberReference(PROFILE, null, 0);
                        profile = null;
                    }
                    status.setText(restoring ? "试点配置已失效或变更，请重选配置" : "配置无效，未替换已选文件");
                } else if (!restoring && !documentReferences.edit().putString(BINDING, pin).commit()) {
                    status.setText("无法记录本机试点绑定，未替换配置");
                } else {
                    boolean changed = !previous.isEmpty() && !pin.equals(previous);
                    if (!restoring) {
                        if (changed) {
                            rememberReference(CA, null, 0);
                            rememberReference(IDENTITY, null, 0);
                        }
                        rememberReference(PROFILE, uri, flags);
                    }
                    profile = result;
                    status.setText(changed ? "已切换试点，须为新试点选择 CA 和身份" :
                            restoring ? priorStatus : "配置已选择");
                }
                refresh();
            });
        });
    }

    private static final class SelectedFileUnavailable extends IOException {
        final int slot;
        SelectedFileUnavailable(int slot) { this.slot = slot; }
    }

    private InputStream requiredDocument(Uri uri, int slot) throws SelectedFileUnavailable {
        try {
            if (uri != null && localDocument(uri)) {
                InputStream opened = getContentResolver().openInputStream(uri);
                if (opened != null) return opened;
            }
        } catch (IOException | SecurityException ignored) { /* Tell user which selection, not its URI. */ }
        throw new SelectedFileUnavailable(slot);
    }

    private String connectionFailure(Exception error, boolean credentialsReady) {
        if (!credentialsReady && Variant.BUNDLE) return "连接失败：批准回包已失效或已更改";
        if (!credentialsReady) return Variant.DEVICE
                ? "连接失败：请核对试点 CA 和已批准的本机设备证书"
                : "连接失败：请检查 CA、身份文件及身份密码";
        if (error instanceof javax.net.ssl.SSLException) return "连接失败：TLS 证书或身份核验未通过";
        if (error instanceof java.net.SocketTimeoutException) return "连接失败：等候服务超时，请核对网络和服务";
        if (error instanceof java.net.SocketException || error instanceof java.net.UnknownHostException)
            return "连接失败：无法到达试点服务，请核对网络和服务";
        return "连接失败：服务拒绝请求，或试点配置、账本与身份不符";
    }

    private void readProfile(Uri document) {
        int current = begin("正在核对试点配置");
        worker.execute(() -> {
            TrialProfile checked = null;
            if (current == ticket) {
                try (InputStream input = getContentResolver().openInputStream(document)) {
                    checked = TrialProfile.read(input, Variant.PRIVATE);
                } catch (Exception ignored) { }
            }
            TrialProfile result = checked;
            runOnUiThread(() -> {
                if (current != ticket) return;
                busy = false;
                profile = result;
                status.setText(result == null ? "配置无效" : "配置已选择");
                refresh();
            });
        });
    }

    private void connect() {
        TrialProfile selectedProfile = Variant.BUNDLE ? DeviceLink.approvedProfile(this) : profile;
        if (busy || connected || (!Variant.BUNDLE && caUri == null)
                || (Variant.DEVICE ? !DeviceLink.available(this) : identityUri == null)
                || (Variant.NAMED && selectedProfile == null)) return;
        Uri selectedProfileUri = profileUri;
        Editable text = passwordBox.getText();
        char[] password = new char[text.length()];
        text.getChars(0, text.length(), password, 0);
        text.clear();
        String portText = Variant.NAMED ? Integer.toString(selectedProfile.port) : portBox.getText().toString();
        if (!portText.matches("[0-9]{4,5}") || Integer.parseInt(portText) < 1024
                || Integer.parseInt(portText) > 65535 || (!Variant.DEVICE && password.length == 0)) {
            Arrays.fill(password, '\0');
            status.setText(Variant.DEVICE ? "试点端口无效" : "请检查端口和身份密码");
            return;
        }
        int port = Integer.parseInt(portText);
        Uri ca = caUri, identity = identityUri;
        if (!Variant.PRIVATE) {
            profile = null;
            caUri = null;
            identityUri = null;
        }
        int current = begin("连接中");
        worker.execute(() -> {
            boolean credentialsReady = false;
            try {
                clearTransport();
                require(current == ticket);
                if (Variant.PRIVATE && !Variant.BUNDLE) {
                    try (InputStream config = requiredDocument(selectedProfileUri, PROFILE)) {
                        require(binding(selectedProfile).equals(binding(TrialProfile.read(config, true))));
                    } catch (Exception ignored) {
                        throw new SelectedFileUnavailable(PROFILE);
                    }
                    require(current == ticket);
                }
                try {
                    if (Variant.BUNDLE) {
                        transport=DeviceLink.openApproved(this,selectedProfile);
                    } else try (InputStream authority = (Variant.PRIVATE || Variant.DEVICE)
                            ? requiredDocument(ca, CA) : getContentResolver().openInputStream(ca)) {
                    require(authority != null);
                    if (Variant.DEVICE) {
                        transport = TlsPilot.openDevice(selectedProfile,authority,DeviceLink.managers(this));
                    } else {
                        try (InputStream client = Variant.PRIVATE ? requiredDocument(identity, IDENTITY)
                                    : getContentResolver().openInputStream(identity)) {
                            require(client != null);
                            transport = Variant.NAMED
                                    ? TlsPilot.openNamed(selectedProfile, authority, client, password)
                                    : TlsPilot.open(port, authority, client, password);
                        }
                    }
                    }
                    credentialsReady = true;
                } finally {
                    Arrays.fill(password, '\0');
                }
                require(current == ticket);
                JSONObject health = transport.call("/health", null);
                String candidate = health.getString("epoch");
                require((Variant.PRIVATE ? PRIVATE_MODE : MODE).equals(health.get("mode"))
                        && candidate.matches("[0-9a-f]{32}"));
                require(!Variant.NAMED || selectedProfile.lineage.equals(candidate));
                require(current == ticket);
                String token = Variant.EDITOR ? receipts.getString(PENDING, null) : null;
                int target = PendingReceipt.target(token, candidate);
                if (target < 0) {
                    clearTransport();
                    runOnUiThread(() -> {
                        if (current == ticket) reset("账本不同，请重连原服务核对", true);
                    });
                    return;
                }
                JSONObject checkpoint = transport.call("/checkpoint", new JSONObject().put("epoch", candidate));
                require("mobile-fixture".equals(checkpoint.get("device"))
                        && candidate.equals(checkpoint.get("lineage")));
                sequence = number(checkpoint, "client_seq", 0, MAX_EVENTS);
                require(Variant.EDITOR ? "reschedule-appointment-v1".equals(checkpoint.get("scope"))
                                       : sequence == 0 && !checkpoint.has("scope"));
                require(checkpoint.has("last_event_id") && (sequence == 0
                        ? checkpoint.isNull("last_event_id")
                        : checkpoint.getString("last_event_id").matches("[0-9a-f-]{36}")));
                JSONArray known = checkpoint.getJSONArray("retired");
                require(known.length() <= 2);
                for (int i = 0; i < known.length(); i++) require(retired.add(subject(known.getString(i))));
                epoch = candidate;
                if (Variant.EDITOR) {
                    String historical = null;
                    if (target > 0 && sequence > target && !retired.contains("sample-appointment")) {
                        require(current == ticket);
                        JSONObject proof = transport.call("/checkpoint", new JSONObject()
                                .put("epoch", epoch).put("receipt_seq", target));
                        require(epoch.equals(proof.get("lineage")) && checkpoint.get("scope").equals(proof.get("scope"))
                                && checkpoint.get("device").equals(proof.get("device"))
                                && checkpoint.get("last_event_id").equals(proof.get("last_event_id"))
                                && known.toString().equals(proof.getJSONArray("retired").toString()));
                        number(proof, "client_seq", sequence, sequence);
                        number(proof, "receipt_seq", target, target);
                        historical = proof.optString("receipt_id", "");
                    }
                    String check = PendingReceipt.check(token, epoch, sequence,
                            checkpoint.optString("last_event_id", ""), retired.contains("sample-appointment"), historical);
                    runOnUiThread(() -> { if (current == ticket) verdict = check; });
                }
                result(current, "已连接", "", 0);
            } catch (SelectedFileUnavailable e) {
                clearTransport();
                runOnUiThread(() -> {
                    if (current != ticket) return;
                    rememberReference(e.slot, null, 0);
                    if (e.slot == PROFILE) profile = null;
                    reset(e.slot == PROFILE ? "配置文件已失效或变更，请仅重选配置"
                            : e.slot == CA ? "CA 文件已不可读，请仅重选 CA"
                            : "身份文件已不可读，请仅重选身份", true);
                });
            } catch (Exception e) {
                failure(current, (Variant.PRIVATE || Variant.DEVICE)
                        ? connectionFailure(e, credentialsReady) : "连接失败");
            } finally {
                Arrays.fill(password, '\0');
            }
        });
    }

    private int begin(String title) {
        int current = ++ticket;
        busy = true;
        projection.setText("");
        status.setText(title);
        refresh();
        return current;
    }

    private void synchronize() {
        if (!connected || busy || offered != 0 || draft != null) return;
        revision = 0;
        if (Variant.EDITOR) newDay.setText("");
        int current = begin("同步中");
        worker.execute(() -> {
            try {
                Map<String, String> visible = new LinkedHashMap<>();
                Map<String, Integer> original = new LinkedHashMap<>();
                int after = 0, editableRevision = 0, appointmentDay = 0;
                // Full rebuild from zero, not a cache. Nothing is published before the last page.
                for (int page = 0; page <= MAX_EVENTS / PAGE; page++) {
                    require(current == ticket);
                    String route = "/sync?epoch=" + epoch + "&after=" + after + "&limit=" + PAGE;
                    JSONObject response = transport.call(route, null);
                    JSONArray rows = response.getJSONArray("records");
                    boolean more = booleanValue(response, "more");
                    int next = number(response, "next_after", after, MAX_EVENTS);
                    require(rows.length() <= PAGE);
                    int last = after;
                    if ("revocations".equals(response.get("kind"))) {
                        require(next == after && rows.length() > 0 && rows.length() <= 2 && !more);
                        // Revocation may be sent again on a later page even if its sequence is below 'after'.
                        last = 0;
                        StringBuilder withdrawn = new StringBuilder();
                        for (int i = 0; i < rows.length(); i++) {
                            JSONObject row = rows.getJSONObject(i);
                            last = number(row, "seq", last + 1, MAX_EVENTS);
                            number(row, "revision", 1, MAX_EVENTS);
                            String name = subject(row.getString("subject"));
                            retired.add(name);
                            withdrawn.append("已撤销 ").append(name).append('\n');
                        }
                        if (Variant.EDITOR && retired.contains("sample-appointment")) {
                            runOnUiThread(() -> {
                                if (current == ticket) verdict = "预约已撤回，请确认撤销";
                            });
                        }
                        result(current, "待确认撤销", withdrawn.toString().trim(), last);
                        return;
                    }
                    require("events".equals(response.get("kind")) && (!more || next > after));
                    for (int i = 0; i < rows.length(); i++) {
                        JSONObject row = rows.getJSONObject(i);
                        last = number(row, "seq", last + 1, next);
                        int revision = number(row, "revision", 1, MAX_EVENTS);
                        String name = subject(row.getString("subject"));
                        require(!retired.contains(name));
                        JSONObject payload = row.getJSONObject("payload");
                        int day = number(payload, "day_offset", 0, 31);
                        String phase = payload.getString("phase");
                        require("planned".equals(phase) || "rescheduled".equals(phase) || "done".equals(phase));
                        if (Variant.EDITOR && "sample-appointment".equals(name)) {
                            editableRevision = "done".equals(phase) ? 0 : revision;
                            appointmentDay = day;
                        }
                        if (revision == 1) original.put(name, day);
                        String history = Variant.EDITOR && revision > 1 && original.containsKey(name)
                                ? " · 原定 D+" + original.get(name) : "";
                        visible.put(name, name + (Variant.EDITOR ? " · 当前 D+" : " · D+")
                                + day + history + " · " + phase + " · rev " + revision);
                    }
                    if (!more) {
                        StringBuilder output = new StringBuilder();
                        for (String line : visible.values()) output.append(line).append('\n');
                        int rev = editableRevision, day = appointmentDay;
                        runOnUiThread(() -> {
                            if (current == ticket) {
                                revision = rev;
                                oldDay = day;
                            }
                        });
                        result(current, "已同步", output.length() == 0 ? "没有可见样例" : output.toString().trim(), 0);
                        return;
                    }
                    after = next;
                }
                throw new IOException();
            } catch (Exception e) {
                failure(current);
            }
        });
    }

    private void stage() {
        if (!connected || busy || revision == 0 || draft != null) return;
        String value = newDay.getText().toString();
        if (!value.matches("[0-9]{1,2}") || Integer.parseInt(value) > 31 || Integer.parseInt(value) == oldDay) {
            status.setText("请输入不同的日期，范围 0 到 31");
            return;
        }
        int day = Integer.parseInt(value);
        try {
            draft = new JSONObject().put("epoch", epoch).put("event_id", java.util.UUID.randomUUID().toString())
                    .put("subject", "sample-appointment").put("op", "put")
                    .put("expected_revision", revision).put("client_seq", sequence + 1)
                    .put("payload", new JSONObject().put("phase", "rescheduled").put("day_offset", day));
        } catch (org.json.JSONException e) {
            reset("无法创建草稿", true);
            return;
        }
        status.setText("待确认 · sample-appointment · rev " + revision + " · D+" + oldDay + " → D+" + day);
        refresh();
    }

    private void submit() {
        if (!connected || busy || draft == null) return;
        JSONObject request = draft;
        int expected = revision + 1;
        draft = null;
        revision = 0;
        newDay.setText("");
        int current = begin("正在提交改期");
        worker.execute(() -> {
            String token;
            try {
                token = PendingReceipt.encode(request.getString("epoch"), request.getInt("client_seq"),
                        request.getString("event_id"));
                synchronized (PendingReceipt.class) {
                    require(current == ticket && !receipts.contains(PENDING));
                    require(receipts.edit().putString(PENDING, token).commit());
                }
            } catch (Exception e) {
                runOnUiThread(() -> {
                    if (current == ticket) reset("无法保存核对编号，未发送", true);
                });
                return;
            }
            try {
                require(current == ticket);
                JSONObject receipt = transport.call("/events", request);
                number(receipt, "revision", expected, expected);
                number(receipt, "seq", 1, MAX_EVENTS);
                booleanValue(receipt, "replayed");
                require(current == ticket && clearReceipt(token));
                sequence++;
                result(current, "改期已确认", "请手动同步核对日期", 0);
            } catch (TlsPilot.Rejected e) {
                if ((e.status == 409 || e.status == 410) && current == ticket && clearReceipt(token)) {
                    result(current, "草稿已失效", "请同步核对最新修订或撤回，必要时重新连接", 0);
                } else {
                    writeFailure(current);
                }
            } catch (Exception e) {
                writeFailure(current);
            }
        });
    }

    private void writeFailure(int current) {
        clearTransport();
        runOnUiThread(() -> {
            if (current == ticket) reset("未获改期回执，请重连同步核对", true);
        });
    }

    private void acknowledge() {
        if (!connected || busy || offered == 0) return;
        int through = offered;
        int current = begin("确认撤销中");
        worker.execute(() -> {
            try {
                require(current == ticket);
                JSONObject response = transport.call("/sync/ack",
                        new JSONObject().put("epoch", epoch).put("through", through));
                require(number(response, "acknowledged", through, through) == through);
                result(current, "已撤销", "请手动同步以查看其余样例", 0);
            } catch (Exception e) {
                failure(current);
            }
        });
    }

    private void result(int current, String title, String body, int pending) {
        runOnUiThread(() -> {
            if (current != ticket) return;
            busy = false;
            connected = true;
            offered = pending;
            projection.setText(body);
            status.setText(title);
            refresh();
        });
    }

    private void failure(int current) {
        failure(current, "连接失败");
    }

    private void failure(int current, String title) {
        clearTransport();
        runOnUiThread(() -> {
            if (current == ticket) reset(title, true);
        });
    }

    private void reset(String title, boolean discardCredentials) {
        ++ticket;
        busy = false;
        connected = false;
        verdict = "";
        offered = 0;
        revision = 0;
        draft = null;
        if (Variant.EDITOR) newDay.setText("");
        projection.setText("");
        status.setText(title);
        passwordBox.getText().clear();
        if (discardCredentials && !Variant.PRIVATE) {
            profile = null;
            caUri = null;
            identityUri = null;
        }
        TlsPilot active = transport;
        if ((Variant.PRIVATE || Variant.DEVICE) && active != null) active.close();
        worker.execute(this::clearTransport);
        refresh();
    }

    private void clearTransport() {
        if (transport != null) transport.close();
        transport = null;
        epoch = null;
        retired.clear();
    }

    @Override protected void onStart() {
        super.onStart();
        if (Variant.PRIVATE && !Variant.BUNDLE && picker == 0 && profileUri != null && profile == null && !busy)
            readPrivateProfile(profileUri, 0, true);
    }

    @Override protected void onSaveInstanceState(Bundle out) {
        super.onSaveInstanceState(out);
        if (Variant.PRIVATE && isTrialFile(picker)) out.putInt(PICKER_STATE, picker);
    }

    @Override protected void onStop() {
        // Private SAF may stop the Activity to choose a document. It has no live session while doing so.
        if (!Variant.PRIVATE || picker == 0) reset("未连接", picker == 0);
        super.onStop();
    }

    @Override protected void onDestroy() {
        ++ticket;
        profile = null;
        caUri = identityUri = null;
        worker.execute(this::clearTransport);
        worker.shutdown(); // queued closures also clear typed char[] in their finally blocks
        super.onDestroy();
    }

    private static String subject(String value) throws IOException {
        require("sample-appointment".equals(value) || "sample-project".equals(value));
        return value;
    }

    private static int number(JSONObject object, String key, int low, int high) throws Exception {
        Object raw = object.get(key);
        require(raw instanceof Integer && (int) raw >= low && (int) raw <= high);
        return (int) raw;
    }

    private static boolean booleanValue(JSONObject object, String key) throws Exception {
        Object raw = object.get(key);
        require(raw instanceof Boolean);
        return (boolean) raw;
    }

    private static void require(boolean condition) throws IOException {
        if (!condition) throw new IOException();
    }
}
