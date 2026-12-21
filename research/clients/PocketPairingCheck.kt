package org.amadeus.pocket

fun main() {
    fun view(reply: Triple<String, Long, String>, previous: Long = 0L): Throwable? =
        runCatching { requirePocketView(reply.first, reply.second, reply.third, previous) }.exceptionOrNull()

    val intact = decodePocketReply("pocket_state\t4\t{\"agenda\":[]}")
    check(intact == Triple("pocket_state", 4L, "{\"agenda\":[]}"))
    check(view(intact) == null)
    check(view(decodePocketReply("same\t4\t"), previous = 4L) == null)
    check((view(decodePocketReply("same\t4\t"), previous = 3L) as PocketViewRejected).problem == PocketViewProblem.UNRECOGNIZED)
    val denied = view(decodePocketReply("denied\t0\t"))!!
    check(pocketSyncRecoveryHint(denied).contains("最新的 Pocket 同步码"))
    check(pocketSyncRecoveryHint(denied).contains("不要用联机朗读码"))
    check(pocketSyncRecoveryHint(view(decodePocketReply("backup\t0\t"))!!).contains("启用同机备份"))
    check(pocketSyncRecoveryHint(view(decodePocketReply("locked\t0\t"))!!).contains("普通模式"))
    val noReply = pocketSyncRecoveryHint(PocketReadInterrupted())
    check(noReply.contains("可信 USB") && noReply.contains("手动重连") && !noReply.contains("连接码"))
    val invalid = pocketSyncRecoveryHint(view(decodePocketReply("invalid\t0\t"))!!)
    check(invalid.contains("未能识别") && !invalid.contains("连接码"))
    val unsupportedHeader = runCatching { decodePocketReply("not a complete reply") }.exceptionOrNull()!!
    check((unsupportedHeader as PocketViewRejected).problem == PocketViewProblem.UNRECOGNIZED)
    // The server can deny individual non-view operations for other reasons.
    check(!pocketSyncRecoveryHint(IllegalStateException("denied")).contains("连接码"))
    check(pocketSyncRecoveryHint(IllegalStateException("upgrade")).contains("更新电脑端"))
    check(pocketSyncRecoveryHint(IllegalStateException("failed")).contains("未能写入"))
    print("14 Pocket pairing checks passed: successful view, refusal, interrupted USB, unknown reply, prior hints.\n")
}