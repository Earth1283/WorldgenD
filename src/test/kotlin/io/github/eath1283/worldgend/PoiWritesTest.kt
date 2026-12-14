package io.github.eath1283.worldgend

import java.util.concurrent.CompletableFuture
import java.util.concurrent.CompletionException
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFailsWith
import kotlin.test.assertSame

class PoiWritesTest {
    @Test
    fun verifiesTheBarrierWithoutWaitingOnAnUnfinishedWrite() {
        val probe = PoiWrites.Probe()
        val pending = CompletableFuture<Unit>()
        probe.watch(CompletableFuture.completedFuture(Unit))
        probe.watch(pending)
        assertEquals(1, probe.pending())
        assertFailsWith<IllegalStateException> { probe.checkComplete() }
        pending.complete(Unit)
        assertEquals(0, probe.pending())
        assertEquals(2, probe.checkComplete())
    }

    @Test
    fun completedFailureIsNotMistakenForASuccessfulDrain() {
        val probe = PoiWrites.Probe()
        val failure = IllegalStateException("failed write")
        probe.watch(CompletableFuture.failedFuture<Unit>(failure))
        assertEquals(0, probe.pending())
        assertSame(failure, assertFailsWith<CompletionException> { probe.checkComplete() }.cause)
    }
}
