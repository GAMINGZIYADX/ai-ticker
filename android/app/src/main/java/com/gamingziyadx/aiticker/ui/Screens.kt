package com.gamingziyadx.aiticker.ui

import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.SegmentedButton
import androidx.compose.material3.SegmentedButtonDefaults
import androidx.compose.material3.SingleChoiceSegmentedButtonRow
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.material3.pulltorefresh.PullToRefreshBox
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.lifecycle.compose.LifecycleResumeEffect
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.gamingziyadx.aiticker.BuildConfigInfo
import com.gamingziyadx.aiticker.data.AppSettings

// ------------------------------------------------------------------ Feed
@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun FeedScreen(vm: MainViewModel) {
    val context = LocalContext.current
    val items by vm.feed.collectAsStateWithLifecycle()
    val chips by vm.chipCompanies.collectAsStateWithLifecycle()
    // (layout: LATEST ticker strip, status, cards, section tabs, lead story, story list)
    val filter by vm.companyFilter.collectAsStateWithLifecycle()
    val syncing by vm.syncing.collectAsStateWithLifecycle()
    val online by vm.online.collectAsStateWithLifecycle()
    val settings by vm.settings.collectAsStateWithLifecycle()
    val now by vm.clock.collectAsStateWithLifecycle()

    PullToRefreshBox(isRefreshing = syncing, onRefresh = vm::refresh, modifier = Modifier.fillMaxSize()) {
        LazyColumn(Modifier.fillMaxSize(), contentPadding = PaddingValues(bottom = 16.dp)) {
            item(key = "ticker") { TickerStrip(items.take(6)) }
            item(key = "status") { StatusLine(online, syncing, settings.lastSyncAt, settings.lastSyncError, now) }
            item(key = "perm") { NotificationPermissionCard() }
            item(key = "battery") { BatteryCard() }
            item(key = "tabs") { SectionTabs(vm.config, chips, filter) { vm.companyFilter.value = it } }
            if (items.isEmpty()) {
                item(key = "empty") {
                    EmptyState(if (syncing) "Fetching news…" else "No headlines yet. Pull down to refresh.")
                }
            }
            // Lead story: the newest item that has a photo (else simply the newest)
            val lead = items.take(8).firstOrNull { !it.imageUrl.isNullOrEmpty() } ?: items.firstOrNull()
            if (lead != null) {
                item(key = "lead:" + lead.id) {
                    LeadStory(vm.config, lead, now, onOpen = { vm.open(context, lead) }, onStar = { vm.toggleStar(lead) })
                }
            }
            items(items.filter { it.id != lead?.id }, key = { it.id }) { item ->
                StoryRow(vm.config, item, now, onOpen = { vm.open(context, item) }, onStar = { vm.toggleStar(item) })
            }
        }
    }
}

// --------------------------------------------------------------- Starred
@Composable
fun StarredScreen(vm: MainViewModel) {
    val context = LocalContext.current
    val items by vm.starred.collectAsStateWithLifecycle()
    val now by vm.clock.collectAsStateWithLifecycle()
    LazyColumn(Modifier.fillMaxSize()) {
        if (items.isEmpty()) item { EmptyState("Long-press a headline to star it.") }
        items(items, key = { it.id }) { item ->
            StoryRow(vm.config, item, now, onOpen = { vm.open(context, item) }, onStar = { vm.toggleStar(item) })
        }
    }
}

// -------------------------------------------------------------- Settings
@Composable
private fun SectionTitle(text: String) {
    Text(text.uppercase(), fontWeight = androidx.compose.ui.text.font.FontWeight.Black, fontSize = 13.sp,
        letterSpacing = 1.sp, color = MaterialTheme.colorScheme.primary,
        modifier = Modifier.padding(start = 20.dp, top = 22.dp, bottom = 4.dp))
}

@Composable
private fun SwitchRow(title: String, subtitle: String? = null, checked: Boolean, enabled: Boolean = true,
                      onChange: (Boolean) -> Unit) {
    Row(
        Modifier.fillMaxWidth().clickable(enabled = enabled) { onChange(!checked) }.padding(horizontal = 20.dp, vertical = 10.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Column(Modifier.weight(1f)) {
            Text(title, style = MaterialTheme.typography.bodyLarge)
            if (subtitle != null) Text(subtitle, style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant)
        }
        Switch(checked = checked, onCheckedChange = onChange, enabled = enabled)
    }
}

@Composable
private fun <T> ChoiceRow(title: String, choices: List<T>, selected: T, label: (T) -> String, onSelect: (T) -> Unit) {
    Column(Modifier.padding(horizontal = 20.dp, vertical = 8.dp)) {
        Text(title, style = MaterialTheme.typography.bodyLarge, modifier = Modifier.padding(bottom = 6.dp))
        SingleChoiceSegmentedButtonRow(Modifier.fillMaxWidth()) {
            choices.forEachIndexed { i, c ->
                SegmentedButton(
                    selected = c == selected,
                    onClick = { onSelect(c) },
                    shape = SegmentedButtonDefaults.itemShape(index = i, count = choices.size),
                ) { Text(label(c)) }
            }
        }
    }
}

@Composable
private fun Stepper(title: String, value: String, subtitle: String? = null, onMinus: () -> Unit, onPlus: () -> Unit) {
    Row(Modifier.fillMaxWidth().padding(horizontal = 20.dp, vertical = 6.dp), verticalAlignment = Alignment.CenterVertically) {
        Column(Modifier.weight(1f)) {
            Text(title, style = MaterialTheme.typography.bodyLarge)
            if (subtitle != null) Text(subtitle, style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant)
        }
        SmallTextButton("−", onMinus)
        Text(value, fontWeight = androidx.compose.ui.text.font.FontWeight.Bold, fontSize = 18.sp, modifier = Modifier.width(64.dp),
            textAlign = androidx.compose.ui.text.style.TextAlign.Center)
        SmallTextButton("+", onPlus)
    }
}

@Composable
fun SettingsScreen(vm: MainViewModel, onFeedHealth: () -> Unit) {
    val s by vm.settings.collectAsStateWithLifecycle()
    val context = LocalContext.current
    var batteryOptimized by remember { mutableStateOf(Battery.isOptimized(context)) }
    LifecycleResumeEffect(Unit) {
        batteryOptimized = Battery.isOptimized(context)
        onPauseOrDispose { }
    }
    val hnDefault = vm.config.hn.minPoints

    LazyColumn(Modifier.fillMaxSize(), contentPadding = PaddingValues(bottom = 24.dp)) {
        item { SectionTitle("Sync") }
        item {
            ChoiceRow("Check for news every", AppSettings.SYNC_CHOICES, s.syncMinutes, { "$it min" }, vm::setSyncMinutes)
        }
        item {
            SwitchRow("Only on Wi-Fi", "A sync uses about 0.5 MB (about 45 MB/day at 15 min)", s.wifiOnly, onChange = vm::setWifiOnly)
        }
        item {
            Row(Modifier.fillMaxWidth().clickable(onClick = onFeedHealth).padding(horizontal = 20.dp, vertical = 14.dp)) {
                Column(Modifier.weight(1f)) {
                    Text("Feed health", style = MaterialTheme.typography.bodyLarge)
                    Text("Last success / failure of every source", style = MaterialTheme.typography.bodySmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant)
                }
                Text("›", fontSize = 22.sp)
            }
        }

        item { SectionTitle("Notifications") }
        item {
            SwitchRow("Quiet hours", "No notifications in this window; news still syncs", s.quietHours, onChange = vm::setQuietHours)
        }
        if (s.quietHours) {
            item {
                Stepper("From", "%02d:00".format(s.quietStartHour),
                    onMinus = { vm.setQuietStart((s.quietStartHour + 23) % 24) },
                    onPlus = { vm.setQuietStart((s.quietStartHour + 1) % 24) })
            }
            item {
                Stepper("Until", "%02d:00".format(s.quietEndHour),
                    onMinus = { vm.setQuietEnd((s.quietEndHour + 23) % 24) },
                    onPlus = { vm.setQuietEnd((s.quietEndHour + 1) % 24) })
            }
        }
        item {
            SwitchRow(
                "Battery optimization",
                if (batteryOptimized) "On: background checks may be delayed. Tap to allow." else "Off: background checks run on time",
                checked = !batteryOptimized,
                onChange = { Battery.requestExemption(context) },
            )
        }

        item { SectionTitle("PC LCD") }
        item {
            val last = if (s.lastBatteryLevel < 0) "Not sent yet." else {
                val at = java.time.Instant.ofEpochMilli(s.lastBatteryAt).atZone(java.time.ZoneId.systemDefault())
                "Last sent: ${s.lastBatteryLevel}%${if (s.lastBatteryCharging) " charging" else ""} at " +
                    java.time.format.DateTimeFormatter.ofPattern("HH:mm").format(at) + "."
            }
            val noTopic = s.batteryTopic.isBlank()
            SwitchRow(
                "Send battery level to the PC",
                if (noTopic) "Needs a topic: set aiticker.phoneTopic in android/local.properties and rebuild." else
                    "Shown by the LCD Studio. Sent through ntfy.sh with each background check" +
                        (if (s.wifiOnly) ", so only on Wi-Fi" else "") + ". $last",
                s.shareBattery && !noTopic,
                enabled = !noTopic,
                onChange = vm::setShareBattery,
            )
        }
        if (s.shareBattery && s.batteryTopic.isNotBlank()) item {
            Row(Modifier.fillMaxWidth().padding(horizontal = 20.dp, vertical = 4.dp)) {
                OutlinedButton(onClick = { vm.reportBattery(force = true) }) { Text("Send now") }
            }
        }

        item { SectionTitle("Hacker News") }
        item {
            val points = s.hnMinPoints ?: hnDefault
            Stepper("Minimum points", "$points", "Stories mentioning a tracked company count from ${vm.config.hn.keywordMinPoints}",
                onMinus = { vm.setHnMinPoints((points - 10).coerceAtLeast(50)) },
                onPlus = { vm.setHnMinPoints((points + 10).coerceAtMost(1000)) })
        }

        item { SectionTitle("Companies") }
        item {
            Row(Modifier.fillMaxWidth().padding(horizontal = 20.dp), horizontalArrangement = Arrangement.End) {
                Text("Show", style = MaterialTheme.typography.labelMedium, modifier = Modifier.width(64.dp))
                Text("Notify", style = MaterialTheme.typography.labelMedium, modifier = Modifier.width(56.dp))
            }
        }
        items(vm.config.companies.values.toList(), key = { it.name }) { c ->
            val shown = c.name !in s.hiddenCompanies
            val canNotify = c.category != "news"
            Row(Modifier.fillMaxWidth().padding(horizontal = 20.dp, vertical = 2.dp), verticalAlignment = Alignment.CenterVertically) {
                Box(Modifier.size(12.dp).clip(CircleShape).background(Color(c.color)))
                Spacer(Modifier.width(10.dp))
                Column(Modifier.weight(1f)) {
                    Text(c.name, style = MaterialTheme.typography.bodyLarge)
                    if (!canNotify) Text("News site: feed only", style = MaterialTheme.typography.bodySmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant)
                }
                Switch(checked = shown, onCheckedChange = { vm.setCompanyShown(c.name, it) })
                Spacer(Modifier.width(8.dp))
                Switch(checked = canNotify && shown && c.name !in s.mutedCompanies, enabled = canNotify && shown,
                    onCheckedChange = { vm.setCompanyNotify(c.name, it) })
            }
        }

        item { SectionTitle("Data") }
        item {
            ChoiceRow("Keep news for", AppSettings.RETENTION_CHOICES, s.retentionDays, { "${it}d" }, vm::setRetentionDays)
        }
        item {
            ChoiceRow("Keep at most", AppSettings.MAX_ITEM_CHOICES, s.maxItems, { "$it" }, vm::setMaxItems)
        }
        item {
            Row(Modifier.fillMaxWidth().padding(horizontal = 20.dp, vertical = 10.dp)) {
                OutlinedButton(onClick = { vm.markAllRead() }) { Text("Mark all read") }
            }
        }
        item {
            Text("AI Ticker ${BuildConfigInfo.versionName(context)} · starred items are never deleted",
                style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant,
                modifier = Modifier.padding(20.dp))
        }
    }
}

// ----------------------------------------------------------- Feed health
@Composable
fun FeedHealthScreen(vm: MainViewModel) {
    val feeds by vm.feedHealth.collectAsStateWithLifecycle()
    val now by vm.clock.collectAsStateWithLifecycle()
    LazyColumn(Modifier.fillMaxSize(), contentPadding = PaddingValues(vertical = 8.dp)) {
        if (feeds.isEmpty()) item { EmptyState("No sync has run yet.") }
        items(feeds, key = { it.url }) { f ->
            val failing = f.lastFailureAt != null && (f.lastSuccessAt == null || f.lastFailureAt > f.lastSuccessAt)
            Row(Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 8.dp), verticalAlignment = Alignment.Top) {
                Box(Modifier.padding(top = 6.dp).size(10.dp).clip(CircleShape)
                    .background(if (failing) Color(0xFFE5674C) else Color(0xFF4CC38A)))
                Spacer(Modifier.width(12.dp))
                Column(Modifier.weight(1f)) {
                    Text(f.name, style = MaterialTheme.typography.bodyLarge)
                    Text("${f.company} · ok ${relativeTime(f.lastSuccessAt, now)}" +
                        (f.lastCount?.let { " · $it items" } ?: ""),
                        style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
                    if (failing) Text("failed ${relativeTime(f.lastFailureAt, now)}: ${f.lastError}",
                        style = MaterialTheme.typography.bodySmall, color = Color(0xFFE5674C), maxLines = 3)
                }
            }
            HorizontalDivider(color = MaterialTheme.colorScheme.outlineVariant)
        }
    }
}
