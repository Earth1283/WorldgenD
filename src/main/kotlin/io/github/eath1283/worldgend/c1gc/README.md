# C1GC (Chunk-First Garbage Collector)

*A collector for a heap that Java's own collectors were never told about.*

## The incident

Someone ran Orion v5.3 at 256x256 chunks (65,536 of them, per the discovery report) and
watched it either OOM outright or grind itself into GC purgatory depending on the heap you
gave it. Nothing was wrong with generation. Nothing was wrong with the scheduler. The bug was
that WorldgenD was never taught that a chunk, once generated, is allowed to stop existing.

When `getChunkFuture(..., true)` requests a chunk, Minecraft adds a
`TicketType.UNKNOWN` ticket. A ticking server ages these tickets. The
headless generation loop skips the ordinary tick, so the tickets can keep
chunks reachable from `ChunkMap` for the rest of the job. A full GC cannot
free an object if the server still holds a reference to it.

C1GC is not a JIT trick, not a new GC algorithm, and not a lie about what "garbage collected"
means. It is a bouncer standing at the door of `ChunkMap`, and its only job is convincing
Java's real garbage collector that some of these chunks are, in fact, allowed to leave.

## The five stages of chunk grief

```
ACTIVE ---> QUARANTINED ---> COLLECTIBLE ---> DETACHED ---> PERSISTED
             (past frontier)   (processed)     (snapshot)     (write complete)
```

**ACTIVE.** The chunk is alive, resented by nobody, possibly still load-bearing for a
neighbor's generation step. Standard chunk behavior. Boring. Fine.

**QUARANTINED.** The x-frontier says this chunk is now more than `RETAIN_RADIUS` (12; the
generation pyramid's real dependency radius is 8, per `ChunkEvictor.kt`'s own bytecode-checked
math, plus a margin because trust is earned) columns behind the leading edge of generation.
Nobody *should* need it anymore. This is a heuristic, not a proof, and C1GC is very clear with
itself about the difference — which is why nothing gets thrown away yet.

**COLLECTIBLE.** Orion flushes the chunk's POI data and requests removal of
its `FULL` generation ticket. In each batch it runs a bounded loop of distance-manager
updates, processes unloads and clears the chunk's POI entries. C1GC still holds
the chunk in the pending batch while taking its snapshot.

**DETACHED.** Minecraft's `SerializableChunkData.copyOf(level, chunk)` makes
the snapshot used by the encoder. The asynchronous job receives the record and
position. Orion clears the pending batch after submitting all its snapshots.
Other server objects can still hold references. The lifecycle counters track
Orion's work. They cannot tell us when the JVM reclaimed any particular chunk.

**PERSISTED.** The write future completes through Minecraft's
`ChunkMap.write(ChunkPos, CompoundTag)`, inherited from `SimpleRegionStorage`
and dispatched to `IOWorker` and `RegionFileStorage`. This records completion
of a region write. Findings #93 and #95 check the contents and reloads
of exported worlds separately.

A chunk may only advance one state at a time, in this exact order, or the transition table in
`ChunkLifecycle.kt` throws. This project has learned the hard way (many times over, see
`cursed-scientific-advancements.md`) that a scheduler which "shouldn't" reach an impossible
state and a scheduler which *cannot* reach an impossible state are very different scheduling
guarantees. C1GC picked the second one.

## The plot twist nobody asked for

Mojang already ships a dedicated IO worker. It's called `IOWorker`. It has a
`PriorityConsecutiveExecutor` and a `pendingWrites` map and everything. It's sitting right there
in every vanilla server, doing nothing useful in a benchmark harness that never asked it to
persist anything, because `-Dsaveworld=false` is the default and nobody was calling `save()`
until a chunk got evicted.

C1GC did not reinvent this. C1GC noticed it, and got out of its way for the part it's actually
good at (writing bytes to an `.mca` file, which is a solved problem Mojang solved years ago) —
while keeping the part that was missing entirely: an explicit, *bounded*, elastic pool of
workers doing the CPU-bound NBT encode *before* handing off to that real `IOWorker`, so
serializing a chunk's data doesn't have to fight Orion's own generation threads for a slot on
the shared `ForkJoinPool` they both, until now, were quietly sharing.

## How the queues apply backpressure

The frontier ring delays reclamation behind the 12-column safety margin. The I/O queue
holds detached snapshots. Both use `orion.c1gc.ringCapacity` (512 by default). The encoder
pool starts with one thread and can grow to `orion.c1gc.maxIoWorkers` (four by default).
The separate write gate limits the number of encodes and submitted writes waiting for
completion. Its default is 512 permits.

When the I/O queue and all encoders are busy, `SnapshotHandoff` holds the remainder of
the current batch, up to 64 snapshots. New target admissions pause. The poller keeps
serving Minecraft tasks and tries to enqueue the waiting snapshots without blocking.
It takes another batch only after those snapshots fit. The result reports the cumulative
`deferredSnapshots` and the high-water mark `peakDeferredSnapshots`. Once all targets finish
and the poller has joined, the final flush can wait for queue capacity.

The old `CallerRunsPolicy` could block the poller on a write permit. A vanilla save on
the same I/O lane can depend on a worldgen worker that needs the poller to answer a
chunk request. See #94 for the stall and the saturated-queue tests.

## The bill vanilla was actually sending us

The first cut of C1GC settled vanilla's distance/light graph (`runDistanceManagerUpdates()`,
which walks `ChunkTracker`/`DynamicGraphMinFixedPoint`) once per chunk, immediately after removing
that chunk's ticket. A JFR profile at champion scale said otherwise: that one call chain was
**~40% of all CPU time**, more than actual worldgen. Vanilla doesn't need to hear about a ticket
removal the instant it happens — the graph keeps its own pending-update state regardless of how
many mutations pile up before the next settle. So C1GC now removes tickets one at a time (cheap)
and settles the graph and calls `processUnloads()` once per batch of up to
`BATCH_SIZE` (64) chunks. The profile after batching attributed 0.7% to this work.

## v5.5: collect when there's pressure, on the right thread, with a cheaper codec

**Don't collect an empty heap.** Under `orion5.5`, C1GC keeps its bookkeeping from the first chunk
but only starts reclaiming once the old generation's *current* occupancy crosses
`-Dorion.c1gc.pressure` (default `0.5`) of its max. At champion scale (6,400 chunks) it never
arms, so the ticket/POI/NBT/disk work costs nothing. At 65,536 chunks it arms partway through,
drains the backlog it had been deferring, then behaves like v5.4. `pressure=0` reproduces v5.4's
reclaim-from-the-first-chunk behavior. The first cut read `collectionUsage` (live set after the
last collection). That was a mistake: ParallelGC refreshes it only after a full GC, and the first
full GC happens only once the old gen is already full. It armed at 10.6GB live, then spent 698s
in back-to-back full GCs. Current occupancy arms while there's still room (finding #70).

**Main-thread work happens on the main thread.** `markComplete` fires from whichever thread
completed the chunk future, often a worker. v5.4 removed tickets and settled `DistanceManager`
right there, racing the poll thread's own `runDistanceManagerUpdates()` on a graph that isn't
thread-safe. It showed up once as an `ArrayIndexOutOfBoundsException` inside
`LongLinkedOpenHashSet.fixPointers`. Now `markComplete` only records (and checks pressure), and
`drain()` does the reclamation from the poll thread between `pollTask` calls, where no vanilla
task is mid-update. This fix applies to `orion5.4` as well.

**LZ4 regions.** `orion5.5` sets vanilla's own `region-file-compression=lz4`
(`RegionFileVersion` id 4, `LZ4BlockOutputStream`) before boot. Vanilla reads it back through
the per-chunk codec byte. Verified by decoding a whole 65,536-chunk world through
`RegionFile.getChunkDataInputStream` with 0 errors. `-Dorion.c1gc.compression=deflate`
restores the default. The tradeoff: about 45% more disk for less encode CPU on the `IO-Worker`
lane.

## v5.6: earlier pressure trigger

`orion5.6` defaults to `-Dorion.c1gc.pressure=0.3`. In one 65,536-chunk comparison with
the same 16-chunk admission window, this completed in 519.6s with 28 full GCs totaling
64.0s; `pressure=0.5` completed in 553.4s with 37 full GCs totaling 85.4s. The lower
trigger reduced old-generation occupancy at arming, but the end of the run still had
repeated allocation-failure full GCs. This is a mitigation, not a complete GC fix.

## v5.10 and the first drain

With the 26.3 terrain pipeline, v5.10 starts reclamation immediately once the request
covers at least 36,864 chunks in the Overworld (tile 12), 57,600 in the Nether
(tile 15) or 82,944 in the End (tile 18). Finding #94 used 16 GiB ParallelGC.
Smaller jobs and the legacy pipeline keep the 30% threshold.
`-Dorion.c1gc.pressure` overrides that choice. Immediate reclamation only changes when
the poll thread can start emptying the backlog. The 12-column retention rule still applies.
See [finding #90](../../../../../../../../scientific-findings-81-120.md) for the
pause that triggered the investigation.

The result line includes `armedAtCompletion`, `peakBacklog` and `peakOldGenUsedMb`.
Backlog counts eligible chunks waiting for the poll thread after leaving the ring. Old-gen
occupancy is sampled every 64 completions, including after arming, and includes garbage that
has not been collected yet. `peakPendingWrites` counts the separate I/O permits.

On all versions with C1GC, a write holds its permit through the completion callback.
After the I/O producers stop, flush acquires every permit and checks the persisted count.
It propagates the first callback failure, including errors from the lifecycle tracker.
If final world saving is enabled, the server also waits for the point-of-interest storage
barrier on each level after saving chunks. This last step is outside the generation timer.

## What C1GC bounds

The retention radius and the bounded queues limit how many completed chunks we keep
in memory once reclamation starts. Other state, such as the lifecycle tracker, still
grows with the requested square. Reclamation costs CPU and disk bandwidth. Starting
it early can reduce wall time by overlapping writes with generation when the job
would otherwise build a backlog. A small job can finish faster without any eviction.
Findings #90 and #94 measure both effects.

At 1,048,576 targets in Minecraft 26.3, 5.10 persisted 1,036,288 chunks in
each timed run. Heap occupancy immediately after full collections still
reached 9,859 and 9,921 MiB on a 16 GiB heap. Allow for the memory held
by the rest of the server when selecting a world size. Finding #96 compares
the progress and memory readings at this scale.

In 26.3, removing the level-33 `FULL` ticket leaves tickets for other
statuses intact. During structure placement, cat variant selection can
request `STRUCTURE_REFERENCES` through the server chunk cache. A level-36
ticket for that lookup can keep a 17 by 17 square of holders loaded.
Finding #96 reconstructs the remaining map from the ticket coordinates.
The removal experiment there runs only on a separate diagnostic build
after all generation and C1GC writes finish.

## Known simplifications (said out loud, not buried)

- `ChunkMap.save()`'s own `markPosition(pos, chunkType)` bookkeeping (an `isExistingChunkFull`
  bitset used for later save-path checks) is skipped — C1GC bypasses `save()` entirely rather
  than calling it, so this one piece of vanilla accounting never runs. Costs nothing observable
  in a one-shot headless run that exits after generation; would need revisiting for a long-lived
  ticking server.
- The final `chunkMap.write()` dispatch still funnels through vanilla's own single `IOWorker`
  thread underneath, regardless of how many C1GC IO workers call it. The elastic pool
  parallelizes the CPU-bound `copyOf`/`write()` encode step, not the actual disk fsync — that
  part of the ceiling is still Mojang's, on purpose, because two threads racing to write the
  same region file is a corruption bug waiting to happen, not a feature.
- `tryMarkSaved()`'s dirty flag turned out to be a red herring in this headless runtime (see
  the finding this shipped with) — it's consumed for hygiene, not trusted as a gate. If this
  code ever runs inside an actual ticking server, that assumption is exactly the first thing to
  re-check.
