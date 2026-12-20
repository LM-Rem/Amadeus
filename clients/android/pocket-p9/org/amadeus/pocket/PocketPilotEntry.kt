package org.amadeus.pocket

import android.app.Activity
import android.app.AlertDialog
import android.content.ActivityNotFoundException
import android.content.ComponentName
import android.content.Intent
import android.content.pm.PackageManager

/** Opens only the reviewed, separately sandboxed synthetic P9 app. Never sends a payload. */
internal object PocketPilotEntry {
    const val BUILT = true
    private const val CANDIDATE = "org.amadeus.pocket.p9candidate"
    private const val TARGET = "org.amadeus.p9tlsprivate"
    private const val ACTIVITY = "org.amadeus.p9tls.Main"
    private const val REVIEWED_VERSION = 2L
    // SHA-256 of the public signing certificate of the reviewed #70 independent v2 APK.
    private val SIGNER = "72450b2460fbf521a9cc5b75d367b3daaf9a60aa02ab6049b5c68c9ba9f69d0c"
        .chunked(2).map { it.toInt(16).toByte() }.toByteArray()

    fun open(activity: Activity, canContinue: () -> Boolean, beforeLaunch: () -> Unit) {
        if (activity.packageName != CANDIDATE || !canContinue()) return
        AlertDialog.Builder(activity)
            .setTitle("打开独立私域试点？")
            .setMessage("这里只访问虚构预约。离开 Pocket 会断开电脑记忆同步；普通对话、改期草稿和凭据不会传给试点。进入后仍需手动连接。按系统返回键即可回到 Pocket。")
            .setNegativeButton("留在 Pocket", null)
            .setPositiveButton("打开独立试点") { _, _ ->
                if (!canContinue()) return@setPositiveButton
                val component = ComponentName(TARGET, ACTIVITY)
                val error = checkInstalled(activity, component)
                if (error != null) {
                    explain(activity, error)
                    return@setPositiveButton
                }
                if (!canContinue()) return@setPositiveButton
                beforeLaunch()
                try {
                    // No action, URI, extras, clip data, URI grant or result channel.
                    activity.startActivity(Intent().setComponent(component))
                } catch (_: ActivityNotFoundException) {
                    explain(activity, "已核验的试点入口不可用；未切换或连接。")
                } catch (_: SecurityException) {
                    explain(activity, "Android 拒绝启动试点；未切换或连接。")
                }
            }.show()
    }

    private fun checkInstalled(activity: Activity, target: ComponentName): String? {
        val manager = activity.packageManager
        return try {
            @Suppress("DEPRECATION")
            val info = manager.getPackageInfo(TARGET, PackageManager.GET_SIGNING_CERTIFICATES)
            val signers = info.signingInfo?.apkContentsSigners
            if (signers?.size != 1 ||
                !java.security.MessageDigest.isEqual(SIGNER, java.security.MessageDigest.getInstance("SHA-256").digest(signers[0].toByteArray())))
                return "试点应用签名不符；未切换或连接。"
            if (info.longVersionCode != REVIEWED_VERSION)
                return "此候选仅打开已核验的私域试点 v2；未切换或连接。"
            @Suppress("DEPRECATION")
            val entry = manager.getActivityInfo(target, 0)
            if (entry.packageName != TARGET || entry.name != ACTIVITY || entry.targetActivity != null ||
                !entry.enabled || !entry.exported || !entry.applicationInfo.enabled ||
                entry.applicationInfo.uid == activity.applicationInfo.uid)
                "试点应用入口不符合隔离要求；未切换或连接。" else null
        } catch (_: PackageManager.NameNotFoundException) {
            "尚未安装独立的私域试点 v2；请从已核验的本机候选安装，不会自动下载。"
        } catch (_: SecurityException) {
            "Android 不允许核验试点应用；未切换或连接。"
        }
    }

    private fun explain(activity: Activity, message: String) {
        AlertDialog.Builder(activity).setTitle("未打开试点").setMessage(message)
            .setPositiveButton("知道了", null).show()
    }
}
