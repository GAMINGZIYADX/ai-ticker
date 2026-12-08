package com.gamingziyadx.aiticker.data

import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test
import java.io.File

/** The PC (core/live.py) parses exactly this message, from exactly this topic. */
class BatteryReporterTest {
    private val testdata = File(System.getProperty("testdata.dir") ?: "../../testdata")

    @Test
    fun payloadMatchesWhatThePcParses() {
        assertEquals(File(testdata, "phone_battery.txt").readText().trim(), BatteryReporter.payload(76, true))
    }

    @Test
    fun topicMatchesThePcDefault() {
        val pcSettings = File(testdata.parentFile, "core/settings.py").readText()
        assertTrue(pcSettings.contains("\"ntfy_topic\": \"${BatteryReporter.DEFAULT_TOPIC}\""))
        assertTrue("never the headline topic", BatteryReporter.DEFAULT_TOPIC != "ai-news-xxxxxxxx")
    }
}
