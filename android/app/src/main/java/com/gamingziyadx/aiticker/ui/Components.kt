package com.gamingziyadx.aiticker.ui

import android.Manifest
import android.content.pm.PackageManager
import android.os.Build
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.ExperimentalFoundationApi
import androidx.compose.foundation.MarqueeSpacing
import androidx.compose.foundation.background
import androidx.compose.foundation.basicMarquee
import androidx.compose.foundation.clickable
import androidx.compose.foundation.combinedClickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.aspectRatio
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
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
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.HorizontalDivider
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
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalHapticFeedback
import androidx.compose.ui.text.SpanStyle
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.buildAnnotatedString
import androidx.compose.ui.text.withStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.rememberTextMeasurer
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.core.content.ContextCompat
import androidx.lifecycle.compose.LifecycleResumeEffect
import coil3.compose.AsyncImage
import com.gamingziyadx.aiticker.core.FeedsConfig
import com.gamingziyadx.aiticker.core.Iso
import com.gamingziyadx.aiticker.data.Item
import kotlinx.coroutines.delay
import java.time.Duration
import java.time.Instant

fun companyColor(config: FeedsConfig, company: String) = Color(config.companies[company]?.color ?: 0xFF777777)
fun companyShort(config: FeedsConfig, company: String) = config.companies[company]?.short ?: company.take(5).uppercase()

/** "NEW": unread and fetched within the last 2 hours. */
fun isFresh(item: Item, now: Instant): Boolean = !item.read && try {
    Duration.between(Iso.parse(item.fetchedAt), now) < Duration.ofHours(2)
} catch (e: Exception) { false }

/** Small caps company label in the company's color (the "kicker" above a headline). */
@Composable
fun Kicker(config: FeedsConfig, item: Item, now: Instant) {
    Row(verticalAlignment = Alignment.CenterVertically) {
        if (isFresh(item, now)) {
            Box(Modifier.clip(RoundedCornerShape(2.dp)).background(NewsRed).padding(horizontal = 5.dp, vertical = 1.dp)) {
                Text("NEW", color = Color.White, style = MaterialTheme.typography.labelSmall)
            }
            Spacer(Modifier.width(6.dp))
        }
        Text(item.company.uppercase(), color = labelColor(companyColor(config, item.company)),
            style = MaterialTheme.typography.labelSmall, maxLines = 1)
    }
}

@Composable
private fun Meta(item: Item, now: Instant) {
    Row(verticalAlignment = Alignment.CenterVertically) {
        Text("${item.source} · ${relativeTime(item.publishedAt, now)}", style = MaterialTheme.typography.bodySmall,
            color = MaterialTheme.colorScheme.onSurfaceVariant, maxLines = 1, overflow = TextOverflow.Ellipsis,
            modifier = Modifier.weight(1f, fill = false))
        if (item.starred) {
            Icon(Icons.Filled.Star, contentDescription = "Starred", tint = Color(0xFFF2A900),
                modifier = Modifier.padding(start = 6.dp).size(14.dp))
        }
    }
}

/** Article photo; collapses to nothing if it can't be loaded. */
@Composable
fun NewsImage(url: String?, modifier: Modifier) {
    if (url.isNullOrEmpty()) return
    var failed by remember(url) { mutableStateOf(false) }
    if (failed) return
    AsyncImage(
        model = url,
        contentDescription = null,
        contentScale = ContentScale.Crop,
        onError = { failed = true },
        modifier = modifier.background(PaperAlt),
    )
}

/** Broadcast-style "LATEST" crawl: the newest headlines slide right-to-left in a continuous loop
 *  (VT323 on LCD blue, a nod to the hardware ticker). */
@OptIn(ExperimentalFoundationApi::class)
@Composable
fun TickerStrip(items: List<Item>) {
    Row(Modifier.fillMaxWidth().background(LcdBlue).height(40.dp), verticalAlignment = Alignment.CenterVertically) {
        Box(Modifier.background(NewsRed).height(40.dp).padding(horizontal = 10.dp), contentAlignment = Alignment.Center) {
            Text("LATEST", color = Color.White, fontWeight = FontWeight.Black, fontSize = 13.sp, letterSpacing = 1.sp)
        }
        val crawl = remember(items.map { it.id }) {
            buildAnnotatedString {
                if (items.isEmpty()) append("waiting for news...")
                items.forEachIndexed { i, item ->
                    if (i > 0) withStyle(SpanStyle(color = NewsRed)) { append("   ●   ") }
                    withStyle(SpanStyle(color = LcdDim)) { append(item.company.uppercase() + ": ") }
                    append(item.title)
                }
            }
        }
        Text(
            crawl,
            style = TextStyle(fontFamily = Vt323, fontSize = 24.sp, color = LcdText),
            maxLines = 1,
            modifier = Modifier
                .weight(1f)
                .padding(start = 12.dp)
                .basicMarquee(
                    iterations = Int.MAX_VALUE,
                    initialDelayMillis = 800,
                    repeatDelayMillis = 0,
                    spacing = MarqueeSpacing(64.dp),
                    velocity = 55.dp,
                ),
        )
    }
}

/** Section bar: TOP STORIES + one tab per company, red underline on the active one. */
@Composable
fun SectionTabs(config: FeedsConfig, companies: List<String>, selected: String?, onSelect: (String?) -> Unit) {
    Column {
        LazyRow(contentPadding = PaddingValues(horizontal = 8.dp)) {
            item { SectionTab("TOP STORIES", selected == null) { onSelect(null) } }
            items(companies, key = { it }) { c -> SectionTab(c.uppercase(), selected == c) { onSelect(if (selected == c) null else c) } }
        }
        HorizontalDivider(color = Rule)
    }
}

@Composable
private fun SectionTab(label: String, active: Boolean, onClick: () -> Unit) {
    Column(Modifier.clickable(onClick = onClick).padding(horizontal = 10.dp), horizontalAlignment = Alignment.CenterHorizontally) {
        Text(label, fontSize = 13.sp, fontWeight = if (active) FontWeight.Black else FontWeight.SemiBold,
            letterSpacing = 0.5.sp, color = if (active) Ink else InkMuted, modifier = Modifier.padding(top = 12.dp, bottom = 9.dp))
        Box(Modifier.height(3.dp).width(if (active) 28.dp else 0.dp).background(NewsRed))
    }
}

/** The big lead story at the top of the feed. */
@OptIn(ExperimentalFoundationApi::class)
@Composable
fun LeadStory(config: FeedsConfig, item: Item, now: Instant, onOpen: () -> Unit, onStar: () -> Unit) {
    val haptic = LocalHapticFeedback.current
    Column(Modifier.fillMaxWidth().combinedClickable(onClick = onOpen, onLongClick = {
        haptic.performHapticFeedback(HapticFeedbackType.LongPress)
        onStar()
    })) {
        NewsImage(item.imageUrl, Modifier.fillMaxWidth().aspectRatio(16f / 9f))
        Column(Modifier.padding(horizontal = 16.dp, vertical = 12.dp)) {
            Kicker(config, item, now)
            Text(item.title, style = MaterialTheme.typography.headlineSmall, color = Ink,
                modifier = Modifier.padding(top = 4.dp, bottom = 6.dp), maxLines = 4, overflow = TextOverflow.Ellipsis)
            Meta(item, now)
        }
        HorizontalDivider(color = Rule, thickness = 6.dp)
    }
}

/** A regular story: kicker, bold headline, meta; thumbnail on the right when there is a photo. */
@OptIn(ExperimentalFoundationApi::class)
@Composable
fun StoryRow(config: FeedsConfig, item: Item, now: Instant, onOpen: () -> Unit, onStar: () -> Unit) {
    val haptic = LocalHapticFeedback.current
    Column(Modifier.fillMaxWidth().combinedClickable(onClick = onOpen, onLongClick = {
        haptic.performHapticFeedback(HapticFeedbackType.LongPress)
        onStar()
    })) {
        Row(Modifier.padding(horizontal = 16.dp, vertical = 12.dp), verticalAlignment = Alignment.Top) {
            Column(Modifier.weight(1f)) {
                Kicker(config, item, now)
                Text(
                    item.title,
                    style = MaterialTheme.typography.titleMedium,
                    color = if (item.read) InkMuted else Ink,
                    fontWeight = if (item.read) FontWeight.Medium else FontWeight.Bold,
                    maxLines = 3, overflow = TextOverflow.Ellipsis,
                    modifier = Modifier.padding(top = 3.dp, bottom = 4.dp),
                )
                Meta(item, now)
            }
            if (!item.imageUrl.isNullOrEmpty()) {
                Spacer(Modifier.width(12.dp))
                NewsImage(item.imageUrl, Modifier.width(108.dp).aspectRatio(4f / 3f).clip(RoundedCornerShape(4.dp)))
            }
        }
        HorizontalDivider(color = Rule, modifier = Modifier.padding(horizontal = 16.dp))
    }
}

@Composable
fun StatusLine(online: Boolean, syncing: Boolean, lastSyncAt: String?, lastError: String?, now: Instant) {
    val (dot, text) = when {
        syncing -> NewsRed to "Updating…"
        !online -> Color(0xFF8A8A8A) to "Offline · showing saved news"
        lastError != null -> Color(0xFFE08A00) to "Update failed · showing saved news (pull to retry)"
        lastSyncAt == null -> Color(0xFF8A8A8A) to "Not updated yet · pull to refresh"
        else -> Color(0xFF1E9E5A) to "Updated " + relativeTime(lastSyncAt, now)
    }
    Row(Modifier.padding(horizontal = 16.dp, vertical = 6.dp), verticalAlignment = Alignment.CenterVertically) {
        Box(Modifier.size(7.dp).clip(CircleShape).background(dot))
        Spacer(Modifier.width(6.dp))
        Text(text, style = MaterialTheme.typography.bodySmall, color = InkMuted)
    }
}

@Composable
private fun InfoCard(text: String, extra: String? = null, button: String, onClick: () -> Unit) {
    Column(Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 6.dp).clip(RoundedCornerShape(6.dp))
        .background(PaperAlt).padding(14.dp)) {
        Text(text, style = MaterialTheme.typography.bodyMedium, color = Ink, fontWeight = FontWeight.SemiBold)
        if (extra != null) {
            Text(extra, style = MaterialTheme.typography.bodySmall, color = InkMuted, modifier = Modifier.padding(top = 6.dp))
        }
        Row(Modifier.fillMaxWidth().padding(top = 8.dp), horizontalArrangement = Arrangement.End) {
            Button(onClick = onClick, shape = RoundedCornerShape(4.dp),
                colors = ButtonDefaults.buttonColors(containerColor = Ink, contentColor = Color.White)) { Text(button) }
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
        Text(text, style = MaterialTheme.typography.bodyMedium, color = InkMuted)
    }
}

@Composable
fun SmallTextButton(text: String, onClick: () -> Unit) = TextButton(onClick = onClick) { Text(text) }
