package com.gamingziyadx.aiticker.ui

import android.Manifest
import android.content.pm.PackageManager
import android.os.Build
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.ExperimentalFoundationApi
import androidx.compose.foundation.background
import androidx.compose.foundation.combinedClickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyRow
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Star
import androidx.compose.material3.Button
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.FilterChip
import androidx.compose.material3.FilterChipDefaults
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.hapticfeedback.HapticFeedbackType
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalHapticFeedback
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.rememberTextMeasurer
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.core.content.ContextCompat
import androidx.lifecycle.compose.LifecycleResumeEffect
import com.gamingziyadx.aiticker.core.FeedsConfig
import com.gamingziyadx.aiticker.data.Item
import kotlinx.coroutines.delay
import java.time.Instant

fun companyColor(config: FeedsConfig, company: String) = Color(config.companies[company]?.color ?: 0xFFCCCCCC)
fun companyShort(config: FeedsConfig, company: String) = config.companies[company]?.short ?: company.take(5).uppercase()

@Composable
fun CompanyBadge(config: FeedsConfig, company: String, modifier: Modifier = Modifier) {
    val bg = companyColor(config, company)
    Box(
        modifier.clip(RoundedCornerShape(6.dp)).background(bg).padding(horizontal = 6.dp, vertical = 1.dp),
        contentAlignment = Alignment.Center,
    ) {
        Text(companyShort(config, company), color = textOn(bg), fontFamily = Vt323, fontSize = 18.sp, maxLines = 1)
    }
}

/** The hardware LCD's look: latest headline, page-flipped two lines at a time. */
@Composable
fun LcdCard(config: FeedsConfig, item: Item?, now: Instant, pageMillis: Long = 3500) {
    Card(
        colors = CardDefaults.cardColors(containerColor = LcdBlue),
        shape = RoundedCornerShape(14.dp),
        modifier = Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 8.dp),
    ) {
        Column(Modifier.padding(horizontal = 16.dp, vertical = 12.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                if (item != null) {
                    CompanyBadge(config, item.company)
                    Spacer(Modifier.width(8.dp))
                    Text("· " + relativeTime(item.publishedAt, now), color = LcdDim, fontFamily = Vt323, fontSize = 20.sp)
                } else {
                    Text("AI TICKER", color = LcdDim, fontFamily = Vt323, fontSize = 20.sp)
                }
            }
            BoxWithConstraints(Modifier.fillMaxWidth().padding(top = 4.dp)) {
                val measurer = rememberTextMeasurer()
                val style = TextStyle(fontFamily = Vt323, fontSize = 28.sp, color = LcdText)
                val width = constraints.maxWidth
                val text = item?.title ?: "waiting for news..."
                val pages = remember(text, width) {
                    splitLines(text) { measurer.measure(it, style).size.width <= width }.chunked(2)
                }
                var page by remember(text, width) { mutableIntStateOf(0) }
                LaunchedEffect(text, pages.size) {
                    while (pages.size > 1) {
                        delay(pageMillis)
                        page = (page + 1) % pages.size
                    }
                }
                Column {
                    val lines = pages.getOrElse(page) { listOf("") }
                    Text(lines.getOrElse(0) { "" }, style = style, maxLines = 1)
                    Text(lines.getOrElse(1) { " " }, style = style, maxLines = 1)
                }
            }
        }
    }
}

@Composable
fun StatusLine(online: Boolean, syncing: Boolean, lastSyncAt: String?, lastError: String?, now: Instant) {
    val (dot, text) = when {
        syncing -> MaterialTheme.colorScheme.primary to "Syncing…"
        !online -> Color(0xFF8A8FA8) to "Offline · showing saved news"
        lastError != null -> Color(0xFFE5A23C) to "Sync failed · showing saved news (pull to retry)"
        lastSyncAt == null -> Color(0xFF8A8FA8) to "Not synced yet · pull to refresh"
        else -> Color(0xFF4CC38A) to "Synced " + relativeTime(lastSyncAt, now)
    }
    Row(Modifier.padding(horizontal = 20.dp, vertical = 2.dp), verticalAlignment = Alignment.CenterVertically) {
        Box(Modifier.size(8.dp).clip(CircleShape).background(dot))
        Spacer(Modifier.width(8.dp))
        Text(text, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
    }
}

@Composable
fun CompanyChips(config: FeedsConfig, companies: List<String>, selected: String?, onSelect: (String?) -> Unit) {
    LazyRow(
        horizontalArrangement = Arrangement.spacedBy(8.dp),
        contentPadding = androidx.compose.foundation.layout.PaddingValues(horizontal = 16.dp, vertical = 6.dp),
    ) {
        item {
            FilterChip(selected = selected == null, onClick = { onSelect(null) }, label = { Text("All") })
        }
        items(companies, key = { it }) { c ->
            val color = companyColor(config, c)
            FilterChip(
                selected = selected == c,
                onClick = { onSelect(if (selected == c) null else c) },
                label = { Text(c) },
                leadingIcon = { Box(Modifier.size(10.dp).clip(CircleShape).background(color)) },
                colors = FilterChipDefaults.filterChipColors(selectedContainerColor = color, selectedLabelColor = textOn(color)),
            )
        }
    }
}

@OptIn(ExperimentalFoundationApi::class)
@Composable
fun ItemRow(config: FeedsConfig, item: Item, now: Instant, onOpen: () -> Unit, onStar: () -> Unit) {
    val haptic = LocalHapticFeedback.current
    Row(
        Modifier
            .fillMaxWidth()
            .combinedClickable(onClick = onOpen, onLongClick = {
                haptic.performHapticFeedback(HapticFeedbackType.LongPress)
                onStar()
            })
            .padding(horizontal = 16.dp, vertical = 10.dp),
        verticalAlignment = Alignment.Top,
    ) {
        Box(Modifier.width(10.dp).padding(top = 8.dp)) {
            if (!item.read) Box(Modifier.size(7.dp).clip(CircleShape).background(MaterialTheme.colorScheme.primary))
        }
        CompanyBadge(config, item.company, Modifier.padding(top = 1.dp))
        Spacer(Modifier.width(10.dp))
        Column(Modifier.weight(1f)) {
            Text(
                item.title,
                style = MaterialTheme.typography.bodyLarge,
                fontWeight = if (item.read) FontWeight.Normal else FontWeight.SemiBold,
                color = if (item.read) MaterialTheme.colorScheme.onSurfaceVariant else MaterialTheme.colorScheme.onSurface,
                maxLines = 3,
                overflow = TextOverflow.Ellipsis,
            )
            Text(
                "${item.source} · ${relativeTime(item.publishedAt, now)}",
                style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
                maxLines = 1,
                overflow = TextOverflow.Ellipsis,
            )
        }
        if (item.starred) {
            Icon(Icons.Filled.Star, contentDescription = "Starred", tint = Color(0xFFFFC94D),
                modifier = Modifier.padding(start = 8.dp).size(18.dp))
        }
    }
}

@Composable
private fun InfoCard(text: String, extra: String? = null, button: String, onClick: () -> Unit) {
    Card(
        colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.secondaryContainer),
        modifier = Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 6.dp),
    ) {
        Column(Modifier.padding(14.dp)) {
            Text(text, style = MaterialTheme.typography.bodyMedium)
            if (extra != null) {
                Text(extra, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant,
                    modifier = Modifier.padding(top = 6.dp))
            }
            Row(Modifier.fillMaxWidth().padding(top = 8.dp), horizontalArrangement = Arrangement.End) {
                Button(onClick = onClick) { Text(button) }
            }
        }
    }
}

/** Android 13+: one-line explanation, then the system permission prompt. */
@Composable
fun NotificationPermissionCard() {
    if (Build.VERSION.SDK_INT < 33) return
    val context = LocalContext.current
    fun granted() = ContextCompat.checkSelfPermission(context, Manifest.permission.POST_NOTIFICATIONS) ==
        PackageManager.PERMISSION_GRANTED
    var isGranted by remember { mutableStateOf(granted()) }
    LifecycleResumeEffect(Unit) {
        isGranted = granted()
        onPauseOrDispose { }
    }
    val launcher = rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) { isGranted = it }
    if (!isGranted) {
        InfoCard("Allow notifications so AI Ticker can tell you when there's new AI news.", button = "Allow") {
            launcher.launch(Manifest.permission.POST_NOTIFICATIONS)
        }
    }
}

/** Shown while battery optimization can delay background checks. */
@Composable
fun BatteryCard() {
    val context = LocalContext.current
    var optimized by remember { mutableStateOf(Battery.isOptimized(context)) }
    LifecycleResumeEffect(Unit) {
        optimized = Battery.isOptimized(context)
        onPauseOrDispose { }
    }
    if (optimized) {
        InfoCard(
            "Battery optimization is on for AI Ticker, so background checks may be delayed.",
            extra = Battery.vendorHint(),
            button = "Allow background",
        ) { Battery.requestExemption(context) }
    }
}

@Composable
fun EmptyState(text: String) {
    Box(Modifier.fillMaxWidth().padding(32.dp), contentAlignment = Alignment.Center) {
        Text(text, style = MaterialTheme.typography.bodyMedium, color = MaterialTheme.colorScheme.onSurfaceVariant)
    }
}

@Composable
fun SmallTextButton(text: String, onClick: () -> Unit) = TextButton(onClick = onClick) { Text(text) }
