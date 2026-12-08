package com.gamingziyadx.aiticker.sync

import android.content.Context
import androidx.work.Constraints
import androidx.work.CoroutineWorker
import androidx.work.ExistingPeriodicWorkPolicy
import androidx.work.NetworkType
import androidx.work.PeriodicWorkRequestBuilder
import androidx.work.WorkManager
import androidx.work.WorkerParameters
import com.gamingziyadx.aiticker.AiTickerApp
import com.gamingziyadx.aiticker.data.BatteryReporter
import java.util.concurrent.TimeUnit

/** Background sync (WorkManager): runs every 15/30/60 min when a network is available. */
class SyncWorker(context: Context, params: WorkerParameters) : CoroutineWorker(context, params) {
    override suspend fun doWork(): Result {
        val app = applicationContext as AiTickerApp
        try {   // on its own: a failed news sync must not stop the battery report, nor the reverse
            BatteryReporter.report(app, app.sync.http, app.settings)
        } catch (e: Exception) {
        }
        return try {
            app.sync.sync(notify = true)
            Result.success()
        } catch (e: Exception) {
            Result.retry()
        }
    }

    companion object {
        private const val NAME = "periodic-sync"

        fun schedule(context: Context, minutes: Int, wifiOnly: Boolean) {
            val constraints = Constraints.Builder()
                .setRequiredNetworkType(if (wifiOnly) NetworkType.UNMETERED else NetworkType.CONNECTED)
                .build()
            val request = PeriodicWorkRequestBuilder<SyncWorker>(minutes.toLong().coerceAtLeast(15), TimeUnit.MINUTES)
                .setConstraints(constraints)
                .build()
            WorkManager.getInstance(context)
                .enqueueUniquePeriodicWork(NAME, ExistingPeriodicWorkPolicy.UPDATE, request)
        }
    }
}
