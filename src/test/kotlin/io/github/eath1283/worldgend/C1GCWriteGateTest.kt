package io.github.eath1283.worldgend.c1gc

import java.util.concurrent.CompletableFuture
import java.util.concurrent.CountDownLatch
import java.util.concurrent.Executors
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicInteger
import java.util.concurrent.atomic.AtomicReference
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFailsWith
import kotlin.test.assertNotNull
import kotlin.test.assertNull
import kotlin.test.assertTrue

class C1GCWriteGateTest {
    @Test
    fun boundsConcurrentWritesAndTracksPeakAndThrottled() {
        val limit = 2
        val total = 6
        val gate = PendingWriteGate(limit)
        val futures = Array(total) { CompletableFuture<Void>() }
        val started = AtomicInteger(0)
        val initialFull = CountDownLatch(limit)
        val pool = Executors.newFixedThreadPool(total)
        val completed = AtomicInteger(0)

        try {
            val tasks = (0 until total).map { i ->
                pool.submit {
                    gate.submit(
                        write = {
                            val idx = started.getAndIncrement()
                            if (idx < limit) initialFull.countDown()
                            futures[i]
                        },
                        onComplete = { err ->
                            assertNull(err)
                            completed.incrementAndGet()
                        },
                    )
                }
            }

            assertTrue(initialFull.await(5, TimeUnit.SECONDS))
            // Give remaining threads a moment to hit tryAcquire() while permits are exhausted.
            val deadline = System.nanoTime() + TimeUnit.SECONDS.toNanos(5)
            while (gate.throttledCount() == 0 && System.nanoTime() < deadline) {
                Thread.sleep(5)
            }
            assertEquals(limit, gate.activeCount())
            assertTrue(gate.throttledCount() > 0)

            for (f in futures) f.complete(null)
            tasks.forEach { it.get(5, TimeUnit.SECONDS) }
            gate.awaitAll()

            assertEquals(limit, gate.peakCount())
            assertEquals(0, gate.activeCount())
            assertEquals(total, completed.get())
        } finally {
            pool.shutdownNow()
        }
    }

    @Test
    fun awaitAllWaitsForInFlightAndHandlesAlreadyCompletedFutures() {
        val gate = PendingWriteGate(4)
        val doneCount = AtomicInteger(0)
        gate.submit(
            write = { CompletableFuture.completedFuture(null) },
            onComplete = { doneCount.incrementAndGet() },
        )
        assertEquals(0, gate.activeCount())

        val slow = CompletableFuture<Void>()
        gate.submit(
            write = { slow },
            onComplete = { doneCount.incrementAndGet() },
        )
        assertEquals(1, gate.activeCount())

        val waiterDone = CountDownLatch(1)
        val thread = Thread {
            gate.awaitAll()
            waiterDone.countDown()
        }.apply { start() }

        Thread.sleep(25)
        assertEquals(1L, waiterDone.count)
        slow.complete(null)
        assertTrue(waiterDone.await(5, TimeUnit.SECONDS))
        thread.join(5000)

        assertEquals(0, gate.activeCount())
        assertEquals(2, doneCount.get())
    }

    @Test
    fun releasesPermitWhenWriteThrowsSynchronously() {
        val gate = PendingWriteGate(1)
        assertFailsWith<IllegalStateException> {
            gate.submit(
                write = { error("encode failed") },
                onComplete = { },
            )
        }
        assertEquals(0, gate.activeCount())

        val ok = AtomicInteger(0)
        gate.submit(
            write = { CompletableFuture.completedFuture(null) },
            onComplete = { err ->
                assertNull(err)
                ok.incrementAndGet()
            },
        )
        gate.awaitAll()
        assertEquals(1, ok.get())
        assertEquals(0, gate.activeCount())
    }

    @Test
    fun releasesPermitWhenFutureCompletesExceptionally() {
        val gate = PendingWriteGate(1)
        val failed = CompletableFuture<Void>()
        val captured = AtomicReference<Throwable>()

        gate.submit(
            write = { failed },
            onComplete = { err -> captured.set(err) },
        )
        assertEquals(1, gate.activeCount())

        failed.completeExceptionally(RuntimeException("disk write failed"))
        assertNotNull(captured.get())
        assertEquals(0, gate.activeCount())

        val nextCompleted = AtomicInteger(0)
        gate.submit(
            write = { CompletableFuture.completedFuture(null) },
            onComplete = { err ->
                assertNull(err)
                nextCompleted.incrementAndGet()
            },
        )
        gate.awaitAll()
        assertEquals(1, nextCompleted.get())
        assertEquals(0, gate.activeCount())
    }
}
