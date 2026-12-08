package com.gamingziyadx.aiticker.core

import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test
import java.io.File

/** The real feeds.json must parse: the app reads it at launch (notification channels). */
class FeedsConfigTest {
    private val json = File(System.getProperty("feeds.json") ?: "../../feeds.json").readText()

    @Test
    fun realFeedsJsonParses() {
        val config = FeedsConfig.parse(json)
        assertTrue("companies", config.companies.size >= 10)
        assertTrue("feeds", config.feeds.size >= 20)
        config.feeds.forEach { assertTrue("${it.url} company ${it.company}", it.company in config.companies) }
        assertTrue("HN feed appended", config.feeds.any { it.type == "hn_algolia" })
        assertTrue("news keywords", config.newsPatterns.isNotEmpty())
        assertTrue("every feed has a name", config.feeds.all { it.name.isNotBlank() })
    }

    /** The 22 notifications a phone got overnight (all notified under the old rules): only the AI ones may notify now. */
    @Test
    fun notifyRulesOnRealNotifications() {
        val config = FeedsConfig.parse(json)
        val dir = File(System.getProperty("testdata.dir") ?: "../../testdata")
        val cases = org.json.JSONArray(File(dir, "notify_cases.json").readText())
        var notifying = 0
        for (i in 0 until cases.length()) {
            val c = cases.getJSONObject(i)
            val expected = c.getBoolean("notify")
            assertEquals(c.getString("title"), expected,
                config.shouldNotify(c.getString("company"), c.getString("title"), c.getString("feed_url")))
            if (expected) notifying++
        }
        assertEquals(8, notifying)
    }

    @Test
    fun hnMinPointsOverride() {
        val config = FeedsConfig.parse(json) { it.copy(minPoints = 300) }
        assertEquals(300, config.hn.minPoints)
    }
}
