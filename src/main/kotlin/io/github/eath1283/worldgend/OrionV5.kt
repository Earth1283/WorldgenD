package io.github.eath1283.worldgend

import java.lang.invoke.MethodHandles
import java.lang.reflect.Method
import java.io.File
import java.util.Collections
import java.util.concurrent.CompletableFuture
import java.util.concurrent.Semaphore
import java.util.concurrent.atomic.AtomicBoolean
import java.util.concurrent.atomic.AtomicInteger
import java.util.concurrent.atomic.AtomicReference
import java.util.concurrent.locks.LockSupport

class OrionV5(
    private val mc: Mc,
    private val dedicatedServer: Any,
    private val chunkSource: Any,
    getChunkFuture: Method,
    private val fullStatus: Any,
    private val pollTask: Method,
    private val mainThreadProcessor: Any,
    private val maxInFlight: Int,
    private val telemetryFile: File? = null,
) {
    init {
        require(maxInFlight > 0) { "maxInFlight must be positive" }
    }

    companion object {
        private const val POLL_BACKOFF_FLOOR_NANOS = 1_000L
        private const val POLL_BACKOFF_CAP_NANOS = 100_000L
        private const val STALL_CHECK_NANOS = 2_000_000_000L
        private val pollIsServerThread = System.getProperty("orion.pollServerThread")?.toBoolean()
            ?: Orion5Profile.current.v59
    }

    data class Result(val ok: Int, val failed: Int, val totalMs: Long)

    val stalls = AtomicInteger()
    private val stallNanos = java.lang.Long.getLong("orion.stallSeconds", 30L) * 1_000_000_000L

    val chunkMspc: MutableList<Double> = Collections.synchronizedList(mutableListOf())

    private val getChunkFutureHandle = MethodHandles.lookup().unreflect(getChunkFuture)

    fun fill(
        coords: List<Pair<Int, Int>>,
        onComplete: (cx: Int, cz: Int, success: Boolean, result: Any?, error: Any?) -> Unit = { _, _, _, _, _ -> },
        onProgress: (completed: Int, total: Int, elapsedMs: Long) -> Unit = { _, _, _ -> },
        // Runs on the poll thread between pollTask calls: main-thread work outside any vanilla task.
        onPoll: () -> Boolean = { false },
        // Backpressure belongs here. A worker needed by an I/O future can be waiting for the poller.
        pauseAdmission: () -> Boolean = { false },
        // A target still unfinished after stallNanos; called once per target from the waiting thread.
        onStall: (cx: Int, cz: Int, ageMs: Long) -> Unit = { _, _, _ -> },
    ): Result {
        val start = System.nanoTime()
        val telemetry = telemetryFile?.let { OrionTelemetry(it, start) }
        OrionTrace.begin { OrionParallelSteps.executor }
        val inFlight = AtomicInteger(0)
        val permits = Semaphore(maxInFlight)
        val completions = AtomicInteger(0)
        val settled = AtomicInteger(0)
        val progressEvery = maxOf(1, coords.size / 100)
        val stop = AtomicBoolean(false)
        val ok = AtomicInteger(0)
        val failed = AtomicInteger(0)

        // Single caller of pollTask(), same #34 constraint as every scheduler since v2.
        // stderr is unreliable after Bootstrap (#56), so a dead poller surfaces through fill() instead.
        val pollFailure = AtomicReference<Throwable>()
        val pollThread = Thread({
            var backoffNanos = 0L
            OrionServerThread.claim(pollIsServerThread)
            try {
                while (!stop.get()) {
                    val ranServer = pollTask.call(dedicatedServer) as Boolean
                    val ranChunks = pollTask.call(mainThreadProcessor) as Boolean
                    val ranHook = onPoll()
                    backoffNanos = if (ranServer || ranChunks || ranHook) 0L
                        else minOf(maxOf(backoffNanos * 2, POLL_BACKOFF_FLOOR_NANOS), POLL_BACKOFF_CAP_NANOS)
                    if (backoffNanos > 0L) LockSupport.parkNanos(backoffNanos)
                }
            } catch (t: Throwable) {
                pollFailure.set(t)
            } finally {
                OrionServerThread.release()
            }
        }, "orion5-poll").apply { isDaemon = true; start() }

        // onComplete used to fire from a loop *after* every chunk had already finished (a
        // second pass over a `futures` array kept alive for the whole run), so nothing that
        // relies on it -- like evicting a chunk once it's done -- ever ran until it was too
        // late to matter: every chunk was already resident. Firing it straight from
        // whenComplete (per-chunk, as it actually finishes) is what makes streaming eviction
        // possible; a future's own result is dropped as soon as its callback returns instead
        // of being retained in an array for the whole fill(). A future completing
        // exceptionally (not a normal ChunkResult.isSuccess()==false, but a real thrown
        // exception) is fatal, same as the old code's unchecked `future.join()!!` -- recorded
        // here and rethrown from the wait loop instead of thrown from inside a worker thread.
        val fillFailure = AtomicReference<Throwable>()
        val dispatchedAt = java.util.concurrent.ConcurrentHashMap<Pair<Int, Int>, Long>()
        val submitThread = Thread({
            try {
                for (coord in coords) {
                    permits.acquire()
                    while (!stop.get() && pauseAdmission()) LockSupport.parkNanos(POLL_BACKOFF_CAP_NANOS)
                    if (stop.get()) {
                        permits.release()
                        break
                    }
                    try {
                        val submitNanos = System.nanoTime()
                        dispatchedAt[coord] = submitNanos
                        telemetry?.record("DISPATCH", coord.first, coord.second, inFlight.incrementAndGet(), completions.get())
                        if (OrionTrace.enabled) OrionTrace.dispatched(coord.first, coord.second)
                        @Suppress("UNCHECKED_CAST")
                        val future = getChunkFutureHandle.invoke(chunkSource, coord.first, coord.second, fullStatus, true) as CompletableFuture<Any?>
                        future.whenComplete { result, error ->
                            try {
                                dispatchedAt.remove(coord)
                                chunkMspc.add((System.nanoTime() - submitNanos) / 1_000_000.0)
                                if (OrionTrace.enabled) OrionTrace.completed(coord.first, coord.second)
                                if (error != null) {
                                    fillFailure.compareAndSet(null, error)
                                } else if (mc.publicMethodCached(result!!.javaClass, "isSuccess").call(result) as Boolean) {
                                    ok.incrementAndGet()
                                    onComplete(coord.first, coord.second, true, result, null)
                                } else {
                                    failed.incrementAndGet()
                                    onComplete(coord.first, coord.second, false, null, mc.publicMethodCached(result.javaClass, "getError").call(result))
                                }
                            } catch (t: Throwable) {
                                fillFailure.compareAndSet(null, t)
                            } finally {
                                val completed = completions.incrementAndGet()
                                if (telemetry != null) {
                                    try {
                                        telemetry.record("COMPLETE", coord.first, coord.second, inFlight.decrementAndGet(), completed)
                                    } catch (t: Throwable) {
                                        fillFailure.compareAndSet(null, t)
                                    }
                                }
                                permits.release()
                                if (completed == coords.size || completed % progressEvery == 0) {
                                    try {
                                        onProgress(completed, coords.size, (System.nanoTime() - start) / 1_000_000)
                                    } catch (t: Throwable) {
                                        fillFailure.compareAndSet(null, t)
                                    }
                                }
                                settled.incrementAndGet()
                            }
                        }
                    } catch (t: Throwable) {
                        permits.release()
                        throw t
                    }
                }
            } catch (t: Throwable) {
                fillFailure.compareAndSet(null, t)
            }
        }, "orion5-submit").apply { isDaemon = true; start() }

        try {
            val reported = HashMap<Pair<Int, Int>, Long>()
            var nextStallCheck = System.nanoTime() + STALL_CHECK_NANOS
            while (settled.get() < coords.size) {
                pollFailure.get()?.let { throw IllegalStateException("orion5-poll died", it) }
                fillFailure.get()?.let { throw IllegalStateException("orion5-fill failed", it) }
                LockSupport.parkNanos(200_000)
                val now = System.nanoTime()
                if (now >= nextStallCheck) {
                    nextStallCheck = now + STALL_CHECK_NANOS
                    for ((coord, since) in dispatchedAt) {
                        val last = reported[coord]
                        if (now - since > stallNanos && (last == null || now - last > stallNanos)) {
                            if (last == null) stalls.incrementAndGet()
                            reported[coord] = now
                            onStall(coord.first, coord.second, (now - since) / 1_000_000)
                        }
                    }
                }
            }
            fillFailure.get()?.let { throw IllegalStateException("orion5-fill failed", it) }
            OrionTrace.end()
        } finally {
            stop.set(true)
            submitThread.interrupt()
            submitThread.join()
            pollThread.join()
            telemetry?.close()
        }
        fillFailure.get()?.let { throw IllegalStateException("orion5-fill failed", it) }

        return Result(ok.get(), failed.get(), (System.nanoTime() - start) / 1_000_000)
    }
}
