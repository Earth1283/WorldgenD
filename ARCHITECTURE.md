# Architecture

How a WorldgenD run is put together, and what has bitten people before. For the narrative see
[`TUTORIAL.md`](TUTORIAL.md); for evidence see the findings files (cited as `#N`).

## Run flow

1. `HeadlessWorldgen.kt` loads the server jar through `ServerRuntime.kt` (a `URLClassLoader`),
   replays `Bootstrap.bootStrap()`, and builds a real `DedicatedServer` and `ServerLevel` by
   reflection (`Reflect.kt`, `ServerBootstrap.kt`). `ServerBootstrap.kt` selects the auth and
   `DedicatedServer` constructor signatures dynamically across Minecraft 26.1.1 and 26.3. No tick loop ever runs.
2. `-Dscheduler` picks a fill strategy. `mosaic` is the original 256-phase tiling; `orion*` are
   the frontier schedulers.
3. The fill submits `getChunkFuture(..., true)` for every chunk in a `-Dmosaic.tile` square and
   waits with `managedBlock()`. A plain `join()` deadlocks.
4. The run ends by writing the result file (`orion_result.txt`: scheduler, ok/failed counts, total
   time, MSPC percentiles, and one line per active patch or C1GC). Read results from this file.

## Scheduler lineage

| Scheduler | Role |
|---|---|
| `mosaic` | Fixed 16-modulus phases; independence by construction (#7-#8) |
| `orion` .. `orion3` (`Orion*.kt`) | Dispatch a chunk when `isSafe()` says no in-flight chunk is within the dependency radius; v2.1+ narrow candidates with `PendingSpatialIndex`/`HeldCenterIndex`. Baselines only |
| `orion4` | v3 plus the structure-generator thread-safety patch |
| `orion5` .. `orion5.10` (`OrionV5.kt`, `OrionParallelSteps.kt`) | Admits up to `-Dorion.maxinflight` chunks and dispatches generation steps to the background pool (#62) |

Within v5.x each version is the previous one plus patches, so a result file's patch lines show
what actually loaded.

## The agent

`OrionPatchAgent.kt` is the `Premain-Class` of the agent jar (`./gradlew agentJar`, output
`build/libs/orion-agent.jar`). It rewrites vanilla classes with javassist as they load, gated by
flags. v5 and later need all three of:

- `-Dorion.patchReentrancy=true`
- `-Dorion.patchStructureGenState=true`
- `-Dorion.patchParallelSteps=true`

The compute patches (`DensitySimdPatch`, `ImprovedNoisePatch`, `AllocationPatch`,
`DensityCellPatch`, `RegionChunkMemo`, `StagePatch`, `OldChunkScan`) are enabled automatically by the scheduler name; the
`-Dorion.patch*` properties force them on for other schedulers. `HeadlessWorldgen` and `OrionPatchAgent`
gate legacy 26.1.1 compute patches (`DensitySimdPatch`, `DensityCellPatch`, `ImprovedNoisePatch`,
`StagePatch.biomeFlat`, and absent `AllocationPatch` targets) on runtime class presence so both
26.1.1 and 26.3 run from the same agent jar without silently dropping active targets (`requireInstalled`
still enforces every present target). `SavedWorldProbe.kt` verifies saved region NBT via `RegionFileStorage`.

### The 26.3 path

`Orion5Profile` parses the scheduler suffix as an integer. The launcher and agent use the
same version gates. `TerrainPatch` runs only for `orion5.10` with the volume terrain classes
present. It checks the selected transform targets before timing. The Java kernels take arrays
and primitives. The agent resolves Minecraft types inside the server class loader.

* `VolumeNoise` groups vertical samples by noise lattice cell. The table stores the final
  gradient permutation, including the adjacent wraparound gradient. Rounding order matters.
  `VolumeVector` evaluates complete groups of adjacent Y positions within that cell.
  The preferred vector width is reported in `vectorWidth`. Short tails, an absent
  vector module and `-Dorion.simd=scalar` take the scalar path.
* `VolumeCell` handles complete 4 by 8 by 4 interpolation cells in ordinary density
  buffers. It preserves the seven successive float additions down each column. Partial
  cells use the original sampler. `StructureDensityPatch` visits each structure piece
  and junction in order, adding its contribution only within reach of the kernel.
* `ColumnPatch` handles a run of 15 air or default rock blocks during terrain fill.
  The air shortcut requires a matching fluid picker above both the sea and aquifer
  cutoffs. The rock shortcut requires an empty column in a four-bit section with the
  expected palette, a non-ticking dry block and both heightmap predicates. The original
  code still processes the last position and sets the aquifer's fluid update flag.
* `MaterialPatch` compiles the server's actual rules. `MaterialPlan` shortcuts only decisions it
  can prove. The original evaluator handles unknown rules, boundary cases and possible ore.
  A `finally` block returns the borrowed buffers. `DensityPoolPatch` separately releases the
  cached volumes owned by a closing noise chunk.
* `SectionPatch` acquires the section locks for an ordinary protochunk once per surface
  pass. Its setter checks the calling thread against the lock owner before using the
  existing unchecked overload. Cleanup releases only the acquired locks, in reverse
  order, even if material compilation or evaluation fails.
* `GradientPatch` handles the one float that a vertical material gradient draws at
  a position. With the exact Xoroshiro factory it uses the same positional seed,
  the server's 128-bit generator and the high 24 bits of the first result. Other
  factories use the original call. No generator state is reused across positions.
* `AquiferGrid` caches the horizontal part of the twelve distance calculations, retaining the
  original order on ties. `ClimateIndex` flattens the server's tree, keeping its per-thread
  previous result. Unsupported inputs use the server search.
* `LightPagesPatch` copies a table of 512 page references for each visible snapshot.
  `SkyColumnsPatch` uses 256 pages for the separate map of top sky sections.
  Writers clone a shared page before its first mutation. Missing columns read the
  default from the current snapshot, even if the page predates a change to the
  lowest section. Vanilla still manages the light arrays, read cache and publication.
  The opt-in #77 probe disables both patches.
  With `-Dorion.lightAllocation=true`, the agent brackets the map clones with per-thread
  byte counters. The ordinary timing path has no probes at those call sites.

## C1GC

From v5.4, finished chunks are reclaimed so a 65,536-chunk run fits in memory. Per-chunk
lifecycle (`c1gc/ChunkLifecycle.kt`): `ACTIVE -> QUARANTINED -> COLLECTIBLE -> DETACHED ->
PERSISTED`, and illegal transitions throw.

- QUARANTINED: outside `RETAIN_RADIUS` (12) of the frontier, not yet proven safe.
- At `COLLECTIBLE`, Orion has requested ticket removal, processed a bounded set of
  distance updates and unloads, and cleared POI entries. It groups the updates into
  batches of 64 (#69).
- At `DETACHED`, Minecraft has produced the snapshot for asynchronous encoding.
  The JVM can collect the original chunk once all remaining references disappear.
- PERSISTED: written to vanilla `.mca` files under `servers/.run/headless/dimensions/`.

The old-generation threshold (`-Dorion.c1gc.pressure`) defaults to 0.5 on v5.5 and 0.3
from v5.6 onward. With 26.3 terrain, 5.10 uses zero to start streaming eligible chunks
immediately at tile 12 in the Overworld, tile 15 in the Nether and tile 18 in the End.
The cutoffs reflect the 16 GiB ParallelGC experiments in #94. A write permit covers submission
through completion of the callback. Flush waits for all permits and checks that the
persisted and detached counts agree. A full encoder queue pauses new admissions. The poll
thread retries up to one batch of snapshots between Minecraft tasks so it can keep answering
worker requests even when a write depends on those workers.

The default codec is LZ4. `orion.c1gc.ringCapacity` and `orion.c1gc.maxPendingWrites`
both default to 512 and bound different queues. Benchmark in fresh directories.
The queues have fixed limits, but the lifecycle map and other server data can
grow with the world. Minecraft can retain holders through separate loading
tickets for structure references after Orion removes its `FULL` ticket.
At 1,048,576 targets the 5.10 heap still reached 9.7 GiB after a full GC.
See `src/main/kotlin/io/github/eath1283/worldgend/c1gc/README.md`
and #69–71, #89–90, #94 and #96.

## Correctness checks

Timing runs leave verification off. For correctness use a small tile with
`-Dorion.deterministicFeatures=region`, `-Dorion.patchWorldgenLight=true`,
`-Dorion.parallelSteps.verify=true`, `-Dorion.simd.verify=true` and
`-Ddescribe.histogramfile=<path>` (SHA-256 over every block position, #66). "Bit-exact" claims in
the docs mean equal digests in this mode.

The v5.10 study adds `-Dorion.terrain.verify=true` to check shortcuts against server
calculations. `findings/run_orion510.py --mode check` checks live block and biome hashes,
decodes the saved palettes through the server's block codec and checks the round trip.
The probe derives expected point-of-interest coordinates and types from the saved blocks with
the server registry. It also compares serialized states, biomes, heightmaps, light, points
of interest, structure starts and references between arms. Nether fortress starts own
their mutable piece weights in all patched modes.

In ordered mode INITIALIZE_LIGHT waits for feature writers one chunk away. A target
on the edge also waits for the adjacent exterior chunks to reach LIGHT. Only target
chunks take this second dependency, so the outer ring cannot wait back on the target.
`region` orders feature work within two chunks of the requested square. `closure`
also follows lower-color dependencies beyond that bound. The `boundaryLights`
counter measures distinct exterior requests. Older `region` results used a one-chunk
feature boundary and can differ near the perimeter. The control flag
`-Dorion.orderBoundaryLight=false` restores that extent and skips the exterior LIGHT
requests. Neither wait applies to ordinary runs.

## Gotchas

- **Console output vanishes after `Bootstrap.bootStrap()`** (#56; root cause unisolated). Do not
  rely on stdout or stderr after bootstrap. Use the result file or `-Dworldgen.progressfile`.
- **One `pollTask` caller.** Only the poll thread (`orion5-poll`) may call `pollTask` (#34).
  Main-thread-only vanilla work (ticket removal, `runDistanceManagerUpdates`, `processUnloads`)
  goes through the `onPoll` hook. `onComplete` fires on whichever thread finished the chunk;
  doing that work there races the poll thread and corrupts fastutil sets
  (`AIOOBE` in `LongLinkedOpenHashSet.fixPointers`) (#70).
- **Never gate persistence on `ChunkAccess.tryMarkSaved()` or `isUnsaved()`.** With no tick
  loop, the flag is already false for nearly every chunk (63 of 64 in a smoke test), and false
  does not mean the data reached disk. Treat every chunk as needing persistence. Revisit this
  entirely if the code ever runs in a ticking server.
- **ParallelGC `collectionUsage` lags.** It refreshes for Old Gen only after a full GC, which
  happens when old gen is already full. A pressure gate built on it armed at 10.6 GB and cost 698 s
  of full GCs. Use current `usage.used` (#70).
- **Validate memory triggers at tile 16.** Both traps above passed small smoke tests and showed
  up only at 65,536 chunks or with `pressure=0` repeated.
- **Queued server tasks never run unless told to.** Vanilla runs `MinecraftServer` tasks only
  while a tick has time left, and nothing ticks here. `onStructureStartsAvailable` and POI updates
  queue one task per chunk, each holding its `ProtoChunk`, so before v5.8 every generated chunk
  stayed reachable (~180 KB each) and C1GC freed nothing. v5.8 sets `nextTickTimeNanos` to
  `Long.MAX_VALUE` so the poll thread runs them. Check the result file's `serverTasks pending=`
  (#82).
- **Two dispatchers share one queue level.** Each chunk holder has a single `queueLevel` field,
  and the worldgen and light dispatchers both write it from their own threads. A late write puts
  back a stale level, and a generation task submitted then is filed under it (35-44 instead of
  33). Level 33 never empties during a fill, so that task waits until the end. v5.9 patches
  `ChunkTaskPriorityQueue` to keep its own levels (`-Dorion.dispatcherResort`, #83).
- **The poll thread must count as the server thread everywhere.** The reentrancy patch only
  covers code running inside `pollTask()`. C1GC unloads chunks between tasks; an Allay removed
  there calls `getChunk`, which queued a task for the poll thread and waited on it forever. v5.9
  sets `OrionServerThread` for the whole fill (`-Dorion.pollServerThread`, #83).
- **Stuck chunks.** `-Dorion.stallSeconds` (default 30) appends a dump to `orion_stall.txt` for any
  chunk unfinished that long: neighbor statuses, futures, dispatcher queues and the poll thread's
  stack. The result file's `stalls count=` should be 0.
- **Screen scheduler changes at tile 16.** At 6,400 chunks warm-up dominates; #75's nulls became
  wins at 65,536 chunks (#83).
- **Noise floor is ~9%.** Run-to-run variance on the reference box (#16/#17). Pair and rotate
  runs, and report medians. Several shipped "wins" (v5.1, v5.2, v5.3) are inside it.
- **The seed defaults to 69** (`-Dworldgen.seed` overrides). Changing it changes every digest.
- **The light engine is not a lever.** v5.7's top allocator is `swapSectionMap`, but removing
  its copy did not speed anything up (#76, #77).

## Adding a scheduler or patch

Add the name to `HeadlessWorldgen.kt`'s scheduler checks (patch install, `maxinflight` default,
C1GC pressure default, result-file lines), to `OrionPatchAgent.kt`'s patch selection, to
`../harness/src/config.rs` (`SCHEDULERS` and the per-scheduler flag lists), and to the `-Dscheduler`
list in `README.md`. Then add a finding and a row to `findings/leaderboard_entries.csv`.
