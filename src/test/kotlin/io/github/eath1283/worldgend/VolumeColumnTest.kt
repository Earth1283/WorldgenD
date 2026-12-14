package io.github.eath1283.worldgend

import kotlin.random.Random
import kotlin.test.Test
import kotlin.test.assertContentEquals
import kotlin.test.assertFalse
import kotlin.test.assertTrue

class VolumeColumnTest {
    @Test
    fun onlyFillsTheTopFifteenAirSlots() {
        val random = Random(69)
        for (x in 0..15) for (z in 0..15) {
            val words = LongArray(256) { random.nextLong() }
            val mask = 15L shl (4 * x)
            for (y in 1..15) {
                val index = y * 16 + z
                words[index] = words[index] and mask.inv()
            }
            val expected = words.clone()
            for (y in 1..15) {
                val slot = 256 * y + 16 * z + x
                expected[slot / 16] = expected[slot / 16] or (1L shl (4 * (slot % 16)))
            }
            assertTrue(VolumeColumn.place(words, x, z))
            assertFalse(VolumeColumn.place(words, x, z))
            assertContentEquals(expected, words)
        }
    }

    @Test
    fun occupiedOrInvalidColumnsStayUntouched() {
        for (y in 1..15) for (id in 1..15) {
            val words = LongArray(256)
            words[16 * y + 15] = id.toLong() shl 60
            val before = words.clone()
            assertFalse(VolumeColumn.place(words, 15, 15))
            assertContentEquals(before, words)
        }
        assertFalse(VolumeColumn.place(null, 0, 0))
        assertFalse(VolumeColumn.place(LongArray(255), 0, 0))
        assertFalse(VolumeColumn.place(LongArray(257), 0, 0))
        assertFalse(VolumeColumn.place(LongArray(256), 16, 15))
        assertFalse(VolumeColumn.place(LongArray(256), 0, -1))
    }
}
