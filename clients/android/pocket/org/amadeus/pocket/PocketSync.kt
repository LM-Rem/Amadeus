package org.amadeus.pocket

import android.Manifest
import android.app.Activity
import android.app.AlertDialog
import android.content.pm.PackageManager
import android.os.Handler
import android.os.Looper
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.ScrollView
import android.view.inputmethod.EditorInfo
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
    private var inspected:List<Turn>? = null
    var withdrawn:Set<Turn> = emptySet()
        private set
    private var conflicts = 0

    // Match pocket_import.key: compact UTF-8 JSON with literal non-ASCII and slash.
    private fun fingerprint(turn:Turn,answer:Boolean):String {
        fun quote(s:String) = "\"" + s.replace("\\","\\\\").replace("\"","\\\"")
            .replace("\n","\\n").replace("\r","\\r").replace("\t","\\t")
            .replace("\b","\\b").replace("\u000C","\\f") + "\""
        val suffix = if(answer) "," + quote(turn.answer) else ""
        val json = "[${turn.at},${quote(turn.question)}$suffix]"
        return java.security.MessageDigest.getInstance("SHA-256").digest(json.toByteArray())
            .joinToString("") { "%02x".format(it) }
    }

    private fun submit(stamp:Long,token:String,version:Long,op:String,body:JSONObject):String {
        val key = UUID.randomUUID().toString().replace("-","")
        var result = call(stamp,token,op,key,body.toString(),version).first
        repeat(12) {
            if (result=="pending") {
                Thread.sleep(150)
                result = call(stamp,token,"pocket_result",key,"").first
            }
        }
        return result
    }

    private fun syncHistory(stamp:Long,token:String,version:Long,current:List<Turn>):String? {
        val pairs = org.json.JSONArray()
        for (turn in current) {
            pairs.put(org.json.JSONArray().put(fingerprint(turn,false)).put(fingerprint(turn,true)))
        }
        val body = JSONObject().put("client",installation).put("rows",pairs)
        val receipt = submit(stamp,token,version,"pocket_history",body)
        if (receipt in setOf("pending","busy","stale","revoked")) return null
        val flags = receipt.removePrefix("history_").toCharArray()
        check(receipt.startsWith("history_") && flags.size==current.size && flags.all { it in "NCDR" }) {
            if (receipt=="denied" || receipt=="invalid") "upgrade" else receipt
        }
        for ((i,turn) in current.withIndex()) {
            if (flags[i]!='N') continue
            val row = JSONObject().put("at",turn.at).put("question",turn.question).put("answer",turn.answer)
            flags[i] = when(val result=submit(stamp,token,version,"pocket_add",row)) {
                "new","duplicate" -> 'D'
                "conflict" -> 'C'
                "pending","busy","stale","removed","revoked" -> return null
                else -> error(result)
            }
        }
        return String(flags)
    }
    private val tick = Runnable { refresh() }


    private var agendaItems = emptyList<AgendaItem>()
    private var draftDialog: AlertDialog? = null
    private val drafts by lazy { AgendaDraftStore(app.noBackupFilesDir) }
    private var checkedId: String? = null
    private var draftState = ""
    private var draftNotice = ""
    private var successor:AgendaItem? = null

    private val installation by lazy {
        val file = android.util.AtomicFile(java.io.File(app.noBackupFilesDir,"pocket-install.id"))
        if (!file.baseFile.exists() && !java.io.File(file.baseFile.path+".bak").exists()) {
            val out = file.startWrite()
            try {
                out.write(UUID.randomUUID().toString().replace("-","").toByteArray())
                file.finishWrite(out)
            } catch (e:Exception) { file.failWrite(out); throw e }
        }
        file.readFully().decodeToString().also { check(it.matches(Regex("[0-9a-f]{32}"))) }
    }
    // Worker only. Never reuse a receipt across foreground connections.
    private var reported:Triple<Long,Long,String>? = null

    private fun report(stamp:Long,token:String,version:Long,state:String):Boolean {
        val current = Triple(stamp,version,state)
        if (state!="enroll" && reported==current) return true
        reported = null
        val body = JSONObject().put("client",installation).put("state",state)
        val result = submit(stamp,token,version,"pocket_cache",body)
        if (result in setOf("busy","pending","stale","revoked")) return false
        check(result=="recorded") { if(result=="invalid") "upgrade" else result }
        reported = current
        return true
    }

    private fun resetCheck() {
        checkedId = null
        successor = null
        draftState = ""
        draftNotice = ""
    }

    private fun canSubmit(draft:AgendaDraft):Boolean {
        if (draft.blocked || draft.due==draft.source.original || code==null || revision<=0) return false
        return draft.source.binding==null || (draft.id==checkedId && draftState=="current")
    }

    // This request contains only references. The proposal stays on the phone.
    private fun checkDraft(stamp:Long, token:String, draft:AgendaDraft, candidate:AgendaItem?):String {
        val key=UUID.randomUUID().toString().replace("-","")
        val probe=draft.probe()
        candidate?.let { probe.put("candidate",it.binding) }
        var state=call(stamp,token,"pocket_check",key,probe.toString()).first
        if(state=="invalid" && candidate!=null) return checkDraft(stamp,token,draft,null)
        repeat(6) {
            if (state!="pending") return state
            Thread.sleep(100)
            state=call(stamp,token,"pocket_result",key,"").first
        }
        return state
    }

    private fun reconcile(draft:AgendaDraft, state:String, candidate:AgendaItem?) {
        if (rows()==null || runCatching { drafts.read() }.getOrNull()!=draft) return
        val verified=candidate?.takeIf { state=="successor" && it in agendaItems }
        val changed = checkedId!=draft.id || draftState!=state || successor!=verified
        successor=verified
        checkedId=draft.id
        draftState=state
        draftNotice=when(state) {
            "retired","confirmed" -> {
                draftDialog?.dismiss()
                draftDialog=null
                val reason=if(state=="retired") "电脑原安排已撤回" else "电脑已确认上次改期"
                if (runCatching { drafts.clear() }.isSuccess) "$reason，已清除本机草稿。"
                else "$reason，本机清理失败，请手动删除草稿。"
            }
            "successor" -> "电脑已改期，打开「改期草稿」核对差异。"
            "changed" -> "电脑安排已有更新，未核实为同一段日程。已保留草稿。"
            "paused" -> "电脑已暂停该安排，草稿保留，暂不可提交。"
            "unverified" -> "无法核对草稿来源，草稿保留。请连接原电脑和模式。"
            "current" -> if(draft.sent) "上次改期尚未确认，可手动核对重试。" else "草稿来源有效，尚未提交。"
            else -> "草稿暂未核对，未自动提交。"
        }
        if(changed && state !in setOf("current","confirmed","retired")) draftDialog?.dismiss()
    }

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
                    if (rows()!=null && choices[i] in agendaItems) editDraft(AgendaDraft.new(choices[i]),true)
                }.setNegativeButton("取消",null).show()
        } else {
            val items=mutableListOf<Pair<String,()->Unit>>()
            if (!draft.sent) items.add("修改日期和原因" to { editDraft(draft) })
            successor?.takeIf { checkedId==draft.id && it in agendaItems }?.let { latest ->
                items.add("核对改期差异" to { compareDraft(draft,latest) })
            }
            if (canSubmit(draft)) {
                items.add("核对并提交" to { confirmDraft(draft) })
            }
            items.add("删除草稿" to {
                draftDialog=AlertDialog.Builder(app).setTitle("删除本机改期草稿？")
                    .setNegativeButton("取消",null).setPositiveButton("删除") {_,_->
                        if(rows()!=null) runCatching { drafts.clear(); resetCheck() }.onFailure { alert("错误","无法删除草稿。") }
                    }.show()
            })
            draftDialog=AlertDialog.Builder(app).setTitle("改期草稿 · ${draft.source.key}\n${draft.source.original} → ${draft.due}"+
                    if (draft.blocked) "\n电脑未采纳，请核对原安排。" else "")
                .setNegativeButton("关闭",null)
                .setItems(items.map { it.first }.toTypedArray()) {_,index->if(rows()!=null) items[index].second()}.show()
        }
    }

    private fun compareDraft(draft:AgendaDraft, latest:AgendaItem) {
        val stamp=generation
        fun valid() = rows()!=null && code!=null && generation==stamp && revision>0 &&
            draft.id==checkedId && successor==latest && latest in agendaItems &&
            runCatching { drafts.read() }.getOrNull()==draft
        if(!valid()) return
        val same=latest.original==draft.due
        val message="草稿依据 #${draft.source.revision}：${draft.source.original}\n"+
            "电脑最新 #${latest.revision}：${latest.original}\n手机拟改：${draft.due}"+
            (draft.reason?.let { "\n手机原因：$it" } ?: "")+
            if(same) "\n\n日期已一致。可删除本机草稿，电脑不会收到草稿原因。"
            else "\n\n按电脑新版重新起草会保留拟改日期和原因。仍需另行确认提交。"
        draftDialog=AlertDialog.Builder(app).setTitle("核对改期 · ${latest.key}")
            .setMessage(message).setNegativeButton("保留原稿",null)
            .setPositiveButton(if(same) "删除本机草稿" else "按新版起草") {_,_->
                if(!valid()) return@setPositiveButton alert("安排已变化","请重新核对电脑安排。")
                runCatching {
                    if(same) drafts.clear()
                    else drafts.save(AgendaDraft.new(latest).copy(due=draft.due,reason=draft.reason))
                    resetCheck()
                }.onSuccess {
                    alert(if(same) "本机草稿已删除" else "已按新版起草","未提交任何改动。")
                    refresh()
                }.onFailure { alert("操作失败","请重新核对本机草稿。") }
            }.show()
    }

    private fun editDraft(draft:AgendaDraft,creating:Boolean=false) {
        if(rows()==null || draft.sent) return
        val input=EditText(app).apply {
            hint="YYYY-MM-DD"
            setText(draft.due)
            isSaveEnabled=false
        }
        val reason=EditText(app).apply {
            hint="改期原因（选填，最多 60 字）"
            setText(draft.reason)
            isSaveEnabled=false
            importantForAutofill=android.view.View.IMPORTANT_FOR_AUTOFILL_NO_EXCLUDE_DESCENDANTS
            imeOptions=EditorInfo.IME_FLAG_NO_PERSONALIZED_LEARNING
        }
        val fields=LinearLayout(app).apply {
            orientation=LinearLayout.VERTICAL
            addView(input)
            addView(reason)
        }
        draftDialog=AlertDialog.Builder(app).setTitle("设置草稿日期").setView(ScrollView(app).apply { addView(fields) })
            .setNegativeButton("取消",null).setPositiveButton("保存草稿") {_,_->
                if(rows()!=null) {
                    val due=AgendaDraft.date(input.text.toString().trim())
                    val cause=java.text.Normalizer.normalize(reason.text.toString(),java.text.Normalizer.Form.NFKC)
                        .trim().ifEmpty { null }
                    if(cause!=null && !AgendaDraft.validReason(cause))
                        alert("请核对原因","只填确定的原因，限 60 字，可用文字、数字、空格、短横线和下划线。")
                    else if(due==null) alert("日期无效","请输入有效的 YYYY-MM-DD 日期。")
                    else if(runCatching {
                        val stored = drafts.read()
                        if (creating) check(stored==null && draft.source in agendaItems && revision>0 && code!=null)
                        else check(stored==draft)
                        drafts.save(draft.copy(due=due,reason=cause))
                    }.isSuccess) {
                        if(checkedId!=draft.id) resetCheck()
                        alert("草稿已加密保存","只留在本机，重连后仍需确认才能提交。")
                    }
                    else alert("无法保存","请重新核对安排和本机草稿。")
                }
            }.show()
    }

    private fun confirmDraft(draft:AgendaDraft) {
        val token=code ?: return
        if(rows()==null || !canSubmit(draft)) return
        draftDialog=AlertDialog.Builder(app).setTitle("确认更改电脑安排？")
            .setMessage("${draft.source.key}：${draft.source.original} → ${draft.due}"+
                (draft.reason?.let { "\n原因：$it" } ?: "")+"\n电脑会核对原修订，并保存为普通对话。")
            .setNegativeButton("取消",null).setPositiveButton("确认提交") {_,_->
                val stamp=generation
                if(code!=token || rows()==null || !canSubmit(draft) ||
                    runCatching { drafts.read() }.getOrNull()!=draft) return@setPositiveButton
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
                                if(runCatching { drafts.clear(); resetCheck() }.isSuccess) alert("电脑已确认","已清除本机草稿。")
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
            .setMessage("用可信 USB。先比对近期普通对话摘要，只上传新对话。电脑保存撤回匹配状态，手机副本需手动确认删除。可查看电脑安排并核对草稿。原安排已撤回或改期已确认时清除对应草稿。电脑会保存随机安装标识的摘要、草稿有无或读取失败状态与时间。不会自动提交改期或同步私密内容。")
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
        resetCheck()
        draftDialog?.dismiss()
        draftDialog = null
        agendaItems = emptyList()
        inspected = null
        conflicts = 0
        withdrawn = emptySet()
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
        val alreadyChecked = inspected == current
        val previous = revision
        val sameAgenda = agendaText
        val sameItems = agendaItems
        val disk = runCatching { drafts.read() }
        val cacheState = disk.fold({ if(it==null) "empty" else "held" },{ "unreadable" })
        val draft = disk.getOrNull()?.takeIf { it.source.binding!=null }
        running = true
        worker.execute {
            var flags:String? = null
            var projection = sameAgenda
            var newRevision = previous
            var items = sameItems
            var busyView = false
            var checked:String? = null
            var candidate:AgendaItem? = null
            val failure = runCatching {
                val (state,version,body) = call(stamp,token,"pocket_view","","",previous)
                if (state == "busy") {
                    busyView = true
                    return@runCatching
                }
                check(state == "pocket_state" || (state == "same" && previous > 0 && previous == version)) { state }
                // Report a file observation only after the UI applied this projection.
                if (!report(stamp,token,version,if(state=="pocket_state") "enroll" else cacheState)) {
                    busyView = true
                    return@runCatching
                }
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
                    val binding=row.optString("binding").takeIf { it.matches(Regex("[0-9a-f]{64}")) }
                    AgendaItem(key,source,due,marker,binding)
                }
                projection = items.joinToString("\n") { "${it.original}  ${it.key}" }
                }
                if (draft!=null) {
                    candidate=items.singleOrNull { it.key==draft.source.key && it.revision>draft.source.revision &&
                        it.marker!=null && it.binding!=null }
                    checked=checkDraft(stamp,token,draft,candidate)
                }
                if (state=="pocket_state" || !alreadyChecked) {
                    flags = syncHistory(stamp,token,version,current)
                    if (flags==null) busyView = true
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
                        "upgrade" -> "请更新电脑端以核对草稿状态。"
                        "backup" -> "电脑需先启用同机备份。"
                        "failed" -> "电脑未能写入，已暂停同步。请检查电脑并重新配对。"
                        "locked" -> "电脑暂不可同步，请在普通模式重新配对。"
                        else -> "电脑记忆已断开，请重新连接。"
                    })
                } else if (busyView) {
                    revision = 0L
                    agendaText = ""
                    agendaItems = emptyList()
                    if(successor!=null) draftDialog?.dismiss()
                    resetCheck()
                    render("电脑暂忙，正在重新核对…",true)
                    ui.postDelayed(tick,1800)
                } else {
                    revision = newRevision
                    agendaText = projection
                    agendaItems = items
                    if(draft!=null) checked?.let { reconcile(draft,it,candidate) }
                    flags?.let { result ->
                        if (rows()==current) {
                            inspected = current
                            conflicts = result.count { it=='C' }
                            withdrawn = current.filterIndexed { i,_ -> result[i]=='R' }.toSet()
                        }
                    }
                    val notice=if(draftNotice.isEmpty()) "" else "\n$draftNotice"
                    render("电脑近期安排 · 北京时间\n"+projection.ifEmpty { "暂无" }+notice+if (conflicts > 0) "\n已跳过 $conflicts 条冲突记录。" else "",true)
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
