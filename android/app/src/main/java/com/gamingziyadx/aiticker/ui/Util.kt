package com.gamingziyadx.aiticker.ui

import android.annotation.SuppressLint
import android.content.ActivityNotFoundException
import android.content.Context
import android.content.Intent
import android.net.ConnectivityManager
import android.net.Network
import android.net.NetworkCapabilities
import android.net.Uri
import android.os.Build
import android.os.PowerManager
import android.provider.Settings
import androidx.browser.customtabs.CustomTabColorSchemeParams
import androidx.browser.customtabs.CustomTabsIntent
import com.gamingziyadx.aiticker.core.Iso
import kotlinx.coroutines.channels.awaitClose
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.callbackFlow
import kotlinx.coroutines.flow.distinctUntilChanged
import java.time.Duration
import java.time.Instant

/** Opens an article in a Chrome Custom Tab (falls back to any browser). */
fun openArticle(context: Context, url: String) {
    val uri = Uri.parse(url)
    try {
        CustomTabsIntent.Builder()
            .setShowTitle(true)
            .setColorScheme(CustomTabsIntent.COLOR_SCHEME_DARK)
            .setDefaultColorSchemeParams(CustomTabColorSchemeParams.Builder().setToolbarColor(0xFF0D1020.toInt()).build())
            .build()
            .launchUrl(context, uri)
    } catch (e: ActivityNotFoundException) {
        try {
            context.startActivity(Intent(Intent.ACTION_VIEW, uri).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
        } catch (_: ActivityNotFoundException) {
        }
    }
}

fun relativeTime(iso: String?, now: Instant = Instant.now()): String {
    if (iso == null) return "never"
    val then = try { Iso.parse(iso) } catch (e: Exception) { return "" }
    val s = Duration.between(then, now).seconds
    return when {
        s < 60 -> "now"
        s < 3600 -> "${s / 60}m ago"
        s < 86400 -> "${s / 3600}h ago"
        else -> "${s / 86400}d ago"
    }
}

/** Greedy word wrap into lines that fit (same algorithm as desktop/common.py split_pages). */
fun splitLines(text: String, fits: (String) -> Boolean): List<String> {
    val lines = mutableListOf<String>()
    var line = ""
    for (w in text.split(Regex("\\s+")).filter { it.isNotEmpty() }) {
        var word = w
        val candidate = if (line.isEmpty()) word else "$line $word"
        if (fits(candidate)) { line = candidate; continue }
        if (line.isNotEmpty()) lines += line
        while (!fits(word) && word.length > 1) {
            var cut = word.length
            while (cut > 1 && !fits(word.substring(0, cut))) cut--
            lines += word.substring(0, cut)
            word = word.substring(cut)
        }
        line = word
    }
    if (line.isNotEmpty()) lines += line
    return lines.ifEmpty { listOf("") }
}

/** true while a validated internet connection exists. */
fun onlineFlow(context: Context): Flow<Boolean> = callbackFlow {
    val cm = context.getSystemService(ConnectivityManager::class.java)
    fun current(): Boolean = cm.getNetworkCapabilities(cm.activeNetwork)
        ?.hasCapability(NetworkCapabilities.NET_CAPABILITY_VALIDATED) == true
    val callback = object : ConnectivityManager.NetworkCallback() {
        override fun onAvailable(network: Network) { trySend(current()) }
        override fun onLost(network: Network) { trySend(current()) }
        override fun onCapabilitiesChanged(network: Network, caps: NetworkCapabilities) { trySend(current()) }
    }
    trySend(current())
    cm.registerDefaultNetworkCallback(callback)
    awaitClose { cm.unregisterNetworkCallback(callback) }
}.distinctUntilChanged()

object Battery {
    fun isOptimized(context: Context): Boolean =
        !context.getSystemService(PowerManager::class.java).isIgnoringBatteryOptimizations(context.packageName)

    @SuppressLint("BatteryLife")   // sideloaded app; the exemption is what background checks need
    fun requestExemption(context: Context) {
        try {
            context.startActivity(Intent(Settings.ACTION_REQUEST_IGNORE_BATTERY_OPTIMIZATIONS, Uri.parse("package:${context.packageName}")))
        } catch (e: ActivityNotFoundException) {
            context.startActivity(Intent(Settings.ACTION_IGNORE_BATTERY_OPTIMIZATION_SETTINGS))
        }
    }

    /** Extra, vendor-specific steps (text only: their settings screens have no stable intents). */
    fun vendorHint(): String? = when (Build.MANUFACTURER.lowercase()) {
        "realme", "oppo", "oneplus" ->
            "realme UI / ColorOS also stops background apps: open Settings › Apps › AI Ticker › " +
                "Battery usage and turn on “Allow background activity” (and “Auto launch” if shown)."
        "samsung" ->
            "Samsung: Settings › Battery › Background usage limits — add AI Ticker to “Never sleeping apps”."
        "xiaomi", "redmi", "poco" ->
            "MIUI / HyperOS: Settings › Apps › AI Ticker › Battery saver › “No restrictions”, and enable Autostart."
        "huawei", "honor" ->
            "Huawei / Honor: Settings › Battery › App launch — set AI Ticker to manage manually and allow running in background."
        "vivo", "iqoo" ->
            "vivo: Settings › Battery › Background power consumption — allow AI Ticker."
        else -> null
    }
}
