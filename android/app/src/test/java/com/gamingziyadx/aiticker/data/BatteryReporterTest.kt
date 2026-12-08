package com.gamingziyadx.aiticker.data

import org.junit.Assert.assertEquals
import org.junit.Test
import java.io.File

/** The PC (core/live.py) parses exactly this message. (The topic comes from local.properties.) */
class BatteryReporterTest {
    private val testdata = File(System.getProperty("testdata.dir") ?: "../../testdata")

    @Test
    fun payloadMatchesWhatThePcParses() {
        assertEquals(File(testdata, "phone_battery.txt").readText().trim(), BatteryReporter.payload(76, true))
    }

    /** "charging" = plugged in (AC 1, USB 2, wireless 4, dock 8), whatever isCharging() thinks. */
    @Test
    fun chargingMeansPluggedIn() {
        assertEquals(41 to true, BatteryReporter.fromBatteryIntent(41, 100, 1))
        assertEquals(41 to true, BatteryReporter.fromBatteryIntent(41, 100, 2))
        assertEquals(100 to true, BatteryReporter.fromBatteryIntent(100, 100, 4))
        assertEquals(41 to false, BatteryReporter.fromBatteryIntent(41, 100, 0))
        assertEquals(50 to false, BatteryReporter.fromBatteryIntent(128, 255, 0))   // other scales
        assertEquals(null, BatteryReporter.fromBatteryIntent(-1, 100, 1))
        assertEquals(null, BatteryReporter.fromBatteryIntent(41, 0, 1))
    }
}
