package org.amadeus.pocket

import android.Manifest
import android.app.Activity
import android.app.AlertDialog
import android.content.pm.PackageManager
import android.os.Handler
import android.os.Looper
import android.widget.EditText
import org.json.JSONObject
import java.io.DataInputStream
import java.io.DataOutputStream
import java.net.InetSocketAddress
import java.net.Socket
import java.util.UUID
import java.util.concurrent.Executors

internal class PocketSync(private val app: Activity, private val rows: () -> List<Turn>?,
                          private val render: (String, Boolean) -> Unit) {
    val available = app.checkSelfPermission(Manifest.permission.INTERNET) == PackageManager.PERMISSION_GRANTED
    private val ui = Handler(Looper.getMainLooper())
    private val worker = Executors.newSingleThreadExecutor()
    private val lock = Any()
    @Volatile private var generation = 0L
    private var socket: Socket? = null
    private var code: String? = null
    private var running = false
    private var revision = 0L
    private var agendaText = ""
    private val acknowledged = mutableSetOf<Turn>()
    private val tick = Runnable { refresh() }


    private var agendaItems = emptyList<AgendaItem>()
    private var draftDialog: AlertDialog? = null
    private val drafts by lazy { AgendaDraftStore(app.noBackupFilesDir) }

    private fun alert(title:String,message:String) {
        if (rows()==null) return
        draftDialog=AlertDialog.Builder(app).setTitle(title).setMessage(message)
            .setPositiveButton("知道了",null).show()
    }

    fun agendaDraft() {
        if (!available || rows()==null) return
        val draft=try { drafts.read() } catch (_:Exception) {
            draftDialog=AlertDialog.Builder(app).setTitle("无法读取改期草稿")
                .setNegativeButton("取消",null).setPositiveButton("删除草稿") {_,_-> if(rows()!=null) runCatching { drafts.clear() } }.show()
            return
        }
        if (draft==null) {
            val choices=agendaItems.filter { it.marker!=null }
            if (choices.isEmpty()) return alert("改期草稿","先连接电脑，选一项当前安排留作离线草稿。")
            draftDialog=AlertDialog.Builder(app).setTitle("选一项安排留作草稿")
                .setItems(choices.map { "${it.key} · ${it.original}" }.toTypedArray()) {_,i->
                    if (rows()!=null && choices[i] in agendaItems) editDraft(AgendaDraft.new(choices[i]))
                }.setNegativeButton("取消",null).show()
        } else {
            val items=mutableListOf<Pair<String,()->Unit>>()
            if (!draft.sent) items.add("修改草稿日期" to { editDraft(draft) })
            if (!draft.blocked && draft.due!=draft.source.original && code!=null && revision>0) {
                items.add("核对并提交" to { confirmDraft(draft) })
            }
            items.add("删除草稿" to {
                draftDialog=AlertDialog.Builder(app).setTitle("删除本机改期草稿？")
                    .setNegativeButton("取消",null).setPositiveButton("删除") {_,_->
                        if(rows()!=null) runCatching { drafts.clear() }.onFailure { alert("错误","无法删除草稿。") }
                    }.show()
            })
            draftDialog=AlertDialog.Builder(app).setTitle("改期草稿 · ${draft.source.key}\n${draft.source.original} → ${draft.due}"+
                    if (draft.blocked) "\n电脑未采纳，请核对原安排。" else "")
                .setNegativeButton("关闭",null)
                .setItems(items.map { it.first }.toTypedArray()) {_,index->if(rows()!=null) items[index].second()}.show()
        }
    }

    private fun editDraft(draft:AgendaDraft) {
        if(rows()==null || draft.sent) return
        val input=EditText(app).apply {
            hint="YYYY-MM-DD"
            setText(draft.due)
            isSaveEnabled=false
        }
        draftDialog=AlertDialog.Builder(app).setTitle("设置草稿日期").setView(input)
            .setNegativeButton("取消",null).setPositiveButton("保存草稿") {_,_->
                if(rows()!=null) {
                    val due=AgendaDraft.date(input.text.toString().trim())
                    if(due==null) alert("日期无效","请输入有效的 YYYY-MM-DD 日期。")
                    else if(runCatching { drafts.save(draft.copy(due=due)) }.isSuccess)
                        alert("草稿已加密保存","只留在本机，重连后仍需确认才能提交。")
                    else alert("无法保存","本机加密保存失败。")
                }
            }.show()
    }

    private fun confirmDraft(draft:AgendaDraft) {
        val token=code ?: return
        if(rows()==null || draft.blocked) return
        draftDialog=AlertDialog.Builder(app).setTitle("确认更改电脑安排？")
            .setMessage("${draft.source.key}：${draft.source.original} → ${draft.due}\n电脑会核对原修订。")
            .setNegativeButton("取消",null).setPositiveButton("确认提交") {_,_->
                val stamp=generation
                if(code!=token || rows()==null) return@setPositiveButton
                if(!runCatching { drafts.save(draft.copy(sent=true)) }.isSuccess)
                    return@setPositiveButton alert("无法提交","本机未能记录提交状态。")
                worker.execute {
                    val result=runCatching {
                        var status=call(stamp,token,"pocket_plan",draft.id,draft.payload().toString()).first
                        repeat(10) {
                            if(status=="pending") {
                                Thread.sleep(200)
                                status=call(stamp,token,"pocket_result",draft.id,"").first
                            }
                        }
                        status
                    }.getOrDefault("failed")
                    ui.post {
                        if(generation!=stamp || rows()==null) return@post
                        val replacement=runCatching { drafts.read() }.getOrNull()
                        if(replacement?.id!=draft.id) return@post
                        when(result) {
                            "applied","duplicate" -> {
                                if(runCatching { drafts.clear() }.isSuccess) alert("电脑已确认","已清除本机草稿。")
                                else alert("电脑已确认","未能清除本机草稿，请手动删除。")
                                refresh()
                            }
                            "conflict","removed","invalid" -> {
                                runCatching { drafts.save(draft.copy(sent=true,blocked=true)) }
                                alert("电脑未采纳改期","不会自动重试。请核对原安排，或手动删除草稿。")
                            }
                            else -> alert("尚未确认改期","草稿保留。可重新连接后手动核对并提交同一草稿。")
                        }
                    }
                }
            }.show()
    }

    fun toggle() {
        if (!available || rows() == null) return
        if (code != null) { stop(); return }
        val input = EditText(app).apply {
            hint = "16 位连接码"
            isSaveEnabled = false
            importantForAutofill = android.view.View.IMPORTANT_FOR_AUTOFILL_NO_EXCLUDE_DESCENDANTS
            inputType = android.text.InputType.TYPE_CLASS_TEXT or android.text.InputType.TYPE_TEXT_VARIATION_PASSWORD
        }
        AlertDialog.Builder(app).setTitle("连接电脑记忆").setView(input)
            .setMessage("用可信 USB。配对后自动把手机最近的普通完成对话同步到电脑，并查看电脑近期安排；私密不会同步。")
            .setNegativeButton("取消",null).setPositiveButton("连接") { _,_ ->
                val id = input.text.toString().trim().lowercase()
                input.text.clear()
                if (rows() != null && id.matches(Regex("[a-f0-9]{16}"))) {
                    code = id
                    render("正在连接电脑记忆…",true)
                    refresh()
                } else render("请检查 Pocket 连接码。",false)
            }.show()
    }

    fun stop(message: String = "") {
        code = null
        draftDialog?.dismiss()
        draftDialog = null
        agendaItems = emptyList()
        acknowledged.clear()
        revision = 0L
        agendaText = ""
        ui.removeCallbacks(tick)
        synchronized(lock) {
            generation++
            runCatching { socket?.close() }
            socket = null
        }
        render(message,false)
    }

    fun close() { stop(); worker.shutdownNow() }

    fun refresh() {
        val token = code ?: return
        val current = rows() ?: return stop()
        if (running) return
        val stamp = generation
        val batch = current.filterNot { it in acknowledged }.take(30)
        val previous = revision
        val sameAgenda = agendaText
        val sameItems = agendaItems
        running = true
        worker.execute {
            val done = mutableListOf<Turn>()
            var projection = sameAgenda
            var newRevision = previous
            var items = sameItems
            var busyView = false
            var skipped = 0
            val failure = runCatching {
                val (state,version,body) = call(stamp,token,"pocket_view","","",previous)
                if (state == "busy") {
                    busyView = true
                    return@runCatching
                }
                check(state == "pocket_state" || (state == "same" && previous > 0 && previous == version)) { state }
                if (state == "pocket_state") {
                newRevision = version
                val agenda = JSONObject(body).getJSONArray("agenda")
                check(agenda.length() <= 20)
                items = (0 until agenda.length()).map {
                    val row = agenda.getJSONObject(it)
                    val due = row.getString("due")
                    val key = row.getString("key")
                    val source = row.getLong("revision")
                    check(AgendaDraft.date(due)!=null && key.length in 1..80 && source>0)
                    val marker=row.optString("source").takeIf { it.matches(Regex("[0-9a-f]{64}")) }
                    AgendaItem(key,source,due,marker)
                }
                projection = items.joinToString("\n") { "${it.original}  ${it.key}" }
                }
                for (turn in batch) {
                    val id = UUID.randomUUID().toString().replace("-","")
                    val json = JSONObject().put("at",turn.at).put("question",turn.question).put("answer",turn.answer)
                    var result = call(stamp,token,"pocket_put",id,json.toString()).first
                    if (result == "busy") break
                    repeat(12) {
                        if (result == "pending") {
                            Thread.sleep(200)
                            result = call(stamp,token,"pocket_result",id,"").first
                        }
                    }
                    if (result == "pending" || result == "busy") break
                    check(result in setOf("new","duplicate","conflict","removed")) { result }
                    if (result == "conflict" || result == "removed") skipped++
                    done.add(turn)
                }
            }.exceptionOrNull()
            ui.post {
                running = false
                if (generation != stamp) {
                    if (code != null) refresh()
                    return@post
                }
                if (failure != null) {
                    stop(when (failure.message) {
                        "backup" -> "电脑需先启用同机备份。"
                        "failed" -> "电脑未能写入，已暂停同步。请检查电脑并重新配对。"
                        "locked" -> "电脑暂不可同步，请在普通模式重新配对。"
                        else -> "电脑记忆已断开，请重新连接。"
                    })
                } else if (busyView) {
                    revision = 0L
                    agendaText = ""
                    agendaItems = emptyList()
                    render("电脑暂忙，正在重新核对…",true)
                    ui.postDelayed(tick,1800)
                } else {
                    revision = newRevision
                    agendaText = projection
                    agendaItems = items
                    acknowledged.retainAll(rows().orEmpty().toSet())
                    acknowledged.addAll(done)
                    render("电脑近期安排 · 北京时间\n"+projection.ifEmpty { "暂无" }+if (skipped > 0) "\n已跳过 $skipped 条冲突或曾删除记录。" else "",true)
                    ui.removeCallbacks(tick)
                    ui.postDelayed(tick,1800)
                }
            }
        }
    }

    private fun call(stamp: Long, code: String, op: String, key: String, text: String, version: Long = 0): Triple<String,Long,String> {
        val request = "$code\t$op\t$version\t$key\t$text".toByteArray(Charsets.UTF_8)
        check(request.size <= 12500)
        return Socket().use { channel ->
            synchronized(lock) {
                check(generation == stamp)
                socket = channel
            }
            try {
                channel.connect(InetSocketAddress("127.0.0.1",38194),900)
                channel.soTimeout = 1800
                val output = DataOutputStream(channel.getOutputStream())
                output.writeInt(request.size); output.write(request); output.flush()
                val input = DataInputStream(channel.getInputStream())
                val size = input.readInt()
                check(size in 1..16000)
                val bytes = ByteArray(size)
                input.readFully(bytes)
                check(input.readInt() == 0)
                val fields = bytes.toString(Charsets.UTF_8).split("\t",limit=3)
                check(fields.size == 3)
                Triple(fields[0],fields[1].toLong(),fields[2])
            } finally {
                synchronized(lock) { if (socket == channel) socket = null }
            }
        }
    }
}
