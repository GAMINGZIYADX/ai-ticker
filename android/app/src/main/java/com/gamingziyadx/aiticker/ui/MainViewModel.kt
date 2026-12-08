package com.gamingziyadx.aiticker.ui

import android.app.Application
import android.content.Context
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import com.gamingziyadx.aiticker.AiTickerApp
import com.gamingziyadx.aiticker.core.FeedsConfig
import com.gamingziyadx.aiticker.data.AppSettings
import com.gamingziyadx.aiticker.data.BatteryReporter
import com.gamingziyadx.aiticker.data.FeedState
import com.gamingziyadx.aiticker.data.Item
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.SharingStarted
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.combine
import kotlinx.coroutines.flow.flow
import kotlinx.coroutines.flow.stateIn
import kotlinx.coroutines.launch
import java.time.Instant

class MainViewModel(application: Application) : AndroidViewModel(application) {
    private val app = application as AiTickerApp
    private val dao = app.db.items()
    val config: FeedsConfig = app.baseConfig

    val settings: StateFlow<AppSettings> = app.settings.flow.stateIn(viewModelScope, SharingStarted.Eagerly, AppSettings())
    val companyFilter = MutableStateFlow<String?>(null)
    val syncing = MutableStateFlow(false)
    val online: StateFlow<Boolean> = onlineFlow(application).stateIn(viewModelScope, SharingStarted.Eagerly, true)

    /** Re-emits every 30 s so "3 min ago" labels stay current. */
    val clock: StateFlow<Instant> = flow { while (true) { emit(Instant.now()); delay(30_000) } }
        .stateIn(viewModelScope, SharingStarted.WhileSubscribed(5_000), Instant.now())

    private val all = dao.observeLatest(AppSettings.MAX_ITEM_CHOICES.max())

    /** Feed list: hidden companies removed, then the chip filter applied. */
    val feed: StateFlow<List<Item>> = combine(all, settings, companyFilter) { items, s, filter ->
        items.filter { it.company !in s.hiddenCompanies && (filter == null || it.company == filter) }
    }.stateIn(viewModelScope, SharingStarted.WhileSubscribed(5_000), emptyList())

    /** Companies that have items (chip row), in feeds.json order. */
    val chipCompanies: StateFlow<List<String>> = combine(all, settings) { items, s ->
        val present = items.map { it.company }.toSet()
        (config.companies.keys + present).distinct().filter { it in present && it !in s.hiddenCompanies }
    }.stateIn(viewModelScope, SharingStarted.WhileSubscribed(5_000), emptyList())

    val starred: StateFlow<List<Item>> = dao.observeStarred()
        .stateIn(viewModelScope, SharingStarted.WhileSubscribed(5_000), emptyList())

    val feedHealth: StateFlow<List<FeedState>> = app.db.feeds().observeAll()
        .stateIn(viewModelScope, SharingStarted.WhileSubscribed(5_000), emptyList())

    fun refresh() {
        reportBattery()
        if (syncing.value) return
        viewModelScope.launch {
            syncing.value = true
            try {
                app.sync.sync(notify = false)   // the app is open: new items show in the list, no notifications
            } catch (e: Exception) {
                // never a full-screen error: the status line shows the problem, saved items stay
            } finally {
                syncing.value = false
            }
        }
    }

    fun open(context: Context, item: Item) {
        if (item.url.isNotEmpty()) openArticle(context, item.url)
        viewModelScope.launch(Dispatchers.IO) { dao.markRead(item.id) }
    }

    fun toggleStar(item: Item) = viewModelScope.launch(Dispatchers.IO) { dao.setStarred(item.id, !item.starred) }
    fun markAllRead() = viewModelScope.launch(Dispatchers.IO) { dao.markAllRead() }

    fun setCompanyShown(c: String, on: Boolean) = viewModelScope.launch { app.settings.setCompanyShown(c, on) }
    fun setCompanyNotify(c: String, on: Boolean) = viewModelScope.launch { app.settings.setCompanyNotify(c, on) }
    fun setHnMinPoints(v: Int) = viewModelScope.launch { app.settings.setHnMinPoints(v) }
    fun setSyncMinutes(v: Int) = viewModelScope.launch { app.settings.setSyncMinutes(v) }
    fun setWifiOnly(v: Boolean) = viewModelScope.launch { app.settings.setWifiOnly(v) }
    fun setQuietHours(v: Boolean) = viewModelScope.launch { app.settings.setQuietHours(v) }
    fun setQuietStart(h: Int) = viewModelScope.launch { app.settings.setQuietStart(h) }
    fun setQuietEnd(h: Int) = viewModelScope.launch { app.settings.setQuietEnd(h) }
    fun setRetentionDays(v: Int) = viewModelScope.launch { app.settings.setRetentionDays(v) }
    fun setMaxItems(v: Int) = viewModelScope.launch { app.settings.setMaxItems(v) }

    /** Battery level -> the PC's LCD. Errors stay quiet: the Settings row shows the last send. */
    fun reportBattery(force: Boolean = false) = viewModelScope.launch {
        runCatching { BatteryReporter.report(app, app.sync.http, app.settings, force) }
    }

    fun setShareBattery(v: Boolean) = viewModelScope.launch {
        app.settings.setShareBattery(v)
        if (v) runCatching { BatteryReporter.report(app, app.sync.http, app.settings, force = true) }
    }
}
