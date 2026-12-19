package org.amadeus.preview

import android.app.Activity
import android.graphics.Canvas
import android.graphics.Paint
import android.media.AudioAttributes
import android.media.AudioFormat
import android.media.AudioTrack
import android.os.Bundle
import android.os.SystemClock
import android.view.Gravity
import android.view.View
import android.view.WindowInsets
import android.widget.Button
import android.widget.LinearLayout
import android.widget.TextView
import org.amadeus.motion.NativeMotion
import org.amadeus.motion.PlaybackGate
import java.nio.ByteBuffer
import java.nio.ByteOrder
import kotlin.math.min

private const val RATE = 44100
private const val SESSION = "preview"
private const val OWNER = "android"
private const val GOLD = 0xffffb36b.toInt()
private const val TEXT = 0xfff3eee8.toInt()
private const val DARK = 0xff101317.toInt()

open class MainActivity : Activity() {
    private var gate = PlaybackGate(SESSION)
    private var epoch = 1L
    private var sequence = 0L
    @Volatile private var active: AudioTrack? = null
    private var pcm = ShortArray(0)
    private var curve = FloatArray(0)
    private var deadline = 0L
    private lateinit var scene: Instrument
    protected lateinit var status: TextView
    private lateinit var caption: TextView
    protected lateinit var play: Button
    protected lateinit var stop: Button
    protected open val linked = false
    protected open fun chatControls(layout: LinearLayout) {}
    protected open fun stopped(drained: Boolean) {}
    protected open fun validAudio() = true
    protected fun pauseAudio() {
        try { active?.pause() } catch (_: IllegalStateException) { }
    }
    private val loaded get() = pcm.isNotEmpty() && curve.isNotEmpty()

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val layout = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setBackgroundColor(DARK)
            setOnApplyWindowInsetsListener { view, insets ->
                val bars = insets.getInsets(WindowInsets.Type.systemBars() or WindowInsets.Type.displayCutout() or WindowInsets.Type.ime())
                val pad = (resources.displayMetrics.density * 16).toInt()
                view.setPadding(bars.left + pad, bars.top + pad, bars.right + pad, bars.bottom + pad)
                insets
            }
        }
        fun label(value: String, size: Float, color: Int) = TextView(this).apply {
            text = value
            textSize = size
            setTextColor(color)
            gravity = Gravity.CENTER
            layout.addView(this, LinearLayout.LayoutParams(-1, -2))
        }
        label(if (linked) "AMADEUS   /   USB" else "AMADEUS   /   MOTION 01", 18f, GOLD)
        status = label("本地预览 · 准备中", 14f, TEXT)
        scene = Instrument(this)
        layout.addView(scene, LinearLayout.LayoutParams(-1,0,if (linked) 0.32f else 1f))
        caption = label("点击试听日语问候\n不会打开麦克风", 17f, TEXT)
        val bar = LinearLayout(this)
        layout.addView(bar, LinearLayout.LayoutParams(-1,-2))
        fun control(title: String, action: () -> Unit) = Button(this).apply {
            text = title
            isEnabled = false
            setOnClickListener { action() }
            bar.addView(this, LinearLayout.LayoutParams(0,-2,1f))
        }
        play = control("播放问候") { startClip() }
        stop = control("停止") { finishClip("已停止") }
        setContentView(layout)
        if (linked) {
            caption.visibility = View.GONE
            scene.enabledMotion = true
            chatControls(layout)
            return
        }
        gate.grant(SESSION, OWNER, 1)
        Thread {
            try {
                val bytes = assets.open("greeting.pcm").use { it.readBytes() }
                require(bytes.size in 2..RATE*20 && bytes.size%2 == 0)
                val data = ShortArray(bytes.size/2)
                ByteBuffer.wrap(bytes).order(ByteOrder.LITTLE_ENDIAN).asShortBuffer().get(data)
                val samples = FloatArray(data.size) { data[it] / 32768f }
                val envelope = requireNotNull(NativeMotion.envelope(samples,RATE))
                runOnUiThread {
                    if (!isDestroyed && !isFinishing) {
                        pcm = data
                        curve = envelope
                        play.isEnabled = true
                        status.text = "离线 · 固定声 F1"
                        scene.enabledMotion = true
                    }
                }
            } catch (_: LinkageError) {
                unavailable("原生组件不可用")
            } catch (_: Exception) {
                unavailable("缺少有效的本地试听样本")
            }
        }.start()
    }

    private fun unavailable(message: String) = runOnUiThread {
        if (!isDestroyed && !isFinishing) {
            status.text = message
            caption.text = "未启动音频输出"
        }
    }

    protected fun startRemote(data: ShortArray, envelope: FloatArray, generation: Long) {
        gate = PlaybackGate(SESSION)
        epoch = generation
        check(gate.grant(SESSION, OWNER, epoch))
        pcm = data
        curve = envelope
        startClip()
        if (active == null) finishClip("未能开始播放")
    }

    private fun startClip() {
        if (!loaded || active != null || !hasWindowFocus()) return
        val duration = (pcm.size*1000L + RATE-1)/RATE
        sequence++
        if (!gate.begin(SESSION,OWNER,epoch,sequence.toString(),curve,duration)) {
            status.text = "播放参数不匹配"
            return
        }
        try {
            val track = AudioTrack.Builder()
                .setAudioAttributes(AudioAttributes.Builder()
                    .setUsage(AudioAttributes.USAGE_MEDIA)
                    .setContentType(AudioAttributes.CONTENT_TYPE_SPEECH).build())
                .setAudioFormat(AudioFormat.Builder().setSampleRate(RATE)
                    .setEncoding(AudioFormat.ENCODING_PCM_16BIT)
                    .setChannelMask(AudioFormat.CHANNEL_OUT_MONO).build())
                .setTransferMode(AudioTrack.MODE_STATIC)
                .setBufferSizeInBytes(pcm.size*2)
                .build()
            active = track
            check(track.write(pcm,0,pcm.size) == pcm.size)
            check(validAudio())
            track.play()
            deadline = SystemClock.elapsedRealtime()+duration+2000
            play.isEnabled = false
            stop.isEnabled = true
            status.text = "播放中 · 本机音频"
            caption.text = "こんにちは。今日は何を調べますか。\n你好。今天想研究什么？"
        } catch (_: RuntimeException) {
            finishClip("音频设备不可用")
        }
    }

    protected fun finishClip(message: String, drained: Boolean = false) {
        gate.stop()
        val track = active
        active = null
        scene.pose[NativeMotion.MOUTH] = 0f
        scene.invalidate()
        if (track != null) {
            try { track.pause() } catch (_: IllegalStateException) { }
            track.release()
        }
        play.isEnabled = loaded
        stop.isEnabled = false
        status.text = message
        if (linked) {
            pcm = ShortArray(0)
            curve = FloatArray(0)
            stopped(drained && track != null && validAudio())
        }
    }

    override fun onResume() {
        super.onResume()
        scene.running = true
        scene.postInvalidateOnAnimation()
    }

    override fun onPause() {
        scene.running = false
        if (active != null) finishClip("已停止 · 返回后请手动播放")
        super.onPause()
    }

    private fun updatePlayback() {
        val track = active ?: return
        val pos = track.playbackHeadPosition
        when {
            SystemClock.elapsedRealtime() > deadline -> finishClip("播放进度超时")
            !validAudio() -> finishClip("连接失效，已停播")
            pos >= pcm.size -> finishClip("播放结束", drained = true)
            !gate.progress(SESSION,OWNER,epoch,sequence.toString(),pos*1000L/RATE) -> finishClip("播放进度异常")
        }
    }

    private inner class Instrument(owner: Activity) : View(owner) {
        private val brush = Paint(Paint.ANTI_ALIAS_FLAG)
        private val start = SystemClock.elapsedRealtime()
        private val mood = floatArrayOf(.45f,.2f,0f,.35f,0f)
        val pose = FloatArray(10).apply { this[NativeMotion.LIDS] = .9f }
        var running = false
        var enabledMotion = false
            set(value) { field = value; invalidate() }

        private fun Canvas.oval(x: Float,y: Float,w: Float,h: Float,color: Int) {
            brush.color = color
            drawOval(x-w,y-h,x+w,y+h,brush)
        }

        override fun onDraw(canvas: Canvas) {
            if (running && enabledMotion) {
                updatePlayback()
                gate.render(23,SystemClock.elapsedRealtime()-start,NativeMotion.IDLE,mood,pose)
                postInvalidateOnAnimation()
            }
            val zoom = min(width,height)/270f
            canvas.save()
            canvas.translate(width/2f,height/2f)
            canvas.scale(zoom,zoom)
            canvas.oval(0f,0f,112f,112f,0xff293847.toInt())
            canvas.oval(0f,0f,110f,110f,0xff151b22.toInt())
            canvas.oval(0f,88f,38f,5f,DARK)
            canvas.oval(68f*pose[8],53f,43f,33f,0xffd7d7cc.toInt())
            canvas.oval(68f*pose[8],66f,12f,10f,0xff293847.toInt())
            canvas.oval(68f*pose[8],66f,7f,5f,GOLD)
            canvas.translate(pose[6]*55f,pose[7]*50f-10f-pose[9]*5f)
            canvas.oval(0f,0f,80f,22f,GOLD)
            canvas.oval(0f,0f,70f,56f,0xffeee7d9.toInt())
            canvas.translate(pose[6]*24f,pose[7]*12f)
            canvas.oval(0f,2f,58f,39f,0xff10202c.toInt())
            for (side in -1..1 step 2) {
                val x = side*24f+pose[4]*15
                val y = -4f+pose[5]*13
                canvas.oval(x,y,5f,1f+pose[2]*9f,0xff8de6dc.toInt())
                brush.strokeWidth = 2f
                canvas.drawLine(x-7,y-16-side*pose[3]*4,x+7,y-16+side*pose[3]*4,brush)
            }
            canvas.oval(0f,17f,7f+3f*pose[1],1f+pose[0]*10f,GOLD)
            canvas.restore()
        }
    }
}
