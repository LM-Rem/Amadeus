package org.amadeus.pocket

import android.app.Activity

// Normal Pocket compiles this disabled stub. Only the side-by-side candidate replaces it.
internal object PocketPilotEntry {
    const val BUILT = false

    @Suppress("UNUSED_PARAMETER")
    fun open(activity: Activity, canContinue: () -> Boolean, beforeLaunch: () -> Unit) = Unit
}
