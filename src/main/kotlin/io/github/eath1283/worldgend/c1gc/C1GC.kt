package io.github.eath1283.worldgend.c1gc

import io.github.eath1283.worldgend.Mc
import io.github.eath1283.worldgend.call
import java.lang.invoke.MethodHandles
import java.lang.management.ManagementFactory
import java.lang.management.MemoryPoolMXBean
import java.lang.management.MemoryType
import java.util.concurrent.ArrayBlockingQueue
import java.util.concurrent.BlockingQueue
import java.util.concurrent.CompletableFuture
import java.util.concurrent.RejectedExecutionHandler
import java.util.concurrent.Semaphore
import java.util.concurrent.ThreadPoolExecutor
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicInteger
import java.util.concurrent.atomic.AtomicReference

// Same x-frontier bound as ChunkEvictor.kt, kept as its own copy since this ring feeds the
// COLLECTIBLE proof rather than a direct evict.
private class FrontierRing(private val capacity: Int) {
    private val buf = LongArray(capacity)
    private var head = 0
    private var size = 0

    @Synchronized
    fun push(value: Long): Long? {
        var bumped: Long? = null
        if (size == capacity) {
            bumped = buf[head]
            head = (head + 1) % capacity
            size--
        }
        buf[(head + size) % capacity] = value
        size++
        return bumped
    }

    @Synchronized
    fun drainAll(): LongArray {
        val out = LongArray(size)
        for (i in out.indices) out[i] = buf[(head + i) % capacity]
        head = 0
        size = 0
        return out
    }

    @Synchronized
    fun occupancy() = size
}

// Only the poller submits snapshots during fill. It must keep servicing chunk requests
// even if a vanilla save on the I/O lane needs a worldgen worker to finish its encoding.
internal class SnapshotHandoff(private val batchSize: Int) : RejectedExecutionHandler {
    private val deferred = ArrayDeque<Runnable>()
    private var flushing = false
    @Volatile var paused = false
        private set
    var peak = 0
        private set
    var deferrals = 0
        private set

    override fun rejectedExecution(task: Runnable, executor: ThreadPoolExecutor) {
        check(!executor.isShutdown)
        if (flushing) {
            executor.queue.put(task)
            return
        }
        check(deferred.size < batchSize) { "More than one batch of snapshots deferred" }
        deferred.addLast(task)
        paused = true
        deferrals++
        peak = maxOf(peak, deferred.size)
    }

    // Rejection implies all workers were started. At least the core worker stays alive.
    fun resume(queue: BlockingQueue<Runnable>): Boolean {
        if (!paused) return true
        while (deferred.isNotEmpty()) {
            if (!queue.offer(deferred.first())) return false
            deferred.removeFirst()
        }
        paused = false
        return true
    }

    // Called after the submitter and poller have joined. The final drain can block.
    fun beginFlush(queue: BlockingQueue<Runnable>) {
        flushing = true
        while (deferred.isNotEmpty()) {
            queue.put(deferred.first())
            deferred.removeFirst()
        }
        paused = false
    }
}

// Bounds pending IOWorker writes so a slow disk backpressures serialization instead of piling up tags in heap.
internal class PendingWriteGate(val limit: Int) {
    init {
        require(limit > 0) { "maxPendingWrites must be positive" }
    }

    private val permits = Semaphore(limit)
    private val active = AtomicInteger(0)
    private val peak = AtomicInteger(0)
    private val throttled = AtomicInteger(0)
    private val callbackFailure = AtomicReference<Throwable>()

    fun activeCount() = active.get()
    fun peakCount() = peak.get()
    fun throttledCount() = throttled.get()

    fun submit(write: () -> CompletableFuture<*>, onComplete: (Throwable?) -> Unit) {
        if (!permits.tryAcquire()) {
            throttled.incrementAndGet()
            permits.acquireUninterruptibly()
        }
        val cur = active.incrementAndGet()
        peak.accumulateAndGet(cur, Math::max)
        val future = try {
            write()
        } catch (t: Throwable) {
            release()
            throw t
        }
        future.whenComplete { _, err ->
            try {
                onComplete(err)
            } catch (failure: Throwable) {
                // whenComplete would otherwise capture this only in its discarded return value.
                callbackFailure.compareAndSet(null, failure)
            } finally {
                release()
            }
        }
    }

    private fun release() {
        active.decrementAndGet()
        permits.release()
    }

    // Producers have stopped. A completed future alone says nothing about its callback.
    fun awaitAll() {
        permits.acquireUninterruptibly(limit)
        permits.release(limit)
        callbackFailure.get()?.let { throw IllegalStateException("C1GC write callback failed", it) }
    }
}

// Bounded chunk-reclamation for sustained Orion runs. See c1gc/README.md for the pitch.
class C1GC(
    private val mc: Mc,
    private val chunkSource: Any,
    private val minX: Int,
    private val maxX: Int,
    private val zPerX: Int,
    private val ringCapacity: Int = RING_CAPACITY,
    maxIoWorkers: Int = MAX_IO_WORKERS,
    // A positive pressure waits for this fraction of current old-gen occupancy.
    private val pressure: Double = 0.0,
    maxPendingWrites: Int = MAX_PENDING_WRITES,
) {
    companion object {
        const val RETAIN_RADIUS = 12
        const val RING_CAPACITY = 512
        const val MAX_IO_WORKERS = 4
        const val MAX_PENDING_WRITES = 512
        // #69's JFR profile: runDistanceManagerUpdates()'s graph settle (DynamicGraphMinFixedPoint)
        // was ~40% of total CPU time called once per chunk. Removing tickets in batches before
        // settling once amortizes that cost across BATCH_SIZE chunks instead of paying it per chunk.
        const val BATCH_SIZE = 64
        const val PRESSURE_CHECK_EVERY = 64
        // Per drain() call, so the poll thread keeps serving vanilla's main-thread tasks between batches.
        const val DRAIN_PER_CALL = BATCH_SIZE

        private fun oldGen(): MemoryPoolMXBean? = ManagementFactory.getMemoryPoolMXBeans().firstOrNull {
            it.type == MemoryType.HEAP && it.isCollectionUsageThresholdSupported &&
                (it.name.contains("Old") || it.name.contains("Tenured"))
        }
    }

    private data class Pending(val cx: Int, val cz: Int, val pos: Any, val packed: Long, val chunk: Any)

    private val lifecycle = LifecycleTracker()
    private val remainingPerX = IntArray(maxX - minX + 1) { zPerX }
    private var frontier = 0
    private val pendingByX = HashMap<Int, MutableList<Int>>()
    private val ring = FrontierRing(ringCapacity)
    private val pendingBatch = mutableListOf<Pending>()
    private val backlog = ArrayDeque<Long>()
    private val oldGenPool = oldGen()
    private var peakBacklog = 0
    @Volatile private var armed = pressure <= 0.0
    private var armedAtCompletion = if (armed) 0 else -1
    private var completions = 0
    private var peakOldGenUsed = 0L

    private val quarantined = AtomicInteger(0)
    private val collectible = AtomicInteger(0)
    private val detached = AtomicInteger(0)
    private val persisted = AtomicInteger(0)
    private val ioThreadNum = AtomicInteger(0)
    private val writeGate = PendingWriteGate(maxPendingWrites)

    private val chunkMap = mc.field(chunkSource.javaClass, "chunkMap", chunkSource)!!
    private val ticketStorage = mc.field(chunkMap.javaClass, "ticketStorage", chunkMap)!!
    private val level = mc.field(chunkMap.javaClass, "level", chunkMap)!!
    private val cChunkPos = mc.c("net.minecraft.world.level.ChunkPos")
    private val chunkPosCtor = mc.ctor(cChunkPos, Int::class.javaPrimitiveType!!, Int::class.javaPrimitiveType!!)
    private val packChunkPos = mc.publicMethod(cChunkPos, "pack")
    private val cTicket = mc.c("net.minecraft.server.level.Ticket")
    private val cTicketType = mc.c("net.minecraft.server.level.TicketType")
    private val ticketCtor = mc.ctor(cTicket, cTicketType, Int::class.javaPrimitiveType!!)
    private val ticketTypeUnknown = mc.staticField(cTicketType, "UNKNOWN")!!
    private val ticketLevel: Int = run {
        val cChunkLevel = mc.c("net.minecraft.server.level.ChunkLevel")
        val cChunkStatus = mc.c("net.minecraft.world.level.chunk.status.ChunkStatus")
        val full = mc.staticField(cChunkStatus, "FULL")
        mc.publicMethod(cChunkLevel, "byStatus", cChunkStatus).call(null, full) as Int
    }
    private val removeTicket = ticketStorage.javaClass.getMethod("removeTicket", cTicket, cChunkPos)
    private val runDistanceManagerUpdates = mc.method(chunkSource.javaClass, "runDistanceManagerUpdates")
    private val processUnloads = mc.method(
        chunkMap.javaClass, "processUnloads", java.util.function.BooleanSupplier::class.java,
    )
    private val alwaysTrue = java.util.function.BooleanSupplier { true }

    private val poiManager = mc.field(chunkMap.javaClass, "poiManager", chunkMap)!!
    private val cSectionStorage = mc.c("net.minecraft.world.level.chunk.storage.SectionStorage")
    private val poiStorage = mc.field(cSectionStorage, "storage", poiManager)!!
    private val poiLoadedChunks = mc.field(cSectionStorage, "loadedChunks", poiManager)!!
    private val poiFlush = mc.publicMethod(cSectionStorage, "flush", cChunkPos)
    private val lookup = MethodHandles.publicLookup()
    private val poiStorageRemove = lookup.unreflect(poiStorage.javaClass.getMethod("remove", Long::class.javaPrimitiveType)).bindTo(poiStorage)
    private val poiLoadedChunksRemove = lookup.unreflect(poiLoadedChunks.javaClass.getMethod("remove", Long::class.javaPrimitiveType)).bindTo(poiLoadedChunks)
    private val heightAccessor = mc.field(cSectionStorage, "levelHeightAccessor", poiManager)!!
    private val cLevelHeightAccessor = mc.c("net.minecraft.world.level.LevelHeightAccessor")
    private val minSectionY = mc.publicMethod(cLevelHeightAccessor, "getMinSectionY").call(heightAccessor) as Int
    private val maxSectionY = mc.publicMethod(cLevelHeightAccessor, "getMaxSectionY").call(heightAccessor) as Int
    private val cSectionPos = mc.c("net.minecraft.core.SectionPos")
    private val sectionPosAsLong = lookup.unreflect(mc.publicMethod(
        cSectionPos, "asLong",
        Int::class.javaPrimitiveType!!, Int::class.javaPrimitiveType!!, Int::class.javaPrimitiveType!!,
    ))

    private val getUpdatingChunkIfPresent = chunkMap.javaClass.getMethod("getUpdatingChunkIfPresent", Long::class.javaPrimitiveType)
    private val getLatestChunk = mc.publicMethod(mc.c("net.minecraft.server.level.GenerationChunkHolder"), "getLatestChunk")

    private val cChunkAccess = mc.c("net.minecraft.world.level.chunk.ChunkAccess")
    private val tryMarkSaved = mc.publicMethod(cChunkAccess, "tryMarkSaved")
    private val cServerLevel = mc.c("net.minecraft.server.level.ServerLevel")
    private val cSerializableChunkData = mc.c("net.minecraft.world.level.chunk.storage.SerializableChunkData")
    private val copyOf = mc.publicMethod(cSerializableChunkData, "copyOf", cServerLevel, cChunkAccess)
    private val writeRecord = mc.publicMethod(cSerializableChunkData, "write")
    private val cCompoundTag = mc.c("net.minecraft.nbt.CompoundTag")
    // inherited from SimpleRegionStorage; getMethod (unlike getDeclaredMethod) finds it anyway
    private val writeToRegionFile = mc.publicMethod(chunkMap.javaClass, "write", cChunkPos, cCompoundTag)

    // Once the pool and queue fill, defer at most one batch and throttle new admissions.
    private val handoff = SnapshotHandoff(BATCH_SIZE)
    private val ioQueue = ArrayBlockingQueue<Runnable>(ringCapacity)
    private val ioPool = ThreadPoolExecutor(
        1, maxIoWorkers, 30, TimeUnit.SECONDS, ioQueue,
        { r -> Thread(r, "c1gc-io-${ioThreadNum.incrementAndGet()}").apply { isDaemon = true } },
        handoff,
    )

    private fun pack(cx: Int, cz: Int) = (cx.toLong() shl 32) or (cz.toLong() and 0xFFFFFFFFL)
    private fun unpackX(p: Long) = (p shr 32).toInt()
    private fun unpackZ(p: Long) = p.toInt()

    @Synchronized
    fun markComplete(cx: Int, cz: Int) {
        val idx = cx - minX
        remainingPerX[idx]--
        while (frontier <= maxX - minX && remainingPerX[frontier] == 0) frontier++
        pendingByX.getOrPut(cx) { mutableListOf() }.add(cz)

        val safeUpToX = (minX + frontier) - RETAIN_RADIUS - 1
        val it = pendingByX.entries.iterator()
        while (it.hasNext()) {
            val (x, zs) = it.next()
            if (x > safeUpToX) continue
            for (z in zs) {
                val bumped = ring.push(pack(x, z))
                if (bumped != null) backlog.addLast(bumped)
            }
            it.remove()
        }

        peakBacklog = maxOf(peakBacklog, backlog.size)
        if (++completions % PRESSURE_CHECK_EVERY == 0) checkPressure()
    }

    @Synchronized
    private fun takeBacklog(max: Int): LongArray {
        val n = minOf(max, backlog.size)
        return LongArray(n) { backlog.removeFirst() }
    }

    // Ticket removal, distance-manager settles, and processUnloads mutate vanilla's main-thread-only
    // DistanceManager graph. markComplete fires on whichever thread completed the chunk (often a
    // worker), so reclamation runs here instead: on the poll thread, between pollTask calls, where
    // nothing vanilla is mid-update. Returns whether it did any work.
    fun drain(): Boolean {
        if (!armed || !handoff.resume(ioQueue)) return false
        val items = takeBacklog(DRAIN_PER_CALL)
        for (p in items) quarantineOne(unpackX(p), unpackZ(p))
        return items.isNotEmpty()
    }

    fun pauseAdmission() = handoff.paused

    // Current occupancy, not collectionUsage: ParallelGC only refreshes the latter after a full GC,
    // which first happens once the old gen is already full (#70's 65,536-chunk run armed at 10.6GB
    // live and spent 698s in full GCs). Promoted garbage can arm it early; that only costs v5.4's
    // always-on behavior, never an unbounded heap.
    private fun checkPressure() {
        val pool = oldGenPool ?: run {
            if (!armed) arm()
            return
        }
        val usage = pool.usage
        peakOldGenUsed = maxOf(peakOldGenUsed, usage.used)
        val max = usage.max.takeIf { it > 0 } ?: Runtime.getRuntime().maxMemory()
        if (!armed && usage.used > pressure * max) arm()
    }

    private fun arm() {
        armed = true
        armedAtCompletion = completions
    }

    // Only after fill() has stopped the poll thread, so this is the sole main-thread caller.
    fun flush() {
        handoff.beginFlush(ioQueue)
        if (armed) {
            for (p in takeBacklog(Int.MAX_VALUE)) quarantineOne(unpackX(p), unpackZ(p))
            for (p in ring.drainAll()) quarantineOne(unpackX(p), unpackZ(p))
        }
        settleBatch()
        ioPool.shutdown()
        while (!ioPool.awaitTermination(1, TimeUnit.MINUTES)) { /* wait for IO workers to drain */ }
        writeGate.awaitAll()
        check(persisted.get() == detached.get()) {
            "C1GC persisted ${persisted.get()} of ${detached.get()} detached chunks"
        }
    }

    // tryMarkSaved()'s dirty flag tracks incremental re-saves on a ticking server; this
    // runtime never ticks, so it's already false for most chunks by the time we get here
    // (set at status promotion, never consumed by anything else). Not a signal we can gate
    // on -- call it anyway so vanilla's own processUnloads-triggered save() no-ops instead of
    // racing us, but detach unconditionally regardless of what it returns.
    //
    // Only the ticket removal itself happens per chunk here. The distance-manager settle and
    // processUnloads are shared, expensive, whole-graph operations (#69's JFR profile: ~40% of
    // total CPU in DynamicGraphMinFixedPoint/ChunkTracker) -- paying that cost once per chunk
    // instead of once per batch was the actual bug, not anything about C1GC's own bookkeeping.
    private fun quarantineOne(cx: Int, cz: Int) {
        val pos = chunkPosCtor.newInstance(cx, cz)
        val packed = packChunkPos.call(pos) as Long
        lifecycle.advance(packed, ChunkLifecycle.QUARANTINED)

        val holder = getUpdatingChunkIfPresent.invoke(chunkMap, packed)
        val chunk = holder?.let { getLatestChunk.invoke(it) } ?: error("no live chunk at $cx,$cz for quarantine")
        quarantined.incrementAndGet()

        poiFlush.invoke(poiManager, pos)
        tryMarkSaved.invoke(chunk)

        val ticket = ticketCtor.newInstance(ticketTypeUnknown, ticketLevel)
        removeTicket.invoke(ticketStorage, ticket, pos)

        pendingBatch.add(Pending(cx, cz, pos, packed, chunk))
        if (pendingBatch.size >= BATCH_SIZE) settleBatch()
    }

    private fun settleBatch() {
        if (pendingBatch.isEmpty()) return
        var rounds = 0
        while (runDistanceManagerUpdates.invoke(chunkSource) as Boolean && rounds++ < 8) { /* drain */ }
        processUnloads.invoke(chunkMap, alwaysTrue)

        for (item in pendingBatch) {
            for (y in minSectionY..maxSectionY) {
                val key = sectionPosAsLong.invoke(item.cx, y, item.cz) as Long
                poiStorageRemove.invoke(key)
            }
            poiLoadedChunksRemove.invoke(item.packed)
            collectible.incrementAndGet()
            lifecycle.advance(item.packed, ChunkLifecycle.COLLECTIBLE)

            detachOne(item.pos, item.packed, item.chunk)
        }
        pendingBatch.clear()
    }

    private fun detachOne(pos: Any, packed: Long, chunk: Any) {
        val record = copyOf.invoke(null, level, chunk)
        detached.incrementAndGet()
        lifecycle.advance(packed, ChunkLifecycle.DETACHED)

        ioPool.execute {
            writeGate.submit(
                write = {
                    val tag = writeRecord.invoke(record)
                    writeToRegionFile.invoke(chunkMap, pos, tag) as CompletableFuture<*>
                },
                onComplete = { err ->
                    if (err != null) throw IllegalStateException("C1GC persist failed for $pos", err)
                    lifecycle.advance(packed, ChunkLifecycle.PERSISTED)
                    persisted.incrementAndGet()
                },
            )
        }
    }

    fun report(): String {
        val counts = lifecycle.countsByState()
        return "quarantined=${quarantined.get()} collectible=${collectible.get()} " +
            "detached=${detached.get()} persisted=${persisted.get()} " +
            "ringOccupancy=${ring.occupancy()} ioQueueOccupancy=${ioQueue.size} " +
            "ringCapacity=$ringCapacity maxIoWorkers=${ioPool.maximumPoolSize} " +
            "ioPoolSize=${ioPool.poolSize} ioPoolActive=${ioPool.activeCount} " +
            "deferredSnapshots=${handoff.deferrals} peakDeferredSnapshots=${handoff.peak} " +
            "pressure=$pressure armed=$armed armedAtCompletion=$armedAtCompletion unreclaimed=${backlog.size + ring.occupancy()} " +
            "peakBacklog=$peakBacklog oldGen=${oldGenPool?.name} peakOldGenUsedMb=${peakOldGenUsed shr 20} " +
            "inFlightWrites=${writeGate.activeCount()} peakPendingWrites=${writeGate.peakCount()} " +
            "writeThrottled=${writeGate.throttledCount()} maxPendingWrites=${writeGate.limit} " +
            "lifecycleCounts=$counts"
    }
}
