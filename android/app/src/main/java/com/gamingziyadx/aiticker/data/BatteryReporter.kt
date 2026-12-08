package com.gamingziyadx.aiticker.data

import android.content.Context
import android.os.BatteryManager
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import java.io.IOException

/**
 * Sends the phone's battery level to the PC's LCD Studio ({phone_bat} / {phone_chg}),
 * through ntfy.sh on a topic of its own: the headline topic would buzz the phone.
 * The PC polls the same topic (config.json phone.ntfy_topic).
 */
object BatteryReporter {
    const val DEFAULT_TOPIC = "ai-news-xxxxxxxx-phone"
    private const val SERVER = "https://ntfy.sh/"
    /** Unchanged values are re-sent at most this often, so the PC knows the phone is still there. */
    const val HEARTBEAT_MS = 60 * 60_000L

    /** The message: {"battery":76,"charging":true} (testdata/phone_battery.txt, parsed by core/live.py). */
    fun payload(level: Int, charging: Boolean): String = "{\"battery\":$level,\"charging\":$charging}"

    fun read(context: Context): Pair<Int, Boolean>? {
        val bm = context.getSystemService(BatteryManager::class.java) ?: return null
        val level = bm.getIntProperty(BatteryManager.BATTERY_PROPERTY_CAPACITY)
        return if (level in 0..100) level to bm.isCharging else null
    }

    /** Sends the battery level if it changed or the heartbeat is due (or always, with force). */
    suspend fun report(context: Context, http: OkHttpClient, settings: SettingsRepository, force: Boolean = false) {
        val s = settings.current()
        if (!s.shareBattery) return
        val (level, charging) = read(context) ?: return
        val now = System.currentTimeMillis()
        val same = level == s.lastBatteryLevel && charging == s.lastBatteryCharging
        if (!force && same && now - s.lastBatteryAt < HEARTBEAT_MS) return
        withContext(Dispatchers.IO) {
            val request = Request.Builder()
                .url(SERVER + s.batteryTopic)
                .post(payload(level, charging).toRequestBody("text/plain; charset=utf-8".toMediaType()))
                .build()
            http.newCall(request).execute().use { if (!it.isSuccessful) throw IOException("ntfy answered ${it.code}") }
        }
        settings.recordBattery(level, charging, now)
    }
}
