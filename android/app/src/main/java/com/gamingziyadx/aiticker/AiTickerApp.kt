package com.gamingziyadx.aiticker

import android.app.Application
import com.gamingziyadx.aiticker.core.FeedsConfig
import com.gamingziyadx.aiticker.data.AppDatabase
import com.gamingziyadx.aiticker.data.AppSettings
import com.gamingziyadx.aiticker.data.BatteryReporter
import com.gamingziyadx.aiticker.data.SettingsRepository
import com.gamingziyadx.aiticker.data.SyncEngine
import com.gamingziyadx.aiticker.notify.Notifier
import com.gamingziyadx.aiticker.sync.SyncWorker
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.flow.distinctUntilChanged
import kotlinx.coroutines.flow.map
import kotlinx.coroutines.launch

/** App-wide singletons (no DI framework needed at this size). */
class AiTickerApp : Application() {
    val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)
    lateinit var db: AppDatabase
    lateinit var settings: SettingsRepository
    lateinit var notifier: Notifier
    lateinit var sync: SyncEngine

    /** feeds.json from the APK assets (copied from the repo root at build time). */
    val baseConfig: FeedsConfig by lazy {
        FeedsConfig.parse(assets.open("feeds.json").bufferedReader().use { it.readText() })
    }

    fun config(s: AppSettings): FeedsConfig {
        val json = assets.open("feeds.json").bufferedReader().use { it.readText() }
        return FeedsConfig.parse(json) { hn -> s.hnMinPoints?.let { hn.copy(minPoints = it) } ?: hn }
    }

    override fun onCreate() {
        super.onCreate()
        db = AppDatabase.create(this)
        settings = SettingsRepository(this)
        notifier = Notifier(this)
        sync = SyncEngine(this, db, settings, notifier, ::config)
        notifier.createChannels(baseConfig)
        BatteryReporter.watchCharger(this, scope, { sync.http }, settings)

        // (Re)schedule the background sync whenever its settings change (UPDATE keeps the timer if unchanged).
        scope.launch {
            settings.flow.map { it.syncMinutes to it.wifiOnly }.distinctUntilChanged().collect { (minutes, wifi) ->
                SyncWorker.schedule(this@AiTickerApp, minutes, wifi)
            }
        }
    }
}
