package org.amadeus.pocket

/** Only the current task's mode is restored. Neither mode's draft, session, nor
 *  history belongs in the Activity state bundle. In private mode the ordinary
 *  journal reader must not even be invoked. */
internal object PocketPrivateRestore {
    private const val FLAG = "pocket_private_mode_active"

    fun restore(read: ((String) -> Boolean)?):Boolean = read?.invoke(FLAG) ?: false

    fun save(isPrivate:Boolean, put:(String,Boolean)->Unit) {
        put(FLAG,isPrivate)
    }

    fun <T> rows(isPrivate:Boolean, readOrdinary:()->List<T>):List<T> =
        if (isPrivate) emptyList() else readOrdinary()

    fun privateStatus(modelReady:Boolean, thinking:Boolean):String = when {
        !modelReady -> "私密 · 正在准备本机模型，不写入记录"
        thinking -> "私密 · 正在手机上思考，不写入记录"
        else -> "私密 · 离开页面即清空，不写入记录"
    }
}
