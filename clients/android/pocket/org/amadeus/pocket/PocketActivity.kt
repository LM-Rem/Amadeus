package org.amadeus.pocket

import android.app.Activity
import android.app.AlertDialog
import android.content.Intent
import android.os.Bundle
import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import android.util.AtomicFile
import android.view.View
import android.view.WindowInsets
import android.view.WindowManager
import android.widget.*
import org.json.JSONArray
import org.json.JSONObject
import java.io.File
import java.security.KeyStore
import java.security.MessageDigest
import java.util.concurrent.atomic.AtomicLong
import javax.crypto.Cipher
import javax.crypto.KeyGenerator
import javax.crypto.SecretKey
import javax.crypto.spec.GCMParameterSpec

private const val GOLD = 0xffffb36b.toInt()
private const val BG = 0xff101317.toInt()
private const val CARD = 0xff222932.toInt()
private const val INK = 0xfff3eee8.toInt()
private const val HASH = "74a4da8c9fdbcd15bd1f6d01d621410d31c6fc00986f5eb687824e7b93d7a9db"
private const val EXPORT_HISTORY = 8401
private const val ALIAS = "amadeus.pocket.history.1"

object Engine {
    init { System.loadLibrary("amadeus_pocket") }
    val ids = AtomicLong()
    external fun generate(job: Long, path: ByteArray, input: ByteArray): ByteArray?
    external fun cancel(job: Long)

    @Synchronized fun prepare(dir: File, context: android.content.Context): File {
        val model = File(dir,"model-$HASH.gguf")
        if (model.length() == 491400032L) return model
        val temp = File(dir,"model.partial")
        val digest = MessageDigest.getInstance("SHA-256")
        context.assets.open("model.gguf").use { src ->
            temp.outputStream().use { dst ->
                val buffer = ByteArray(256*1024)
                while (true) {
                    val n = src.read(buffer)
                    if (n < 0) break
                    digest.update(buffer,0,n)
                    dst.write(buffer,0,n)
                }
            }
        }
        check(digest.digest().joinToString("") { "%02x".format(it) } == HASH)
        check(temp.renameTo(model))
        return model
    }
}

internal data class Turn(val at: Long, val question: String, val answer: String)

private class Journal(dir: File) {
    private val file = AtomicFile(File(dir,"recent.ama"))
    private fun key(create: Boolean): SecretKey {
        val keys = KeyStore.getInstance("AndroidKeyStore").apply { load(null) }
        (keys.getKey(ALIAS,null) as? SecretKey)?.let { return it }
        check(create)
        val gen = KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES,"AndroidKeyStore")
        gen.init(KeyGenParameterSpec.Builder(ALIAS, KeyProperties.PURPOSE_ENCRYPT or KeyProperties.PURPOSE_DECRYPT)
            .setBlockModes(KeyProperties.BLOCK_MODE_GCM)
            .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE).build())
        return gen.generateKey()
    }
    fun read(): List<Turn> {
        if (!file.baseFile.exists() && !File(file.baseFile.path+".bak").exists()) {
            check(!File(file.baseFile.path+".new").exists())
            check(file.baseFile.parentFile?.list()?.none { it in setOf("recent.ama","recent.ama.bak","recent.ama.new") }==true)
            return emptyList()
        }
        val data = file.readFully()
        val cipher = Cipher.getInstance("AES/GCM/NoPadding")
        cipher.init(Cipher.DECRYPT_MODE,key(false),GCMParameterSpec(128,data,0,12))
        val rows = JSONArray(String(cipher.doFinal(data,12,data.size-12),Charsets.UTF_8))
        return List(rows.length()) {
            val item = rows.getJSONArray(it)
            Turn(item.getLong(0),item.getString(1),item.getString(2))
        }
    }
    fun write(turns: List<Turn>) {
        val data = JSONArray()
        for (turn in turns) data.put(JSONArray().put(turn.at).put(turn.question).put(turn.answer))
        val cipher = Cipher.getInstance("AES/GCM/NoPadding")
        cipher.init(Cipher.ENCRYPT_MODE,key(true))
        val body = cipher.doFinal(data.toString().toByteArray())
        check(cipher.iv.size == 12)
        val stream = file.startWrite()
        try {
            stream.write(cipher.iv)
            stream.write(body)
            file.finishWrite(stream)
        } catch (e: Exception) {
            file.failWrite(stream)
            throw e
        }
    }
    fun clear() {
        file.delete()
        check(read().isEmpty() && !file.baseFile.exists())
        KeyStore.getInstance("AndroidKeyStore").apply { load(null); deleteEntry(ALIAS) }
    }
}

class PocketActivity : Activity() {
    private lateinit var status: TextView
    private lateinit var sync: PocketSync
    private lateinit var connection: Button
    private lateinit var draftButton: Button
    private lateinit var review: Button
    private var reviewDialog:AlertDialog? = null
    private var linkedChat: Button? = null
    private var pilotEntry: Button? = null
    private var sharing = false
    private lateinit var sharedAgenda: TextView
    private var foreground = false
    private lateinit var history: LinearLayout
    private lateinit var scroll: ScrollView
    private lateinit var send: Button
    private lateinit var mode: Button
    private lateinit var erase: Button
    private lateinit var export: Button
    private var pendingExport: List<Turn>? = null
    private lateinit var input: EditText
    private val journal by lazy { Journal(noBackupFilesDir) }
    private var turns = emptyList<Turn>()
    private var privateMode = false
    private var unreadable = false
    private var job = 0L
    private var file: File? = null
    private val Int.dp get() = (this * resources.displayMetrics.density).toInt()

    override fun onCreate(state: Bundle?) {
        super.onCreate(state)
        // Restore only task chrome, never a private question, answer, or connection.
        privateMode = PocketPrivateRestore.restore(state?.let { saved -> { key -> saved.getBoolean(key,false) } })
        window.addFlags(WindowManager.LayoutParams.FLAG_SECURE)
        val body = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setBackgroundColor(BG)
            setOnApplyWindowInsetsListener { v, i ->
                val bars = i.getInsets(WindowInsets.Type.systemBars() or WindowInsets.Type.displayCutout() or WindowInsets.Type.ime())
                v.setPadding(bars.left+14.dp,bars.top+12.dp,bars.right+14.dp,bars.bottom+10.dp)
                i
            }
        }
        fun row() = LinearLayout(this).also { body.addView(it,LinearLayout.LayoutParams(-1,-2)) }
        val top = row()
        top.addView(label("AMADEUS",19f,GOLD),LinearLayout.LayoutParams(0,-2,1f))
        mode = Button(this).apply {
            text = "私密"
            setOnClickListener {
                cancel()
                sync.stop()
                privateMode = !privateMode
                input.text.clear()
                reload()
            }
            top.addView(this)
        }
        erase = Button(this).apply {
            text = "清空"
            setOnClickListener {
                AlertDialog.Builder(this@PocketActivity).setTitle("清空当前模式？")
                    .setMessage("删除本机当前模式的对话和输入草稿。无法撤销。")
                    .setNegativeButton("取消",null).setPositiveButton("删除") { _,_ ->
                        cancel()
                        try {
                            sync.stop()
                            if (!privateMode) journal.clear()
                            input.text.clear()
                            reload()
                        } catch (_: Exception) { status.text = "未能确认删除，请重试" }
                    }.show()
            }
            top.addView(this)
        }
        val actions = row()
        if (checkSelfPermission(android.Manifest.permission.INTERNET) == android.content.pm.PackageManager.PERMISSION_GRANTED) {
            linkedChat = Button(this).apply {
                text = "联机对话与朗读"
                setTextColor(GOLD)
                setOnClickListener {
                    if (!this@PocketActivity.foreground || privateMode || job != 0L || unreadable || pendingExport != null) return@setOnClickListener
                    sync.stop()
                    startActivity(Intent().setClassName(packageName, "org.amadeus.preview.LinkActivity"))
                }
                actions.addView(this, LinearLayout.LayoutParams(0,-2,1f))
            }
        }
        export = Button(this).apply {
            text = "导出手机对话"
            setOnClickListener { chooseExport() }
            actions.addView(this)
        }
        connection = Button(this).apply { text = "连接电脑记忆" }
        sharedAgenda = label("",13f,GOLD).apply {
            maxLines = 5
            movementMethod = android.text.method.ScrollingMovementMethod.getInstance()
            isVerticalScrollBarEnabled = true
        }
        review = Button(this).apply {
            visibility = View.GONE
            setOnClickListener { reviewRemoved() }
        }
        sync = PocketSync(this,{ if (foreground && !privateMode && !unreadable) turns else null }) { text, connected ->
            val changed = connected != sharing
            sharing = connected
            connection.text = if (connected) "断开电脑记忆" else "连接电脑记忆"
            sharedAgenda.text = text
            sharedAgenda.visibility = if (sync.available && text.isNotEmpty() && !privateMode) View.VISIBLE else View.GONE
            val count = sync.withdrawn.size
            review.visibility = if (connected && !privateMode && count>0) View.VISIBLE else View.GONE
            review.text = "核对撤回 ($count)"
            if (!connected || count==0) reviewDialog?.dismiss()
            if (changed) controls()
        }
        connection.setOnClickListener { sync.toggle() }
        draftButton = Button(this).apply {
            text = "改期草稿"
            setOnClickListener { sync.agendaDraft() }
        }
        if (sync.available) {
            row().apply { addView(connection); addView(draftButton) }
            body.addView(review)
            body.addView(sharedAgenda)
            sharedAgenda.visibility = View.GONE
        }
        if (PocketPilotEntry.BUILT) {
            pilotEntry = Button(this).apply {
                text = "私域试点（仅合成）"
                setOnClickListener {
                    PocketPilotEntry.open(this@PocketActivity, ::canOpenPilot) { sync.stop() }
                }
                row().addView(this)
            }
        }
        status = label("正在准备离线模型…",13f,0xffbac3cc.toInt())
        body.addView(status)
        history = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        scroll = ScrollView(this).apply { addView(history) }
        body.addView(scroll,LinearLayout.LayoutParams(-1,0,1f))
        val compose = row()
        input = EditText(this).apply {
            hint = "在手机上提问"
            maxLines = 4
            isSaveEnabled = false
            importantForAutofill = View.IMPORTANT_FOR_AUTOFILL_NO_EXCLUDE_DESCENDANTS
            imeOptions = android.view.inputmethod.EditorInfo.IME_FLAG_NO_PERSONALIZED_LEARNING
            compose.addView(this,LinearLayout.LayoutParams(0,-2,1f))
        }
        send = Button(this).apply {
            setOnClickListener { if (job == 0L) ask() else cancel() }
            compose.addView(this)
        }
        setContentView(body)
        reload()
        restoreExport(state)
        controls()
        Thread {
            val ready = try { Engine.prepare(noBackupFilesDir,applicationContext) }
                catch (_: LinkageError) { null } catch (_: Exception) { null }
            runOnUiThread {
                if (!isDestroyed) {
                    file = ready
                    controls()
                    if (ready == null) status.text = (if (privateMode) "私密 · " else "")+
                        "模型未就绪，请检查安装和可用空间后重新打开"
                }
            }
        }.start()
    }

    private fun label(value: String, size: Float, color: Int) = TextView(this).apply {
        text = value
        textSize = size
        setTextColor(color)
        setPadding(5.dp,7.dp,5.dp,7.dp)
        isSaveEnabled = false
    }

    private fun controls() {
        mode.text = if (privateMode) "返回普通" else "私密"
        send.text = if (job != 0L) "停止" else "发送"
        send.isEnabled = file != null && !unreadable
        input.isEnabled = job == 0L
        connection.isEnabled = !privateMode && !unreadable
        draftButton.isEnabled = !privateMode && !unreadable
        linkedChat?.isEnabled = !privateMode && !unreadable && job == 0L && pendingExport == null
        pilotEntry?.apply {
            visibility = if (privateMode) View.GONE else View.VISIBLE
            isEnabled = canOpenPilot()
        }
        export.isEnabled = canExport() && pendingExport == null
        status.text = when {
            privateMode -> PocketPrivateRestore.privateStatus(file != null,job != 0L)
            unreadable -> "记录无法读取，已阻止覆盖。可切换私密或清空"
            file == null -> "首次准备模型 · 约需 500 MB 可用空间"
            job != 0L -> "正在手机上思考…"
            sharing -> "本机回答 · 普通对话同步中，切到联机页会断开同步"
            else -> "离线 · 仅在手机加密保留最近 30 轮"
        }
    }

    private fun canOpenPilot() = foreground && !privateMode && !unreadable && job == 0L && pendingExport == null

    private fun reviewRemoved() {
        if (!foreground || privateMode || !sharing || unreadable) return
        if (job!=0L || pendingExport!=null) {
            status.text = "请先结束生成或导出"
            return
        }
        val matches = turns.filter { it in sync.withdrawn }
        if (matches.isEmpty()) return
        val choices = matches.map {
            android.text.format.DateFormat.format("MM-dd HH:mm",it.at).toString()+"  "+it.question.take(60)
        }
        reviewDialog = AlertDialog.Builder(this).setTitle("电脑已撤回 · 选择本机副本")
            .setItems(choices.toTypedArray()) { _,i ->
                val selected = matches[i]
                reviewDialog = AlertDialog.Builder(this).setTitle("删除这条手机对话？")
                    .setMessage("电脑已删除同时间、同问题的记录，回答可能不同。只删除本机这一轮，无法撤销。\\n\\n"+
                        selected.question+"\\n\\n"+selected.answer)
                    .setNegativeButton("保留",null)
                    .setPositiveButton("删除本机副本") { _,_ -> removeTurn(selected) }.show()
            }.setNegativeButton("取消",null).show()
    }

    private fun removeTurn(selected:Turn) {
        if (!foreground || privateMode || unreadable || !sharing || job!=0L || pendingExport!=null ||
            selected !in sync.withdrawn || selected !in turns) return
        val kept = turns - selected
        try {
            check(journal.read()==turns)
            if (kept.isEmpty()) journal.clear() else journal.write(kept)
            check(journal.read()==kept)
            turns = kept
            redraw()
            controls()
            review.visibility = View.GONE
            status.text = "已删除本机副本，正在重新核对"
            sync.refresh()
        } catch (_:Exception) {
            sync.stop()
            reload()
            status.text = "未能确认删除，请重新核对本机记录"
        }
    }

    private fun reload() {
        unreadable = false
        turns = try { PocketPrivateRestore.rows(privateMode) { journal.read() } }
            catch (_: Exception) { unreadable = true; emptyList() }
        redraw()
        controls()
    }

    private fun redraw() {
        history.removeAllViews()
        if (turns.isEmpty()) {
            history.addView(label("今天想聊点什么？",21f,INK))
            history.addView(label("Qwen2.5 0.5B 在本机运行。可以接着上一句聊，也可以起草文字。无法访问电脑记忆或执行操作。",15f,0xffbac3cc.toInt()))
        }
        for (t in turns) {
            val whenText = android.text.format.DateFormat.format("MM-dd HH:mm",t.at)
            history.addView(label("你  ·  $whenText\n"+t.question,16f,INK).apply { setBackgroundColor(CARD) })
            history.addView(label("Amadeus",13f,GOLD))
            history.addView(label(t.answer,17f,INK))
        }
        scroll.post { scroll.fullScroll(View.FOCUS_DOWN) }
    }

    // The document picker may outlive this Activity. Keep only positional
    // selection and a journal equality check in saved state, never turn text.
    private fun exportRows(rows: List<Turn>): JSONArray = JSONArray().apply {
        for (turn in rows) {
            put(JSONObject().put("at",turn.at).put("question",turn.question).put("answer",turn.answer))
        }
    }

    private fun journalFingerprint(): ByteArray = MessageDigest.getInstance("SHA-256")
        .digest(exportRows(turns).toString().toByteArray(Charsets.UTF_8))

    override fun onSaveInstanceState(state: Bundle) {
        super.onSaveInstanceState(state)
        PocketPrivateRestore.save(privateMode,state::putBoolean)
        val selected = pendingExport ?: return
        if (!canExport()) return
        val positions = selected.map { turns.indexOf(it) }
        if (positions.any { it < 0 } || positions.distinct().size != selected.size) return
        state.putIntArray("pocket_export_positions",positions.toIntArray())
        state.putByteArray("pocket_export_journal",journalFingerprint())
    }

    private fun restoreExport(state: Bundle?) {
        if (!canExport()) return
        val positions = state?.getIntArray("pocket_export_positions") ?: return
        val fingerprint = state.getByteArray("pocket_export_journal") ?: return
        if (positions.size in 1..30 && positions.distinct().size == positions.size &&
            positions.all { it in turns.indices } && fingerprint.contentEquals(journalFingerprint())) {
            pendingExport = positions.map { turns[it] }
        }
    }

    private fun canExport() = !privateMode && !unreadable && job == 0L && turns.isNotEmpty()

    private fun chooseExport() {
        if (!canExport() || pendingExport != null) return
        val rows = turns.takeLast(30)
        val labels = rows.map {
            val date = android.text.format.DateFormat.format("MM-dd HH:mm", it.at)
            "$date · " + it.question.replace("\n", " ").take(36)
        }.toTypedArray()
        val selected = BooleanArray(rows.size)
        AlertDialog.Builder(this).setTitle("选择导出的普通对话")
            .setMultiChoiceItems(labels, selected) { _, index, checked -> selected[index] = checked }
            .setNegativeButton("取消", null).setPositiveButton("下一步") { _, _ ->
                val picked = rows.filterIndexed { index, _ -> selected[index] }
                if (picked.isEmpty()) {
                    status.text = "未选择对话，不会创建文件"
                } else {
                    AlertDialog.Builder(this).setTitle("导出 ${picked.size} 轮？")
                        .setMessage("导出的 JSON 是明文，仅保存到手机本地目录。请用可信 USB 手动移动到电脑，导入后删除导出文件。私密对话不会导出。")
                        .setNegativeButton("取消", null).setPositiveButton("选择本地位置") { _, _ ->
                            if (canExport() && turns.takeLast(30) == rows) {
                                pendingExport = picked
                                controls()
                                try {
                                    startActivityForResult(Intent(Intent.ACTION_CREATE_DOCUMENT).apply {
                                        addCategory(Intent.CATEGORY_OPENABLE)
                                        type = "application/json"
                                        putExtra(Intent.EXTRA_LOCAL_ONLY, true)
                                        putExtra(Intent.EXTRA_TITLE, "Amadeus-Pocket-History.json")
                                    }, EXPORT_HISTORY)
                                } catch (_: Exception) {
                                    pendingExport = null
                                    controls()
                                    status.text = "无法打开本地保存窗口"
                                }
                            }
                        }.show()
                }
            }.show()
    }

    @Deprecated("Uses Activity's built-in result API without additional dependencies")
    override fun onActivityResult(requestCode: Int, resultCode: Int, data: Intent?) {
        super.onActivityResult(requestCode, resultCode, data)
        if (requestCode != EXPORT_HISTORY) return
        val picked = pendingExport
        pendingExport = null
        controls()
        if (resultCode != RESULT_OK) return
        val uri = data?.data
        // The picker hint alone is not sufficient: reject unknown providers and
        // non-primary external roots before writing any actual conversation.
        val local = uri?.scheme == "content" && when (uri.authority) {
            "com.android.externalstorage.documents" -> runCatching {
                android.provider.DocumentsContract.getDocumentId(uri).startsWith("primary:")
            }.getOrDefault(false)
            "com.android.providers.downloads.documents" -> true
            else -> false
        }
        if (picked == null || !canExport() || !local || uri == null || !turns.containsAll(picked)) {
            status.text = "未写入对话。若已创建空文件请删除，返回普通模式重新导出"
            return
        }
        try {
            val payload = JSONObject().put("format","amadeus-pocket-history-v1").put("turns",exportRows(picked))
            checkNotNull(contentResolver.openOutputStream(uri, "wt")).use {
                it.write(payload.toString().toByteArray(Charsets.UTF_8))
            }
            status.text = "已导出 ${picked.size} 轮普通对话 · 请通过可信 USB 转移并删除明文文件"
        } catch (_: Exception) {
            status.text = "导出失败。请删除可能不完整的文件后重试"
        }
    }

    private fun prompt(q: String): ByteArray {
        fun safe(s: String) = s.replace("<|","＜|")
        val context = StringBuilder()
        for (turn in turns.filterNot { it in sync.withdrawn }.takeLast(5).reversed()) {
            val pair = "<|im_start|>user\n"+safe(turn.question)+"<|im_end|>\n<|im_start|>assistant\n"+safe(turn.answer)+"<|im_end|>\n"
            if (pair.toByteArray().size + context.toString().toByteArray().size > 760) break
            context.insert(0,pair)
        }
        return ("<|im_start|>system\n你是Amadeus，手机离线助手。简短准确地用中文回答。没有联网或执行工具的能力，不编造经历。<|im_end|>\n"+
                context+"<|im_start|>user\n"+safe(q)+"<|im_end|>\n<|im_start|>assistant\n").toByteArray()
    }

    private fun ask() {
        val model = file ?: return
        val q = input.text.toString().trim()
        if (q.isEmpty() || unreadable) return
        if (q.toByteArray().size > 480) { status.text = "请将消息缩短至 480 字节以内"; return }
        val token = Engine.ids.incrementAndGet()
        val bytes = prompt(q)
        job = token
        controls()
        Thread {
            val answer = Engine.generate(token,model.path.toByteArray(),bytes)?.toString(Charsets.UTF_8)?.trim()
            runOnUiThread {
                if (job != token || isDestroyed || isFinishing) return@runOnUiThread
                job = 0
                controls()
                if (answer.isNullOrBlank()) {
                    status.text = "本次生成失败，草稿已保留"
                    return@runOnUiThread
                }
                val updated = (turns + Turn(System.currentTimeMillis(),q,answer)).takeLast(30)
                if (!privateMode) try { journal.write(updated) }
                    catch (_: Exception) { status.text = "保存失败，未追加本轮"; return@runOnUiThread }
                turns = updated
                if (!privateMode) sync.refresh()
                input.text.clear()
                redraw()
                controls()
            }
        }.start()
    }

    private fun cancel() {
        if (job == 0L) return
        Engine.cancel(job)
        job = 0
        controls()
    }

    override fun onResume() {
        super.onResume()
        foreground = true
        pilotEntry?.isEnabled = canOpenPilot()
    }

    override fun onDestroy() {
        sync.close()
        super.onDestroy()
    }

    override fun onPause() {
        foreground = false
        sync.stop()
        cancel()
        if (privateMode) {
            turns = emptyList()
            input.text.clear()
            redraw()
        }
        super.onPause()
    }
}
