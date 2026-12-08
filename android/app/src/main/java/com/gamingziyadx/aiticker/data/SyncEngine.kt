package com.gamingziyadx.aiticker.data

import android.content.Context
import android.util.Log
import android.util.Xml
import com.gamingziyadx.aiticker.core.ApiParsers
import com.gamingziyadx.aiticker.core.Entry
import com.gamingziyadx.aiticker.core.Feed
import com.gamingziyadx.aiticker.core.FeedParser
import com.gamingziyadx.aiticker.core.FeedsConfig
import com.gamingziyadx.aiticker.core.Iso
import com.gamingziyadx.aiticker.core.Keywords
import com.gamingziyadx.aiticker.core.NotifyLevel
import com.gamingziyadx.aiticker.notify.Notifier
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.async
import kotlinx.coroutines.awaitAll
import kotlinx.coroutines.coroutineScope
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.withContext
import kotlinx.coroutines.withTimeoutOrNull
import okhttp3.Cache
import okhttp3.OkHttpClient
import okhttp3.Request
import org.json.JSONArray
import org.json.JSONObject
import java.io.File
import java.io.IOException
import java.time.Duration
import java.time.Instant
import java.time.LocalTime

data class SyncResult(val newItems: Int, val failedFeeds: Int, val totalFeeds: Int, val seeded: Int, val offline: Boolean)

/**
 * Fetches every feed (in parallel), stores new items, applies retention, and posts
 * notifications. Same rules as the PC engine (core/engine.py + core/store.py).
 */
class SyncEngine(
    private val context: Context,
    private val db: AppDatabase,
    private val settings: SettingsRepository,
    private val notifier: Notifier,
    private val loadConfig: (AppSettings) -> FeedsConfig,
) {
    companion object {
        private const val TAG = "AiTickerSync"
        private const val FEED_DEADLINE_MS = 30_000L
        private val lock = Mutex()   // periodic work, app-open and pull-to-refresh never overlap
    }

    val http: OkHttpClient = OkHttpClient.Builder()
        .cache(Cache(File(context.cacheDir, "http"), 20L * 1024 * 1024))   // ETag/Last-Modified revalidation -> 304s
        .connectTimeout(Duration.ofSeconds(10))
        .callTimeout(Duration.ofSeconds(25))
        .addInterceptor { chain ->
            chain.proceed(chain.request().newBuilder().header("User-Agent", "ai-ticker-android/0.1").build())
        }
        .build()

    /** @param notify false for syncs started while the app is open (the user is looking at the list). */
    suspend fun sync(notify: Boolean): SyncResult = lock.withLock {
        withContext(Dispatchers.IO) { syncLocked(notify) }
    }

    private suspend fun syncLocked(notify: Boolean): SyncResult {
        val s = settings.current()
        val config = loadConfig(s)
        val now = Instant.now()
        val cutoff = Iso.format(now.minus(Duration.ofDays(s.retentionDays.toLong())))

        val results: List<Pair<Feed, Result<List<Entry>>>> = coroutineScope {
            config.feeds.map { feed ->
                async {
                    feed to (withTimeoutOrNull(FEED_DEADLINE_MS) { runCatching { fetch(feed, config) } }
                        ?: Result.failure(IOException("no answer within ${FEED_DEADLINE_MS / 1000} s")))
                }
            }.awaitAll()
        }

        val items = db.items()
        val feeds = db.feeds()
        var newTotal = 0
        var failed = 0
        var seeded = 0
        for ((feed, result) in results) {   // all DB writes on this one coroutine
            val state = feeds.get(feed.url) ?: FeedState(feed.url, feed.company, feed.name)
            val entries = result.getOrElse { e ->
                failed++
                Log.w(TAG, "${feed.company}: ${feed.url} failed: $e")
                feeds.upsert(state.copy(lastFailureAt = Iso.format(now), lastError = e.toString().take(300)))
                return@getOrElse null
            } ?: continue

            val seeding = state.seededAt == null
            var added = 0
            for (e in entries) {
                val published = e.published?.let(Iso::format) ?: Iso.format(now)
                if (published < cutoff) continue                 // age gate: never store what retention would delete
                val id = e.id
                if (items.isPruned(id)) continue                  // deleted before: never comes back as "new"
                val inserted = items.insert(Item(
                    id = id, company = e.company, title = e.title, url = e.link, source = feed.name,
                    feedUrl = feed.url, publishedAt = published, fetchedAt = Iso.format(now),
                    read = seeding,                                      // silent seed: stored as read
                    notified = when {
                        seeding -> 1
                        feed.notify == NotifyLevel.NONE -> 3
                        else -> 0
                    },
                    imageUrl = e.image,
                )) != -1L
                if (inserted) added++ else if (e.image != null) items.setImageIfMissing(id, e.image)
            }
            if (seeding) seeded++ else newTotal += added
            feeds.upsert(state.copy(
                company = feed.company, name = feed.name,
                seededAt = state.seededAt ?: Iso.format(now),
                lastSuccessAt = Iso.format(now), lastCount = entries.size,
            ))
        }

        prune(s, now)
        if (notify) notifyPending(s, config) else skipPending()
        val allFailed = failed == config.feeds.size
        settings.recordSync(
            at = if (allFailed) null else Iso.format(now),
            error = if (allFailed) "all ${config.feeds.size} feeds failed" else null,
        )
        Log.i(TAG, "sync done: ${config.feeds.size} sources, $newTotal new, $failed failed, $seeded seeded")
        return SyncResult(newTotal, failed, config.feeds.size, seeded, offline = allFailed)
    }

    // ------------------------------------------------------------------ fetch
    private fun get(url: String): String {
        val req = Request.Builder().url(url).build()
        http.newCall(req).execute().use { r ->
            if (!r.isSuccessful) throw IOException("HTTP ${r.code}")
            return r.body.string()
        }
    }

    private fun fetch(feed: Feed, config: FeedsConfig): List<Entry> {
        val entries = when (feed.type) {
            "rss" -> {
                val req = Request.Builder().url(feed.url).build()
                http.newCall(req).execute().use { r ->
                    if (!r.isSuccessful) throw IOException("HTTP ${r.code}")
                    val parser = Xml.newPullParser()
                    parser.setInput(r.body.byteStream(), null)
                    FeedParser.parse(parser, feed.company)
                }
            }
            "hf_models" -> ApiParsers.parseHfModels(JSONArray(get(ApiParsers.hfUrl(feed.url))), feed.company)
            "hn_algolia" -> ApiParsers.parseHn(JSONObject(get(ApiParsers.hnUrl(config.hn, Instant.now().epochSecond))), config)
            else -> throw IllegalArgumentException("unknown feed type ${feed.type}")
        }
        return if (feed.newsFilter) entries.filter { Keywords.matchesAny(it.title, config.newsPatterns) } else entries
    }

    // -------------------------------------------------------------- retention
    private suspend fun prune(s: AppSettings, now: Instant) {
        val items = db.items()
        val stamp = Iso.format(now)
        val cutoff = Iso.format(now.minus(Duration.ofDays(s.retentionDays.toLong())))
        items.tombstoneOld(cutoff, stamp)
        items.deleteOld(cutoff)
        // Item cap: the overflow is still inside the retention window and still listed
        // by its feeds, so it needs tombstones too or it would come back as "new".
        val overflow = items.overflowIds(s.maxItems)
        if (overflow.isNotEmpty()) {
            overflow.forEach { items.tombstone(it, stamp) }
            overflow.chunked(500).forEach { items.delete(it) }
        }
        items.expireTombstones(Iso.format(now.minus(Duration.ofDays(365))))
    }

    // ---------------------------------------------------------- notifications
    private suspend fun skipPending() {
        val pending = db.items().pendingNotifications()
        if (pending.isNotEmpty()) db.items().setNotified(pending.map { it.id }, 2)
    }

    private suspend fun notifyPending(s: AppSettings, config: FeedsConfig) {
        val items = db.items()
        val pending = items.pendingNotifications()
        if (pending.isEmpty()) return
        val skip = pending.filter {
            it.company in s.mutedCompanies || it.company in s.hiddenCompanies ||
                !config.shouldNotify(it.company, it.title, it.feedUrl)
        }
        val quiet = s.inQuietHours(LocalTime.now().hour)
        val toPost = if (quiet || !notifier.canPost()) emptyList() else pending - skip.toSet()
        // Mark everything handled *before* posting, so an overlapping sync can't post it twice.
        items.setNotified(pending.map { it.id }, 2)
        if (toPost.isEmpty()) return
        items.setNotified(toPost.map { it.id }, 1)
        notifier.post(toPost) { feedUrl -> config.feed(feedUrl)?.notify == NotifyLevel.QUIET }
    }
}
