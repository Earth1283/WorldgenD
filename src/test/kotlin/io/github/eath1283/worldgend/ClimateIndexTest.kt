package io.github.eath1283.worldgend

import kotlin.random.Random
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertSame

class ClimateIndexTest {
    @Test
    fun preservesTiesAndSkipsSubtrees() {
        val last = ThreadLocal<Any>()
        val index = ClimateIndex(last)
        val nodes = Array(80) { Any() }
        fun add(low: Int, high: Int, inside: (Int) -> Unit) {
            val i = index.begin()
            repeat(7) { index.bounds(i, it, low.toLong(), high.toLong()) }
            inside(i)
            index.end(i)
        }
        add(-40, 39) {
            repeat(8) { band ->
                add(band * 10 - 40, band * 10 - 31) {
                    repeat(10) {
                        val n = band * 10 + it
                        add(n - 40, n - 40) { row -> index.leaf(row, nodes[n], n) }
                    }
                }
            }
        }
        val rng = Random(1001)
        var previous = -1
        repeat(2000) {
            val t = LongArray(7) { if (it == 6) 0 else rng.nextLong(-60, 60) }
            fun score(n: Int) = t.sumOf { (it + 40 - n) * (it + 40 - n) }
            val winner = nodes.indices.minBy(::score)
            if (previous < 0 || score(winner) < score(previous)) previous = winner
            val row = index.search(t[0], t[1], t[2], t[3], t[4], t[5])
            assertEquals(previous, index.select(row))
            assertSame(nodes[previous], last.get())
        }
        assertEquals(-1, index.search(0, 0, Long.MIN_VALUE, 0, 0, 0))
    }

    @Test
    fun matchingPriorLeafWinsAnExactTie() {
        val last = ThreadLocal<Any>()
        val index = ClimateIndex(last)
        val root = index.begin()
        val nodes = List(2) { Any() }
        nodes.forEach { node ->
            val i = index.begin()
            index.leaf(i, node, node)
            index.end(i)
        }
        index.end(root)
        fun query() = index.select(index.search(0, 0, 0, 0, 0, 0))
        assertSame(nodes.first(), query())
        last.set(nodes.last())
        assertSame(nodes.last(), query())
    }
}
