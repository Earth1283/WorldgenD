package io.github.eath1283.worldgend

import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertTrue

class Orion5ProfileTest {
    @Test
    fun exactSchedulerIds() {
        for (id in listOf(null, "mosaic", "orion4", "orion5.0", "orion5.01", "orion5.11", "5.10", "10")) {
            assertFalse(Orion5Profile(id).enabled, id)
        }
        assertFalse(Orion5Profile("orion5.1").v510)
        assertTrue(Orion5Profile("orion5.10").v510)
    }

    @Test
    fun preservesEarlierSchedulerDefaults() {
        for (n in 0..10) {
            val p = Orion5Profile(if (n == 0) "orion5" else "orion5.$n")
            assertTrue(p.enabled)
            assertEquals(n in listOf(1, 2, 5, 6), p.densitySimd)
            assertEquals(n in listOf(2, 5, 6, 7, 8, 9, 10), p.improvedNoise)
            assertEquals(n >= 3, p.allocations)
            assertEquals(n >= 4, p.c1gc)
            assertEquals(n >= 5, p.regionMemo)
            assertEquals(n >= 7, p.noiseCell)
            assertEquals(n >= 8, p.drainServerTasks)
            assertEquals(n >= 9, p.v59)
            assertEquals(listOf(64, 64, 64, 64, 64, 64, 16, 16, 16, 32, 32)[n], p.maxInFlight)
        }
    }

    @Test
    fun startsStreamingAtTheMeasuredSizeForEachDimension() {
        val profile = Orion5Profile("orion5.10")
        val cutoffs = mapOf(
            WorldgenDimension.OVERWORLD to 12,
            WorldgenDimension.NETHER to 15,
            WorldgenDimension.END to 18,
        )
        for ((dimension, tile) in cutoffs) {
            val chunks = tile * 16 * tile * 16
            assertEquals(0.3, profile.defaultPressure(chunks - 1, true, dimension))
            assertEquals(0.0, profile.defaultPressure(chunks, true, dimension))
            assertEquals(0.0, profile.defaultPressure(262144, true, dimension))
            assertEquals(0.3, profile.defaultPressure(262144, false, dimension))
            assertEquals(0.3, Orion5Profile("orion5.9").defaultPressure(262144, true, dimension))
            assertEquals(0.5, Orion5Profile("orion5.5").defaultPressure(262144, true, dimension))
            assertEquals(0.0, Orion5Profile("orion5.4").defaultPressure(262144, true, dimension))
        }
    }

    @Test
    fun explicitPressureOverridesTheDimensionDefault() {
        val name = "orion.c1gc.pressure"
        val previous = System.setProperty(name, "0.6")
        try {
            for (dimension in WorldgenDimension.entries) {
                val profile = Orion5Profile("orion5.10")
                assertEquals(0.6, profile.pressure(6400, true, dimension))
                assertEquals(0.6, profile.pressure(262144, true, dimension))
            }
        } finally {
            if (previous == null) System.clearProperty(name) else System.setProperty(name, previous)
        }
    }
}
