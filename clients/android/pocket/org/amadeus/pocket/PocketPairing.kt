package org.amadeus.pocket

internal class PocketReadInterrupted : Exception()

internal class PocketViewRejected(val problem: PocketViewProblem) : Exception()

internal enum class PocketViewProblem { CODE, BACKUP, PAUSED, UNRECOGNIZED }

internal fun unrecognizedPocketReply(): Nothing = throw PocketViewRejected(PocketViewProblem.UNRECOGNIZED)

internal fun decodePocketReply(text: String): Triple<String, Long, String> {
    val fields = text.split('\t', limit = 3)
    if (fields.size != 3) unrecognizedPocketReply()
    val version = fields[1].toLongOrNull() ?: unrecognizedPocketReply()
    return Triple(fields[0], version, fields[2])
}

internal fun requirePocketView(state: String, version: Long, body: String, previous: Long) {
    if (state == "pocket_state" || (state == "same" && previous > 0 && previous == version)) return
    val reason = if (version == 0L && body.isEmpty()) when (state) {
        "denied" -> PocketViewProblem.CODE
        "backup" -> PocketViewProblem.BACKUP
        "locked" -> PocketViewProblem.PAUSED
        else -> PocketViewProblem.UNRECOGNIZED
    } else PocketViewProblem.UNRECOGNIZED
    throw PocketViewRejected(reason)
}

internal fun pocketSyncRecoveryHint(error: Throwable): String = when (error) {
    is PocketReadInterrupted -> "没有收到完整的电脑回复。请检查可信 USB，并确认电脑已开启 Pocket 同步，然后手动重连。"
    is PocketViewRejected -> when (error.problem) {
        PocketViewProblem.CODE -> "电脑未接受这个 Pocket 连接码。请在电脑「手机」里查看最新的 Pocket 同步码，不要用联机朗读码。"
        PocketViewProblem.BACKUP -> "电脑需先启用同机备份。"
        PocketViewProblem.PAUSED -> "电脑暂不可同步，请在普通模式重新配对。"
        PocketViewProblem.UNRECOGNIZED -> "未能识别电脑的同步回复，已停止同步。请核对电脑端版本后手动重连。"
    }
    else -> when (error.message) {
        "upgrade" -> "请更新电脑端以核对草稿状态。"
        "backup" -> "电脑需先启用同机备份。"
        "failed" -> "电脑未能写入，已暂停同步。请检查电脑并重新配对。"
        "locked" -> "电脑暂不可同步，请在普通模式重新配对。"
        else -> "未能完成电脑同步，已停止连接。请检查电脑端状态后手动重连。"
    }
}