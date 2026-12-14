package io.github.eath1283.worldgend

import kotlin.random.Random
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertTrue

class AquiferGridTest {
    private data class Point(val x: Int, val y: Int, val z: Int) {
        fun packed() = ((x.toLong() and 67108863) shl 38) or
            ((z.toLong() and 67108863) shl 12) or (y.toLong() and 4095)
        fun distance(px: Int, py: Int, pz: Int) =
            (x - px) * (x - px) + (y - py) * (y - py) + (z - pz) * (z - pz)
    }

    @Test
    fun nearestFourMatchFullSort() {
        val rng = Random(69)
        val grid = AquiferGrid()
        val visits = listOf(0, 4, 20, 24, 40, 44, 1, 5, 21, 25, 41, 45)
        val centers = LongArray(60) { Long.MAX_VALUE }
        assertFalse(grid.find(centers, 0, 4, 5, 1, 2, 3))
        repeat(512) { j ->
            val x = rng.nextInt(-29999900, 29999900)
            val y = rng.nextInt(-1990, 1990)
            val z = rng.nextInt(-29999900, 29999900)
            val points = List(60) { if (j % 8 == 0) Point(x, y, z) else
                Point(x + rng.nextInt(-20, 20), y + rng.nextInt(-17, 17), z + rng.nextInt(-20, 20)) }
            for (i in points.indices) centers[i] = points[i].packed()
            val start = j % 3
            for (dy in -5..6) {
                assertTrue(grid.find(centers, start, 4, 5, x, y + dy, z))
                val nearest = visits.asReversed().map { start + it }.sortedBy { points[it].distance(x, y + dy, z) }
                listOf(grid.first, grid.second, grid.third, grid.fourth).forEachIndexed { i, score ->
                    assertEquals(nearest[i], grid.index(score))
                    assertEquals(points[nearest[i]].distance(x, y + dy, z), score ushr 4)
                }
            }
        }
    }
}
