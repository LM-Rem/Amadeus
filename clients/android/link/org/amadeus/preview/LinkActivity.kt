package org.amadeus.preview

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
        stop.isEnabled = loading || epoch != 0L
    }

    private fun disconnect(reason: String) {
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

    private fun submit() {
        val peer = client ?: return
        val text = draft.text.toString().trim()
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

    private fun speak() {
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

    override fun stopped() {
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
