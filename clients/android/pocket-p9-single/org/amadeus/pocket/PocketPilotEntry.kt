package org.amadeus.pocket

import android.app.Activity
import android.app.AlertDialog
import android.content.ActivityNotFoundException
import android.content.ComponentName
import android.content.Intent
import android.content.pm.PackageManager
import java.security.MessageDigest

/** Candidate-only UI. Explicitly opens one separately signed Android sandbox, with no data. */
internal object PocketPilotEntry {
    const val BUILT = true
    private const val CANDIDATE = "org.amadeus.pocket.p9candidate"
    private const val ENROLL_ACTIVITY = "org.amadeus.p9enroll.Main"
    private const val ENROLL_SIGNER = "ba50e1d678fa7af061167ef57f9b4d841da8173283fb7fde418eaf8f9ef36ad3"
    private const val LEGACY_SIGNER = "72450b2460fbf521a9cc5b75d367b3daaf9a60aa02ab6049b5c68c9ba9f69d0c"

    private data class Choice(val label: String, val app: String, val entry: String,
        val version: Long, val signingSha: String, val handoff: String)

    private val choices = listOf(
        Choice("单回包 · 私域 v5（推荐）", "org.amadeus.p9enroll", ENROLL_ACTIVITY, 5L, ENROLL_SIGNER,
            "在独立应用自己生成公开申请、核对并选入一份批准回包，无需 P12 或密码。"),
        Choice("单回包 · Android 10 r2", "org.amadeus.p9enroll.qcompat", ENROLL_ACTIVITY, 2L, ENROLL_SIGNER,
            "这是独立的兼容应用和设备身份，不会采用普通 v5 的身份。首次使用仍需另行批准。"),
        Choice("旧版兼容 · v2（三文件）", "org.amadeus.p9tlsprivate", "org.amadeus.p9tls.Main", 2L, LEGACY_SIGNER,
            "请选择旧版自己的配置、CA 和身份；不会复用单回包应用的身份。")
    )

    fun open(activity: Activity, canContinue: () -> Boolean, beforeLaunch: () -> Unit) {
        if (activity.packageName != CANDIDATE || !canContinue()) return
        AlertDialog.Builder(activity)
            .setTitle("选择独立私域试点")
            .setItems(choices.map { it.label }.toTypedArray()) { _, index ->
                if (canContinue()) confirm(activity, choices[index], canContinue, beforeLaunch)
            }
            .setNegativeButton("留在 Pocket", null).show()
    }

    private fun confirm(activity: Activity, choice: Choice, canContinue: () -> Boolean, beforeLaunch: () -> Unit) {
        AlertDialog.Builder(activity)
            .setTitle("打开所选独立应用？")
            .setMessage(choice.label + "\n" + choice.handoff +
                "\n此处只用虚构预约。离开 Pocket 会断开电脑记忆同步；不会传对话、草稿或凭据。进入后仍须手动连接。")
            .setNegativeButton("留在 Pocket", null)
            .setPositiveButton("打开所选应用") { _, _ ->
                if (activity.packageName != CANDIDATE || !canContinue()) return@setPositiveButton
                val component = ComponentName(choice.app, choice.entry)
                val issue = checkInstalled(activity, choice, component)
                if (issue != null) {
                    explain(activity, issue)
                    return@setPositiveButton
                }
                if (!canContinue()) return@setPositiveButton
                beforeLaunch()
                try {
                    // No action, data URI, extras, clip data, URI permission, activity result or fallback.
                    activity.startActivity(Intent().setComponent(component))
                } catch (_: ActivityNotFoundException) {
                    explain(activity, "已核验的所选入口不可用；未切换或连接。")
                } catch (_: SecurityException) {
                    explain(activity, "Android 拒绝打开所选应用；未连接。")
                }
            }.show()
    }

    private fun checkInstalled(activity: Activity, choice: Choice, target: ComponentName): String? {
        val manager = activity.packageManager
        return try {
            @Suppress("DEPRECATION")
            val info = manager.getPackageInfo(choice.app, PackageManager.GET_SIGNING_CERTIFICATES)
            val signers = info.signingInfo?.apkContentsSigners
            val expected = choice.signingSha.chunked(2).map { it.toInt(16).toByte() }.toByteArray()
            if (info.packageName != choice.app || signers?.size != 1 ||
                !MessageDigest.isEqual(expected, MessageDigest.getInstance("SHA-256").digest(signers[0].toByteArray())))
                return "所选应用签名不符；未切换或连接。"
            if (info.longVersionCode != choice.version)
                return "所选应用不是已核验的确切版本；不会切换到别的版本。"
            @Suppress("DEPRECATION")
            val entry = manager.getActivityInfo(target, 0)
            val app = info.applicationInfo
            if (app == null || entry.packageName != choice.app || entry.name != choice.entry ||
                entry.targetActivity != null || !entry.enabled || !entry.exported ||
                !entry.applicationInfo.enabled || app.uid != entry.applicationInfo.uid ||
                entry.applicationInfo.uid == activity.applicationInfo.uid)
                "所选试点入口不符合应用隔离要求；未切换。" else null
        } catch (_: PackageManager.NameNotFoundException) {
            "没有找到所选的独立试点或入口；不会自动安装、下载或改开别的版本。"
        } catch (_: SecurityException) {
            "Android 不允许核验所选试点；未切换。"
        }
    }

    private fun explain(activity: Activity, text: String) {
        AlertDialog.Builder(activity).setTitle("未打开试点").setMessage(text)
            .setPositiveButton("知道了", null).show()
    }
}

