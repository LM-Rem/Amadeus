package org.amadeus.preview

import android.app.AlertDialog
import android.os.Handler
import android.os.Looper
import android.os.SystemClock
import android.text.InputType
import android.view.View.IMPORTANT_FOR_AUTOFILL_NO_EXCLUDE_DESCENDANTS
import android.view.WindowManager
import android.widget.Button
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import org.amadeus.motion.NativeMotion
import org.json.JSONArray
import java.nio.ByteBuffer
import java.nio.ByteOrder
import java.util.UUID
import java.util.concurrent.Executors
import java.util.concurrent.TimeUnit

class LinkActivity : MainActivity() {
    override val linked = true
    private val ui = Handler(Looper.getMainLooper())
    private val watchdog = Executors.newSingleThreadScheduledExecutor()
    private lateinit var transcript: TextView
    private lateinit var scroll: ScrollView
    private lateinit var code: EditText
    private lateinit var draft: EditText
    private lateinit var send: Button
    private lateinit var connect: Button
    private lateinit var resume: Button
    private lateinit var dates: Button
    private var choice: AlertDialog? = null
    private var fetchingDates = false
    private var sentence = 0
    private var client: UsbClient? = null
    private var version = 0L
    private var pending = ""
    private var sending = false
    private var attempt = 0
    private var loading = false
    private var notice = ""
    @Volatile private var epoch = 0L
    @Volatile private var watch = LeaseWatch()
    private fun now() = SystemClock.elapsedRealtime()

    override fun chatControls(layout: LinearLayout) {
        window.addFlags(WindowManager.LayoutParams.FLAG_SECURE)
        status.text = "仅限可信 USB · 电脑保存普通对话"
        play.text = "朗读最新首句"
        play.setOnClickListener { speak() }
        stop.setOnClickListener { finishClip("已停止") }

        fun row() = LinearLayout(this).also { layout.addView(it, LinearLayout.LayoutParams(-1,-2)) }
        val actions = row()
        if (packageName == "org.amadeus.pocket") {
            actions.addView(Button(this).apply {
                text = "返回手机对话"
                setOnClickListener { disconnect("已停止共享"); finish() }
            }, LinearLayout.LayoutParams(0,-2,1f))
        }
        dates = Button(this).apply {
            text = "核对日期"
            isEnabled = false
            setOnClickListener { chooseDate() }
            actions.addView(this, LinearLayout.LayoutParams(0,-2,1f))
        }
        val pairing = row()
        code = EditText(this).apply {
            hint = "电脑端 16 位连接码"
            isSingleLine = true
            inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_PASSWORD
            isSaveEnabled = false
            importantForAutofill = IMPORTANT_FOR_AUTOFILL_NO_EXCLUDE_DESCENDANTS
            pairing.addView(this, LinearLayout.LayoutParams(0,-2,1f))
        }
        connect = Button(this).apply {
            text = "连接"
            setOnClickListener {
                if (client != null) {
                    disconnect("已断开")
                } else {
                    val token = code.text.toString().trim().lowercase()
                    if (!token.matches(Regex("[0-9a-f]{16}"))) {
                        status.text = "请核对连接码"
                        return@setOnClickListener
                    }
                    code.text.clear()
                    code.isEnabled = false
                    text = "断开"
                    watch = LeaseWatch()
                    val peer = UsbClient(token,38194)
                    client = peer
                    status.text = "正在同步…"
                    poll(peer)
                }
            }
            pairing.addView(this)
        }
        resume = Button(this).apply {
            text = "接续朗读"
            isEnabled = false
            setOnClickListener { resumeReading() }
            pairing.addView(this)
        }
        transcript = TextView(this).apply {
            textSize = 16f
            setTextColor(0xfff3eee8.toInt())
            isSaveEnabled = false
        }
        scroll = ScrollView(this).apply { addView(transcript) }
        layout.addView(scroll, LinearLayout.LayoutParams(-1,0,1f))
        val compose = row()
        draft = EditText(this).apply {
            hint = "输入消息 · 离线仅保留草稿"
            maxLines = 3
            isSaveEnabled = false
            importantForAutofill = IMPORTANT_FOR_AUTOFILL_NO_EXCLUDE_DESCENDANTS
            compose.addView(this, LinearLayout.LayoutParams(0,-2,1f))
        }
        send = Button(this).apply {
            text = "发送"
            isEnabled = false
            setOnClickListener { submit() }
            compose.addView(this)
        }
        watchdog.scheduleWithFixedDelay({
            val active = epoch
            if (active != 0L && !watch.valid(active, now())) {
                pauseAudio()
                ui.post { if (epoch == active) finishClip("续约超时，已停播") }
            }
        }, 50, 50, TimeUnit.MILLISECONDS)
    }

    private fun controls() {
        val online = client != null && version > 0
        send.isEnabled = online && !sending && pending.isEmpty()
        draft.isEnabled = !sending && pending.isEmpty()
        play.isEnabled = send.isEnabled && !loading && epoch == 0L
        resume.isEnabled = play.isEnabled
        dates.isEnabled = play.isEnabled && !fetchingDates
        stop.isEnabled = loading || epoch != 0L
    }

    private fun disconnect(reason: String) {
        choice?.dismiss()
        choice = null
        fetchingDates = false
        finishClip(reason)
        client = null
        code.isEnabled = true
        code.text.clear()
        connect.text = "连接"
        version = 0
        transcript.text = ""
        notice = ""
        sending = false
        controls()
    }

    private fun poll(peer: UsbClient) {
        if (client !== peer) return
        val after = version
        val key = pending
        Thread {
            try {
                val result = if (key.isEmpty()) null else peer.call("result",0,key,"")
                val update = peer.call("sync",after,"","")
                ui.post {
                    if (client !== peer) return@post
                    if (update.status !in listOf("same","snapshot")) {
                        disconnect(if (update.status == "locked") "电脑已暂停共享" else "请核对连接码")
                        return@post
                    }
                    if (update.status == "snapshot" && update.version > version) {
                        choice?.dismiss()
                        choice = null
                        if (epoch != 0L || loading) finishClip("记录已更新")
                        version = update.version
                        transcript.text = update.text.ifBlank { "已连接，开始聊天吧。" }
                        scroll.post { scroll.fullScroll(android.view.View.FOCUS_DOWN) }
                    }
                    if (result != null && pending == key && result.status != "pending") {
                        notice = when (result.status) {
                            "done", "readonly" -> { draft.text.clear(); "" }
                            "unknown" -> "未确认发送结果，请先核对记录"
                            else -> "消息未完成，请核对后再发送"
                        }
                        pending = ""
                    }
                    if (epoch == 0L && !loading) {
                        status.text = when {
                            pending.isNotEmpty() || sending -> "正在等待电脑回复…"
                            notice.isNotEmpty() -> notice
                            else -> "已同步 · 电脑保存普通对话"
                        }
                    }
                    controls()
                    ui.postDelayed({ poll(peer) }, 1000)
                }
            } catch (_: Exception) {
                ui.post { if (client === peer) disconnect("连接中断 · 重连后核对记录") }
            }
        }.start()
    }

    private fun chooseDate() {
        val peer = client ?: return
        val base = version
        if (draft.text.isNotEmpty()) {
            notice = "请先处理输入框里的草稿"
            status.text = notice
            return
        }
        fetchingDates = true
        controls()
        Thread {
            val plans = runCatching {
                val response = peer.call("agenda",base,"","")
                check(response.status == "agenda" && response.version == base)
                val items = JSONArray(response.text)
                check(items.length() <= 20)
                (0 until items.length()).map {
                    val row = items.getJSONObject(it)
                    val key = row.getString("key")
                    val due = java.time.LocalDate.parse(row.getString("due"))
                    check(key.matches(Regex("[\\p{L}\\p{N}_-]{1,32}")))
                    key to "$due  $key"
                }
            }.getOrNull()
            ui.post {
                if (client !== peer) return@post
                fetchingDates = false
                controls()
                if (version != base || !dates.isEnabled || draft.text.isNotEmpty()) return@post
                if (plans.isNullOrEmpty()) {
                    notice = if (plans == null) "无法核对，请刷新电脑连接" else "暂无可核对的近期安排"
                    status.text = notice
                    return@post
                }
                choice = AlertDialog.Builder(this).setTitle("选择要核对的电脑安排")
                    .setItems(plans.map { it.second }.toTypedArray()) { _, index ->
                        if (client !== peer || version != base) return@setItems
                        val topic = plans[index].first
                        val questions = arrayOf(
                            "${topic}原定哪天，现在呢？",
                            "${topic}改了几次？",
                            "${topic}改了几次，分别为什么？"
                        )
                        var selected = 0
                        choice = AlertDialog.Builder(this).setTitle("核对日程 · 发送后保存在电脑普通对话")
                            .setSingleChoiceItems(questions, selected) { _, position -> selected = position }
                            .setNegativeButton("取消",null)
                            .setPositiveButton("发送问题") { _, _ ->
                                if (client === peer && version == base && draft.text.isEmpty() && dates.isEnabled)
                                    submit(questions[selected])
                            }.create().secureShow()
                    }.setNegativeButton("取消",null).create().secureShow()
            }
        }.start()
    }

    private fun AlertDialog.secureShow() = apply {
        window?.addFlags(WindowManager.LayoutParams.FLAG_SECURE)
        show()
    }

    private fun submit(question: String? = null) {
        val peer = client ?: return
        val text = question ?: draft.text.toString().trim()
        if (!send.isEnabled || text.isEmpty()) return
        if (text.toByteArray().size > 12000) {
            status.text = "消息过长"
            return
        }
        finishClip("正在发送…")
        sending = true
        notice = ""
        controls()
        val base = version
        val key = UUID.randomUUID().toString().replace("-", "")
        Thread {
            val state = try { peer.call("send",base,key,text).status } catch (_: Exception) { "unknown" }
            ui.post {
                if (client !== peer) return@post
                sending = false
                if (state in listOf("pending","done","readonly","unknown")) {
                    pending = key
                } else {
                    notice = "会话已变化或忙碌，核对后请重新发送"
                    status.text = notice
                }
                controls()
            }
        }.start()
    }

    private fun resumeReading() {
        val peer = client ?: return
        val base = version
        val job = ++attempt
        loading = true
        notice = ""
        controls()
        status.text = "等待电脑停止朗读…"
        Thread {
            val sent = now()
            val lease = try { peer.call("take_next",base,"","") } catch (_: Exception) { null }
            ui.post {
                val number = lease?.text?.toIntOrNull()
                if (job != attempt || client !== peer || version != base) {
                    if (lease?.status == "ok") release(peer,lease.version)
                    return@post
                }
                if (lease?.status != "ok" || number == null || number !in 1..8 ||
                    !watch.grant(lease.version,sent,now())) {
                    if (lease?.status == "ok") release(peer,lease.version)
                    notice = when (lease?.status) {
                        "finished" -> "本轮已全部播完"
                        "busy" -> "暂时无法接管，请稍后再试"
                        else -> "暂无可接续的普通双语回复"
                    }
                    finishClip(notice)
                    return@post
                }
                epoch = lease.version
                beat(peer,job,lease.version)
                nextAudio(peer,job,lease.version,number)
            }
        }.start()
    }

    private fun nextAudio(peer: UsbClient, job: Int, generation: Long, number: Int) {
        sentence = number
        loading = true
        controls()
        status.text = "正在准备第 ${number} 句…"
        Thread {
            try {
                val answer = peer.call("next_audio",generation,number.toString(),"")
                check(answer.status == "audio" && answer.version == generation && answer.audio.isNotEmpty())
                val data = ShortArray(answer.audio.size/2)
                ByteBuffer.wrap(answer.audio).order(ByteOrder.LITTLE_ENDIAN).asShortBuffer().get(data)
                val curve = requireNotNull(NativeMotion.envelope(FloatArray(data.size) { data[it]/32768f },44100))
                ui.post {
                    if (job != attempt || client !== peer || epoch != generation) return@post
                    if (!validAudio()) return@post finishClip("播放权已失效")
                    loading = false
                    startRemote(data,curve,generation)
                    if (epoch == generation) status.text = "接续朗读 · 第 ${number} 句"
                }
            } catch (_: Exception) {
                ui.post { if (job == attempt) finishClip("语音不可用，未确认本句") }
            }
        }.start()
    }

    private fun confirmSentence(peer: UsbClient, job: Int, generation: Long, number: Int) {
        loading = true
        controls()
        status.text = "核对播放进度…"
        Thread {
            val result = try { peer.call("drain",generation,number.toString(),"") } catch (_: Exception) { null }
            ui.post {
                if (job != attempt || client !== peer || epoch != generation) return@post
                when {
                    result == null || result.version != generation || !validAudio() ->
                        finishClip("进度待核对，接续时可能重读")
                    result.status == "finished" -> {
                        notice = "本轮已全部播完"
                        finishClip(notice)
                    }
                    result.status == "next" && number < 8 && result.text == (number+1).toString() ->
                        nextAudio(peer,job,generation,number+1)
                    else -> finishClip("播放进度已失效")
                }
            }
        }.start()
    }

    private fun speak() {
        notice = ""
        val peer = client ?: return
        val base = version
        val job = ++attempt
        loading = true
        controls()
        status.text = "电脑正在准备日语语音…"
        Thread {
            try {
                val answer = peer.call("audio",base,"","")
                check(answer.status == "audio" && answer.version == base && answer.audio.isNotEmpty())
                val data = ShortArray(answer.audio.size/2)
                ByteBuffer.wrap(answer.audio).order(ByteOrder.LITTLE_ENDIAN).asShortBuffer().get(data)
                val curve = requireNotNull(NativeMotion.envelope(FloatArray(data.size) { data[it]/32768f },44100))
                ui.post {
                    if (job == attempt && client === peer && base == version) take(peer,base,job,data,curve)
                }
            } catch (_: Exception) {
                ui.post { if (job == attempt) finishClip("无可用语音，请检查电脑固定声") }
            }
        }.start()
    }

    private fun take(peer: UsbClient, base: Long, job: Int, data: ShortArray, curve: FloatArray) {
        Thread {
            val sent = now()
            val lease = try { peer.call("take",base,"","") } catch (_: Exception) { null }
            ui.post {
                if (job != attempt || client !== peer || version != base) {
                    if (lease?.status == "ok") release(peer,lease.version)
                    return@post
                }
                if (lease == null || lease.status != "ok" || !watch.grant(lease.version,sent,now())) {
                    finishClip("未能接管音频，请重试")
                    return@post
                }
                loading = false
                epoch = lease.version
                startRemote(data,curve,epoch)
                beat(peer,job,lease.version)
            }
        }.start()
    }

    private fun beat(peer: UsbClient, job: Int, generation: Long) {
        ui.postDelayed({
            if (job != attempt || epoch != generation) return@postDelayed
            Thread {
                val sent = now()
                val ok = try { peer.call("beat",generation,"","").status == "ok" } catch (_: Exception) { false }
                ui.post {
                    if (job != attempt || epoch != generation) return@post
                    if (ok && watch.renew(generation,sent,now())) beat(peer,job,generation)
                    else finishClip("失去播放权限，已停播")
                }
            }.start()
        }, 500)
    }

    override fun validAudio() = watch.valid(epoch,now())

    private fun release(peer: UsbClient, generation: Long) {
        Thread { try { peer.call("release",generation,"","") } catch (_: Exception) { } }.start()
    }

    override fun stopped(drained: Boolean) {
        val peer = client
        if (drained && peer != null && sentence > 0 && epoch != 0L) {
            confirmSentence(peer,attempt,epoch,sentence)
            return
        }
        sentence = 0
        ++attempt
        val old = epoch
        epoch = 0
        watch.stop()
        loading = false
        if (old != 0L) client?.let { release(it,old) }
        controls()
    }

    override fun onPause() {
        disconnect("已停止共享，回来后请重新连接")
        super.onPause()
    }

    override fun onDestroy() {
        watchdog.shutdownNow()
        super.onDestroy()
    }
}
