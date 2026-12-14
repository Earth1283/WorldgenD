package io.github.eath1283.worldgend.c1gc

import java.util.concurrent.ArrayBlockingQueue
import java.util.concurrent.CompletableFuture
import java.util.concurrent.CountDownLatch
import java.util.concurrent.Executors
import java.util.concurrent.ThreadPoolExecutor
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
    fun saturationLeavesThePollThreadFreeToUnblockTheWriter() {
        val handoff = SnapshotHandoff(2)
        val queue = ArrayBlockingQueue<Runnable>(1)
        val writers = ThreadPoolExecutor(1, 1, 1, TimeUnit.SECONDS, queue, handoff)
        val poller = Executors.newSingleThreadExecutor()
        val workerReady = CountDownLatch(1)
        val polled = CountDownLatch(1)
        val counts = Array(4) { AtomicInteger() }
        try {
            writers.execute {
                workerReady.countDown()
                polled.await()
            }
            assertTrue(workerReady.await(5, TimeUnit.SECONDS))
            poller.submit {
                repeat(3) { i -> writers.execute { counts[i].incrementAndGet() } }
                assertTrue(handoff.paused)
                assertEquals(2, handoff.peak)
                assertEquals(2, handoff.deferrals)
                assertTrue(!handoff.resume(queue))
                assertTrue(counts.all { it.get() == 0 })
                polled.countDown()
                while (!handoff.resume(queue)) Thread.yield()
            }.get(5, TimeUnit.SECONDS)
            assertTrue(!handoff.paused)
            handoff.beginFlush(queue)
            writers.execute { counts[3].incrementAndGet() }
            writers.shutdown()
            assertTrue(writers.awaitTermination(5, TimeUnit.SECONDS))
            assertTrue(counts.all { it.get() == 1 })
        } finally {
            polled.countDown()
            writers.shutdownNow()
            poller.shutdownNow()
        }
    }

    @Test
    fun finalDrainPreservesThePartOfABatchThatDidNotFit() {
        val handoff = SnapshotHandoff(2)
        val queue = ArrayBlockingQueue<Runnable>(1)
        val writers = ThreadPoolExecutor(1, 1, 1, TimeUnit.SECONDS, queue, handoff)
        val order = mutableListOf<Int>()
        val wait = CountDownLatch(1)
        try {
            writers.execute { wait.await() }
            repeat(3) { i -> writers.execute { order.add(i) } }
            assertTrue(handoff.paused)
            wait.countDown()
            handoff.beginFlush(queue)
            writers.execute { order.add(3) }
            writers.shutdown()
            assertTrue(writers.awaitTermination(5, TimeUnit.SECONDS))
            assertEquals(listOf(0, 1, 2, 3), order)
        } finally {
            wait.countDown()
            writers.shutdownNow()
        }
    }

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
    fun flushWaitsForThePersistenceCallback() {
        val gate = PendingWriteGate(1)
        val write = CompletableFuture<Void>()
        val entered = CountDownLatch(1)
        val release = CountDownLatch(1)
        val pool = Executors.newFixedThreadPool(2)
        try {
            gate.submit({ write }) {
                entered.countDown()
                release.await()
            }
            val completing = pool.submit { write.complete(null) }
            assertTrue(entered.await(5, TimeUnit.SECONDS))
            val waiter = pool.submit { gate.awaitAll() }
            assertFailsWith<java.util.concurrent.TimeoutException> { waiter.get(100, TimeUnit.MILLISECONDS) }
            release.countDown()
            completing.get(5, TimeUnit.SECONDS)
            waiter.get(5, TimeUnit.SECONDS)
            assertEquals(0, gate.activeCount())
        } finally {
            release.countDown()
            pool.shutdownNow()
        }
    }

    @Test
    fun flushReportsTheFirstCallbackFailureAfterReturningPermits() {
        val gate = PendingWriteGate(1)
        val write = CompletableFuture<Void>()
        val failure = IllegalStateException("persistence transition failed")
        gate.submit({ write }) { throw failure }
        write.complete(null)
        assertEquals(0, gate.activeCount())
        gate.submit({ CompletableFuture.completedFuture(null) }) { error("later failure") }
        val thrown = assertFailsWith<IllegalStateException> { gate.awaitAll() }
        assertEquals(failure, thrown.cause)
        assertEquals(0, gate.activeCount())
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
