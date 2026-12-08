package com.gamingziyadx.aiticker.data

import android.content.Context
import androidx.datastore.preferences.core.Preferences
import androidx.datastore.preferences.core.booleanPreferencesKey
import androidx.datastore.preferences.core.edit
import androidx.datastore.preferences.core.intPreferencesKey
import androidx.datastore.preferences.core.stringPreferencesKey
import androidx.datastore.preferences.core.stringSetPreferencesKey
import androidx.datastore.preferences.preferencesDataStore
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.flow.map

private val Context.dataStore by preferencesDataStore(name = "settings")

/** Every tweakable value of the Android app (defaults from PLAN.md). */
data class AppSettings(
    val hiddenCompanies: Set<String> = emptySet(),   // not shown in the feed
    val mutedCompanies: Set<String> = emptySet(),    // shown, but never notified
    val hnMinPoints: Int? = null,                    // null = feeds.json value
    val syncMinutes: Int = 15,                       // 15 / 30 / 60 (15 is Android's minimum)
    val wifiOnly: Boolean = false,
    val quietHours: Boolean = true,          // on by default: no buzzing at night
    val quietStartHour: Int = 23,
    val quietEndHour: Int = 8,
    val retentionDays: Int = 30,
    val maxItems: Int = 2000,
    val lastSyncAt: String? = null,                  // last successful sync (ISO UTC)
    val lastSyncError: String? = null,
) {
    fun inQuietHours(hour: Int): Boolean = quietHours && when {
        quietStartHour == quietEndHour -> false
        quietStartHour < quietEndHour -> hour in quietStartHour until quietEndHour
        else -> hour >= quietStartHour || hour < quietEndHour
    }

    companion object {
        val SYNC_CHOICES = listOf(15, 30, 60)
        val RETENTION_CHOICES = listOf(7, 14, 30, 60, 90)
        val MAX_ITEM_CHOICES = listOf(500, 1000, 2000, 5000)
    }
}

class SettingsRepository(private val context: Context) {
    private object K {
        val hidden = stringSetPreferencesKey("hidden_companies")
        val muted = stringSetPreferencesKey("muted_companies")
        val hnMin = intPreferencesKey("hn_min_points")
        val sync = intPreferencesKey("sync_minutes")
        val wifi = booleanPreferencesKey("wifi_only")
        val quiet = booleanPreferencesKey("quiet_hours")
        val quietStart = intPreferencesKey("quiet_start_hour")
        val quietEnd = intPreferencesKey("quiet_end_hour")
        val retention = intPreferencesKey("retention_days")
        val maxItems = intPreferencesKey("max_items")
        val lastSync = stringPreferencesKey("last_sync_at")
        val lastError = stringPreferencesKey("last_sync_error")
    }

    val flow: Flow<AppSettings> = context.dataStore.data.map(::read)

    suspend fun current(): AppSettings = flow.first()

    private fun read(p: Preferences): AppSettings {
        val d = AppSettings()
        return AppSettings(
            hiddenCompanies = p[K.hidden] ?: d.hiddenCompanies,
            mutedCompanies = p[K.muted] ?: d.mutedCompanies,
            hnMinPoints = p[K.hnMin],
            syncMinutes = p[K.sync] ?: d.syncMinutes,
            wifiOnly = p[K.wifi] ?: d.wifiOnly,
            quietHours = p[K.quiet] ?: d.quietHours,
            quietStartHour = p[K.quietStart] ?: d.quietStartHour,
            quietEndHour = p[K.quietEnd] ?: d.quietEndHour,
            retentionDays = p[K.retention] ?: d.retentionDays,
            maxItems = p[K.maxItems] ?: d.maxItems,
            lastSyncAt = p[K.lastSync],
            lastSyncError = p[K.lastError],
        )
    }

    suspend fun setCompanyShown(company: String, shown: Boolean) = context.dataStore.edit {
        val set = (it[K.hidden] ?: emptySet()).toMutableSet()
        if (shown) set -= company else set += company
        it[K.hidden] = set
    }

    suspend fun setCompanyNotify(company: String, notify: Boolean) = context.dataStore.edit {
        val set = (it[K.muted] ?: emptySet()).toMutableSet()
        if (notify) set -= company else set += company
        it[K.muted] = set
    }

    suspend fun setHnMinPoints(v: Int) = context.dataStore.edit { it[K.hnMin] = v }
    suspend fun setSyncMinutes(v: Int) = context.dataStore.edit { it[K.sync] = v }
    suspend fun setWifiOnly(v: Boolean) = context.dataStore.edit { it[K.wifi] = v }
    suspend fun setQuietHours(v: Boolean) = context.dataStore.edit { it[K.quiet] = v }
    suspend fun setQuietStart(h: Int) = context.dataStore.edit { it[K.quietStart] = h }
    suspend fun setQuietEnd(h: Int) = context.dataStore.edit { it[K.quietEnd] = h }
    suspend fun setRetentionDays(v: Int) = context.dataStore.edit { it[K.retention] = v }
    suspend fun setMaxItems(v: Int) = context.dataStore.edit { it[K.maxItems] = v }

    suspend fun recordSync(at: String?, error: String?) = context.dataStore.edit {
        if (at != null) it[K.lastSync] = at
        if (error != null) it[K.lastError] = error else it.remove(K.lastError)
    }
}
