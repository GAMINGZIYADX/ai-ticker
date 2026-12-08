package com.gamingziyadx.aiticker.data

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.os.BatteryManager
import androidx.core.content.ContextCompat
import com.gamingziyadx.aiticker.BuildConfig
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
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
    /** aiticker.phoneTopic from android/local.properties (kept out of git: the topic is the
     *  password). Empty: the app has nowhere to send the battery and the switch is off. */
    val DEFAULT_TOPIC: String = BuildConfig.PHONE_TOPIC
    private const val SERVER = "https://ntfy.sh/"
    /** Unchanged values are re-sent at most this often, so the PC knows the phone is still there. */
    const val HEARTBEAT_MS = 60 * 60_000L
    private val sending = Mutex()   // app start + worker + plug event at once: one message, not three

    /** The message: {"battery":76,"charging":true} (testdata/phone_battery.txt, parsed by core/live.py).
     *  "charging" means plugged in, see [fromBatteryIntent]. */
    fun payload(level: Int, charging: Boolean): String = "{\"battery\":$level,\"charging\":$charging}"

    /**
     * Level and "on the charger" from the battery service's sticky ACTION_BATTERY_CHANGED extras.
     * Not BatteryManager.isCharging(): that only turns true once Android decides the level is
     * rising, and on some phones it stayed false for minutes while plugged in and charging
     * (dumpsys jobscheduler: "Power connected: true", "Battery charging: false").
     */
    fun fromBatteryIntent(level: Int, scale: Int, plugged: Int): Pair<Int, Boolean>? {
        if (level < 0 || scale <= 0) return null
        val percent = (level * 100 + scale / 2) / scale
        return if (percent in 0..100) percent to (plugged != 0) else null
    }

    fun read(context: Context): Pair<Int, Boolean>? {
        val intent = context.registerReceiver(null, IntentFilter(Intent.ACTION_BATTERY_CHANGED)) ?: return null
        return fromBatteryIntent(
            intent.getIntExtra(BatteryManager.EXTRA_LEVEL, -1),
            intent.getIntExtra(BatteryManager.EXTRA_SCALE, -1),
            intent.getIntExtra(BatteryManager.EXTRA_PLUGGED, 0),
        )
    }

    /** Sends the battery level if it changed or the heartbeat is due (or always, with force).
     *  @param plugged the plug state from a power broadcast, which is newer than read()'s. */
    suspend fun report(context: Context, http: OkHttpClient, settings: SettingsRepository, force: Boolean = false,
                       plugged: Boolean? = null) {
        sending.withLock {
            val s = settings.current()
            if (!s.shareBattery || s.batteryTopic.isBlank()) return@withLock
            val (level, readCharging) = read(context) ?: return@withLock
            val charging = plugged ?: readCharging
            val now = System.currentTimeMillis()
            val same = level == s.lastBatteryLevel && charging == s.lastBatteryCharging
            if (!force && same && now - s.lastBatteryAt < HEARTBEAT_MS) return@withLock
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

    /**
     * Report as soon as the charger is plugged in or out, while the app's process is alive.
     * (Android delivers these two broadcasts only to receivers registered at run time, and a
     * "run when charging" background job never fires on a phone that isn't "considered
     * charging"; when the process is gone, the next background check reports instead.)
     */
    fun watchCharger(context: Context, scope: CoroutineScope, http: () -> OkHttpClient, settings: SettingsRepository) {
        val receiver = object : BroadcastReceiver() {
            override fun onReceive(c: Context, intent: Intent) {
                // The broadcast says what happened. The sticky battery snapshot that read() uses is
                // updated after it, so reading it here still gives the old plug state (seen on real phones).
                val plugged = intent.action == Intent.ACTION_POWER_CONNECTED
                scope.launch { runCatching { report(c.applicationContext, http(), settings, plugged = plugged) } }
            }
        }
        val filter = IntentFilter().apply {
            addAction(Intent.ACTION_POWER_CONNECTED)
            addAction(Intent.ACTION_POWER_DISCONNECTED)
        }
        ContextCompat.registerReceiver(context, receiver, filter, ContextCompat.RECEIVER_NOT_EXPORTED)
    }
}
