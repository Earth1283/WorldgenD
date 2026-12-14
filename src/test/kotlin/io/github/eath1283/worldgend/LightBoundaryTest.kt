package io.github.eath1283.worldgend

import java.util.concurrent.CompletableFuture
import java.util.concurrent.CompletionException
import java.util.concurrent.ConcurrentHashMap
import java.util.concurrent.atomic.AtomicInteger
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFailsWith
import kotlin.test.assertFalse
import kotlin.test.assertNull
import kotlin.test.assertSame
import kotlin.test.assertTrue

class LightBoundaryTest {
    @Test
    fun onlyEdgesWaitForTheirOutsideNeighbors() {
        val requests = mutableMapOf<Pair<Int, Int>, CompletableFuture<Unit>>()
        val ring = OrionParallelSteps.LightBoundary(-3, 0) { x, z ->
            CompletableFuture<Unit>().also { requests[x to z] = it }
        }
        assertNull(ring.neighbors(-1, -1))
        assertNull(ring.neighbors(1, 0))
        assertNull(ring.neighbors(-4, -4))
        assertEquals(0, ring.size)
        val edge = ring.neighbors(0, -1)!!
        assertEquals(setOf(1 to -2, 1 to -1, 1 to 0), requests.keys)
        val corner = ring.neighbors(0, 0)!!
        assertEquals(6, ring.size)
        assertFalse(edge.isDone)
        for (z in -2..0) requests.getValue(1 to z).complete(Unit)
        assertTrue(edge.isDone)
        assertFalse(corner.isDone)
        for (x in -1..1) requests.getValue(x to 1).complete(Unit)
        corner.join()
    }

    @Test
    fun adjacentEdgesShareOneRequestPerExteriorChunk() {
        val calls = ConcurrentHashMap<Pair<Int, Int>, AtomicInteger>()
        val ring = OrionParallelSteps.LightBoundary(-306, -291) { x, z ->
            calls.computeIfAbsent(x to z) { AtomicInteger() }.incrementAndGet()
            CompletableFuture.completedFuture(Unit)
        }
        val target = (-306..-291).flatMap { x -> (-306..-291).map { z -> x to z } }
        (target + target.asReversed()).parallelStream().forEach { (x, z) ->
            ring.neighbors(x, z)?.join()
        }
        assertEquals(68, ring.size)
        assertTrue(calls.values.all { it.get() == 1 })
        assertTrue(calls.keys.all { (x, z) -> x !in -306..-291 || z !in -306..-291 })
    }

    @Test
    fun aFailedRequestAlsoFailsEveryDependentChunk() {
        val failure = IllegalStateException("LIGHT failed")
        for (synchronous in listOf(true, false)) {
            val ring = OrionParallelSteps.LightBoundary(3, 3) { x, z ->
                if (x != 2 || z != 4) CompletableFuture.completedFuture(Unit)
                else if (synchronous) throw failure
                else CompletableFuture.failedFuture<Unit>(failure)
            }
            repeat(2) {
                assertSame(failure, assertFailsWith<CompletionException> { ring.neighbors(3, 3)!!.join() }.cause)
            }
            assertEquals(8, ring.size)
        }
    }
}
