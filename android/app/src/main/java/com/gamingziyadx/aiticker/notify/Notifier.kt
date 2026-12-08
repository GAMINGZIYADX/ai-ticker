package com.gamingziyadx.aiticker.notify

import android.Manifest
import android.app.NotificationChannel
import android.app.NotificationChannelGroup
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.os.Build
import androidx.core.app.NotificationCompat
import androidx.core.app.NotificationManagerCompat
import androidx.core.content.ContextCompat
import com.gamingziyadx.aiticker.MainActivity
import com.gamingziyadx.aiticker.R
import com.gamingziyadx.aiticker.core.FeedsConfig
import com.gamingziyadx.aiticker.data.Item

/**
 * One notification channel per company (so companies can also be muted in Android's
 * own settings). 1-3 new items -> one notification each; more -> a single summary.
 */
class Notifier(private val context: Context) {
    companion object {
        private const val GROUP = "ai_ticker_news"
        private const val CHANNEL_GROUP = "companies"
        private const val SUMMARY_CHANNEL = "summary"
        private const val SUMMARY_ID = 1
        const val MAX_INDIVIDUAL = 1   // at most one buzz per check: 2+ new items become one summary
        fun channelId(company: String) = "company:$company"
    }

    private val nm = context.getSystemService(NotificationManager::class.java)

    fun createChannels(config: FeedsConfig) {
        nm.createNotificationChannelGroup(NotificationChannelGroup(CHANNEL_GROUP, "Companies"))
        val channels = config.companies.values
            .filter { it.category != "news" }      // news sites never notify
            .map { c ->
                NotificationChannel(channelId(c.name), c.name, NotificationManager.IMPORTANCE_DEFAULT).apply {
                    description = "New headlines from ${c.name}"
                    group = CHANNEL_GROUP
                }
            }
        nm.createNotificationChannels(channels + NotificationChannel(
            SUMMARY_CHANNEL, "Several new headlines", NotificationManager.IMPORTANCE_DEFAULT,
        ).apply { description = "One summary when more than $MAX_INDIVIDUAL headlines arrive at once" })
    }

    fun canPost(): Boolean {
        if (Build.VERSION.SDK_INT >= 33 &&
            ContextCompat.checkSelfPermission(context, Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED
        ) return false
        return NotificationManagerCompat.from(context).areNotificationsEnabled()
    }

    fun post(items: List<Item>, isQuiet: (feedUrl: String) -> Boolean) {
        if (items.isEmpty() || !canPost()) return
        try {
            if (items.size <= MAX_INDIVIDUAL) {
                items.forEach { postOne(it, isQuiet(it.feedUrl)) }
            } else {
                postSummary(items, allQuiet = items.all { isQuiet(it.feedUrl) })
            }
        } catch (e: SecurityException) {
            // permission revoked between the check and the post
        }
    }

    private fun postOne(item: Item, quiet: Boolean) {
        val open = Intent(context, OpenArticleActivity::class.java)
            .putExtra(OpenArticleActivity.EXTRA_ID, item.id)
            .putExtra(OpenArticleActivity.EXTRA_URL, item.url)
        val pending = PendingIntent.getActivity(
            context, item.id.hashCode(), open, PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT,
        )
        val n = NotificationCompat.Builder(context, channelId(item.company))
            .setSmallIcon(R.drawable.ic_stat_ticker)
            .setContentTitle(item.company)
            .setContentText(item.title)
            .setStyle(NotificationCompat.BigTextStyle().bigText(item.title))
            .setSubText(item.source)
            .setContentIntent(pending)
            .setAutoCancel(true)
            .setGroup(GROUP)
            .setSilent(quiet)
            .setColor(0xFF1B3BFF.toInt())
            .build()
        NotificationManagerCompat.from(context).notify(item.id.hashCode(), n)   // stable id per item
    }

    private fun postSummary(items: List<Item>, allQuiet: Boolean) {
        val companies = items.map { it.company }.distinct()
        val text = "${items.size} new: " + companies.take(4).joinToString(", ") + if (companies.size > 4) "…" else ""
        val pending = PendingIntent.getActivity(
            context, SUMMARY_ID, Intent(context, MainActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_CLEAR_TOP),
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT,
        )
        val inbox = NotificationCompat.InboxStyle().setBigContentTitle(text)
        items.take(6).forEach { inbox.addLine("${it.company}: ${it.title}") }
        val n = NotificationCompat.Builder(context, SUMMARY_CHANNEL)
            .setSmallIcon(R.drawable.ic_stat_ticker)
            .setContentTitle(text)
            .setContentText(items.first().let { "${it.company}: ${it.title}" })
            .setStyle(inbox)
            .setContentIntent(pending)
            .setAutoCancel(true)
            .setSilent(allQuiet)
            .setColor(0xFF1B3BFF.toInt())
            .build()
        NotificationManagerCompat.from(context).notify(SUMMARY_ID, n)
    }
}
