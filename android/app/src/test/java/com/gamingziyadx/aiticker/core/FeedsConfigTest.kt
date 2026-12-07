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

    @Test
    fun hnMinPointsOverride() {
        val config = FeedsConfig.parse(json) { it.copy(minPoints = 300) }
        assertEquals(300, config.hn.minPoints)
    }
}
