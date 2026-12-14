# WorldgenD: Findings #81-120

**Continuation from [`scientific-findings-41-80.md`](scientific-findings-41-80.md).** Same methodology. The timing runs use seed `69` except where an experiment labels an alternate seed.

From here on, each entry leads with the plain answer and keeps exact flags and file paths in a **Method** block at the end.

For **Orion 5.10 on Minecraft 26.3**, start with the [release comparison](#92-orion-510-against-59-on-minecraft-263)
and [saved worlds](#93-what-throughput-misses-in-saved-worlds). The [worker profiles](#91-where-minecraft-263-spends-the-saved-worker-time)
include the changes we rejected. The [million-chunk runs](#96-a-million-chunks-on-a-16-gib-heap)
cover sustained throughput and the memory still in use after the last write.

---

## 81. Why CPU savings seemed not to shorten the run: they do, but the "invisible" wins never saved CPU

**Short answer.** Orion v5.7 is limited by how much work its 7 workers have to do. Every extra
CPU-second of worker work adds about 1/7 of a second to the run, the most it can cost with 7
workers. No single-threaded part of the pipeline is close to full. So any change that really
cuts worker CPU will shorten the run in proportion.

The earlier optimizations that "saved CPU but didn't speed anything up" mostly did not save CPU
in the first place. Their savings came from profiler sample shares or from flawed timing, not
from measured worker CPU.

### The question

Several past changes looked like clear CPU wins on a profile but did not move total time: the
Perlin port (#67), the allocation fixes (#68), and the `mapAll` memo (#75). One explanation was
that the run is held up by something single-threaded (a lock, a lane, the main thread) rather
than by the workers. If so, worker CPU savings would be soaked up by waiting and never show.

### What we did

1. **Traced every run.** For every chunk step we recorded when it was requested, when it could
   start, when it actually started, and when it finished. We also timed how busy each
   single-threaded part was: the light lane, the worldgen lane, the main thread, and the global
   structures lock.
2. **Added CPU on purpose.** This is the direct test. A worker spins for a fixed amount of CPU
   time inside every noise step (1, 2, 3 or 6 ms). If the run has slack, the extra work
   disappears into it and total time barely moves. If the workers are the limit, total time grows
   by the added CPU divided by 7.
3. **Added CPU inside the structures lock.** A 0.5 ms spin is placed while that lock is held. If
   the lock is a true bottleneck, every millisecond there adds a full millisecond to the run.

Every arm ran interleaved with a plain baseline in the same rounds (39 runs at 6,400 chunks).

### Result 1: extra worker CPU costs the full 1/7

![#81: extra worker CPU vs extra run time](findings/critpath81_dose.png)

| Extra work | Added worker CPU per run | Runs | Extra run time (mean ± SE) | Expected if workers are the limit |
|---|---:|---:|---:|---:|
| 1 ms per noise step | 7.0 s | 6 | +1.90 ± 1.16 s | +1.0 s |
| 2 ms per noise step (block 1) | 14.1 s | 3 | +0.84 ± 0.82 s | +2.0 s |
| 2 ms per noise step (block 2) | 14.1 s | 6 | +1.04 ± 0.97 s | +2.0 s |
| 3 ms per noise step | 21.1 s | 6 | +2.21 ± 1.06 s | +3.0 s |
| 6 ms per noise step | 42.2 s | 3 | +6.61 ± 1.08 s | +6.0 s |

- A straight-line fit gives **0.135 ± 0.022 s of run time per added CPU-second** (about 1/7.4).
  The full-saturation value for 7 workers is 1/7 (0.143).
- The spin adds the CPU it claims: measured worker CPU rose 1.08 s per injected CPU-second.
- Small doses sit on the same line within their error bars. There is no flat "free" region at
  the start, so there is no slack for small savings to vanish into.
- The 65 runs from #74 tell the same story without any injection. Total time rises 1/7.0 s per
  extra worker CPU-second, correlation 0.98.

### Result 2: nothing single-threaded is the bottleneck

![#81: busy time of serial parts, and where a chunk's time goes](findings/critpath81_where.png)

- **Single-threaded parts are mostly idle.** The light lane is busy 31% of the time, the
  structures lock is held 18%, the main thread 14%, the worldgen lane 12%.
- **Workers are nearly full.** On average 5.6 of 7 workers are running code and about 0.6 are
  parked waiting for the structures lock. That leaves under one worker's worth of idle time.
- **A requested chunk takes about 108 ms.** Most of that is waiting rather than working: about
  29 ms waiting for neighbors to release their area locks, 24 ms waiting to be scheduled, and
  the rest running steps (noise is the biggest at 14 ms). These waits are what queueing looks like
  when workers are busy. They are not a fixed delay.
- **The numbers add up.** With 16 chunks in flight at 108 ms each, 6,400 chunks should take
  43.0 s. The six baseline runs averaged 43.3 s.

### Result 3: the structures lock is a partial exception

The 0.5 ms spin inside the structures lock added 4.9 s of lock-held time per run. Total time
rose **1.88 ± 1.05 s**. That is more than spreading the same CPU over 7 workers would cost
(+0.7 s), and much less than a true bottleneck would cost (+4.9 s).

The reason is that workers wait for this lock by parking, and a parked worker can't do anything
else. Lock waiting rose from 25 to 40 worker-seconds, so each extra second of holding the lock
kept about 3 workers parked. The lock is not the run's limit, but it costs more than its own CPU.

### Result 4: the old "invisible" wins, re-read

| Change | What was reported | Did worker CPU actually drop? | Reading now |
|---|---|---|---|
| `mapAll` memo (#75) | "removes ~18 thread-s of constructor time" | No: 284.2 vs 285.7 worker CPU-s in its own A/B | The 18 s came from comparing against an instrumented baseline its author flagged as inflated. No CPU was saved, so nothing to see. |
| Perlin port (#67) | `ImprovedNoise.p` fell from 10.6% to 0% of samples | Not measured | A profiler share can fall while total CPU stays the same (work moves to the caller). The wall-time tie is consistent with no net saving. |
| Allocation fixes (#68) | Fewer young GCs | Not measured | An allocation change, not a CPU change. #77 already showed allocation is not the lever. |
| Surface/biome shortcuts (#75) | 3.5-4.5% less worker CPU | Yes | Total time moved -3.7% (n=16), exactly what 1/7 predicts. It was under-powered for the 3-4% bar, not invisible. |

### What this means

- **Judge compute changes by measured worker CPU-seconds.** Profiler sample shares can't show
  whether total CPU went down. The trace now records worker CPU on every run.
- **Expect to need many pairs.** In this session a baseline run varied by about 3% run to run,
  so one pair's difference varies by about 4.5%. Confirming a real 3% win takes roughly 20-30
  interleaved pairs, not 5-10.
- **The big targets are still the big CPU users.** Noise, surface and biomes cover most of a
  chunk's working time. Scheduler tricks can't buy much, because there is under one idle worker
  to recover.
- **The structures lock is the one structural lever left.** It ties up about 0.6 workers in
  parking. #75's lane experiment found the freed workers had nothing else ready to do, so the
  win is unproven, but a finer-grained lock remains the only place where scheduling might help.

### Caveats

- **Heap was 10 GiB, not the 16 GiB champion spec.** A Minecraft server elsewhere on the VM held ~16 GB,
  so a 16 GiB pretouched heap was OOM-killed. Tile 5 peaks at ~1.6 GB of old gen. Every comparison
  here is within this study only.
- **Tracing is on in all study runs.** Four traced/untraced pairs showed no measurable cost
  (42.37 s vs 42.33 s mean).
- **A spin is not real code.** It uses CPU but doesn't allocate or touch memory. A real change
  can also shift GC or cache behavior, which a spin can't imitate.

### Method

Orion v5.7, tile 5 (6,400 chunks), 7 workers, seed 69, Corretto from `/root/minecraft-server/runtime/java`,
2026-11-09. Common flags:

```text
-Xms10g -Xmx10g -XX:+AlwaysPreTouch -XX:+UseParallelGC -Dmax.bg.threads=7
-javaagent:build/libs/orion-agent.jar -Dorion.patchReentrancy=true
-Dorion.patchStructureGenState=true -Dorion.patchParallelSteps=true
-Dscheduler=orion5.7 -Dorion.maxinflight=16 -Dorion.c1gc.pressure=0.3
-Dorion.trace=<prefix>   (all study runs)
-Dorion.inject=noise:1000 | noise:2000 | noise:3000 | noise:6000 | structure_starts:500
```

- New code: `OrionTrace.kt` (tracing and injection), hooks in `OrionParallelSteps.kt` and `OrionV5.kt`,
  and an agent patch timing `AbstractConsecutiveExecutor.run` for lane busy time.
- Runner: `findings/run_critpath.py` (blocks `dose1`: 3 rounds; `dose2`: 6 rounds; arm order
  reversed every other round). Overhead pairs: tags `ovh_t1-4` / `ovh_n1-4`.
- Analysis: `findings/critpath_analysis.py` (utilization and waits), `findings/critpath_dag.py`
  (rebuilds the step dependency graph from vanilla 26.1.1's requirement radii and follows each
  chunk's slowest dependency back to its request), `findings/collect_critpath81.py` writes
  `findings/critpath81_runs.csv` and `findings/critpath81_attribution.csv`.
- The CPU-vs-time line for #74 uses `findings/orion57_runs.csv` (65 runs with worker CPU recorded).
- Raw traces (~200 MB) stay local under `findings/critpath_runs/` and are gitignored. Results
  files and the summary CSVs are kept.
- Rows: `orion_results.csv` configs `cp81_*`. On the leaderboard, baseline runs are filed as
  Orion v5.7 and injected runs as Experiment.

---

## 82. Orion v5.8: every generated chunk was being kept in memory forever; fixing it makes long runs 13-14% faster

**Short answer.** Vanilla hands the server thread a small follow-up task for every chunk. A real
server runs those tasks between ticks. WorldgenD never ticks, so the tasks were never run, and each
one kept its whole chunk in memory. Over a long run the heap filled up and the JVM spent about a
minute stuck in back-to-back full garbage collections.

Orion v5.8 is v5.7 plus one change: the poll thread now runs those tasks as they arrive. At 65,536
chunks it finishes **13.0% and 14.4% sooner** in two interleaved pairs (165.7 vs 144.1 and 141.9
chunks per second). At 6,400 chunks nothing changes, because the heap never gets full enough to matter.
Generated blocks are identical.

### How it was found

The 65,536-chunk run in #80 had 31 full GCs, 27 of them in the last 100 seconds. After each one
about 11 GB was still in use, even though C1GC reported every chunk as written to disk and released.

A heap dump taken partway through a run showed why. Of the 3,904 chunk noise objects still alive,
3,353 (86%) were reachable through the same chain:

```text
server task queue -> queued task -> ServerLevel.onStructureStartsAvailable -> ProtoChunk -> NoiseChunk
```

Each queued task holds the chunk's working copy (`ProtoChunk`). That copy holds the noise caches
used to build it, and it shares its block storage with the finished chunk. So nothing C1GC released
could actually be freed. The cost was about 180 KB per chunk, for every chunk ever generated.

Vanilla only runs a queued server task when the current tick has time left. With no tick loop that
is never true. The same queue also carries point-of-interest updates (village beds, job sites),
so those were never applied either.

### The fix

Before the fill starts, v5.8 tells the server its next tick is infinitely far away. From then on
vanilla's own check says "there is time", and the poll thread, which already calls the server's task
poll in its loop, runs each task within moments of it being queued. No scheduling logic changed,
which is why this is v5.8 and not v6.

### Result 1: memory stays low

![#82: heap in use after each GC, v5.7 vs v5.8, 65,536 chunks](findings/orion58_heap.png)

| At 65,536 chunks (mean of 2) | v5.7 | v5.8 |
|---|---:|---:|
| Tasks left in the queue at the end | 79,042 | 0 or 1 |
| Still in use after the last full GC | 11.6 GB | 1.9 GB |
| Full GCs | 30 | 5 |
| Time paused in full GCs | 66.0 s | 1.4 s |
| JVM CPU time | 3,058 s | 2,599 s |

Three of the full GCs in each column happen during startup, before generation begins.

In a separate 16,384-chunk check (10 GiB heap, reclamation always on), memory in use went from
1.2 GB to 2.7 GB between the 62 s and 103 s marks on v5.7. On v5.8 it went from 948 MB to 983 MB.

v5.8's heap still climbs between full GCs. That is ordinary garbage waiting to be collected: chunks
live long enough to be moved to the old part of the heap before they are released. One cheap full
GC (about 0.7 s) clears it.

### Result 2: long runs are faster, short runs are unchanged

![#82: v5.8 vs v5.7 at 6,400 and 65,536 chunks](findings/orion58_throughput.png)

| Size | Version | Runs | Median time | ms per chunk | Chunks per second |
|---|---|---:|---:|---:|---:|
| 6,400 | v5.7 | 12 | 40.74 s | 6.366 | 157.1 |
| 6,400 | v5.8 | 12 | 40.93 s | 6.396 | 156.4 |
| 65,536 | v5.7 | 2 | 458.4 s | 6.994 | 143.0 |
| 65,536 | v5.8 | 2 | 395.5 s | 6.035 | 165.7 |

- **6,400 chunks: a tie.** Across 12 pairs v5.8 is +0.5% (median), 5 of 12 faster, with a
  standard error of 0.76%. Young-GC pause time does fall from 0.92 s to 0.62 s per run, but that
  is under 1% of the run.
- **65,536 chunks: 13.0% and 14.4% less time.** The time saved (59 s and 66 s) matches the full-GC
  pause time removed (64 s and 65 s). Nothing else got faster.
- **Slow chunks are less slow.** The 99th-percentile chunk time at 65,536 chunks drops from about
  800 ms to about 375 ms, because chunks no longer wait behind 2-second pauses.
- **The gap should widen with size.** v5.7 needs about 180 KB of heap per chunk generated, so a
  16 GiB heap runs out somewhere past 65,536 chunks. v5.8 has no such limit in these runs, but
  sizes beyond 65,536 were not tested.

### Correctness

With deterministic ordering on, v5.7 and v5.8 produce the same SHA-256 for every chunk: 0 of 2,304
differ, checked with two runs of each. The target was shifted 100 chunks away from spawn. Chunks
next to spawn differ between any two runs of the same version (33 of 2,304 on v5.7 against itself),
because they are generated during startup before ordering is switched on (#65).

### What this changes about earlier findings

- **C1GC (#69-#73, #80) was tuned against a heap that could not shrink.** Its bookkeeping was
  correct, but the memory it released stayed reachable through the task queue. The "full GCs remain
  after reclamation" result in #73 and #80 was this leak.
- **The young-GC pause climb in #76 and #77** tracked the amount of live memory. That memory was
  mostly these retained chunks.
- **Saved worlds from v5.7 and earlier may be missing point-of-interest data**, since those updates
  were never applied. This was not checked.

### Caveats

- **Two large pairs.** Both agree closely (v5.8: 395.6 s and 395.5 s), but it is still n=2.
- **Memory is not perfectly flat.** The 16,384-chunk check shows about 5 KB per chunk of slow growth
  left, mostly entities and small per-chunk tables. That would be about 1.3 GB at 262,144 chunks.
- **The reclamation threshold was left alone.** C1GC still switches on when the old part of the heap
  is 30% full, which now mostly measures uncollected garbage. Whether it should switch on later, or
  at all on a 16 GiB heap, was not tested.

### Method

Orion v5.7 and v5.8, 7 workers, seed 69, Corretto from `/root/minecraft-server/runtime/java`,
2026-11-10, one session. Common flags:

```text
-Xms16g -Xmx16g -XX:+AlwaysPreTouch -XX:+UseParallelGC -Dmax.bg.threads=7
-javaagent:build/libs/orion-agent.jar -Dorion.patchReentrancy=true
-Dorion.patchStructureGenState=true -Dorion.patchParallelSteps=true
-Dorion.maxinflight=16 -Dsaveworld=false
-Dscheduler=orion5.7 | orion5.8      -Dmosaic.tile=5 | 16
```

- The change: `HeadlessWorldgen.kt` sets `MinecraftServer.nextTickTimeNanos` to `Long.MAX_VALUE`
  before `fill()`. `-Dorion.serverTasks=drain|hold` overrides it on any v5 scheduler (default
  `drain` on v5.8, `hold` otherwise). The result file's `serverTasks` line reports the mode and how
  many tasks were still queued when the fill ended.
- Runner: `findings/run_orion58.py` (arm order reversed every other round; fresh JVM and world per
  run). Blocks `short` (12 rounds, tile 5) and `large` (2 rounds, tile 16).
- Collection: `findings/collect_orion58.py` writes `findings/orion58_runs.csv` and
  `findings/orion58_heap.csv` (one row per GC of the large runs). Rows in `orion_results.csv` are
  configs `o58_*`.
- Heap dump: `jcmd <pid> GC.heap_dump` at about 3,000 of 6,400 chunks, 6 GiB heap, reclamation
  always on. `findings/HprofPath.java` prints the chains that keep a given class alive.
- Correctness runs: tile 3, `-Dorion.deterministicFeatures=region -Dorion.patchWorldgenLight=true
  -Dorion.parallelSteps.verify=true -Dorion.targetShift=100 -Ddescribe.histogramfile=<path>`.
- Raw GC logs and progress files stay local under `findings/orion58_runs/` and are gitignored.

---

## 83. Orion v5.9: long runs are 24% faster, and a vanilla queue race that could stall a chunk for minutes

**Short answer.** Orion v5.9 generates 65,536 chunks in a median **300 s, against 398.5 s for
v5.8 (24.7% less time)**. In the final interleaved block it was 304.8 s vs 398.6 s. Every block
and biome is identical to v5.8. At 6,400 chunks it is **17.3% faster** (6 of 6 pairs, median
34.2 s vs 41.2 s). At 262,144 chunks it takes **1,194 s
instead of 1,571 s (24.0% less time)**: 4.56 ms per chunk against 5.99, 219.5 chunks per second
against 166.9. The 262,144-chunk v5.8 run needed the hang fix described below to finish at all.

![#83: v5.8 vs v5.9 at 6,400, 65,536 and 262,144 chunks](findings/orion59_throughput.png)

v5.9 stacks seven changes. Four are speedups, two fix hangs that v5.8 also has, and one is a
32-chunk admission window:

| Piece | What it does | 65,536-chunk run time (median) |
|---|---|---:|
| v5.8 | starting point | 398.5 s |
| + area lock | a step starts as soon as its own square is free, instead of queueing behind unrelated waiters | 375.5 s (−5.8%) |
| + surface/biome shortcuts | the five exact shortcuts from #75, never shipped | 342.2 s (−14.1%) |
| + lock-free structure starts | structure starts and references stop taking the global structures lock | 326.8 s (−18.0%) |
| + region scan skip, queue fix | no measurable speed change; the queue fix removes the stall | 328.7 s (−17.5%) |
| v5.9 (32 in flight) | the window is now worth widening | 300.2 s (−24.7%) |

![#83: what each v5.9 piece takes off a 65,536-chunk run](findings/orion59_ladder.png)

### Why earlier attempts missed these

Three of these pieces were tried before, one at a time, and filed as nulls or left unshipped:

- lock-free structure starts (#75: −0.9%);
- a 32-chunk window (#75: +0.1%);
- the surface/biome shortcuts (#75: −3.7%, not separable from noise).

They don't pay alone. The FIFO area lock made neighboring FEATURES steps run single file, so
freeing structure steps or admitting more chunks only added waiters. Once the area lock stops
the convoy, the same pieces show: at 6,400 chunks the full set is 17.3% faster, at 65,536
24.7%. The surface/biome shortcuts cut real worker CPU (#81's lever), and at 65,536 chunks they
take 8.9% off, the same in every run.

Each piece was first measured at 65,536 chunks, where runs last 5-7 minutes and the effects stand
well clear of run-to-run spread. **Screen scheduler changes at tile 16.**

### The pieces

**Area lock.** v5.8 gives every chunk a first-in-first-out queue. A FEATURES step (which writes
to its 3x3 neighbors) waits until it heads all nine queues. A step blocked by one neighbor also
blocks everything queued behind it on the other eight, even when those later steps don't touch
the busy neighbor. Neighboring FEATURES steps end up running single file. v5.9 starts any step
whose square is free. A step that has been passed over 16 times reserves its square, so nothing
waits forever. In a traced 6,400-chunk run, FEATURES steps spent 57 s waiting for their squares
instead of 222 s (`orion.areaLock=greedy|fifo`).

**Surface/biome shortcuts.** Ported unchanged from the stages worktree behind #75: cached climate
noise for biomes, a uniform-corner biome check, direct section reads and writes in the surface
column, and skipping surface rules that provably cannot match. With
`-Dorion.stage.surfaceVerify=true` every shortcut is checked against the real rule:
1.66 billion shortcuts in a 65,536-chunk run, 0 mismatches (`orion.stage.<name>`).

**Lock-free structure starts.** Structure starts and references now run without the global
structures lock, as Moonrise (Paper) does. Placement during FEATURES and mob spawning still take
it. #75's version of this was a null at 6,400 chunks. The template palette cache is made
thread-safe (`orion.structureStarts=parallel|serial`).

**Region scan skip.** Blending asks whether any pre-1.18 chunk is nearby. The first ask per
region scans 1,024 chunk slots one disk call at a time, and every biomes or noise step near that
region waits for it. v5.9 first checks whether the region has any saved or pending chunk, and
skips the scan for an empty one. A new world skips all 100 regions. Run time did not measurably
change (−1.6% and −1.2% in two pairs, inside the spread of identical runs). It is kept because it
removes blocking waits on worker threads (`orion.oldChunkScan=skipEmpty|vanilla`).

**32 chunks in flight.** In #42, #73 and #75 the admission window was a latency dial and nothing
more. On v5.9 a wider window keeps 7.2 of 8 cores busy instead of 6.8. The trade-off is latency:
median chunk latency goes from 66 ms to 131 ms, p99 from 248 ms to 564 ms. Use
`-Dorion.maxinflight=16` when latency matters.

| v5.9 window | 65,536-chunk runs | Run time |
|---:|---:|---|
| 16 | 5 | 322.5-331.3 s |
| 24 | 1 | 314.0 s |
| 32 | 4 | 296.4-307.8 s |
| 48 | 1 | 298.9 s |
| 128 | 1 | 301.7 s |

### The stall: a vanilla race, now fixed

One window-64 run took 413.7 s. A single chunk sat unfinished for 281 s. It held back C1GC's
frontier, so nothing behind it could be released; the heap filled and the JVM spent about 30 s in
full GCs.

A new watchdog (`-Dorion.stallSeconds`, default 30) dumps the state around any chunk unfinished
after 30 s. In short window-64 starts it fired often: in 6 of 24 on v5.9, and also on v5.8 (2 of
6), so it predates v5.9. Every dump showed the same thing:

- the chunk had finished `initialize_light`, and all its neighbors were done;
- its generation task was waiting in vanilla's worldgen dispatcher queue, at priority level 35-44;
- the chunk's real level was 33, and level 33 never empties while a fill is running.

The cause is in vanilla. Each chunk has one "queue level" field. The worldgen and light
dispatchers both update it, each on its own thread, whenever the chunk's level changes. If the
light dispatcher applies an older change late, it briefly writes back a stale level. A generation
task submitted at that moment is filed under the stale level, and it starves until level 33
runs dry at the very end of the fill.

v5.9 patches the dispatcher's priority queue. Each queue remembers the levels it has applied
itself and files new tasks under that level; a level change also gathers the chunk's tasks from
every level (`-Dorion.dispatcherResort=allLevels|vanilla`). On the setting that stalled in 11 of
18 starts before, 0 of 8 stalled after. In a normal 65,536-chunk v5.9 run the fix catches about
700-790 stale submissions; the result file's `dispatcherResort` line counts them.

A real server ticks and clears the backlog every tick, so this race rarely matters there. In a
headless fill the backlog never clears.

### A second hang: the poll thread waiting on itself

The first 262,144-chunk v5.8 run stopped dead at 34,073 chunks and sat there until the
two-hour timeout. Every thread was idle. The poll thread, which runs all server-side tasks in
a headless fill, was waiting for a chunk:

- C1GC unloaded a chunk holding an Allay;
- removing the Allay's game-event listener asked for a chunk;
- the poll thread did not count as the server thread at that moment, so it queued the request
  as a server task and waited for it;
- only the poll thread runs server tasks.

Inside a server task the poll thread already counts as the server thread (#47). C1GC's unloading
runs between tasks, where it did not. v5.9 makes the poll thread count as the server thread for
the whole fill, as a real server's main thread does (`-Dorion.pollServerThread=true|false`,
on by default for v5.9 only). The 262,144-chunk v5.8 run below has the same fix switched on and
nothing else.

It takes an Allay at the edge of the unloaded area, so it is rare. The evidence for the fix is
indirect: one deadlock without it, and two complete 262,144-chunk runs with it. Nothing counts
how often the fixed path ran. It did not happen in any of
the 65,536-chunk runs. The fix costs nothing: two interleaved 65,536-chunk pairs of v5.8 with and
without it took 404.0/405.8 s and 405.3/402.8 s.

### Correctness

- **Blocks and biomes.** With deterministic ordering on, v5.9 matches v5.8 chunk for chunk:
  0 of 6,400 differ at tile 5 (at 16 and 32 in flight), and 0 of 2,304 at tile 3 for each piece
  as it landed. Biomes were compared with a separate per-cell digest (`-Ddescribe.biomefile`).
  The tile-5 check was rerun on the final jar, after the poll-thread fix: still 0 of 6,400.
- **Thread safety of lock-free structure starts.** Digests can't catch a rare race, so C2ME's
  worldgen threading fixes were checked one by one against vanilla 26.1.1:
  - stronghold static state is already per-thread (#56);
  - the template palette cache is now synchronized;
  - piece flags (temple chests, spawners, mansion matrix) are only written during placement,
    which still takes the lock;
  - the structure check cache is only used by `/locate`;
  - template loading goes through a `ConcurrentHashMap`;
  - the Nether fortress fixes are Nether-only.

### Caveats

- **Window 16 is still the latency choice.** p99 chunk latency more than doubles at 32 in flight.
- **The harness defaults to 32 in flight for v5.9.** A value already tuned away from the old
  scheduler's default is kept when switching.
- **8 workers did nothing**, on v5.8 or v5.9, at 6,400 or 65,536 chunks. The box has 8 vCPUs, and
  the poll, GC and IO threads use the eighth.
- **The 5-35% slowdown inside a 65,536-chunk run is terrain.** It sits at the same chunks on every
  version, and with reclamation on from the start.
- **Both hangs exist in v5.8.** The 262,144-chunk v5.8 run uses `-Dorion.pollServerThread=true`.
- **The queue race exists in vanilla.** It was found with Orion's tools; whether it shows up on a
  ticking server under heavy load was not tested.

### Method

Orion v5.8 and v5.9, 7 workers, seed 69, Corretto from `/root/minecraft-server/runtime/java`,
2026-11-11, one session. Common flags:

```text
-Xms16g -Xmx16g -XX:+AlwaysPreTouch -XX:+UseParallelGC -Dmax.bg.threads=7
-javaagent:build/libs/orion-agent.jar -Dorion.patchReentrancy=true
-Dorion.patchStructureGenState=true -Dorion.patchParallelSteps=true -Dsaveworld=false
-Dscheduler=orion5.8 | orion5.9      -Dmosaic.tile=5 | 16 | 32
```

- Runner: `findings/run_orion59.py` (arm order reversed every other round; samples every JVM
  thread's CPU once a second into `<label>.cpu.csv`). The runner pins 16 in flight; v5.9 arms at
  the shipped default add `-Dorion.maxinflight=32`.
- Blocks, in order: `lev`, `scale` (6,400 chunks); `long`, `l16`, `ab16`, `pss16`, `scan16`,
  `win16`, `win16b`, `fin16` (65,536 chunks); `fin5` (6,400 chunks); `big` (262,144 chunks);
  `fix16` (65,536 chunks, v5.8 with and without the poll-thread fix). v5.8 ran about 1.5%
  slower in `fix16` than earlier in the session, so compare within a block; `fix16` is filed as
  Experiment and stays out of the v5.8 medians.
  `fin16` and `fin5` are the final blocks, on the shipped jar.
- The poll-thread fix landed after the 65,536-chunk blocks, so those v5.9 runs do not have it.
  It only changes what runs on the poll thread between server tasks. A 6,400-chunk smoke run with
  it took 33.6 s (the `fin5` v5.9 median is 34.2 s), and the 262,144-chunk v5.9 run has it.
- Runs abort after 600 s without progress. The deadlocked run's dump is
  `findings/orion59_runs/bigdead_v58_r1.stall.txt`.
- Stall hunts: `findings/hunt_stall59.py` (short tile-16 starts at 64 in flight, stopped at 70 s
  of fill unless the watchdog fires). Dumps under `findings/orion59_runs/hunt*/`.
- Digests: `findings/check_orion59.py` (`-Dorion.deterministicFeatures=region
  -Dorion.patchWorldgenLight=true -Dorion.parallelSteps.verify=true -Dorion.targetShift=100`).
- Collection: `findings/collect_orion59.py` writes `findings/orion59_runs.csv` and
  `findings/orion59_profile.csv` (throughput and worker cores for each 5% of the large runs). Rows
  in `orion_results.csv` are configs `o59_*`; on the leaderboard, runs of a partial or non-default
  build are filed as Experiment.
- New code: greedy area lock in `OrionParallelSteps.kt`; `StagePatch.kt` (from
  `team/wt-stages13`); `OldChunkScan.kt`; queue, palette and scan patches in `OrionPatchAgent.kt`;
  stall watchdog in `OrionV5.kt` and `HeadlessWorldgen.kt`; `OrionServerThread.kt`.
- Raw logs stay local under `findings/orion59_runs/` and are gitignored.

---

## 84. Orion 5.9 cannot run unchanged against the 26.3 server jar

Tested 2026-11-13 at source commit `605a611928c459dbfdc593ab921e457ca9186452`.
Both jars identify themselves as the expected stable release in their embedded
`version.json`, and both require Java 25. This is a runtime API incompatibility.

The same unchanged build, launcher and flags were used for both isolated runs:
Corretto 25.0.4.1, `-Xms16g -Xmx16g -XX:+AlwaysPreTouch -XX:+UseParallelGC`,
`-Dmax.bg.threads=7 -Dscheduler=orion5.9 -Dmosaic.tile=5`,
`-Dorion.maxinflight=32 -Dsaveworld=false`, the Orion agent, and all three
mandatory flags (`patchReentrancy`, `patchStructureGenState`, `patchParallelSteps`).
Seed stayed at the default nice seed. Each run had its own working directory and exactly
one server jar. Reproduce with:

```bash
python3 findings/run_server_compat.py --output /tmp/worldgend-server-compat --tile 5
```

| Server jar | Result | Chunks completed | Generation ms | eMSPC | CPS |
|---|---|---:|---:|---:|---:|
| 26.3 | Startup failure | No generation started | N/A | N/A | N/A |
| 26.1.1 | Passed | 6,400 / 6,400, zero failures | 34,602 | 5.4065625 | 184.9604 |

26.3 fails in `DensityCellPatch.requireInstalled` with
`ClassNotFoundException: net.minecraft.world.level.levelgen.NoiseChunk$NoiseInterpolator`.
Before that, `StagePatch.patchClimateSampler` also fails because
`NoiseChunk$FlatCache` is absent. The jar's class list confirms both are absent;
it also lacks the old `DensityFunction`, the patched `DensityFunctions` nested
classes, and `SurfaceRules$Context` / `$SequenceRule`.

`javap -p` shows 26.3's `NoiseChunk` now implements `AutoCloseable` and holds
`densityfunction.DensityVolume`, `DensityBufferPool` and `DensitySamplerSet`.
This is broader than a single class rename: the old cell-interpolation and stage
patches require adaptation to a changed implementation. Disabling one shortcut
does not establish compatibility for the remaining patches or reflection calls.
Further incompatibilities may remain beyond the first startup blocker.

The 26.1.1 control confirms `PS MarkSweep, PS Scavenge`, pool parallelism 7,
`stagePatch failed=[]`, `stalls count=0`, `serverTasks mode=drain pending=1`,
and region-file version 4. Its eMSPC is `34602 / 6400`; CPS is
`6400 * 1000 / 34602`. This single short control is a sanity check, with no
cross-version performance comparison possible. No 262,144-chunk runs were used.

Evidence: `findings/server_compat_20261113/results.csv` and `class_presence.csv`;
local raw logs and crashes under the corresponding `mc26.3_r1` / `mc26.1.1_r1`
directories. The successful control is also filed in `orion_results.csv` and
`leaderboard_entries.csv`. The production source and existing server symlink
were unchanged.

---

## 85. Finer structure locks: nothing to give back (null)

**Short answer.** Replacing v5.9's one global placement lock with a lock per structure start
changes run time by **-0.4% ± 0.8%** at 6,400 chunks and **-0.8% ± 1.5%** at 65,536. Both are inside
the noise. Removing the lock completely (unsafe, a ceiling probe) gains **-2.1% ± 0.9%** at 6,400
and **-0.4% ± 1.1%** at 65,536. There is nothing left here to win, so the default stays `global`.

| Run | Arm | n | Mean total | eMSPC (ms/chunk) | CPS | Paired vs `global` |
|---|---|--:|--:|--:|--:|--:|
| 6,400 chunks | global (before) | 6 | 35.40 s | 5.531 | 180.9 | n/a |
| | start (after) | 6 | 35.25 s | 5.507 | 181.6 | -0.4% ± 0.8% |
| | none (ceiling) | 6 | 34.64 s | 5.412 | 184.8 | -2.1% ± 0.9% |
| 65,536 chunks | global (before) | 3 | 327.2 s | 4.993 | 200.3 | n/a |
| | start (after) | 3 | 324.6 s | 4.954 | 201.9 | -0.8% ± 1.5% |
| | none (ceiling) | 3 | 326.0 s | 4.974 | 201.1 | -0.4% ± 1.1% |

**Why it was worth trying.** #81 found about 0.6 workers parked on the structures lock. That was
on v5.7. v5.9 (#83) already took structure starts and references off the lock, so only
`StructureStart.placeInChunk` (inside FEATURES) still takes it. I did not re-measure lock wait on
v5.9 directly, so "the parked time was mostly already gone" is an inference from the ceiling probe.

**Correctness.** At tile 5 in deterministic mode, block and biome digests for `start` and `none`
match `global` on all 6,400 chunks, with zero overlap and order violations. Deterministic mode
orders overlapping FEATURES steps, so this does not prove `none` is safe in normal runs.

**Method.** `-Dorion.structureLock=global|start|none` (default `global`). `start` takes one of 256
locks chosen by the structure start's identity hash. `none` is unsafe and for probing only.
Spec: 10 GiB pretouched heap (not 16, VM memory), ParallelGC, 7 workers, `orion5.9`, default
32 chunks in flight, seed 69, interleaved rounds with alternating order. Tile 5 had 6 rounds, tile
16 had 3. Rows: `orion59_runs.csv` (blocks `lock5`, `lock16`), raw files under
`orion59_runs/lock_bench*` and `lock_det`. Runner: `run_orion59.py`; digests: `check_orion59.py`
(pass an absolute `--output`; a relative one makes the JVM exit 1 with no error).

**Still open.** Trace lock wait on v5.9 (`-Dorion.trace`) to confirm the parked time is gone.

---

## 86. 26.3 boots headlessly with a small core-Orion profile; full v5.9 is still unported

Tested 2026-11-15 on the working tree based on `ae3519b`. Finding #84 remains valid for
the full v5.9 patch set. Removing those compute patches exposed two further bootstrap
changes: `Services.create` now takes `MinecraftServicesDiscoveryService`, and
`DedicatedServer` requires a management-server argument and a notification manager.
`ServerBootstrap.kt` handles both supplied versions' signatures and attaches the new
notification manager without opening a management listener.

With that change, 26.3 `mosaic` and core `orion5` each generated 256 chunks with zero
failures. A separate JVM read all 256 saved targets through vanilla's region reader,
checking coordinates, `FULL` status, data version, and block/biome section presence.
Copies of both saved worlds booted in the official server and stopped cleanly without
world-data fallback or load errors. The same checks passed on 26.1.1 `orion5.9`.

Two deterministic 26.3 Orion runs, shifted away from spawn, had identical positional
block and biome digests on all 256 targets. Both reported zero area overlaps, ordering
violations, failed kicks, stuck gates, and stalls. A first diagnostic near spawn found
ordering violations from chunks generated before ordering was enabled; it is not used
as the deterministic check. Empty saved-region input was correctly rejected by the
new inspector. The existing eight Gradle tests pass.

The local jar also confirms that `TERRAIN` replaces the old noise/surface/carver stages.
The generic `ChunkMap.applyStep` hook still works; `OrionTrace` now recognizes `terrain`
(400 such records in the traced run). Density evaluation has moved to volume sampling,
float-valued samplers, a sampler compiler, and reusable buffer pools. The old Perlin
class and surface-rule classes are absent. This is a new optimization target; no
performance benefit is inferred from the class layout.

**Spec:** system OpenJDK 25.0.5.0.3, `-Xms1g -Xmx4g`, ParallelGC, two workers, tile 1,
seed 69; Orion uses eight in flight, deterministic FEATURES, fixed worldgen-light reads,
verification, server-task draining, poll-thread recognition, and target shift 100.
No pretouch. These are compatibility diagnostics, not benchmark rows or cross-version
timing comparisons. No C1GC, large-world, all-structure, all-dimension, or complete
POI/entity correctness claim follows from them.

Reproducer: `findings/probe_headless_compat.py`. API map and commands:
[`SERVER-26.3.md`](SERVER-26.3.md). Curated results: `findings/headless_compat_263.csv`,
`findings/headless_compat_263_digests.csv`, and `findings/server_263_class_presence.csv`.
Raw worlds, traces and logs are local under `findings/compat263_spike/`. The runner
waits for `worldgen.completionfile` after the blocking save, rather than terminating
as soon as a generation result appears.

---

## 87. Porting Orion v5.9 to Minecraft 26.3: 10% faster than core Orion on 26.3, and ~9% faster than 26.1.1 v5.9 without density patches

**Short answer.** Porting `orion5.9` to the 26.3 server jar (`mojang-26-3-server.jar`, data version 5023) cuts 6,400-chunk generation time by **10.1%** relative to core `orion5` on 26.3 (**31.12 s** mean / `4.862 eMSPC` / **205.7 CPS** vs **34.60 s** / `5.407 eMSPC` / **185.0 CPS** across 3 interleaved rounds, **-54%** p50 chunk latency from `269 ms` to `123 ms`). At 65,536 chunks (n=1), ported `orion5.9` finishes in **276.74 s** (`4.223 eMSPC`, **236.81 CPS**, p50 `120.47 ms`, p99 `291.36 ms`) with C1GC arming cleanly at chunk `29,184` and 5 full GCs totaling `1.77 s`.

Compared against 26.1.1 `orion5.9` (#83: `34.2 s` median at 6,400 chunks and `300.2-304.8 s` at 65,536 chunks), 26.3 is ~9% faster at both scales even though 26.3 runs without `DensityCellPatch`, `DensitySimdPatch`, `ImprovedNoisePatch`, or the underground `SurfaceRules` shortcut. Mojang's own 26.3 rewrite absorbed those compute wins upstream. Caveat: 26.1.1 vs 26.3 compares different worldgen content across separate sessions near the box's ~9% noise band, with n=1 at 65,536 chunks.

### Throughput on Minecraft 26.3

| Scale | Round | Arm | Total ms | eMSPC | CPS | p50 ms | p99 ms | Young / Full GCs |
|---|---:|---|---:|---:|---:|---:|---:|---|
| 6,400 (tile 5) | 1 | 26.3 core `orion5` (w=64) | 35,009 | 5.470 | 182.81 | 269.05 | 1406.92 | 9 / 3 |
| 6,400 (tile 5) | 1 | 26.3 ported `orion5.9` (w=32) | 31,871 | 4.980 | 200.81 | 123.80 | 635.86 | 8 / 3 |
| 6,400 (tile 5) | 2 | 26.3 ported `orion5.9` (w=32) | 30,899 | 4.828 | 207.13 | 123.74 | 593.80 | 8 / 3 |
| 6,400 (tile 5) | 2 | 26.3 core `orion5` (w=64) | 35,117 | 5.487 | 182.25 | 269.32 | 1607.57 | 9 / 3 |
| 6,400 (tile 5) | 3 | 26.3 core `orion5` (w=64) | 33,686 | 5.263 | 189.99 | 269.31 | 909.42 | 9 / 3 |
| 6,400 (tile 5) | 3 | 26.3 ported `orion5.9` (w=32) | 30,589 | 4.780 | 209.23 | 122.01 | 610.67 | 8 / 4 |
| 65,536 (tile 16) | 1 | 26.3 ported `orion5.9` (w=32) | 276,740 | 4.223 | 236.81 | 120.47 | 291.36 | 157 (7.26 s) / 5 (1.77 s) |

In the tile-16 run, C1GC armed at chunk `29,184` (`peakOldGenUsedMb=3293`), quarantined/detached/persisted `62,464` of `62,464` out-of-radius chunks (`unreclaimed=0`), `serverTasks mode=drain pending=1`, `bypasses=26613`, `dispatcherResort rescued=2382 staleSubmits=662`, `oldChunkScan skippedRegions=100 scannedRegions=0`, `stalls count=0`, and `regionFileVersion id=4`. In contrast, 26.3 core `orion5` at tile 5 left `serverTasks mode=hold pending=10554` and spawned `poolSize=61-104` ForkJoinPool compensation threads.

### What shipped, what adapted, and what 26.3 superseded

| Feature | Status on 26.3 | Details |
|---|---|---|
| Core OrionV5, greedy area lock, parallel `structure_starts`, `Template$Palette` sync, `ChunkTaskPriorityQueue` resort, server-task drain, C1GC + LZ4, `RegionChunkMemo`, `fluidEmpty` | Shipped unchanged | Verified against 26.3 bytecode. `TERRAIN` steps run under `OrionParallelSteps` with `overlapViolations=0`. |
| `AllocationPatch` (`Aquifer$NoiseBasedAquifer`) | Shipped (1 of 4 targets) | `computeSubstance` still allocates `new MutableDouble(Double.NaN)` in 26.3; `MutableDoubleScratch` eliminates it. |
| `OldChunkScan` (`orion.oldChunkScan=skipEmpty`) | Adapted | `RegionFileStorage.getRegionFile` gained a `boolean create` parameter (`getRegionFile(ChunkPos, false)`); returns empty immediately when `null`. |
| `StagePatch` `biomeUniform` | Adapted | `BiomeManager` now splits `getBiome(BlockPos)` into `getBiome(int, int, int)`; the quart-uniformity cache hooks the 3-int overload on 26.3. |
| `StagePatch` `surfaceColumn` + `surfaceSet` | Adapted | Ported from `SurfaceSystem` / `SurfaceSystem$1` to `MaterialSystem` / `MaterialSystem$1` (with `val$minY`/`val$maxY` bounds check and `ChunkAccess.markPosForPostProcessing`). |
| `DensityCellPatch`, `DensitySimdPatch`, `ImprovedNoisePatch`, `biomeFlat`, 3 of 4 `AllocationPatch` sites | Superseded by 26.3 | 26.3 uses `DensityFunctionCompiler` (`SLICE_UNIFORM_AXES`), float `DensityVolume`/`DensityBufferPool`, volume `PerlinNoise.addToVolume`, plain `MaterialRuleContext.biome` field, and `RuleEvaluator[]` in `SequenceRule.compile`. |
| `SurfaceRules$Context` underground Y-range shortcut | Intentionally omitted | `data/minecraft/worldgen/material_rule/overworld.json` now evaluates `copper_ore_vein`, `iron_ore_vein`, and `sulfur_cave_bands` below preliminary surface. |

### Thread-safety audit and correctness

Decompiling `RandomState`, `NoiseChunk`, `DensityFunctionCompiler`, `DensityBufferPool`, `NoiseBasedChunkGenerator`, `MaterialSystem`, `MaterialRuleContext`, `Aquifer$NoiseBasedAquifer`, `PerlinNoise`, `NoiseStack`, and `WorldGenRegion` via Recaf's analysis server (`4.0.0-SNAPSHOT` headless) found no shared-state races in parallel `TERRAIN`: `RandomState.acquireDensityBufferPool`/`releaseDensityBufferPool` use a `ReentrantLock`, `DensityFunctionCompiler` guards compilation with `compileLock` and caches samplers in a `ConcurrentHashMap`, and `RandomState.noiseInstances`/`positionalRandoms` are `ConcurrentHashMap`s.

- **Gradle suite**: `./gradlew test agentJar` passed 8/8 unit tests.
- **26.3 `orion5.9` full probe + reload**: tile 1 (256 chunks, shift 100, deterministic) passed with `dataVersion=5023`, `overlapViolations=0`, `orderViolations=0`, `kickFailures=0`, `stuckGates=0`, `stalls count=0`, `stagePatch failed=[]`, `SavedWorldProbe` 256/256, and clean official 26.3 server reload.
- **26.3 bit-exactness**: **0/256** chunks differ on both `blocks.hist` and `biomes.hist` between ported `orion5.9` and 26.3 core `orion5`.
- **26.3 C1GC-armed persistence + reload**: tile 2 (1,024 chunks, `-Dorion.c1gc.pressure=0 -Dsaveworld=true -Dorion.targetShift=100`) quarantined, detached, and persisted all `640/640` out-of-radius chunks (`lifecycleCounts={PERSISTED=640}`, LZ4 `id=4`), passed `SavedWorldProbe` 1,024/1,024 (`dataVersion=5023`), and reloaded cleanly in the official 26.3 server with zero errors.
- **26.1.1 regression check**: `orion5.9` tile 1 + reload passed (`dataVersion=4788`) with all 4 `AllocationPatch` targets, `DensityCellPatch`, `ImprovedNoisePatch`, and full 26.1.1 `StagePatch` active (`failed=[]`).

### Method

Corretto `25.0.4.1` (`/root/minecraft-server/runtime/java/bin/java`), `-Xms16g -Xmx16g -XX:+AlwaysPreTouch -XX:+UseParallelGC` (confirmed `PS MarkSweep, PS Scavenge`), `-Dmax.bg.threads=7` (`backgroundPool parallelism=7`), seed 69, `-Dsaveworld=false`, isolated work dir with `servers/mojang-26-3-server.jar` (default 26.1.1 symlink unchanged):

```bash
python3 run_direct.py -Xms16g -Xmx16g -XX:+AlwaysPreTouch -XX:+UseParallelGC \
  -Dmax.bg.threads=7 -Dmosaic.tile=5 -Dsaveworld=false -Duser.dir=<26.3-workdir> \
  -javaagent:build/libs/orion-agent.jar -Dorion.patchReentrancy=true \
  -Dorion.patchStructureGenState=true -Dorion.patchParallelSteps=true \
  -Dscheduler=orion5.9 -Dorion.maxinflight=32
```

Rows are filed under `mc263_*` in `findings/orion_results.csv` and `#87` (`Experiment`) in `findings/leaderboard_entries.csv`. Code changes: `AllocationPatch.kt`, `OrionPatchAgent.kt`, `StagePatch.kt`, and `HeadlessWorldgen.kt`.

### Still open

- Run an interleaved same-session 26.1.1 vs 26.3 `orion5.9` pair to measure the cross-version speedup directly without session drift.
- Profile 26.3's native `TERRAIN` / `DensityVolume` / `MaterialSystem` path for 26.3-specific optimizations (e.g., `Aquifer$NoiseBasedAquifer` or `MaterialSystem` inner loops).
- Exercise more seeds, non-Overworld dimensions, and a 262,144-chunk run on 26.3.
- Investigate as to why we got a 10% throughput gain when porting to 26.3

---

## 88. Why Minecraft 26.3 runs 10-12% faster than 26.1.1 under Orion v5.9: volume-batched float noise, compiled samplers, and fused TERRAIN cut worker CPU by 11%

**Short answer.** In same-session interleaved runs on Orion v5.9 (Corretto 25.0.4.1, 16 GiB pretouched ParallelGC, 7 workers, 32 in flight, seed 69), Minecraft 26.3 beats 26.1.1 by **-10.4% wall time (+11.6% CPS)** at 6,400 chunks (**30.98 s** mean / **206.6 CPS** vs **34.57 s** / **185.1 CPS**, 3 of 3 rounds) and **-10.7% wall time (+12.0% CPS)** at 65,536 chunks (**273.80 s** / **239.4 CPS** vs **306.61 s** / **213.7 CPS**, with **-48.8% p99 latency** from `547.4 ms` to `280.0 ms`).

Worker utilization stays nearly identical (`7.223` vs `7.219` busy cores at Tile 16; `6.03` vs `6.00` steady pool cores in `OrionTrace`), and GC pauses change by less than 0.5 s. Instead, the speedup tracks **worker CPU work** directly: total worker CPU falls **-10.7%** at Tile 5 (`190.0 s` vs `212.7 s`) and **-11.5%** at Tile 16 (`1,702.9 s` vs `1,924.9 s`, `-222.0 s`). By #81's `1/7` rule, saving `222.0 s` across 7 workers predicts `-31.7 s` of wall time, accounting for 97% of the measured `-32.8 s` gain.

### Same-session interleaved A/B throughput and CPU

![#88: interleaved throughput and CPU breakdown, MC 26.1.1 vs 26.3](findings/profile88_throughput_cpu.png)

| Scale | Arm | Rounds | Mean wall | eMSPC | CPS | Worker CPU | Poll / GC / IO CPU | Young / Full GCs | p50 / p99 ms |
|---|---|---:|---:|---:|---:|---:|---:|---|---:|
| 6,400 (tile 5) | 26.1.1 `orion5.9` | 3 | 34.57 s | 5.402 | 185.1 | 212.7 s | 5.3 / 4.6 / 0.8 s | 11.0 (627 ms) / 3.0 (153 ms) | 135.6 / 806.2 |
| 6,400 (tile 5) | 26.3 `orion5.9` | 3 | **30.98 s** | **4.841** | **206.6** | **190.0 s** | 4.9 / 3.5 / 0.8 s | 8.0 (475 ms) / 3.0 (174 ms) | 123.0 / 603.5 |
| 65,536 (tile 16) | 26.1.1 `orion5.9` | 1 | 306.61 s | 4.679 | 213.7 | 1,924.9 s | 55.6 / 69.8 / 87.2 s | 195 (8,353 ms) / 5 (1,309 ms) | 132.2 / 547.4 |
| 65,536 (tile 16) | 26.3 `orion5.9` | 1 | **273.80 s** | **4.178** | **239.4** | **1,702.9 s** | 53.1 / 65.4 / 81.8 s | 156 (7,368 ms) / 5 (1,798 ms) | 118.3 / 280.0 |

At Tile 16, `26.3` also cuts `parallelSteps` dispatches by **135,200** (`414,272` vs `549,472`, exactly `2 * 67,600` scheduled chunks) because `ChunkPyramid.GENERATION_PYRAMID` fuses `NOISE`, `SURFACE`, and `CARVERS` into a single `TERRAIN` step (`buildTerrain`). Both Tile 16 runs armed C1GC cleanly (`29,248` completions on 26.3, `15,936` on 26.1.1) and persisted `62,464 / 62,464` out-of-radius chunks with `0` stalls and `failed=0`.

### Where worker CPU and allocations changed (JFR + `OrionTrace`)

![#88: Tile 5 subsystem worker CPU budget and 26.3 Tile 16 hot frames](findings/profile88_stage_budget.png)

Multiplying each subsystem's JFR worker `ExecutionSample` share by that run's measured `worker_cpu_s` gives the worker CPU budget (Tile 5 JFR pair: `215.34 s` / `15,289` samples on 26.1.1 vs `186.38 s` / `12,990` samples on 26.3; Tile 16 26.3 JFR: `1,692.79 s` / `110,443` samples):

| Subsystem | 26.1.1 Tile 5 | 26.3 Tile 5 | Tile 5 Delta | 26.3 Tile 16 |
|---|---:|---:|---:|---:|
| **Density / Noise eval + NoiseChunk init** | 80.69 s (37.5%) | 61.35 s (32.9%) | **-19.34 s (-24.0%)** | 572.83 s (33.8%) |
| **Surface / Material** | 22.73 s (10.6%) | 28.94 s (15.5%) | +6.21 s (+27.3%) | 254.57 s (15.0%) |
| **Aquifer** | 13.59 s (6.3%) | 12.90 s (6.9%) | -0.69 s (-5.1%) | 130.74 s (7.7%) |
| **Carvers** | 4.38 s (2.0%) | 2.38 s (1.3%) | **-2.00 s (-45.7%)** | 26.32 s (1.6%) |
| *Combined Terrain subtotal* | *121.39 s (56.4%)* | *105.57 s (56.6%)* | **-15.82 s (-13.0%)** | *984.46 s (58.2%)* |
| **Terrain container / Heightmap** | 27.30 s (12.7%) | 27.68 s (14.9%) | +0.38 s (+1.4%) | 226.14 s (13.4%) |
| **Biomes** | 15.49 s (7.2%) | 10.59 s (5.7%) | **-4.90 s (-31.6%)** | 92.02 s (5.4%) |
| **Features** | 14.58 s (6.8%) | 14.65 s (7.9%) | +0.07 s (+0.5%) | 128.14 s (7.6%) |
| **Light** | 7.85 s (3.6%) | 7.50 s (4.0%) | -0.35 s (-4.5%) | 114.19 s (6.7%) |
| **Structures** | 3.32 s (1.5%) | 2.68 s (1.4%) | -0.64 s (-19.3%) | 14.32 s (0.8%) |
| **Scheduler / FJP** | 5.18 s (2.4%) | 7.60 s (4.1%) | +2.42 s (+46.7%) | 50.75 s (3.0%) |
| **Other (JDK / Lambda / Tag / hashCode)** | 20.14 s (9.4%) | 9.94 s (5.3%) | **-10.20 s (-50.6%)** | 82.20 s (4.9%) |

Note why `Surface / Material` increases (`+6.21 s`) while `Density / Noise` drops (`-19.34 s`): **26.3 moved ore veins out of `NOISE` (`OreVeinifier` in 26.1.1's `NoiseChunk`) into `MaterialSystem` (`OreVeinRule` in `overworld.json`)**, so comparing the **combined Terrain subtotal (`-15.82 s`)** gives the true apples-to-apples terrain speedup.

Worker sampled allocation weight at Tile 5 dropped **-28.5%** from **46.00 GB** (`7.188 MB/chunk`) on 26.1.1 to **32.88 GB** (`5.137 MB/chunk`) on 26.3, cutting young GCs from 11 to 8 at Tile 5 and 195 to 156 at Tile 16.

### Code-level attribution via Recaf (`server-26.3.jar` vs `server-26.1.1.jar`)

Decompiling both inner server jars with Recaf's headless analysis server explains every shift in the JFR and `OrionTrace` tables:

1. **Compiled sampler graph removes per-chunk `mapAll`/`wrap` AST cloning (-10.2 s `other`, lower allocations):**
   In 26.1.1, `NoiseChunk.<init>` called `router.mapAll(this::wrap)` on every chunk (`NoiseChunk.java:142`), recursively allocating wrapped `DensityFunction` records and hashing them (`Objects.hashCode` inside `MulOrAdd`/`Ap2` took `489` JFR samples / `6.89 s` CPU, plus `7.28 GB` of `mapAll`/`wrap` allocations at Tile 5). In 26.3, `DensityFunctionCompiler` compiles the router **once per `RandomState`** into a `ConcurrentHashMap<DensityFunction, DensitySampler>`, applies `DfRewriteRule.SLICE_UNIFORM_AXES` to hoist 1D/2D expressions into `SliceFunction`, and `NoiseChunk` only checks out reusable `float[]` arrays from `RandomState`'s `DensityBufferPool` (`ScopedDensityBuffer`). `Objects.hashCode` falls from `489` to `25` samples (`6.89 s -> 0.36 s`), and `NoiseBasedChunkGenerator.iterateNoiseColumn` (`getBaseHeight`) reuses those compiled samplers too (`OrionTrace` `structure_starts` sync `body_s` drops from `5.40 s` to `2.66 s`).

2. **Volume-batched `float` Perlin kernel (`PerlinNoise.addToVolume` & `SmearedPerlinNoise.addToVolume`):**
   In 26.1.1, `ImprovedNoise.sampleAndLerp`/`noise` (`31.69 s` combined leaf CPU) evaluated 3D Perlin noise point-by-point in `double` precision. In 26.3, `PerlinNoise.addToVolume` loops `Z -> X -> Y` over contiguous `DensityVolume` buffers (`indexY + (indexX + indexZ * sizeX) * sizeY`), hoists `floorZ`, `floorX`, `x0/x1`, `alphaZ`, `alphaX`, and caches `lastFloorY` across Y steps so consecutive blocks in the same grid cell reuse X-Z gradient dots (`d000xz..d111xz`) and skip all 12 `permute`/`permuteToGrad` lookups in `float` arithmetic. Even without Orion's `DensitySimdPatch`, `DensityCellPatch`, or `ImprovedNoisePatch`, Terrain compute drops **-15.82 s (-13.0%)**.

3. **Volume-batched Biomes (`-4.90 s` / `-31.6%` CPU; `OrionTrace` `biomes` tail `44.62 s -> 10.62 s`):**
   In 26.1.1, `MultiNoiseBiomeSource.getNoiseBiome` ran `Climate.Sampler.sample` per quart (`4 x 96 x 4 = 1,536` scalar density evaluations per chunk), and Orion's `ResettableBiomeSupplier` still allocated `2.80 GB` at Tile 5. In 26.3, `MultiNoiseBiomeSource.createResolverForChunk` evaluates all 6 climate channels once per chunk in `4x4x4`-step `DensityVolume` buffers (`6.76 GB` at Tile 16), where `SLICE_UNIFORM_AXES` collapses `yScale=0` climate functions (`temperature`, `humidity`, `continents`, `erosion`, `weirdness`) to a single `4x1x4` Y-slice per chunk.

4. **Pure-bitmask `WorldCarver` & fused `TERRAIN` (`-2.00 s` / `-45.7%` Carvers CPU, `-135,200` step dispatches):**
   In 26.1.1, `WorldCarver` checked `ChunkAccess`, `Aquifer`, and `SurfaceRules` eagerly inside the 289-chunk neighbor scan, and `NOISE -> SURFACE -> CARVERS` ran three separate `ChunkStatusTasks` dispatches, `WorldGenRegion` allocations, and `Blender.of(region)` passes. In 26.3, `WorldCarver.carveEllipsoid` only flips bits in a local `CarvingMask`, and `NoiseBasedChunkGenerator.applyCarvingMask` runs once per chunk (only when `!mask.isEmpty()`) inside `TERRAIN` sharing one `NoiseChunk` and `Aquifer` (`features` `area_wait` in `OrionTrace` drops `99.23 s -> 82.44 s`).

### Ranked 26.3-specific optimization targets (from Tile 16 JFR, `1,692.8 s` worker CPU)

Using #81's `1/7` rule (`~7 s` worker CPU saved = `~1 s` wall time at 7 workers), Tile 16 JFR surfaces clear targets for Orion v6:

| Rank | Target & 26.3 code location | Tile 16 budget | What JFR + Recaf show |
|---:|---|---:|---|
| 1 | **`GradientNoise.permute` / `PerlinNoise.addToVolume`** | **254.1 s** leaf (15.0%) | `PerlinNoise.addToVolume` (`6,934` samples) and `SmearedPerlinNoise.addToVolume` (`6,927` samples) still run scalar `permuteToGrad` (`Gradient` object dereferences) and scalar `Mth.lerp3`; vectorizing or flattening `Gradient[]` and batching Y-runs targets the single largest leaf hotspot. |
| 2 | **`MaterialSystem` / `OreVeinRule` / `MaterialRuleContext`** | **254.6 s** (15.0%) + **57.7 GB** alloc | `SequenceRule.lambda$compile$0` (`83.0 s`), `ConditionRule.lambda$compile$0` (`65.0 s`), `MaterialSystem.buildSurface` (`47.5 s`), `MaterialRuleContext$LazyYCondition` (`36.9 s`, boxed `Boolean`), and `DensityVolume.indexOfBlock` (`40.6 s`, 98% from `OreVeinRule`). `MaterialRuleContext.getDensitiesInChunk` calls `DensityBuffer.createUnpooled` (`57.7 GB`), and `overworld.json` checks `copper_ore_vein` (`Y 0..50`) and `iron_ore_vein` (`Y -60..-8`) before `above_preliminary_surface`. |
| 3 | **`Aquifer$NoiseBasedAquifer.computeSubstance` + `MutableDoubleScratch`** | **130.7 s** (7.7%) + **12.6 GB** alloc | `Aquifer` is untouched in 26.3 except Orion's `MutableDoubleScratch.reset`, whose reflective `Method.invoke(existing, initial)` boxes `Double` (`12.6 GB` at Tile 16) and costs `135` ThreadLocal-lookup samples. |
| 4 | **`NoiseBasedChunkGenerator.doFill` inner loop** | **46.2 s** `doFill` + **78.4 s** `PalettedContainer.getAndSet` | Unlike 26.1.1 (`NoiseBasedChunkGenerator.java:327`), 26.3's `doFill` calls `chunk.getSection(chunk.getSectionIndex(blockY))` on every single Y block (`98,304` times/chunk) instead of caching `lastSectionIndex`. |
| 5 | **`LightEngine` `Long2ObjectOpenHashMap.clone`** | **114.2 s** (6.7%) + **259.0 GB** alloc (47% of total!) | `SkyDataLayerStorageMap.copy` (`151.4 GB`) + `BlockDataLayerStorageMap.copy` (`107.6 GB`) clone the growing global light section map in `LayerLightSectionStorage.swapSectionMap` (40.7% of Tile 16 allocation weight, `28.9 s` CPU in `clone`). |
| 6 | **`BitSet.expandTo` (`OreFeature` + `CarvingMask`)** | **40.9 s** (2.4%) | `OreFeature.doPlace` (`2,406` samples) and `CarvingMask.carve` (`257` samples) hit `BitSet.set` -> `expandTo` on every carved/placed block; replacing `CarvingMask`/`OreFeature` `BitSet` with a fixed `long[]` skips `wordsInUse` checks. |
| 7 | **`WorldGenRegion.warnIfReadOutsideWriteZone`** | **~2.9 s** @ Tile 5 (1.6%) | Debug logger guard runs on every `getBlockState`/`getFluidState`/`getHeight` (primarily `OreFeature.place`), checking chunk distance bounds even when not logging. |

### Caveats

- **Cross-version content difference:** `26.3` (`dataVersion=5023`) is a newer Minecraft release with updated `overworld.json` material rules (including sulfur cave bands and moved ore veins), so `26.3` vs `26.1.1` is not a pure engine-only A/B on identical worldgen rules. However, `Features`, `Aquifer`, and `Terrain container/Heightmap` CPU budgets match within ~2% at Tile 5, confirming the bulk of the `-10.7%` to `-11.5%` worker CPU reduction comes from the rewritten `DensityVolume`/`PerlinNoise`/`MultiNoiseBiomeSource`/`TERRAIN` pipeline.
- **Sample sizes:** Tile 5 interleaved A/B has `n=3` alternating rounds; Tile 16 has `n=1` interleaved pair plus `n=1` `26.3` JFR run; `OrionTrace` has `n=1` Tile 5 pair.
- **JFR stage attribution:** JFR `ExecutionSample` shares are multiplied by measured `worker_cpu_s` (`186.38 s` vs `215.34 s`); `other` is `5.3%` (`26.3` Tile 5), `9.4%` (`26.1.1` Tile 5, dominated by `Objects.hashCode` / `LambdaForm` inside `mapAll`), and `4.9%` (`26.3` Tile 16).

### Method

Corretto `25.0.4.1` (`/root/minecraft-server/runtime/java/bin/java`), `-Xms16g -Xmx16g -XX:+AlwaysPreTouch -XX:+UseParallelGC` (confirmed `PS MarkSweep, PS Scavenge`), `-Dmax.bg.threads=7` (`backgroundPool parallelism=7`), `-Dscheduler=orion5.9 -Dorion.maxinflight=32 -Dsaveworld=false`, seed `69`, isolated `-Duser.dir=<workdir>` per run with `servers/mojang-26-3-server.jar` or `servers/mojang-26-1-1-server.jar`.

```bash
python3 findings/run_mc263_profile.py --mode ab --tile 5 --rounds 3 --tag ab_t5
python3 findings/run_mc263_profile.py --mode ab --tile 16 --rounds 1 --tag ab_t16
python3 findings/run_mc263_profile.py --mode trace --tile 5 --tag trace_t5
python3 findings/run_mc263_profile.py --mode jfr --tile 5 --tag jfr_t5
python3 findings/run_mc263_profile.py --mode jfr --tile 16 --versions 26.3 --tag jfr_t16
python3 findings/analyze_mc263_profile.py
```

- Clean A/B rows are filed in `findings/orion_results.csv` (`mc263_ab88_*`) and `findings/leaderboard_entries.csv` (`#88`); profiling summaries are in `findings/profile88_ab_runs.csv`, `findings/profile88_trace_stages.csv`, `findings/profile88_jfr_stages.csv`, `findings/profile88_jfr_hotframes.csv`, and `findings/profile88_jfr_alloc.csv`. Raw `.jfr`, trace CSVs, and logs remain gitignored under `findings/profile_263_runs/`.

### Still open

- Prototype the top 26.3 optimization targets (`GradientNoise`/`PerlinNoise.addToVolume`, `MaterialSystem`/`OreVeinRule` Y-range + buffer pooling, non-reflective `MutableDoubleScratch`, hoisted `doFill` section lookup, and `CarvingMask` raw `long[]`) as Orion v6 candidates and screen at Tile 16.
- Run a 262,144-chunk (`tile=32`) endurance run and non-Overworld dimension checks on `26.3` `orion5.9`.

---

## 89. Why 65,536-chunk runs could spend ~5 minutes stuck in "saving": vanilla's default sync-chunk-writes=true (O_DSYNC) plus unbounded IOWorker queuing

**Short answer.** On an external 65,536-chunk `orion5.9` (`26.3`) run, generation itself finished in roughly 10 minutes while `orion_result.txt` reported `totalMs=926158` (15.44 minutes). The extra ~5 minutes did not happen in `saveAllChunks`; it happened inside `c1gc.flush()` (which is timed inside `totalMs` before `saveWorldIfRequested()` runs). Vanilla's `server.properties` defaults `sync-chunk-writes=true`, causing every `.mca` region file to open with `StandardOpenOption.DSYNC`. Each persisted chunk pays two serialized `DSYNC` writes on vanilla's single `IO-Worker` thread (~125k+ flushes across 62,464 persisted chunks), compounded by late C1GC arming (`armedAtCompletion=29440`) and unbounded `IOWorker` queuing. This also corrects #71's inference that no fsyncs occurred during C1GC runs.

### Evidence from the external `orion_result.txt`

The external run reported:
- `scheduler=orion5.9 ok=65536 failed=0 totalMs=926158`
- `MSPC (ms/chunk, n=65536): min=13.42 p1=134.33 p25=210.01 p50=255.01 p75=325.32 p99=975.89 max=15419.30`
- `backgroundPool parallelism=7 poolSize=0`
- `c1gc quarantined=62464 collectible=62464 detached=62464 persisted=62464 ringOccupancy=0 ioQueueOccupancy=0 ioPoolSize=0 ioPoolActive=0 pressure=0.3 armed=true armedAtCompletion=29440 unreclaimed=0 oldGen=PS Old Gen peakOldGenUsedMb=3323 lifecycleCounts={PERSISTED=62464}`
- `regionFileVersion id=4`

Three signals pin the ~5-minute stall to `c1gc.flush()`:
1. **MSPC vs. `totalMs`:** With `maxInFlight=32` and `MSPC p50=255.01 ms` / `p75=325.32 ms`, `orion.fill()` completed in ~10 minutes, leaving ~5 minutes unaccounted for before `totalMs` was recorded immediately after `c1gc?.flush()` in `HeadlessWorldgen.kt`.
2. **`backgroundPool poolSize=0`:** In the local Linux 65,536-chunk `26.3` run (`findings/profile_263_runs/ab_t16_mc263_r1/orion_result.txt`, `totalMs=273802`), `backgroundPool` still had `poolSize=9` when `orion_result.txt` was written because `c1gc.flush()` finished quickly. A `poolSize=0` reading means every `ForkJoinPool` worker sat completely idle past its 60 s keep-alive timeout while the main thread remained blocked inside `c1gc.flush()`.
3. **Near-timeout:** `C1GC.flush()` previously ended with `CompletableFuture.allOf(*outstanding).get(5, TimeUnit.MINUTES)` (after `ioPool.awaitTermination(10, TimeUnit.MINUTES)`). Had the flush tail been a few seconds longer, the run would have failed with a `TimeoutException`.

### Bytecode-verified mechanism (`mojang-26-3-server.jar`) and correction to #71

1. **`sync-chunk-writes=true` was silently active.** `HeadlessWorldgen.kt` wrote `server.properties` with only `level-seed` and `generate-structures`. Inspection of `mojang-26-3-server.jar` confirms `DedicatedServerProperties` defaults `sync-chunk-writes` to `true` (`iconst_1`), which flows through `DedicatedServer.forceSynchronousWrites()` -> `ServerLevel` -> `ChunkMap` / `PoiManager` / `EntityStorage` -> `RegionFileStorage` -> `RegionFile`, opening every `.mca` file with `StandardOpenOption.CREATE`, `READ`, `WRITE`, and `DSYNC`.
2. **Two `DSYNC` writes per chunk on a single thread.** `RegionFile.write(ChunkPos, ByteBuffer)` performs two `FileChannel.write` calls per chunk -- the chunk payload sector(s) followed by the 8 KiB `writeHeader()` at offset 0 -- plus `Files.deleteIfExists(externalChunkPath)`, all serialized on vanilla's single `IO-Worker` thread.
3. **Correction to #71.** Finding #71 concluded that no fsyncs occurred because JFR showed zero `jdk.FileForce` events (`O_DSYNC` blocks inside `pwrite64` / `WriteFile`, which JFR attributes to `jdk.FileWrite`, not `jdk.FileForce`). Re-reading #71's own `findings/c1gc71_diskstats.csv` confirms heavy per-write synchronous I/O: **353,829 discrete disk writes** (`6.1 KB` average, `2.16 GB` written for an `890 MB` world, `93.5 s` of `write_ticks`), with 8 KiB writes stalling up to `3.49 s`. On Linux NVMe (`~0.26 ms` average write), that I/O mostly hid behind generation; on storage where `DSYNC` / `FILE_FLAG_WRITE_THROUGH` costs ~3-5 ms per flush, 125k+ serialized flushes exceed 10 minutes.
4. **Late arming + unbounded `IOWorker` queue.** C1GC did not arm until `armedAtCompletion=29440` (~45% into the run), leaving `IO-Worker` idle for the first ~4.5 minutes. Once armed, `C1GC.detachOne()` dispatched async `ChunkMap.write()` calls into `IOWorker`'s unbounded `pendingWrites` map without backpressure, so `ioPool`'s `ArrayBlockingQueue(512)` and `CallerRunsPolicy` never throttled `CompoundTag` encoding and `C1GC.pendingWrites` retained every `CompletableFuture` until `flush()`.

### Fixes implemented

1. **Default `sync-chunk-writes=false` (`HeadlessWorldgen.kt`):** Writes `sync-chunk-writes=$syncChunkWrites` into `server.properties`, defaulting `-Dworldgen.syncChunkWrites` to `false` and recording `syncChunkWrites=<bool>` on the `regionFileVersion` result line. End-of-run durability when `-Dsaveworld=true` is preserved by vanilla: `ChunkMap.saveAllChunks(true)` calls `synchronize(true).join()` -> `RegionFile.flush()` (`FileChannel.force(true)` once per open `.mca`), and `RegionFile.close()` calls `padToFullSector()` + `force(true)` on LRU eviction.
2. **Unbounded `C1GC.flush()` + split `fillMs`/`flushMs` (`C1GC.kt`, `HeadlessWorldgen.kt`):** Replaced the hardcoded 10-minute / 5-minute flush timeouts in `C1GC.flush()` with `while (!ioPool.awaitTermination(1, TimeUnit.MINUTES))` followed by `writeGate.awaitAll()`. Line 1 of `orion_result.txt` now reports `fillMs=<ms> flushMs=<ms>` alongside `totalMs=<ms>` (preserving the `scheduler=... ok=... failed=... totalMs=...` prefix for existing parsers).
3. **Bounded pending writes (`PendingWriteGate` in `C1GC.kt`):** Added a `Semaphore`-backed gate (`-Dorion.c1gc.maxPendingWrites`, default `512`) acquired before `SerializableChunkData.write()` encodes a `CompoundTag`, removing each `CompletableFuture` from the in-flight set on `whenComplete` instead of retaining all futures until `flush()`. `C1GC.report()` now logs `inFlightWrites`, `peakPendingWrites`, `writeThrottled`, and `maxPendingWrites`. C1GC disk persistence remains active under `-Dsaveworld=false` so benchmark runs retain identical serialization and I/O work.

### Still open

- Re-run a 65,536-chunk `orion5.9` benchmark on the affected external hardware and run a local `/proc/diskstats` A/B (`-Dworldgen.syncChunkWrites=true` vs `false`) to quantify the `flushMs` and write-amplification reduction directly.
- Verify whether `-Dsaveworld=true` runs should also synchronize `PoiManager` explicitly before `Runtime.getRuntime().halt()` (`SectionStorage.flushAll()` queues dirty POI entries onto `PoiManager`'s `IOWorker` without calling `synchronize(true)`).

---

## 90. A 20-second pause during generation that the 30-second watchdog misses

**The symptom.** In a fresh Minecraft 26.3 Overworld, Orion 5.9 completed all 65,536 targets with
`stalls count=0` and a 516 ms final flush. One chunk took **20,869 ms**. The 655 completions
from 28,820 to 29,475 took **23.060 s**. C1GC armed at completion 29,376, right inside that
interval. This was on the local VM with #89's write cap already in place.

![Progress and worker activity at the C1GC transition](findings/orion510_pressure.png)

### Change one variable on 5.9

Two alternating pairs on revision `82e95fa`, in execution order. Both configurations kept the
12-column safety margin, 512-entry ring, four C1GC I/O workers, 512 pending-write permits, LZ4,
and `sync-chunk-writes=false`. Immediate reclamation means processing eligible chunks as they
become available. It leaves the safety margin and ring intact.

| Run | Pressure | Total s | eMSPC | Chunks/s | 28,820 to 29,475 s | Longest chunk ms | Flush ms | Write throttles |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 base | 0.3 | 280.892 | 4.28607 | 233.31 | 22.672 | 19,821 | 538 | 23,736 |
| 1 early | 0 | 260.392 | 3.97327 | 251.68 | 2.389 | 2,728 | 518 | 116 |
| 2 early | 0 | 260.325 | 3.97224 | 251.75 | 2.476 | 2,351 | 518 | 148 |
| 2 base | 0.3 | 275.555 | 4.20464 | 237.83 | 22.041 | 19,634 | 486 | 23,502 |

Both stock runs armed at 29,120. All four persisted **62,464 of 62,464** detached chunks.
The remaining 3,072 are the retained frontier. A throttle counts an initial failed
`tryAcquire`, so its count does not measure wait duration. The 5.5% and 7.3% reductions in
whole-run time fall inside the historical ~9% variation from #16/#17. The repeatable effect is
local. The same 655 chunks finished about nine times faster. The p99 stayed in the 265–271 ms
range because relatively few targets were in flight during the pause.

### What the workers did

In the separate `baseline_jfr_t16` recording the slow interval ran from 118.343 to 141.403 s.
Worldgen workers supplied 445.4 execution samples/s in seconds 98–117, 49.2 in seconds
119–140, then 401.0 in seconds 142–161. I/O and C1GC supplied 0.1, 106.7 and 21.1 respectively.
The polling thread has to drain the accumulated eligible chunks, settle tickets, snapshot
chunks and feed the bounded I/O pool while continuing to serve generation. Moving that work
earlier avoids a burst of backpressure. The nearly identical final flushes explain why
optimizing the last half second would miss this effect.

The 5.9 pressure-zero recording (`flight_t16_r1_early`) used 1,659.74 worker CPU seconds versus
1,665.07 in the first recording. The estimated allocation weight at the two light storage map
`copy` sites fell from **292.9 to 137.9 GB**, and young collections from 151 to 113.
Smaller maps copied over the course of the fill are consistent with earlier eviction. These
are JFR allocation samples in decimal GB. They cannot tell us the retained heap size or how
much CPU time an individual allocation cost.

### A separate completion race

The previous pending-write gate removed a completed future before running its persistence
callback. A regression test holds that callback open and starts a flush. The test failed
against the original implementation. The gate now holds a permit through the callback and
takes the entire permit set after the producer pool terminates. A synchronous submission
failure also returns its permit. Flush checks `persisted == detached` before reporting success.
The first test and the existing exceptional-write tests passed. Both schedulers use the
corrected gate in subsequent comparisons. Nothing in these measurements attributes the
20-second pause to the callback race.

The release also checks for exceptions thrown **inside** the callback. `whenComplete`
can put those exceptions into a dependent future that nobody reads. The gate saves the
first exception for flush and increments the persistence count only after the lifecycle
transition succeeds. A regression test throws in two callbacks with one permit available
and checks that flush reports the first error.

### Method and measurement conventions for this series

Run from the project root with the official bundle at `../mojang/mojang-26-3-server.jar`.
The bundle SHA-256 was `d052f14d7a173734fba553711e5b570162e2f2a313267ee31a21b975a679be64`,
with version `26.3` and data version `5023`. The guest had eight AMD EPYC-Milan vCPUs and
32 GiB RAM. OpenJDK 25.0.5.1, fixed 16 GiB heap, pretouch, ParallelGC, seven background workers,
32 targets in flight, seed 69, structures on. The result files confirmed the pool parallelism.
A thread dump during the first 16 GiB recording showed Worker-Main-1 through Worker-Main-7.
Two early 6 GiB diagnostic runs (`pilot6_*`) are filed separately and excluded from comparisons.

```bash
export JAVA_HOME=/usr/lib/jvm/java-25-openjdk-amd64
export PATH="$JAVA_HOME/bin:$PATH"
python3 findings/run_orion510.py --tag pressure --tile 16 --rounds 2 --device vda \
  --arms 'base=orion5.9;early=orion5.9 -Dorion.c1gc.pressure=0'
python3 findings/run_orion510.py --tag baseline --mode jfr --tile 16 --arms 'base=orion5.9'
python3 findings/collect_orion510.py --output build/summary build/orion510
```

[The runner](findings/run_orion510.py) uses a fresh server directory and a fresh JVM per leg
and calls `run_direct.py` with these common switches. The 26.1.1 bundle in the normal
`servers/` directory can stay in place. The runner selects only the requested bundle in each
new working directory. Change `--device vda` to the local whole device, or omit it to skip
disk counters. Use a fresh tag or output directory for repeats.

```text
-Xms16g -Xmx16g -XX:+AlwaysPreTouch -XX:+UseParallelGC
-Dmax.bg.threads=7 -Dmosaic.tile=16 -Dscheduler=orion5.9 -Dorion.maxinflight=32
-javaagent:build/libs/orion-agent.jar -Dorion.patchReentrancy=true
-Dorion.patchStructureGenState=true -Dorion.patchParallelSteps=true
-Dworldgen.dimension=overworld -Dsaveworld=false
```

Each row reports `totalMs / ok` and `1000 * ok / totalMs`. The time includes C1GC flush,
excludes JVM launch, server boot and the optional final world save, and uses independently
rounded millisecond counters. Timings include overlapping generation and I/O. Thread CPU is
the difference in Linux per-thread accounting across the timed window, sampled once per second
to retain threads that exit. Short-lived threads can be missed.
The Java worker counters use start and end snapshots. A zero retirement
count means no worker present at the start disappeared by the end. A
worker that starts and exits between snapshots can escape both readings.
Seven is the configured pool parallelism. The pool can hold additional
threads. At tile 64 it reported 7–10 workers at the end of generation.
This guest denied even a
user-space retired-instructions counter on the measurement process (`EPERM`). GC counts and `pause_ms`
cover the whole JVM, including startup. The `timed_` columns count pauses ending in the
measurement window. An empty `peak_after_full_mib` means no full collection in that window
or no window recorded for that early trace. `peak_old_mb` samples old-generation occupancy
every 64 completions. Early builds stopped sampling at the trigger. This leaves the field
empty for immediate reclamation in those builds. `old_gen_sampling` identifies the policy.
The profile analysis clips
`jdk.ExecutionSample` and weighted `jdk.ObjectAllocationSample` events to the result-file time
window. The initial recordings use the result timestamp minus `totalMs` for the start.

See [runs](findings/orion510_runs.csv), [progress](findings/orion510_progress.csv),
[one-second JFR bins](findings/orion510_seconds.csv), [sample totals](findings/orion510_profile.csv)
and [the JFR reader](findings/Orion510Profile.java). The [two incomplete runs](findings/orion510_incomplete.csv)
have progress markers only. Neither contributes a rate or a timing pair. Reclamation changes the
timing of disk writes even when final world saving is disabled. The external machine in #89
may have very different storage latency.

---

## 91. Where Minecraft 26.3 spends the saved worker time

Finding #88 identified volume noise, material rules and aquifers as the biggest opportunities.
I measured those paths with **immediate C1GC on both sides** at 65,536 chunks. That keeps #90's
pause out of the comparison. The builds in this section are development snapshots of 5.10.
The release comparison is in #92. All times in this section include the C1GC flush.

### First pass through TERRAIN

The first snapshot flattened the noise gradients, grouped samples in a column by their Y
lattice cell, compiled a shortcut for material rules below the preliminary surface, and reused
one aquifer scratch value per noise chunk. It also tried direct stone writes and skipping
heightmap updates below a confirmed top.

| 65,536 chunks, JFR | Total s | eMSPC | Chunks/s | Worker CPU s | Worker samples | Worker allocation GB |
|---|---:|---:|---:|---:|---:|---:|
| 5.9, pressure 0 | 266.872 | 4.07214 | 245.57 | 1,659.74 | 106,698 | 472.3 |
| First snapshot | 235.957 | 3.60042 | 277.75 | 1,434.73 | 92,025 | 406.6 |

That is **11.6% less time** and **13.6% less worker CPU** in one profiled pair. Dividing the
225.01 worker seconds saved by seven predicts 32.14 s of wall time, close to the observed
30.92 s. Two independent signals locate the change.

* The number of execution samples in the volume noise path fell from 13,874 to 8,196. The
  material group went from 15,441 to 7,947. Weighted allocation attributed to material density
  buffers fell from 56.47 to 2.49 GB. This is estimated allocation traffic in decimal GB,
  independent of retained heap size.
* In the 6,400-chunk trace, both versions ran 64,227 steps including 7,031 TERRAIN steps.
  Time from returning the terrain future to its completion fell from 143.676 to 125.246 s
  summed across steps. The corresponding method bodies took 1.270 and 1.266 s. The sums
  overlap across chunks. Looking only at the duration of the Java call misses most of the work.

The small runs also improved with C1GC dormant. In execution order, three unprofiled pairs
took 29.037 / 25.977 s (5.9 first), 26.651 / 29.758 s (candidate first), and
29.477 / 25.922 s (5.9 first). The difference in each pair exceeded the historical ~9% band.

### Turn one change off at a time

Two unprofiled rounds, seven arms, reverse order in round 2. The 5.9 control uses
`-Dorion.c1gc.pressure=0`. Each 5.10 arm other than the full snapshot disables just the
named change. The following values are individual runs.

| Arm | Round 1 s | Round 2 s | Worker CPU 1 s | Worker CPU 2 s |
|---|---:|---:|---:|---:|
| 5.9, pressure 0 | 260.686 | 263.795 | 1,632.88 | 1,653.04 |
| Full first snapshot | 236.404 | 229.596 | 1,446.01 | 1,421.57 |
| Disable volume kernel | 244.392 | 240.976 | 1,509.64 | 1,503.77 |
| Disable material changes | 242.817 | 238.704 | 1,493.88 | 1,493.07 |
| Disable direct single-block writes | 233.498 | 229.521 | 1,425.81 | 1,422.76 |
| Disable heightmap shortcut | 236.076 | 234.747 | 1,442.58 | 1,452.49 |
| Disable aquifer scratch change | 230.009 | 233.427 | 1,401.53 | 1,449.25 |

The first snapshot took **9.3% and 13.0% less time** than the matched 5.9 control.
Disabling either the volume kernel or material shortcuts consistently cost worker CPU.
Individual wall-time effects were inside the historical band. The apparent lead from
disabling aquifer scratch reuse in round 1 reversed in round 2. No individual result here
establishes a speed record. The single-block palette shortcut did too little to justify a
direct write to packed storage. I dropped it.

### A second profile and four more switches

The second snapshot starts from the first with direct single-block writes off. The following
four changes ran together and individually disabled. The `before` arms disable all four.
Both arms again persisted 62,464 chunks per run.

| Arm | Round 1 s | Round 2 s | Worker CPU 1 s | Worker CPU 2 s |
|---|---:|---:|---:|---:|
| Before | 233.207 | 232.904 | 1,450.15 | 1,447.94 |
| All four | 224.410 | 226.623 | 1,375.84 | 1,392.98 |
| Disable aquifer distances | 228.034 | 228.664 | 1,410.24 | 1,412.42 |
| Disable climate index | 227.463 | 229.412 | 1,399.73 | 1,415.20 |
| Disable density buffer return | 223.550 | 224.335 | 1,370.20 | 1,368.92 |
| Disable ore scratch reuse | 224.056 | 221.172 | 1,375.19 | 1,355.40 |

![Worker CPU cost of each switch](findings/orion510_terrain.png)

The additional 3.8% and 2.7% time reductions are inside the noise band. A separate JFR pair
took 234.224 and 228.468 s, with 1,448.84 and 1,401.39 worker CPU seconds. Weighted worker
allocation fell from 410.3 to 368.2 GB. Here is the evidence for each decision.

* **Aquifer grid.** Reuse the horizontal distances to the same twelve centers down a column,
  with the original scan order breaking ties. Vanilla populates cold cells. The aquifer group
  fell from 8,019 to 5,009 execution samples. Disabling this path cost 34.40 and 19.44
  worker seconds.
* **Climate search.** Traverse the server's actual biome search tree in a flat array. Retain
  the previous leaf per thread and the order of equal-distance candidates. The biome group
  fell from 6,053 to 3,759 samples. Disabling the index cost 23.89 and 22.22 worker seconds.
* **Density buffers.** Return the sampler cache's buffers to its pool when the noise chunk
  closes. Weighted sampler cache allocation fell from 30.04 to 0.16 GB. This is a memory
  traffic improvement. The immediate throughput advantage was inconclusive.
* **Ore feature scratch.** Reusing a bit set and array for ore placement was slower in both
  rounds. I dropped this experiment. The fastest single run in this set, 296.31 chunks/s,
  had this change disabled.

The [timings](findings/orion510_runs.csv) use `flight`, `trace`, `screen`, `ablate`,
`extension` and `isolate` as run prefixes. See [TERRAIN and other steps](findings/orion510_trace.csv)
and [JFR samples and weighted bytes](findings/orion510_profile.csv). The JFR reader groups by
the first recognized stack frame. Each recording has a different sample count and JIT
profile. Use the matching control in each pair.

### Sharing light maps without losing the prior snapshot

When Minecraft updates lighting, readers can still see a prior version. The experimental
switch from #77 aliases those two maps. This time the writers keep 512 pages of section
entries, with one page per hash bucket of chunk columns. Publishing a snapshot copies the
array of page references. A writer clones a shared page before its first mutation. Minecraft
still copies the individual light layers and the sky height data as before. The check mode
keeps the original map in parallel and compares layer identities and map sizes.

| 65,536 chunks | Full map s | Paged s | Full map worker GB | Paged worker GB | Young GCs |
|---|---:|---:|---:|---:|---:|
| JFR, full map first | 241.114 | 231.451 | 386.72 | 178.44 | 97 → 59 |
| Unprofiled, pages first | 237.848 | 230.303 | 389.44 | 177.12 | 97 → 59 |
| Unprofiled repeat, full map first | 232.826 | 228.058 | 392.42 | 177.92 | 100 → 59 |

These runs used the first terrain pass plus sampler buffer return and the heightmap
shortcut, without direct stone writes. The second full-map control also completed
(239.616 s, 390.25 GB). Its paired JVM was interrupted at 55,675 targets. I kept the control,
excluded the partial run and started a fresh pair (`lightRepeat`).

The reliable change is **54–55% less worker allocation**. The unprofiled pairs took
3.2% and 2.0% less time. The JFR estimate attributed to lighting fell from 140.47 to
22.23 GB. The table uses the JVM's cumulative thread counters instead of sampling.
No worker present at the first reading retired before the final reading. Allocation
traffic over the run can far exceed the amount of memory in use at one time.

After the poller change in #94 I repeated this comparison in the combined engine. With
the same immediate collection, full map copies took 233.203 and 227.614 s. The paged
version took 224.878 and 219.515 s. Worker allocation went from 365.83 to 169.68 GB and
from 366.40 to 170.12 GB. This reproduces the allocation reduction (53.6% in both rounds).
The time difference was 3.6% in each round.

### Interpolation, structures and vertical runs

In the `shape` experiment I specialized complete 4 × 8 × 4 interpolation cells and
accumulated the contributions to terrain from nearby structures one piece at a time,
limiting iteration to the piece's influence. Partial cells use Minecraft's method.
The second change preserves the order of addition at each point. The control is the
second terrain snapshot with ore scratch and direct single-block writes disabled.

The separate `runs` experiment looked for long runs of air above the aquifer and solid
rock within a section. Each shortcut handles 15 positions and leaves the final block to
the ordinary path, including its fluid-update decision. The rock experiment checks the
palette, storage layout, previous contents and block properties before writing. The
control here has sampler buffer return, and lacks the grid, climate, light and heightmap
changes. Compare each row with its own control.

| Experiment | Round 1 s | Round 2 s | Worker CPU 1 s | Worker CPU 2 s |
|---|---:|---:|---:|---:|
| Shape control | 220.009 | 224.074 | 1,353.09 | 1,374.54 |
| Complete interpolation cells | 214.231 | 225.375 | 1,304.61 | 1,368.18 |
| Structure contributions | 217.253 | 217.435 | 1,325.99 | 1,321.14 |
| Both | 214.382 | 216.308 | 1,298.80 | 1,317.64 |
| Vertical run control | 236.688 | 239.978 | 1,474.81 | 1,493.26 |
| Skip air | 239.344 | 239.146 | 1,483.80 | 1,478.26 |
| Place solid rock | 232.983 | 235.703 | 1,443.07 | 1,456.05 |
| Both | 230.748 | 229.099 | 1,420.92 | 1,412.14 |

The two shape changes saved 54.29 and 56.90 worker CPU seconds together. The two vertical
shortcuts saved 53.89 and 81.12. Each comparison is inside the historical wall-time band.
The isolated air shortcut even changes sign. These results justify testing the combinations
in a common build before committing to more bytecode transformations.

### The first combined run

At 65,536 chunks the `merged` snapshot combined the volume, material, aquifer, climate,
buffer and light changes. Both the single-block write and heightmap experiments were off.
The following three JVMs completed in order before the admission change in #94.

| Arm | Total s | eMSPC | Chunks/s | Worker CPU s | Worker GB | Longest chunk ms |
|---|---:|---:|---:|---:|---:|---:|
| 5.10, immediate | 224.074 | 3.41910 | 292.47 | 1,361.52 | 168.78 | 1,843 |
| 5.9, threshold 0.3 | 282.928 | 4.31714 | 231.63 | 1,695.54 | 633.83 | 20,847 |
| 5.9, immediate | 261.959 | 3.99718 | 250.18 | 1,660.87 | 478.29 | 1,866 |

Early reclamation gained 8.0% throughput on 5.9. With reclamation held early, the
5.10 changes gained another 16.9%. The endpoints give **26.3% more chunks per second**
and **20.8% less time**. The interval in #90 took 22.961 s on 5.9 and 2.087 s on 5.10.
Both the working set and allocation rate can change how a threshold behaves. The fourth
arm, 5.10 at 0.3, stalled. Those three timings alone cannot show independent effects.

### How well did the changes combine?

I repeated all four combinations of engine and pressure after fixing the poller in **both**
arms (#94). The table shows execution order. The `handoff` build contains the same terrain
changes as `merged`. Two additional runs with the light pages disabled, at the end of round
1 and the beginning of round 2, are reported above. The interval column measures gaps
between consecutive progress reports, so it excludes the first 655 chunks while the JVM
warms up. All targets, including warmup, count toward total time and the rates.

| Round | Orion | Pressure | Total s | eMSPC | Chunks/s | Worker CPU s | Worker GB | Slowest 655 chunks, ms |
|---:|---|---:|---:|---:|---:|---:|---:|---:|
| 1 | 5.10 | 0.3 | 234.598 | 3.57968 | 279.35 | 1,393.46 | 177.54 | 3,968 |
| 1 | 5.9 | 0 | 267.630 | 4.08371 | 244.88 | 1,682.62 | 474.53 | 3,179 |
| 1 | 5.9 | 0.3 | 272.558 | 4.15891 | 240.45 | 1,676.02 | 626.55 | 4,768 |
| 1 | 5.10 | 0 | 224.878 | 3.43137 | 291.43 | 1,374.72 | 169.68 | 2,911 |
| 2 | 5.10 | 0 | 219.515 | 3.34953 | 298.55 | 1,339.94 | 170.12 | 2,806 |
| 2 | 5.9 | 0.3 | 274.005 | 4.18098 | 239.18 | 1,698.38 | 639.01 | 4,068 |
| 2 | 5.9 | 0 | 261.894 | 3.99619 | 250.24 | 1,655.38 | 478.90 | 3,232 |
| 2 | 5.10 | 0.3 | 228.311 | 3.48375 | 287.05 | 1,384.50 | 178.01 | 4,295 |

At pressure 0, the terrain and light changes saved **16.0% and 16.2%** of elapsed time.
At 0.3 they saved 13.9% and 16.7%. Switching to early reclamation alone saved 1.8% and
4.4% on 5.9, and 4.1% and 3.9% on 5.10. The smaller pressure effects are within the
historical variation. Removing the blocking poller already reduced the long pause on 5.9.

If the ratios were independent, the time for 5.10 at pressure 0 would be
`T(5.9, 0) × T(5.10, 0.3) / T(5.9, 0.3)`. This prediction uses the other three timings
in the same round.

| Round | Predicted s | Observed s | Residual | Time saved vs 5.9 default | Rate gain | Worker allocation saved |
|---:|---:|---:|---:|---:|---:|---:|
| 1 | 230.356 | 224.878 | -2.38% | 17.49% | 21.20% | 72.92% |
| 2 | 218.220 | 219.515 | +0.59% | 19.89% | 24.82% | 73.38% |

The gains combined well in these two rounds. The residual changes sign, so there is
little evidence of an extra interaction in either direction. The [four-way comparisons](findings/orion510_interactions.csv)
also make clear why adding the individual percentages from the earlier experiments would
overstate the gain. Several of them removed work from the same interval.

### Which allocations went away?

In the original 5.9 recording (`baseline_jfr_t16`), the weighted JFR samples attributed
**189.61 GB** to sky-light map copies and **103.30 GB** to block-light map copies. On a
snapshot the server clones hash tables containing section keys and references to light
layers. A small lighting change could cause another copy of a table covering many chunks.
Waiting to reclaim chunks made those tables larger. Publishing shared pages reduces how
much gets copied even when many chunks remain resident.

The JVM's thread allocation counters give a second way to check the explanation. Each
column below follows one path through the same four settings in the `recovered` runs.
These are decimal GB allocated by generation workers over **65,536 chunks**.

| Setting | Round 1 GB | Round 2 GB | Reduction from preceding row, GB |
|---|---:|---:|---:|
| 5.9 at 0.3 | 626.55 | 639.01 | |
| Start reclamation immediately | 474.53 | 478.90 | 152.02 / 160.11 |
| Also use the 5.10 terrain path, keep full light maps | 365.83 | 366.40 | 108.70 / 112.50 |
| Also switch to light pages | 169.68 | 170.12 | 196.15 / 196.28 |

Changing the order changes the attribution. With the pages already enabled, starting
earlier saved only 7.86 and 7.89 GB. Much of the 5.9 pressure effect and the light-map
effect overlap. Material density arrays, sampler cache buffers and temporary climate
coordinate arrays account for much of the non-lighting change in the profiles above.

The endpoints represent **72.9% and 73.4% less worker allocation**. Across all JVM threads,
including the poller and the storage workers, the readings were 774.58 → 284.26 GB and
787.63 → 285.55 GB. A 16 GiB heap can accommodate this much allocation over time because
the collector repeatedly makes space available. The timed young collection counts fell
from 151 to 58 and from 153 to 58. Each run had one timed full collection.

### Count the bytes inside the light map copies

How much of the reduction came from cloning maps? I bracketed each relevant
`clone()` call with the current thread's allocated-byte counter. The diagnostic
only counts generation workers during the run. It excludes counter updates,
page directories, light propagation and the light layers themselves. Those costs
remain in the worker total. The two rounds used reversed order and separate
JVMs. The [copy counts and byte totals](findings/orion510_light.csv) retain each
site separately.

![Light map copies and other worker allocations by arm, measured twice](findings/orion510_allocations.png)

| Engine and pressure | Map clones, GB | All other worker allocations, GB | Worker total, GB |
|---|---:|---:|---:|
| 5.9, 0.3 | 412.65 / 411.45 | 225.38 / 226.02 | 638.03 / 637.47 |
| 5.9, 0 | 246.18 / 243.87 | 230.90 / 230.14 | 477.09 / 474.01 |
| 5.10 with full copies, 0.3 | 376.18 / 377.92 | 148.90 / 151.00 | 525.09 / 528.92 |
| 5.10 with full copies, 0 | 211.15 / 217.13 | 153.78 / 154.35 | 364.93 / 371.48 |
| 5.10 with pages, 0.3 | 27.93 / 27.73 | 156.11 / 157.19 | 184.04 / 184.92 |
| 5.10 with pages, 0 | 15.31 / 15.55 | 155.11 / 156.21 | 170.42 / 171.75 |

In the first 5.9 run, **39,209 sky and 38,059 block map clones** averaged
5.13 and 5.14 MB apiece. They cost 201.32 and 195.61 GB respectively. Copying
the separate table of top sky sections added 15.73 GB. With paged maps and early
reclamation, each copy of the empty backing map cost 496 bytes. The 689,821
copies of modified pages averaged 6.23 kB each, or 4.30 GB in total.
The remaining 10.97 GB was almost entirely the sky section tops.

Worker allocation fell **73.29% and 73.06%** between the first and last settings.
The map copies alone account for **84.97% and 85.01% of the bytes saved**,
calculated as the reduction in clone bytes divided by the reduction in worker
bytes. Both earlier reclamation and paging contributed to this difference.
At fixed pressure 0, paging alone cut worker allocation by 53.30% and 53.76%.
This is allocation traffic over the whole job. Peak heap occupancy and CPU time
have their own measurements.

### What ran at 330 chunks per second?

The common `sweep` build used the corrected poller, the 5.10 terrain and light changes
listed above, and immediate C1GC. The `core` arm is already an optimized 5.10 build.
This is a comparison of **five more experiments** on top of it. Each pair of values
below gives round 1 followed by round 2. The second round ran bottom to top.
Every JVM generated 65,536 chunks and persisted 62,464 of them.

| Experiment | Seconds | Chunks/s | Worker CPU s | Worker allocation GB |
|---|---:|---:|---:|---:|
| 5.10 control (`core`) | 218.864 / 223.575 | 299.44 / 293.13 | 1,338.21 / 1,364.61 | 170.32 / 178.82 |
| Cells and structure density (`shape`) | 212.431 / 212.880 | 308.50 / 307.85 | 1,293.93 / 1,288.65 | 162.31 / 163.17 |
| Air and rock runs (`spans`) | 212.879 / 210.461 | 307.86 / 311.39 | 1,286.05 / 1,280.40 | 169.21 / 169.17 |
| Single-point Perlin (`points`) | 222.599 / 221.452 | 294.41 / 295.94 | 1,362.31 / 1,354.34 | 171.40 / 169.65 |
| Native region cache (`region`) | 221.494 / 224.675 | 295.88 / 291.69 | 1,350.88 / 1,374.24 | 162.00 / 171.99 |
| Eight-lane volume noise (`simd`) | 236.033 / 232.813 | 277.66 / 281.50 | 1,444.65 / 1,436.51 | 799.96 / 411.27 |
| **Cells, structures and runs** (`strata`) | 198.163 / 198.735 | 330.72 / 329.77 | 1,186.41 / 1,190.77 | 161.91 / 161.45 |
| All five experiments (`full`) | 220.775 / 205.974 | 296.85 / 318.18 | 1,326.83 / 1,225.38 | 401.96 / 284.19 |

![Throughput and worker allocation of five additional experiments](findings/orion510_sweep.png)

`strata` combined the first two changes. The elapsed times correspond to **3.02373 and
3.03246 eMSPC**. Both runs preserved the volume noise kernel that shares lattice
calculations down a column. They also kept the same light snapshot, material,
aquifer, sampler buffer and biome changes as the control.

I excluded three additions from those runs.

* **Single-point Perlin.** A flatter gradient table helped volume sampling in the first
  experiment. Applying it separately to single-point lookups did little for the pipeline.
* **Direct region reads.** In 26.3 the world generation region already holds an array of
  resolved neighbors. I tried reading it directly for ordinary chunk lookups in place of
  Orion's local memo. Worker allocation was 8.31 and 6.84 GB lower than the matching
  controls. Throughput was 1.19% and 0.49% lower. These are whole-run differences.
  They do not measure the size of the memo itself.
* **Explicit eight-lane noise.** This used the incubating Java Vector API for groups
  of eight adjacent Y positions. The check at seed 69 and shift +100 covered
  89,826,592 values processed in vector batches as part of 193,555,504 total noise
  values. All checked values agreed. In the two unprofiled runs this was the slowest
  isolated experiment and had the highest allocation.

The `sweepFlight` profile with all five experiments enabled explains the concern
about explicit vectors. JFR attributed an estimated **138.06 GB** of float arrays
and **44.85 GB** of `Float256Vector` objects to `VolumeVector.mix`. The enclosing
`add` method accounted for another 42.98 and 14.17 GB respectively. These are
weighted samples from a separate JVM. The allocation totals in the table came
from thread counters in the timing runs.

With all five changes enabled, the cost of the extra three varied considerably across
JVMs. The two simpler runs finished **22.612 and 7.239 seconds earlier**. The small
differences in the Perlin and region tests are within the historical noise band.
Neither supplies a reason to add its extra code.

Together the changes increased throughput by **10.45% and 12.50%** over the
5.10 control. Elapsed time fell by 9.46% and 11.11%. Multiplying the independent
time ratios in each round predicts 206.622 and 200.393 s. The observed times were
4.09% and 0.83% shorter than those predictions. The combination beat each
isolated change in both rounds. Differences of that size cannot establish an
additional interaction on this VM.

### Do all four shortcuts still help together?

I removed each shortcut individually from the selected combination in the
`refine` build. Each cell shows two 65,536-chunk runs. `core` had all four off.
The second round ran in reverse order.

| Configuration | Total s | Chunks/s | Worker CPU s | Worker GB |
|---|---:|---:|---:|---:|
| None of the four | 222.346 / 218.810 | 294.75 / 299.51 | 1,366.93 / 1,352.08 | 169.79 / 169.84 |
| Without air runs | 201.031 / 201.184 | 326.00 / 325.75 | 1,221.12 / 1,222.77 | 161.97 / 163.93 |
| Without cell interpolation | 202.833 / 201.627 | 323.10 / 325.04 | 1,232.54 / 1,225.57 | 160.31 / 161.03 |
| **All four** | 197.301 / 198.513 | 332.16 / 330.13 | 1,196.19 / 1,202.73 | 161.65 / 161.31 |
| Without rock runs | 202.970 / 204.169 | 322.89 / 320.99 | 1,236.58 / 1,251.38 | 161.65 / 161.32 |
| Without structure density | 202.332 / 201.572 | 323.90 / 325.12 | 1,234.52 / 1,226.83 | 168.77 / 168.88 |

Every removal cost worker CPU time and elapsed time in both rounds. The individual
elapsed differences were only 1.3–2.9%, small enough to fit the usual variation.
The full combination saved 25.045 and 20.297 s over the control. I kept all four.

### Acquire a section once for the surface pass

The next profile, `selectedFlight`, counted 4,150 worker samples in
`LevelChunkSection.setBlockState` and 2,246 in `PalettedContainer.getAndSet`.
During `buildSurface` one worker already owns the target protochunk. It can
acquire the existing section locks once and release them in reverse order in
a `finally` block. Only the thread that holds the lock takes the unchecked
overload of the original section setter. Other writers still take the regular
path. The section setter still maintains counters and runs the palette logic.
This experiment is distinct from the discarded single-block write shortcut.

The `surfaces` build compared that change (`lease`) with a separate specialization
of four-bit `SimpleBitStorage` reads and writes (`packed`). The previous three
rejected experiments were off in every arm.

| Configuration | Total s | Chunks/s | Worker CPU s | Worker GB |
|---|---:|---:|---:|---:|
| Control | 198.537 / 198.897 | 330.09 / 329.50 | 1,201.88 / 1,196.70 | 162.72 / 162.41 |
| **Once per section** | 192.466 / 192.048 | 340.51 / 341.25 | 1,155.84 / 1,158.43 | 160.98 / 154.30 |
| Four-bit storage | 192.524 / 197.188 | 340.40 / 332.35 | 1,155.53 / 1,195.13 | 161.25 / 160.45 |
| Both | 194.121 / 194.846 | 337.60 / 336.35 | 1,161.81 / 1,167.10 | 161.36 / 161.14 |

Holding the locks for the pass saved **6.071 and 6.849 s** and 46.04 and 38.27
worker CPU seconds. The extra storage change gave no further gain in either
round. I kept the section change alone. The verification run at shift +100
counted 23,530,085 surface writes while checking all 1,024 chunks against 5.9.

### One random float and a second test of vectors

In `selectedFlight`, the vertical gradient test accounted for an estimated
15.88 GB of worker allocation in random number generation. The condition created
a new positional source, took a single float and discarded the source. For the
server's Xoroshiro factory, 5.10 derives the same seed, asks the original
`Xoroshiro128PlusPlus` for its first long and uses the high 24 bits. Other
factories still create the source. A test against the server checked 18,432
draws, including the all-zero seed pair, by comparing the raw float bits.

The first vector implementation passed vectors through a separate interpolation
helper. I wrote the same seven mixes directly in the vector loop and kept the
scalar tail. With that change, a new `draws` build compared four settings
at 65,536 chunks. Each used the same surface locks and immediate C1GC. These
are fresh controls. The two earlier 340–341 chunks/s runs used another build
at a different time.

| Configuration | Total s | Chunks/s | Worker CPU s | Worker GB |
|---|---:|---:|---:|---:|
| Scalar, original random source | 203.600 / 206.317 | 321.89 / 317.65 | 1,210.00 / 1,230.08 | 160.31 / 161.56 |
| Scalar, first draw only | 200.910 / 201.653 | 326.20 / 324.99 | 1,201.59 / 1,202.22 | 145.47 / 145.69 |
| Revised vectors, original source | 198.578 / 196.486 | 330.03 / 333.54 | 1,180.42 / 1,167.32 | 161.64 / 161.33 |
| Both changes | 198.751 / 195.818 | 329.74 / 334.68 | 1,177.92 / 1,161.04 | 144.12 / 147.35 |

The first-draw shortcut saved 14.84 and 15.87 GB with scalar noise and
17.51 and 13.98 GB with vector noise. The revised vector path avoided the
earlier allocation spike in all four timing runs that used it. The combination
saved 32.08 and 69.04 worker CPU seconds over the local control. Its throughput
gain was 2.44% and 5.36%, inside the historical noise band. Once vector noise
was active, the random-source change cost 173 ms in one run and saved 668 ms
in the other. Its consistent benefit was lower allocation.

The two ordered checks (`draw` and `drawNeg`) compared 3,588,337 and 3,500,742
gradient draws and 89,826,592 and 89,644,912 vector noise values with the
server's implementations. Both also matched the 5.9 reference on all the
fields in #93. These tests cover the eight-lane width selected on this host.

I repeated the profile with the scalar control and both changes (`rollFlight`).
The weighted random allocation attributed to `VerticalGradientCondition` was
15.89 GB in the control. It no longer appeared among the leading random
allocation sites with the shortcut enabled. Estimated allocation of float arrays
across **all** workers stayed close to 3.49 and 3.48 GB, respectively.
`VolumeNoise.column` went from 6,946 to 5,396 leaf samples. A separate check
ran the same 32 successive volume additions without the vector module, at the
preferred width, with `-Dorion.terrain.vector=false` and with
`-Dorion.simd=scalar`. The four output array checksums agreed.

### The other sky light table

Paging the two light layer maps left one full clone per sky light snapshot.
`SkyLightSectionStorage` also remembers the highest occupied section in each
column. In 5.10, a snapshot of that index shares **256 pages**. The first
writer to a shared page clones it. A missing key must return the lowest
section **for this snapshot**. Caching the missing value on a page would
give a stale answer after Minecraft lowered that boundary.

For the `crown` comparison I left object headers at the original setting,
kept immediate C1GC and ran these five configurations in both directions.
Each generated 65,536 chunks. Each slash separates the two trials.

| Configuration | Total s | Chunks/s | Worker CPU s | Worker GB |
|---|---:|---:|---:|---:|
| Full sky column copies | 200.297 / 199.651 | 327.19 / 328.25 | 1,192.87 / 1,190.10 | 154.22 / 145.88 |
| All three changes | 198.568 / 197.349 | 330.04 / 332.08 | 1,182.44 / 1,179.18 | 135.72 / 141.85 |
| Scalar in place of revised vectors | 200.514 / 199.348 | 326.84 / 328.75 | 1,198.52 / 1,198.71 | 137.09 / 135.45 |
| Original random source | 198.369 / 199.168 | 330.37 / 329.05 | 1,174.85 / 1,184.82 | 151.65 / 153.42 |
| All three off | 202.609 / 205.025 | 323.46 / 319.65 | 1,205.33 / 1,224.87 | 161.45 / 161.13 |

Compared with full column copies, paging gave **0.87% and 1.17%** more
chunks/s. The revised vectors added 0.98% and 1.01% relative to scalar.
The first-draw change cost 0.10% in round one and gained 0.92% in round
two, while saving 15.93 and 11.57 GB of worker allocation. The three
together gained **2.04% and 3.89%** over the same build with all three
disabled. I kept all three. The individual timing effects are small
relative to the variation between runs.

The whole-worker difference from the column change alone varied from 18.50
to 4.03 GB. I therefore repeated the two configurations with counters
directly around the clone calls.

| Sky index, 65,536 chunks | Index copies | Page copies | GB inside index and page clones | GB inside all light map clones | Worker GB |
|---|---:|---:|---:|---:|---:|
| Full table | 39,202 | 0 | 9.958 | 14.232 | 144.69 |
| Shared pages | 39,958 | 154,102 | 0.191 | 4.475 | 136.38 |

The original index clones averaged 248 KiB each. The new index cost
19.82 MB in root copies and 171.50 MB in page copies, **98.08% fewer
bytes** in total. The count of copies rose. The amount copied per write
fell far enough to save 9.766 GB inside these calls. The whole-worker
difference in this diagnostic was 8.309 GB. Other allocations varied in
the opposite direction. This is one instrumented comparison, separate from
the timing trials above.

A test of 1,500 random operations on an empty index and another 1,500 on
a prefilled one kept up to eight snapshots live. It mixed writes, removals,
changes to the lowest section, copies and reads against independent maps.
The prefilled constructor exercises the native map fallback. The
`columns_overworld` and `columns_the_nether` checks each compared
1,024 chunks across 5.9, 5.10, the verifier and the counters. All measured
fields matched. The Nether has only block light. An early check expected
sky light copies there too. After correcting that assumption I checked the
existing result and inspected the saved chunks. The lost process samples
for that one diagnostic remain blank.

### Method

Use #90's JVM and Minecraft setup. For a current build, these commands measure the
lighting controls with per-thread allocation counters, and compare the four terrain
shortcuts with pressure fixed. The repeated runs alternate the direction of the
listed order. Use fresh tags for each new experiment.

```bash
run=findings/run_orion510.py
v=orion5.10
early=-Dorion.c1gc.pressure=0
late=-Dorion.c1gc.pressure=0.3
copy=-Dorion.terrain.layers=false
python3 "$run" --tag maps --mode light --tile 16 --rounds 2 --device vda \
  --arms "stock=orion5.9;stream=orion5.9 $early;copy=$v $copy $late;copyEarly=$v $copy $early;pagesLate=$v $late;pages=$v $early"

noShape='-Dorion.terrain.structure=false -Dorion.terrain.cell=false'
noRuns='-Dorion.terrain.rock=false -Dorion.terrain.sky=false'
python3 "$run" --tag retained --mode ab --tile 16 --rounds 2 --device vda \
  --arms "core=$v $noShape $noRuns;noAir=$v -Dorion.terrain.sky=false;noCell=$v -Dorion.terrain.cell=false;all=$v;noRock=$v -Dorion.terrain.rock=false;noStructure=$v -Dorion.terrain.structure=false"
```

The [timing table](findings/orion510_runs.csv) includes the build, explicit flags and
actual pressure for each run. For example, `-Dorion.terrain.volume=false` selects
Minecraft's volume noise implementation on 5.10. The other retained controls include
`material`, `aquifer`, `grid`, `pool`, `layers` and `climate` under the same prefix.
Only the development builds contained the rejected experiments. Running with a retired
flag on the release does not restore that experiment. The diagnostic counter tests
run separately from the uninstrumented comparisons.

Here is the last lighting experiment. The `crown` build predates the
launch change in #99. Set the header layout explicitly when repeating it.
The separate `crownMeter` pair brackets allocation by the maps' clone
methods. It counts copies of the small root maps as well as page copies.

```bash
v="orion5.10 -XX:-UseCompactObjectHeaders"
tops=-Dorion.terrain.tops=false
gradient=-Dorion.terrain.gradient=false
vector=-Dorion.terrain.vector=false
both="core=$v $tops;pages=$v"
python3 findings/run_orion510.py --mode ab --tag crown --tile 16 --rounds 2 --device vda \
  --arms "$both;scalar=$v $vector;random=$v $gradient;previous=$v $tops $gradient $vector"
python3 findings/run_orion510.py --mode light --tag crownMeter --tile 16 --device vda --arms "$both"
```

---

## 92. Orion 5.10 against 5.9 on Minecraft 26.3

**5.10 finished all eight 65,536-chunk pairs faster.** In the direct
comparison it took 26.52% less time and delivered 36.09% more chunks per
second, using median paired changes. Worker allocation fell 80.02%.
At 6,400 chunks the median rate gain was 21.98%. The same seed and JVM
settings produced different gains at different sizes. Only the larger
test crossed 5.9's reclamation threshold.

### What the downloadable JAR did

I ran both 65,536-chunk presets twice from the packaged launcher, 5.9 then
5.10, then in reverse order. Each invocation used a fresh work directory and
a local copy of the server bundle. Both presets used Minecraft 26.3, seed 69,
16 GiB pretouched with ParallelGC, seven workers and 32 requests in flight.
I checked the effective VM flags and the scheduler, seed, admission window,
C1GC counters and completed chunk count in the result file.

| Order | Preset | Generation + drain, s | eMSPC | Chunks/s | Whole command, s |
|---:|---|---:|---:|---:|---:|
| 1 | orion59-65k | 278.545 | 4.25026 | 235.28 | 294.083 |
| 2 | orion510-65k | 196.958 | 3.00534 | 332.74 | 211.421 |
| 3 | orion510-65k | 202.536 | 3.09045 | 323.58 | 216.635 |
| 4 | orion59-65k | 275.990 | 4.21127 | 237.46 | 289.777 |

The paired gains were **41.42% and 36.27% more throughput**. The generation
timer fell by 81.587 and 73.454 seconds. The whole command includes JVM startup,
server setup and shutdown. It fell by 82.662 and 73.142 seconds. The four runs
each persisted 62,464 chunks and drained all outstanding writes. Neither preset
requests a final world export. See #95 for the cost of keeping the world.

```bash
java -jar worldgend-orion-5.10.jar --preset orion59-65k --format json --no-progress --jvm-arg=-XX:+PrintFlagsFinal
java -jar worldgend-orion-5.10.jar --preset orion510-65k --format json --no-progress --jvm-arg=-XX:+PrintFlagsFinal
```

The SHA-256 of the tested launcher is
`6c3252a2d7d22ca4c1b44a032586a6798826d39c0025e6b15c5b7393621750fb`.
A clean source rebuild reproduced all 2,100 packaged classes byte for byte.
The launcher also completed a 256-chunk smoke test and exported a separate
1,024-chunk world with compact headers explicitly off. The unmodified server
read that export. The direct timings below use a separate entry point and
fresh processes. The `preset_` and `launcher_` rows stay out of their summaries.

### Direct launch, 6,400 chunks

At this size the worker JVM kept all targets in memory. C1GC never armed on
either scheduler. This separates the compute savings from the timing of eviction.

| Tile | Pair | 5.9 s | 5.9 eMSPC | 5.9 CPS | 5.10 s | 5.10 eMSPC | 5.10 CPS | Time saved | Rate gain |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 5 | 1 | 31.835 | 4.97422 | 201.04 | 26.177 | 4.09016 | 244.49 | +17.77% | +21.61% |
| 5 | 2 | 31.113 | 4.86141 | 205.70 | 26.195 | 4.09297 | 244.32 | +15.81% | +18.77% |
| 5 | 3 | 31.666 | 4.94781 | 202.11 | 25.488 | 3.98250 | 251.10 | +19.51% | +24.24% |
| 5 | 4 | 31.599 | 4.93734 | 202.54 | 26.091 | 4.07672 | 245.30 | +17.43% | +21.11% |
| 5 | 5 | 31.838 | 4.97469 | 201.02 | 26.098 | 4.07781 | 245.23 | +18.03% | +21.99% |
| 5 | 6 | 30.494 | 4.76469 | 209.88 | 25.002 | 3.90656 | 255.98 | +18.01% | +21.97% |
| 5 | 7 | 31.851 | 4.97672 | 200.94 | 25.013 | 3.90828 | 255.87 | +21.47% | +27.34% |
| 5 | 8 | 32.877 | 5.13703 | 194.66 | 26.048 | 4.07000 | 245.70 | +20.77% | +26.22% |

All eight pairs favored 5.10. The median paired reduction in elapsed time
was **18.02%**, with **21.98% higher throughput**. The gain was 23.12% with
5.9 first and 21.54% with 5.10 first. The median reduction in sampled worker
CPU time was 23.22%. Worker allocation fell 63.63% and total JVM allocation
fell 60.02%. No measured worker retired in this set.

Median request latency fell by 25.41% across pairs. The change at p99 ranged
from 2.07% slower to 18.88% faster. The small median p99 reduction of 5.70%
is within the historical noise band on this host. Even with higher throughput,
the longest request could still exceed three seconds.

A shell error generated local CPU activity for several seconds near the end
of the 5.9 run in pair 3. I kept the run in the table. Removing pairs 3 and
4 together to preserve the order balance leaves the same medians of 18.02%
and 21.98% in the six remaining pairs.

I later repeated one pair in each order as a sensitivity check. Replacing
pairs 3 and 4 with the two fresh pairs changes the medians to 17.89% less
time and 21.79% more throughput. I left the original series intact.

| Tile | Repeat | 5.9 s | 5.9 eMSPC | 5.9 CPS | 5.10 s | 5.10 eMSPC | 5.10 CPS | Time saved | Rate gain |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 5 | 1 | 28.383 | 4.43484 | 225.49 | 24.194 | 3.78031 | 264.53 | +14.76% | +17.31% |
| 5 | 2 | 30.172 | 4.71438 | 212.12 | 24.859 | 3.88422 | 257.45 | +17.61% | +21.37% |

### Direct launch, 65,536 chunks

| Tile | Pair | 5.9 s | 5.9 eMSPC | 5.9 CPS | 5.10 s | 5.10 eMSPC | 5.10 CPS | Time saved | Rate gain |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 16 | 1 | 279.884 | 4.27069 | 234.15 | 205.947 | 3.14250 | 318.22 | +26.42% | +35.90% |
| 16 | 2 | 278.995 | 4.25713 | 234.90 | 204.737 | 3.12404 | 320.10 | +26.62% | +36.27% |
| 16 | 3 | 281.742 | 4.29904 | 232.61 | 206.246 | 3.14706 | 317.76 | +26.80% | +36.60% |
| 16 | 4 | 281.189 | 4.29060 | 233.07 | 207.063 | 3.15953 | 316.50 | +26.36% | +35.80% |
| 16 | 5 | 273.404 | 4.17181 | 239.70 | 204.512 | 3.12061 | 320.45 | +25.20% | +33.69% |
| 16 | 6 | 283.173 | 4.32088 | 231.43 | 204.274 | 3.11697 | 320.82 | +27.86% | +38.62% |
| 16 | 7 | 283.321 | 4.32314 | 231.31 | 207.669 | 3.16878 | 315.58 | +26.70% | +36.43% |
| 16 | 8 | 283.708 | 4.32904 | 231.00 | 210.429 | 3.21089 | 311.44 | +25.83% | +34.82% |

The direct launch sustained **311.44–320.82 chunks/s** (3.117–3.211 eMSPC)
in eight fresh 5.10 JVMs. This is a lower range than the two earlier launcher
results. The median paired gain was **36.09%** across all eight, 36.17% with
5.9 first and 36.03% in reverse order. The cumulative time saving across
524,288 targets per scheduler was 594.539 seconds. Both engines had 32 requests
in flight and persisted exactly 62,464 chunks per run during generation.

| Per run, including warmup | 5.9 range | 5.10 range | Median paired reduction |
|---|---:|---:|---:|
| Elapsed s | 273.404–283.708 | 204.274–210.429 | 26.52% |
| Generation worker CPU s, Linux samples | 1,690.88–1,756.66 | 1,221.84–1,262.31 | 28.87% |
| Generation worker CPU s, Java counters | 1,691.00–1,756.72 | 1,221.88–1,262.48 | 28.86% |
| Generation worker allocation, GB | 629.27–644.62 | 125.16–133.29 | 80.02% |
| JVM allocation, GB | 779.46–795.26 | 235.39–243.59 | 69.70% |
| Young collections in the timing window | 152–154 | 49–50 | 67.11% |
| Total GC pause s in the window | 4.702–4.933 | 3.049–3.130 | 35.85% |
| p50 request latency, ms | 117.99–122.63 | 86.94–90.65 | 27.21% |
| p99 request latency, ms | 267.92–291.81 | 245.21–265.13 | 8.86% |
| Longest request, ms | 2,060.55–3,181.37 | 1,817.14–3,280.36 | −8.56% |
| Slowest progress interval after the first, s | 4.161–5.244 | 2.493–2.909 | 39.42% |

No measured worker retired. The two worker CPU estimates agree closely, and
the reduction in worker CPU time is hundreds of seconds per JVM. GC pauses
fell by less than two seconds per run. The pause reduction alone cannot
explain 69–79 seconds saved. Using decimal bytes, workers allocated 9.60–9.84 MB
per chunk on 5.9 and 1.91–2.03 MB per chunk on 5.10. These are cumulative
allocation rates. The live heap measurements in #99 answer a different question.

Both versions had one full GC inside each timed interval. In the
[GC log table](findings/orion510_gc.csv), all eight 5.9 events were code
cache threshold collections at 31–37 seconds. The eight 5.10 events were
metadata threshold collections at 14–17 seconds. Occupancy immediately after
those events samples different points in the run, so it would be a poor
measure of the change in live heap at a fixed generation count.

The slowest 655-completion interval on 5.9 began at 28,820 or 29,475
completions in seven runs. C1GC armed between 29,056 and 29,312.
5.10 started immediately. The peak backlog fell from 25,344–25,600 to 256,
and submissions that had to wait for a write permit fell from 23,794–25,037
to 97–150. Both still reached the 512-write cap. Final drains took
0.506–0.580 seconds on 5.9 and 0.528–0.607 on 5.10. The main change was
how the work was spread across the run.

The p99 request improved in all eight pairs. The maximum got worse in seven.
Both median changes sit close to the historical 9% noise band. The results
support shorter typical waits and faster bulk generation. They leave the
worst individual wait unresolved.

### Direct launch, 262,144 chunks

The 512 × 512 square has four times as many targets as the previous test.
I kept the heap, seed and worker count fixed. The two 5.10 runs were
consecutive, with 5.9 at opposite ends of the series.

| Tile | Pair | 5.9 s | 5.9 eMSPC | 5.9 CPS | 5.10 s | 5.10 eMSPC | 5.10 CPS | Time saved | Rate gain |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 32 | 1 | 1,076.775 | 4.10757 | 243.45 | 772.125 | 2.94542 | 339.51 | +28.29% | +39.46% |
| 32 | 2 | 1,052.933 | 4.01662 | 248.97 | 770.066 | 2.93757 | 340.42 | +26.86% | +36.73% |

![Paired generation rates and eMSPC at all four sizes, including the million-chunk runs in #96](findings/orion510_release.png)

Across the two pairs **5.10 saved 587.517 seconds**. It used 29.37–30.72%
less worker CPU and allocated 81.88–82.01% fewer worker bytes. All four
JVMs persisted 256,000 chunks with no writes outstanding, a 512-write
limit and no worker retirements. 5.9 reached a backlog of 19,456–19,968
chunks when reclamation began. 5.10 peaked at 512. The slowest interval
of 2,621 completions after the first began at completion 26,210 for both
5.9 runs and 110,082 for both 5.10 runs. On 5.9 this interval contains
the C1GC trigger. On 5.10 it contains the first allocation failure that
triggered a full collection.

| Pair | Orion | Worker CPU s | Worker GB | Young / full GC | Pause s | Slowest interval after first, s | p50 ms | p99 ms | Maximum ms |
|---:|---|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 | 5.9 | 6,811.20 | 2,841.44 | 654 / 4 | 23.632 | 18.892 | 118.27 | 290.96 | 3,162.79 |
| 1 | 5.10 | 4,718.55 | 511.06 | 214 / 3 | 15.042 | 8.731 | 81.87 | 237.93 | 3,566.92 |
| 2 | 5.10 | 4,724.51 | 515.90 | 214 / 3 | 14.601 | 9.438 | 81.81 | 239.86 | 3,534.41 |
| 2 | 5.9 | 6,688.67 | 2,847.77 | 653 / 4 | 22.874 | 17.029 | 116.16 | 277.21 | 3,091.32 |

The longest single request grew 12.78% and 14.33% even as p99 fell
18.23% and 13.47%. A long request can overlap many shorter requests.
Per-request latency, the time to finish a batch and eMSPC measure different
things.

![Throughput between progress markers and heap after full collections](findings/orion510_sustained.png)

On 5.10 the first 65,525 targets ran at 315.25 and 318.41 chunks/s.
The last 65,525 before the partial interval ran at 356.11 and 363.10.
The `totalMs` comparison above includes the first interval, the remaining
44 completions and the final drain. The chart leaves out the partial
interval and drain.

**The allocation saving did not stop the live heap from growing.**
After full collections for allocation failure, 5.10 went from 2,555 to
3,150 MiB in one JVM and 2,538 to 3,110 MiB in the other. Placing each
collection at the next progress marker gives about 7.04 and 6.98 KiB of
growth per additional target. The same estimate on 5.9 is 7.25 and
6.95 KiB. These estimates use just two or three collections each. They
describe the whole heap at different points in generation. They cannot
identify which objects survived or predict where occupancy will level off.
The million-chunk test in #96 follows this further.

### Two more profiles of each release path

I recorded four additional 65,536-chunk runs with JFR and four
6,400-chunk runs with OrionTrace. These runs are separate from the
timing pairs. The JFR runs took 281.176 and 278.411 seconds on 5.9,
203.146 and 202.008 on 5.10. The [profile table](findings/orion510_profile.csv)
contains 112,671 and 112,662 classified worker CPU samples on 5.9
and 78,931 and 78,088 on 5.10 under the `finalFlight` labels.

Each entry below is the group's sample share multiplied by the independent
Linux worker CPU measurement for that run. The [reader](findings/Orion510Profile.java)
assigns stacks to the first matching frame, starting at the sampled method.
An aquifer that calls a noise kernel therefore contributes time to noise
while the kernel is running. These are estimates of worker seconds, and
the categories can shift when a method is inlined or a call disappears.

| Worker CPU s | Pair 1, 5.9 | Pair 1, 5.10 | Pair 2, 5.9 | Pair 2, 5.10 |
|---|---:|---:|---:|---:|
| All workers measured | 1,733.25 | 1,226.78 | 1,732.37 | 1,217.49 |
| Terrain and block access | 301.0 | 246.8 | 295.6 | 210.7 |
| Material rules | 286.4 | 188.2 | 242.0 | 185.2 |
| Noise | 266.9 | 161.8 | 263.8 | 160.9 |
| Density | 214.5 | 158.5 | 273.9 | 152.7 |
| Features | 196.4 | 159.5 | 192.6 | 197.2 |
| Aquifer | 136.8 | 56.6 | 134.3 | 59.1 |
| Light | 119.0 | 81.9 | 120.2 | 82.1 |
| Biome | 90.7 | 59.2 | 92.4 | 57.8 |
| Other | 121.4 | 114.3 | 117.8 | 111.9 |

Noise, aquifers and biome work showed similar reductions in both pairs.
`GradientNoise.permute` fell from 15.2% and 14.8% of worker samples
to 3.9% and 4.0%. Some of that work moved to `VolumeNoise.column`,
which reached 7.4% and 7.3%. Comparing the whole noise category gives a
better estimate of the gain than looking only at the old hot method.

The workers used about 507 and 515 fewer CPU seconds overall. Lighting
saved only 37–38 of those seconds even though it accounted for most of
the saved bytes. JFR attributed 307.23 and 300.04 GB of weighted worker
allocations to lighting on 5.9 and 10.91 and 10.93 GB on 5.10. The
corresponding density figures were 118.12 and 121.58 GB versus 4.20 and
3.98 GB. JFR weights and stack grouping are approximate. The site
counters below measure the copy paths directly in separate runs.

The [trace rows](findings/orion510_trace.csv) show the elapsed work
behind futures. The tail is the time from returning the future to its
completion. The area wait precedes scheduling. The body is the synchronous
part of the step. Each entry sums overlapping spans in seconds across all
the recorded steps of that type, including dependencies.

| Step and phase | Steps per trace | Pair 1, 5.9 | Pair 1, 5.10 | Pair 2, 5.9 | Pair 2, 5.10 |
|---|---:|---:|---:|---:|---:|
| BIOMES tail | 7,347 | 11.77 | 7.68 | 12.48 | 6.50 |
| TERRAIN tail | 7,031 | 157.43 | 135.06 | 156.03 | 113.33 |
| FEATURES area wait | 6,715 | 67.12 | 60.67 | 67.63 | 69.99 |
| FEATURES body | 6,715 | 41.78 | 41.63 | 41.91 | 44.50 |
| INITIALIZE_LIGHT tail | 6,715 | 73.13 | 70.10 | 69.16 | 85.55 |
| LIGHT tail | 6,399 | 81.59 | 83.81 | 81.16 | 105.52 |

Both traces showed shorter TERRAIN and BIOMES tails. LIGHT had a longer
tail in both, even though its estimated worker CPU dropped in the larger
profile. Waiting for neighboring work can lengthen a future without
adding CPU to its own step. These runs do not isolate which dependency
caused the wait.

### How much comes from starting C1GC earlier?

I repeated the four-way test from #91 on the release build, this time with
compact headers **on throughout**. The 0.3 setting waits for old-generation
pressure. The 0 setting starts reclamation immediately. Both rounds used
65,536 targets. The second round reversed the first.

| Round | Orion | Pressure | Trigger at completion | Seconds | Chunks/s | Worker GB | JVM GB |
|---:|---|---:|---:|---:|---:|---:|---:|
| 1 | 5.9 | 0.3 | 30,336 | 283.570 | 231.11 | 643.99 | 788.16 |
| 1 | 5.9 | 0 | 0 | 268.383 | 244.19 | 461.13 | 571.29 |
| 1 | 5.10 | 0.3 | 34,176 | 208.872 | 313.76 | 127.83 | 271.49 |
| 1 | 5.10 | 0 | 0 | 206.059 | 318.04 | 126.50 | 236.78 |
| 2 | 5.10 | 0 | 0 | 200.216 | 327.33 | 127.19 | 237.56 |
| 2 | 5.10 | 0.3 | 34,304 | 208.048 | 315.00 | 128.53 | 272.73 |
| 2 | 5.9 | 0 | 0 | 276.202 | 237.28 | 463.58 | 574.94 |
| 2 | 5.9 | 0.3 | 30,656 | 273.179 | 239.90 | 645.18 | 789.31 |

**At the same trigger, moving to 5.10 saved 23.22–27.51% of elapsed time.**
Starting earlier on 5.10 saved another 1.35% and 3.76% in these pairs,
too small to separate from normal run variation. Starting earlier on 5.9
saved 5.36% once and cost 1.11% once. The pressure change on 5.9 removed
181–183 GB of worker allocation. On 5.10 the corresponding reduction was
only 1.33–1.34 GB. JVM allocation still fell by roughly 35 GB on 5.10.

Using the independent-ratios calculation from #91 predicts 197.686 and
210.350 seconds for the combined settings. The actual times were 4.24%
above and 4.82% below those predictions. The two changes work well together
in elapsed time. Their allocation benefits overlap substantially.

### Which allocations disappeared from the release?

The eight `finalAllocation` runs turn on the [light copy counters](findings/orion510_light.csv).
They count the bytes allocated by the snapshot copies, including the root
tables and the changed pages. They leave the original light data in place.
Column headers give decimal GB over 65,536 targets. All workers stayed alive
through measurement. The same two rounds crossed the engine with the header
setting to check whether the attribution depends on object layout.

| Round | Orion | Compact | Sky map | Block map | Sky column map | Light pages | Column pages | All copies | All worker GB |
|---:|---|---|---:|---:|---:|---:|---:|---:|---:|
| 1 | 5.9 | Off | 202.89 | 197.03 | 15.76 | 0 | 0 | 415.68 | 642.28 |
| 1 | 5.9 | On | 211.55 | 205.61 | 15.71 | 0 | 0 | 432.87 | 643.33 |
| 1 | 5.10 | Off | 0.02 | 0.02 | 0.02 | 4.24 | 0.17 | 4.47 | 137.22 |
| 1 | 5.10 | On | 0.02 | 0.02 | 0.02 | 4.24 | 0.17 | 4.47 | 126.06 |
| 2 | 5.10 | On | 0.02 | 0.02 | 0.02 | 4.24 | 0.17 | 4.47 | 126.66 |
| 2 | 5.10 | Off | 0.02 | 0.02 | 0.02 | 4.24 | 0.17 | 4.47 | 135.61 |
| 2 | 5.9 | On | 211.50 | 205.89 | 15.72 | 0 | 0 | 433.12 | 643.34 |
| 2 | 5.9 | Off | 203.38 | 197.50 | 15.79 | 0 | 0 | 416.67 | 644.23 |

With the shipping settings, the copy sites alone fell by 411.21 and
412.20 GB. Total worker allocation fell by 516.22 and 517.58 GB. That
puts **79.66% and 79.64% of the saved worker bytes in lighting snapshots**.
Holding headers off puts the share at 81.42% and 81.04%. Holding them on
puts it at 82.82% and 82.96%. The remaining savings include the volume,
material and biome changes in #91. The trial isolates the allocation sites.
C1GC also changes how large the maps are, so the entire difference cannot
be credited to the page layout alone.

### Comparison against the original 5.9 checkout

Selecting `orion5.9` in the new build gives both schedulers the poller fix
from #94. To measure an upgrade from the previous checkout I also built
commit `82e95fa530a2a8f06780d425ce0db5b5cb2c0775`. I checked all 41
files under `src/main`, `run_direct.py` and `build.gradle.kts` against that
commit and ran its tests. Each arm used its own runner, classes and agent.
I alternated order within each size. Worker CPU comes from Linux because
the previous checkout lacks the new allocation and CPU counters.

| Tile | Pair | 5.9 s | 5.9 eMSPC | 5.9 CPS | 5.10 s | 5.10 eMSPC | 5.10 CPS | Time saved | Rate gain |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 5 | 1 | 30.113 | 4.70516 | 212.53 | 24.683 | 3.85672 | 259.29 | +18.03% | +22.00% |
| 5 | 2 | 30.627 | 4.78547 | 208.97 | 24.458 | 3.82156 | 261.67 | +20.14% | +25.22% |
| 5 | 3 | 29.275 | 4.57422 | 218.62 | 26.338 | 4.11531 | 242.99 | +10.03% | +11.15% |
| 5 | 4 | 30.624 | 4.78500 | 208.99 | 25.229 | 3.94203 | 253.68 | +17.62% | +21.38% |
| 16 | 1 | 277.893 | 4.24031 | 235.83 | 198.219 | 3.02458 | 330.62 | +28.67% | +40.19% |
| 16 | 2 | 279.351 | 4.26256 | 234.60 | 198.467 | 3.02837 | 330.21 | +28.95% | +40.75% |
| 16 | 3 | 275.339 | 4.20134 | 238.02 | 204.309 | 3.11751 | 320.77 | +25.80% | +34.77% |
| 16 | 4 | 279.976 | 4.27209 | 234.08 | 198.641 | 3.03102 | 329.92 | +29.05% | +40.95% |

Against this baseline **5.10 won all eight pairs**. At 6,400 chunks the
median paired changes were 21.69% higher throughput, 17.82% less elapsed
time and 24.31% less worker CPU. At 65,536 they were **40.47% higher
throughput**, 28.81% less elapsed time and 29.22% less worker CPU.

The clearest difference between the two baselines is the worst request.
In the four larger comparisons, the original 5.9 took 19.771–20.517 seconds
for its longest request. 5.10 took 2.227–2.984 seconds. The original
5.9 also spent 22.386–23.085 seconds on the slowest 655-completion
interval after startup. Each of those intervals includes the reclamation
trigger between 29,120 and 29,504 completions. This reproduces #90. The
shared fix explains why the 5.9 mode in the release no longer exhibits
that pause. Both versions still persisted 62,464 chunks per run.

The original checkout and the 5.9 mode in the new build ran in separate
series. Subtracting the two percentage gains would confound the shared
changes with changes in host performance over time.

### Method

Use #90's settings and the Minecraft 26.3 bundle. Both schedulers used the
same release build except in the revision test. Changes to the poller, completion barrier and
fortress counters therefore apply to both arms. The ordered FEATURES and lighting gates
were off for throughput. Each JVM started with an empty world and its own server cache.
The runner starts the generation timer after setup. It records every successful arm
separately, including C1GC's final drain.

```bash
run=findings/run_orion510.py
for tile in 5 16; do
  python3 "$run" --mode ab --tag final --build release --tile "$tile" --rounds 8 --device vda
done
python3 "$run" --mode ab --tag final --build release --tile 32 --rounds 2 --device vda
python3 "$run" --mode jfr --tag finalFlight --build release --tile 16 --rounds 2 --device vda
python3 "$run" --mode trace --tag finalTrace --build release --tile 5 --rounds 2 --device vda
python3 "$run" --mode ab --tag isolatePressure --build release --tile 16 --rounds 2 --device vda \
  --arms 'base=orion5.9 -XX:+UseCompactObjectHeaders;early=orion5.9 -Dorion.c1gc.pressure=0 -XX:+UseCompactObjectHeaders;late=orion5.10 -Dorion.c1gc.pressure=0.3 -XX:+UseCompactObjectHeaders;candidate=orion5.10 -XX:+UseCompactObjectHeaders'
python3 "$run" --mode light --tag finalAllocation --build release --tile 16 --rounds 2 --device vda --arms 'base=orion5.9 -XX:-UseCompactObjectHeaders;smallOld=orion5.9 -XX:+UseCompactObjectHeaders;largeNew=orion5.10 -XX:-UseCompactObjectHeaders;candidate=orion5.10 -XX:+UseCompactObjectHeaders'
python3 "$run" --mode ab --tag repeatSmall --build release --tile 5 --rounds 2 --device vda
mkdir -p build/prior
git archive 82e95fa src gradle gradlew gradle.properties build.gradle.kts settings.gradle.kts run_direct.py | tar -x -C build/prior
(cd build/prior && ./gradlew classes agentJar)
for tile in 5 16; do
  python3 "$run" --mode ab --tag revision --build revision --baseline-root build/prior \
    --tile "$tile" --rounds 4 --device vda
done
python3 findings/collect_orion510.py --output build/summary build/orion510
```

For the full sequence, the [suite driver](findings/run_orion510_suite.py) runs
one JVM at a time. It validates completed results against the workload, source
fingerprint and drain counters before resuming. The `core` stage includes the
`finalHeaders` control in #99. The `repeat` stage adds two independent small
comparisons. The `revision` stage needs a separate checkout of 82e95fa. Run
the command below with `--dry-run` to print the order without starting Java.

```bash
python3 findings/run_orion510_suite.py --output build/series --device vda \
  --baseline-root build/prior --stages core repeat revision product distance admission versions
```

For a fixed chunk count and elapsed times A and B, the time saving is
`100 × (A − B) / A` and the rate gain is `100 × (A − B) / B`. The runs reverse order
each round. I took the median of the paired percentage changes for each setting.
All eMSPC and chunks/s values correspond to individual runs. See [timings](findings/orion510_runs.csv),
[pairs](findings/orion510_pairs.csv), [relative changes by order](findings/orion510_effects.csv),
[GC pauses during generation](findings/orion510_gc.csv) and [progress](findings/orion510_progress.csv).
The order split helps check for drift over the experiment. Repeats on one VM give little
information about performance on a different CPU, collector or device.


The [source table](findings/orion510_sources.csv) lists the launch fingerprint
when recorded and the source tree preserved for each run. Seven early trials
lack an unambiguous snapshot. The release comparisons have both fingerprints.
The primary table excludes profiles, traces, explicit controls, exports, launcher
presets and the [incomplete runs](findings/orion510_incomplete.csv).

---

## 93. What throughput misses in saved worlds

**The first block and biome comparison passed.** Reopening those same 1,024 Overworld
chunks showed differences in the light of 61 chunks. Changing dimension also exposed
changes in the blocks themselves. Both also appeared on **repeats of
5.9 itself**. I kept the failed comparisons in [the correctness table](findings/orion510_checks.csv).
A nonzero difference counts chunks, even if only one block or light value changed.

| Test before fixes | Chunks | Live block differences | Saved block differences | Saved light differences |
|---|---:|---:|---:|---:|
| Overworld, 69, +100, first terrain snapshot vs 5.9 | 1,024 | 0 | 0 | 61 |
| Nether, 69, +200, first 5.10 vs 5.9 | 1,024 | 83 | 83 | 61 |
| Same Nether, 5.9 repeat vs first 5.9 | 1,024 | 52 | 52 | 50 |
| Overworld, -654321, -117, 5.9 repeat vs first 5.9 | 256 | 0 | 0 | 2 |
| Same Overworld, larger region, 5.10 vs 5.9 | 1,024 | 0 | 0 | 54 |
| End, 69, -122, 5.10 vs 5.9 | 1,024 | 0 | 0 | 11 |

All six rows matched on live biomes, saved biomes and heightmaps.

### Nether fortress piece counts

The Nether differences included nether bricks. The previous agent redirected a subset of
`PieceWeight.placeCount` accesses. `StartPiece` reset the counters and `NetherBridgePiece`
incremented them on objects shared between starts. Isolating the two lists alone would still
share the weights inside each list.

The agent now gives each start its own copies of both arrays and their mutable entries.
For a control I used serial starts and left the server's fortress weights unmodified in a
separate build. Two repaired parallel 5.9 runs, a verified 5.10 run and a repaired serial
5.9 run all matched that control across all 1,024 chunks in all six columns. See
`vanillaStarts_t2_r1_serial` and `repair_t2_r1_*`. This control tests the fortress change.
It still uses Orion for the rest of generation.

The saved data explains how this affected chunks outside a fortress's origin. In the
original Nether pair, **all 44 structure starts inside the square matched**. Nine
chunks had different references to nearby structures. Two references pointed to a
fortress at chunk (177, 184) and seven to one at (192, 217). The square covers 184
through 215 on both axes. Both starts lie outside it. A comparison confined to the
starts inside the original square would have missed the difference.

For this check I compared starts with compound keys sorted and list order preserved,
including the order of children. Minecraft writes references from a set, so I sorted
the packed positions within each structure type before hashing. `saved_starts_diffs`
and `saved_references_diffs` in the [check table](findings/orion510_checks.csv) count
affected target chunks.

I expanded the same square to 48 × 48 chunks (176–223). The six `perimeter_t3` runs
each included 120 start records, 1,407 references and all four nearby fortress
origins. All six matched the serial control, including the two attempts to
reproduce the race with unmodified weights and parallel starts. The original
failure was intermittent.

I then generated those four origins with the unmodified server, once from a
fresh world and once by continuing the smaller Orion world. None of the four
chunks already existed in the smaller save. All **645 pieces** matched on type,
bounding box, orientation, depth and order. The piece counts were 154 at
(177, 184), 174 at (180, 209), 170 at (192, 181) and 147 at (192, 217).
In the first two sets of checks, all four complete start records differed from
those in the larger Orion square.
The differences were confined to the `Chest` and `Mob` placement flags on
fortress pieces. The two generation requests cover different sets of pieces
with the placement step. The [frontier table](findings/orion510_frontier.csv)
keeps the complete comparison separate from the geometry check.

In the release check the larger square covered one more ring of feature writers.
Child 44 of the fortress at (177, 184) now recorded its spawner as placed. This
start matched both fresh and resumed vanilla in full. The other three still
differed only in placement flags. All 645 pieces again agreed on geometry and
order. In each build the comparison uses its own larger square as the reference.

### Sky light can diverge even with identical blocks

The Overworld's 54 differing chunks contained 2,361 differing four-bit sky light values.
FEATURES can write a block one chunk away. Initializing a neighbor's light sources before
that write finishes can leave stale sky light even when both runs finish with identical
blocks. Ordering the feature steps against one another left this second dependency open.

In deterministic mode, INITIALIZE_LIGHT now also waits for FEATURES in the surrounding
one-chunk ring covered by the ordering policy. The ordinary throughput path has no such
gate. `-Dorion.orderLight=false` is the control. The `light`, `lightEnd` and `extend`
checks repeated the affected regions and matched across all six comparisons, including
the 1,024-chunk negative-coordinate case. The result's `lightGated` counts actual waits.
These fixes also apply to 5.9 in this checkout. Use the earlier rows for the pre-fix behavior.

To test the cause directly, I turned off only the new dependency on the same
Overworld square at +100 (`order`). With both gates enabled, 5.9 waited 402
times and 5.10 waited 405 times. All 1,024 chunks matched. Without the light
gate, 67 chunks on 5.9 and 61 on 5.10 had different light relative to the
fully ordered 5.9 control. Every other measured field still matched.

### The last block of the square

In a later set of 28 saved worlds (`preview_`), 38,912 target chunks round-tripped.
All 492 expected POI records were present. Just one comparison failed, on a 16 × 16
Overworld square centered at chunk (-298, -298) with seed 69 and `closure` ordering.
Two otherwise equal versions of chunk (-291, -304) disagreed in one half-byte of
`SkyLight`. At block (-4641, 60, -4852), the first 5.9 save recorded 4 and 5.10
recorded 3. Repeating the test with and without compact headers, light table sharing
and verification produced values of **3, 4 and 5**. The first pair and the next 14
runs all agreed on the blocks. Both schedulers varied.

The block is air, surrounded on five sides by solid blocks. The only opening points
east across the target boundary. Minecraft's LIGHT step depends on INITIALIZE_LIGHT
one chunk out. Initializing those neighbors leaves their own light propagation
unscheduled. The order of work inside the square can then affect how much light
finds its way back across the border.

I doubled the side length to 32, keeping the center, seed and `closure` order fixed.
Both larger worlds had **14 immediately east of the block and 13 inside**. Relative
to that interior, all 16 small saves had light differences in **41 of the 60 edge
chunks**. No other target chunk differed. Agreement between two small runs alone
would have missed almost all of this.

![The 41 changed chunks form a border. Sky light at the opening went from 3–5 to 13 with the outer ring.](findings/orion510_edge_light.png)

For ordered generation only, each target edge now waits for the adjoining exterior
chunks to reach LIGHT. The outside chunks never wait back on the target's LIGHT.
Adjacent requests share one future. A square of side N needs 4N + 4 exterior
requests, including the four corners. They stop at LIGHT. The requested FULL count
stays at N². `region` consequently orders FEATURES two chunks out. `closure` still
follows all lower-color dependencies. Neither gate runs in the default speed tests.

All four `edge` repeats, two per scheduler, matched the interior across all 256
coordinates in every saved field, including light. An independent NBT read found
13 and 14 at the two positions in each run. Four `rim` tests using `region` also
matched. Turning off only the new wait in the same binary (`unlit`) restored all 41
differences in all four runs. The two 5.9 runs now gave 4 and 5 at the opening,
and the two 5.10 runs gave 4 and 3. All 24 small controls without the ring differed
in [the same 41 positions](findings/orion510_edge_positions.csv). For the
[boundary comparison](findings/orion510_edge_light.csv) the reference is the larger
5.9 world. In the main [check table](findings/orion510_checks.csv) the reference is
the named arm in each experiment. A blank east value means the probe found no
stored sky light sample there.

### Check the contents of the save independently

I reopened the first **71 saved worlds** with the same decoder, covering 60,416 target
chunk observations including repeated coordinates. Each of those worlds reproduced its own
live blocks and biomes exactly. Comparisons **between** runs still showed four block-state
differences and twelve light differences at the world level, all in the pre-fix checks.
Those counts include the smaller regions and repeats in the CSV.

The server accepts either a compact block ID or a state with properties. I used its
`BlockState.CODEC` and the section palette's packed indices, then hashed each decoded
position in the same Y/Z/X order used in memory. Biomes have their own 64 samples per
section. Neither palette entry counts nor an unordered histogram would catch a swap of two
different states. The serialized state, biome, heightmap and lighting comparisons are
separate from this round trip.

For points of interest (POIs), comparing two saves would miss identical omissions. I
also asked `PoiTypes.forState` for the type associated with each decoded block, then
checked the records in the separate POI region files by absolute position and type.
All **624 expected records** were present. For example, each of the five `mixed` arms
contained 24 records in 15 target chunks. They comprised 18 fisherman sites, three homes,
two leatherworker sites and one cartographer site.

| 1,024 chunks at seed 69, +100 | Persisted by C1GC | Peak pending writes | Write throttles | Final save ms | POI sync ms |
|---|---:|---:|---:|---:|---:|
| 5.9 | 640 | 510 | 0 | 513 | 3 |
| 5.10 | 640 | 489 | 0 | 512 | 3 |
| 5.10 with reference checks | 640 | 365 | 0 | 519 | 4 |
| 5.10, pressure 1 | 0 | 0 | 0 | 1,984 | 3 |
| 5.10, one write permit | 640 | 1 | 637 | 447 | 2 |

All five agreed on live and saved data. The `noEvict` arm shows why timing just the final
save would be misleading. The other arms had already persisted 640 of the 1,024 targets
before the save timer began. The separate `mixNether` and `mixEnd` pairs also matched.

Minecraft saves POIs through a separate storage worker. In each of the five runs above
the verification probe saw 20 submitted POI writes across the world, with none still
pending when the chunk save returned. One write can hold several sites and the server
also prepares spawn. This sample does not demonstrate that a write was lost. The engine
now waits for `synchronize(true)` on that storage in all three levels before exiting a
saved run. The probe confirms completion. The barrier is inside the save timer and
outside the generation timer.

### Check the computations too

For `noise_t2_r1_verify`, the patched JVM evaluated both noise paths and compared
193,555,504 float results by raw bits. It also checked 29,878,677 material choices,
13,225,807 aquifer queries, 2,738,409 climate selections and 7,253,174 light map
entries against Minecraft. All matched. These counters include server startup, spawn
preparation and work beyond the requested square. The other arm runs the actual fast
paths with the reference checks disabled.

### The release checks

The release passed **30 ordered saves and 30 reloads**, covering 39,424 target
chunk observations and 120 chunks explicitly loaded on unmodified servers. Of
these, 38,912 observations and 112 reload targets used Minecraft 26.3. The two
`legacyRelease` saves used 26.1.1. Counts include repeated positions. All 532
expected POI records matched. C1GC persisted 26,880 chunks before final save.
No POI writes were pending after the save barrier.

| Check | Dimension | Seed | Shift | Chunks per run | JVMs | POI records | Start records | Differences |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| positive | Overworld | 69 | 100 | 1,024 | 5 | 120 | 50 | 0 |
| negative | Overworld | -654321 | -117 | 1,024 | 3 | 0 | 24 | 0 |
| fortress | Nether | 69 | 200 | 1,024 | 3 | 0 | 132 | 0 |
| outskirts | Nether | 69 | 200 | 2,304 | 2 | 0 | 240 | 0 |
| islands | End | 69 | -122 | 1,024 | 3 | 0 | 6 | 0 |
| far | Overworld | 123456789123456789 | 1600000 | 1,024 | 3 | 108 | 36 | 0 |
| distant | Overworld | -509243 | -1650000 | 1,024 | 3 | 36 | 15 | 0 |
| closure | Overworld | 69 | -298 | 256 | 2 | 40 | 6 | 0 |
| perimeter | Overworld | 69 | -298 | 256 | 2 | 40 | 6 | 0 |
| legacyRelease | Overworld | 69 | 100 | 256 | 2 | 0 | 12 | 0 |
| wider | Overworld | 69 | 260 | 6,400 | 2 | 188 | 92 | 0 |

Each row compares the selected arms with 5.9 **in the same checkout and ordering
mode**. It also compares each save with its own live blocks and biomes. Record
counts sum over all JVMs on the row. The five-arm check includes scalar execution
and a run with no C1GC eviction. Both matched the version using vector batches
and 640 evictions. The two 6,400-chunk runs each streamed 5,440 chunks during
generation. The small closure and perimeter checks both reproduced the larger
square's interior at the opening described above.

Across seven release verification JVMs, the code checked 1,145,304,050 noise
values, 4,485,582,848 interpolated values, 164,385,454 material selections,
78,017,700 aquifer queries and 17,522,407 climate selections. All checks passed.
These are cumulative counters. Summing them would count work at several stages
of the same computation.

### A changed feature boundary is observable

I also paired [28 saves before and after extending the light boundary](findings/orion510_before_after_light.csv).
This comparison holds the scheduler fixed. On 26.3, 504 of 38,400 observations
changed block states. Of those, 423 were on the outermost row or column and the
rest were within two chunks of the edge. Biomes, POIs and structure references
matched throughout. Light changed in 2,111 observations. On 26.1.1, 80 of 512
chunk observations differed in blocks and 126 in light.

The extra LIGHT requests pull in more FEATURES. In the bounded `region` order,
these writers can change earlier placement decisions. For example, on the
positive square 47 of 1,024 chunks changed blocks in every arm. The `closure`
case at -298 changed light alone. The difference matters when comparing
digests from older versions.

Seven start records [changed on 26.3](findings/orion510_edge_starts.csv).
Three were repeated checks of a stronghold
at (-102, -110) with two chest flags and one spawner flag changed. Two were the
fortress above. The last two were a cold ocean ruin at (220, 226) on the wider
square. Child 9's saved Y and bounding box moved up one block. Its box spans
X = 3503–3509, outside the target beginning at X = 3520. Comparing counts or
masking fortress flags alone would have missed this last change.

To separate this change from other edits, I disabled only the new boundary
wait on each scheduler. The [ten control saves](findings/orion510_feature_border.csv)
reproduced the earlier saved fields across 20,992 observations. I then compared
the same 32 × 32 coordinates to the interior of a 48 × 48 `closure` run for each
scheduler, holding seed, dimension and center fixed.

| Square | Old extent, blocks | New extent, blocks | Closure, blocks | Old extent, light | New extent, light | Closure, light |
|---|---:|---:|---:|---:|---:|---:|
| Overworld +100 | 40 | 23 | 0 | 91 | 23 | 0 |
| Overworld −117 | 40 | 4 | 0 | 97 | 3 | 0 |
| Nether +200 | 5 | 0 | 0 | 70 | 0 | 0 |
| End −122 | 0 | 0 | 0 | 13 | 0 | 0 |

Each cell counts differing chunks out of 1,024. The counts were identical for
5.9 and 5.10. Over both schedulers the wider `region` order reduced differences
in blocks from 170 to 54 and in light from 542 to 52. With `closure`, all recorded
fields agreed across all **8,192 overlapping observations**. Use `region` to
repeat a fixed request and `closure` when the edges of two requests need to agree.

### How close to unmodified Minecraft?

Two Orion versions agreeing under the same feature order can both differ from
Minecraft's normal placement order. I compared two fresh, unmodified 26.3 servers
and several Orion saves over the same interior 256 chunks per square. The
[97 paired comparisons](findings/orion510_vanilla.csv) cover 2,013,265,920 block
position comparisons including repeated worlds. Biomes, POIs, structure starts,
references and piece layouts agreed in every one. Block states, light and
heightmaps varied, including between the two unmodified servers.

| Square | Positions per comparison | Vanilla vs vanilla | Ordered 5.10 vs vanilla 1 | Ordered 5.10 vs vanilla 2 |
|---|---:|---:|---:|---:|
| Overworld +100 | 25,165,824 | 112,133 | 183,359 | 188,540 |
| Overworld −117 | 25,165,824 | 9,804 | 37,707 | 37,162 |
| Overworld +1600000 | 25,165,824 | 2,485 | 18,110 | 18,185 |
| Overworld −1650000 | 25,165,824 | 25,284 | 70,007 | 66,016 |
| Nether +200 | 16,777,216 | 57,788 | 100,707 | 105,043 |
| End −122 | 16,777,216 | 0 | 11 | 11 |

Here a difference counts one **block position**, including state properties.
In all six cases ordered 5.9 and 5.10 matched each other, and the differences
from vanilla exceeded those between the two vanilla runs. This comparison
changes both the surrounding work and the generation order. It cannot assign
the excess to one patch.

The [block changes](findings/orion510_block_changes.csv) show what moved.
In the +100 comparison to vanilla 1, 65,268 changes crossed between leaves and
air. In the Nether, 67,347 of 100,707 changes (66.9%) crossed between air and
nether wart blocks. In the End the 11 changes were nine chorus plant blocks
and two flowers. The two vanilla End runs agreed on blocks but still differed
on the light of 15 chunks.

I tested the light-read patch separately in the Nether. With ordering held
fixed, switching back to the normal light view left the two schedulers equal
to each other and added 71 red and 28 brown mushrooms in 19 interior chunks.
The gap from the first vanilla world only fell from 100,707 positions to
100,610. Those mushroom decisions explain little of the larger difference.

Ordinary parallel generation also varied within a scheduler. At +100, two
5.9 saves differed at 148,637 positions, and two 5.10 saves at 146,415.
In the Nether those counts were 79,438 and 87,016. Across the entire release
check set, including those intentionally variable runs, **all 67 worlds**
reproduced their own live block and biome digests after saving. That covers
98,304 target observations and all 1,114 expected POI records. This is evidence
for persistence and for agreement under controlled scheduling. It does not
establish identical terrain to an unmodified server.

### Method

Use #90's JDK and bundles. The runner requests `-Dsaveworld=true`, immediate reclamation,
`-Dorion.parallelSteps.verify=true`, `-Dorion.deterministicFeatures=region` and
`-Dorion.patchWorldgenLight=true`. The shift moves both coordinates away from the spawn
area generated during boot. Every check uses a new world.

```bash
arms='base=orion5.9;fast=orion5.10;verify=orion5.10 -Dorion.terrain.verify=true'
python3 findings/run_orion510.py --mode check --tile 2 --tag positive --shift 100 \
  --arms "$arms;scalar=orion5.10 -Dorion.simd=scalar -Dorion.terrain.verify=true;noEvict=orion5.10 -Dorion.c1gc.pressure=1" --reload
python3 findings/run_orion510.py --mode check --tile 2 --tag negative --arms "$arms" \
  --seed -654321 --shift -117 --reload
python3 findings/run_orion510.py --mode check --tile 2 --tag fortress --arms "$arms" \
  --dimension the_nether --shift 200 --reload
python3 findings/run_orion510.py --mode check --tile 2 --tag islands --arms "$arms" \
  --dimension the_end --shift -122 --reload
python3 findings/run_orion510.py --mode check --tile 2 --tag far --arms "$arms" \
  --seed 123456789123456789 --shift 1600000 --reload
python3 findings/run_orion510.py --mode check --tile 2 --tag distant --arms "$arms" \
  --seed -509243 --shift -1650000 --reload
pair='base=orion5.9;fast=orion5.10'
python3 findings/run_orion510.py --mode check --tile 1 --tag closure --arms "$pair" \
  --order closure --shift -298 --reload
python3 findings/run_orion510.py --mode check --tile 1 --tag perimeter --arms "$pair" \
  --shift -298 --reload
python3 findings/run_orion510.py --mode check --tile 5 --tag wider --arms "$pair" --shift 260 --reload
python3 findings/run_orion510.py --mode check --tile 1 --tag legacyRelease \
  --version 26.1.1 --shift 100 --reload
```

The runner reads all target coordinates, checks chunk status and data version with the
server's region reader, then compares SHA-256 values at matching coordinates. Live hashes
cover every block state and every 4 × 4 × 4 section biome grid. Separate on-disk hashes
cover the serialized state and biome palettes and data, heightmaps, light layers, POIs,
structure starts and references. Structure starts preserve list order, including the
order of pieces. Compound keys and the entries of a reference set are sorted.

For the edge experiment, use `-Dorion.orderBoundaryLight=false` to reproduce the
old boundary rule while retaining the wait for feature writers. The optional
`--block` read uses Python packages `lz4` and `nbtlib` (4.4.5 and 2.0.4 here).
Without it, the coordinate comparison uses the standard library.

```bash
off=-Dorion.orderBoundaryLight=false
python3 findings/run_orion510.py --mode check --tag expanded --order closure --tile 2 \
  --arms "base=orion5.9 $off;fast=orion5.10 $off" --shift -298 --allow-drift
python3 findings/run_orion510.py --mode check --tag unlit --order closure --tile 1 \
  --arms "base=orion5.9 $off;fast=orion5.10 $off" --shift -298 --allow-drift --rounds 2
python3 findings/check_orion510_boundary.py build/orion510/expanded_t2_r1_base \
  build/orion510/closure_t1_r1_* build/orion510/unlit_t1_* --block -4641 60 -4852 \
  --positions build/edge-positions.csv
```

Early vanilla reloads started the official server on a copy, listened only on loopback,
waited for readiness, requested a clean stop and checked the log. Readiness alone can
miss the entire square away from spawn. The extended test requests four chunks in the
selected dimension, including the last column eligible for C1GC and the first retained
column. It asks for the seed only when all four are loaded, checks the answer and
removes the tickets before shutdown. This passed on three archived worlds including
the one-permit case, the negative seed and the Nether. The region scan still provides
the coverage of every target. `reload_chunks` counts explicit requests during each run.

To repeat the size comparison at +100, keep the versioned bundle and worker
settings fixed. Substitute the seed, shift and dimension from the table above
for each additional square. Compare the `saved.csv` rows by absolute X and Z,
keeping exactly the coordinates of the smaller square.

```bash
off=-Dorion.orderBoundaryLight=false
python3 findings/run_orion510.py --mode check --tag limited_positive --tile 2 \
  --shift 100 --order region --allow-drift --arms "base=orion5.9 $off;fast=orion5.10 $off"
for n in 2 3; do
  python3 findings/run_orion510.py --mode check --tag full_positive --tile "$n" \
    --shift 100 --order closure --allow-drift --arms "$pair"
done
```

Two checks use the unmodified 26.3 bundle. One examines fortress starts just outside
the smaller target square. The other creates fresh worlds, freezes ticking, requests
a 16 by 16 interior square with one `forceload` command, and waits until the server
can answer a seed request conditional on all 256 positions being loaded. Each JVM
uses a disposable directory and listens on loopback. Both checks run outside the
throughput study.

```bash
checks=build/orion510
python3 findings/run_orion510.py --tag outskirts --mode check --dimension the_nether \
  --tile 3 --shift 200 --reload --arms 'base=orion5.9;fast=orion5.10'
python3 findings/check_orion510_frontier.py "$checks/fortress_t2_r1_fast" \
  "$checks/outskirts_t3_r1_fast" --output build/vanilla-frontier
python3 findings/check_orion510_vanilla.py "$checks/positive_t2_r1_base" \
  "$checks/positive_t2_r1_fast" --positions --output build/vanilla-interior
```
For the scheduling controls I used two repetitions per scheduler and compared
every pair of saves. The natural runs use the ordinary generator with the
same forced pressure and target square as the ordered checks. Each still has
to reproduce its own live digests on disk and pass the POI audit.
`--allow-drift` keeps the between-world counts for analysis.

```bash
repeat='base=orion5.9;repeat=orion5.9;fast=orion5.10;other=orion5.10'
python3 findings/run_orion510.py --mode check --allow-drift --order natural \
  --tag naturalOverworld --tile 2 --shift 100 --arms "$repeat"
python3 findings/run_orion510.py --mode check --allow-drift --order natural \
  --tag naturalNether --tile 2 --shift 200 --dimension the_nether --arms "$repeat"
python3 findings/run_orion510.py --mode check --allow-drift --order region \
  --tag readingNether --tile 2 --shift 200 --dimension the_nether \
  --arms 'base=orion5.9;old=orion5.9 -Dorion.patchWorldgenLight=false;new=orion5.10 -Dorion.patchWorldgenLight=false'
python3 findings/check_orion510_vanilla.py --positions \
  "$checks/fortress_t2_r1_"{base,fast} "$checks/naturalNether_t2_r1_"{base,repeat,fast,other} \
  "$checks/readingNether_t2_r1_"{old,new} --output build/vanilla-nether
```

The comparisons exclude timestamps, entities, ticks and other unmeasured NBT. The claim
is limited to the tested seeds, targets and deterministic settings. The regular parallel
timing mode can still vary where overlapping features compete.

---

## 94. I/O backpressure, a stalled poller and when to start C1GC

The write limit in #89 controls how many encoded writes can be waiting for Minecraft's
storage worker. The limit still matters with `sync-chunk-writes=false`. A large backlog
at the first drain can fill both the writer queue and the write gate.

![Trigger crossover and disk flush counts](findings/orion510_boundary.png)

### Storage cost on this VM

I alternated `-Dworldgen.syncChunkWrites=false` and `true` on 5.9 with C1GC active from
the start. Both the generated properties and the result line confirmed the mode.
Every 65,536-chunk run persisted 62,464 chunks, with LZ4 and the 512-write cap.
Here and in the size sweep below the builds predate the poller fix.

| Chunks | Round | DSYNC | Total s | C1GC flush ms | Writes | Flush requests | Sectors written |
|---|---:|:---:|---:|---:|---:|---:|---:|
| 6,400 | 1 | Off | 34.144 | 528 | 529 | 36 | 192,592 |
| 6,400 | 1 | On | 35.527 | 1,244 | 36,546 | 25,825 | 546,699 |
| 65,536 | 1 | Off | 263.894 | 502 | 3,237 | 238 | 1,871,015 |
| 65,536 | 1 | On | 266.554 | 1,201 | 378,242 | 234,180 | 4,214,718 |
| 65,536 | 2 | On | 262.540 | 1,209 | 380,883 | 235,482 | 4,243,912 |
| 65,536 | 2 | Off | 260.310 | 551 | 2,522 | 247 | 1,824,469 |

With synchronous writes the virtual disk saw roughly **a thousand times as many flush
requests** and the final C1GC drain took 650–700 ms longer. The full runs differed by
only 0.9–1.0%, well inside normal variation. Most writing overlapped generation.
These are whole-device `/proc/diskstats` changes on `vda` over the measurement window.
They include other processes and can miss buffered writes completed later. They cannot
predict the minutes-long tail reported on different storage in #89. The default remains
asynchronous chunk writes. An acknowledged write alone gives no power-loss guarantee.

### The cutoff on 16 GiB ParallelGC

I ran 5.10 with each pressure setting twice per size. These are the two timings for
each arm, in round order. A dash means the 30% threshold never armed.

| Tile | Chunks | Threshold 0.3 s | Pressure 0 s | First armed at 0.3 | Peak queued at 0.3 | Persisted at 0.3 / 0 |
|---|---:|---|---|---|---:|---:|
| 10 | 25,600 | 86.192 / 85.522 | 93.413 / 92.109 | — | 23,168 | 0 / 23,680 |
| 11 | 30,976 | 102.785 / 100.855 | 111.348 / 109.508 | — | 28,352 | 0 / 28,864 |
| 12 | 36,864 | 141.807 / 141.977 | 127.642 / 128.468 | 31,936 / 32,000 | 29,056 | 34,560 / 34,560 |

At tiles 10 and 11, starting immediately cost 7.7–8.6%. At tile 12 both settings had to
persist the same number of chunks. Waiting for the threshold produced a 22.830 or
23.432 s interval for 368 completions. Immediate collection saved 10.0% and 9.5%
respectively. The first size that benefited was **36,864 targets**. That is the 5.10
default boundary for the Overworld on 26.3. The dimension comparison below
tests where this result carries over. Heap size, collector and storage can also move the crossover.
On 26.1.1 and for smaller runs the default is still 0.3. The explicit property wins.

### A circular wait during generation

The fourth run of the first combined comparison (`compound_t16_r1_late`) stopped making
progress after the 32,750 completion mark. The harness ended it after 600 s without
progress. All 608 per-target stall reports over the next nine minutes had the same
poller and storage stacks. These are repeated observations of one incident.

1. The poller was running a C1GC encoder through `CallerRunsPolicy`. It had blocked
   in `PendingWriteGate.submit` waiting for a permit.
2. The storage worker was in `IOWorker.store`, waiting on a future from `ChunkMap`.
   Minecraft's ordinary save path submits the encode to the background executor and
   gives storage a supplier that joins that future.
3. A generation worker was inside a structure check waiting in `ServerChunkCache.getChunk`.
   The six other workers were parked on structure locks. The poller needed to serve
   the outstanding request. One server task was pending.

The thread dumps and the server call sites support this explanation. The stalled run
has no timing result. Lowering the trigger alone would leave the same dependency possible
on a sufficiently slow disk.

C1GC now defers the unqueued part of one batch, at most 64 snapshots, and pauses new
admissions. The poller continues to run server and chunk tasks between nonblocking
attempts to submit the waiting snapshots. Only after generation joins both threads
can the final flush wait for space. The encoder queue and the write permits keep their
existing limits. This change applies to the 5.9 comparison arm too.

The regression tests fill a one-worker queue, arrange for the writer to depend on the
poller, and check that all tasks finish exactly once. Other tests cover pausing admission,
the last partially queued batch and waiting for write callbacks.

The `safety_t2_r1_busy` test set the ring, writer pool and write limit to **one each**.
It deferred 553 snapshots with at most 63 waiting at once. This exercised the full-queue
path while 488 writes hit the permit limit. All 640 detached chunks reached persistence
with zero stalls and zero pending writes. All 1,024 target chunks matched 5.9, including
the final save, decoded positions, 24 POI records, light and heightmaps.

### Replay at the scale that stalled

Both replays of the original 65,536-chunk case with pressure 0.3 completed. I also ran
the same case with one I/O worker, a queue of 32 and eight pending writes. The first
four rows used the usual four workers and limits of 512. Deferrals count individual
snapshots over the run. The peak at any instant was 64 in every row.

| Run | Armed at | Peak backlog | Deferred | Waited for permit | Final drain ms | Persisted |
|---|---:|---:|---:|---:|---:|---:|
| 5.10, round 1 | 32,576 | 28,928 | 35,081 | 29,800 | 556 | 62,464 |
| 5.9, round 1 | 29,056 | 25,344 | 29,015 | 23,256 | 462 | 62,464 |
| 5.9, round 2 | 29,184 | 25,536 | 29,357 | 24,176 | 493 | 62,464 |
| 5.10, round 2 | 32,256 | 28,416 | 34,088 | 28,118 | 470 | 62,464 |
| 5.10, one worker | 32,448 | 29,216 | 52,972 | 23,412 | 254 | 62,464 |

All five had zero stalls, zero writes outstanding and empty queues at completion. C1GC
keeps a final 12 columns live. For 256 × 256 targets that leaves
`(256 − 12) × 256 = 62,464` eligible for persistence. The restricted run took 235.904 s
including its final drain, or 277.81 chunks/s. It reached all eight permits. The small
final drain reflects work already done during generation.

On 5.9 the slowest 655-chunk intervals after the first progress marker were 4.768 and
4.068 s, compared with over 22 s in #90. The new policy spreads the cost over several
intervals. The [progress log](findings/orion510_progress.csv) shows this around the
first drain of each `recovered` run. The two replays and the stress run exercised
the blocked queue. Other combinations of disk speed and background load remain untested.

### Retest the boundary with the corrected poller

The `postTrigger` runs used the same terrain changes as `recovered`. The
longest interval is between progress reports after the first marker. At tile 11
the usual interval covers 309 chunks, at tile 12 it covers 368.

| Tile | Pressure | Total s | Armed at | Slowest interval s | Final drain s | Persisted |
|---|---:|---:|---:|---:|---:|---:|
| 11 | 0.3 | 104.400 / 103.125 | — | 1.503 / 1.409 | 0 / 0 | 0 |
| 11 | 0 | 113.715 / 111.421 | 0 | 1.792 / 1.922 | 0.556 / 0.519 | 28,864 |
| 12 | 0.3 | 145.122 / 140.102 | 32,512 / 31,552 | 2.920 / 2.251 | 12.225 / 8.284 | 34,560 |
| 12 | 0 | 129.160 / 128.178 | 0 | 1.872 / 1.874 | 0.523 / 0.467 | 34,560 |

The threshold still won at tile 11. At tile 12 the long mid-run interval
went away, but late reclamation left a backlog near the end. Starting early
saved 15.962 and 11.924 seconds. Of that, 11.702 and 7.817 seconds came
from the final drain alone. Examining only the time to generate the last
chunk would have missed most of the benefit.

### The dimension changes the right time to start

**5.10 begins reclamation immediately at 36,864 Overworld targets, 57,600
Nether targets or 82,944 End targets.** For smaller requests and on 26.1.1
it keeps the 30% rule. These are the first tested sizes where the early
policy won in both directions. The property `-Dorion.c1gc.pressure` still
overrides the choice.

I ran 48 more JVMs with the final terrain changes, compact headers and the
corrected poller. Each pair used the same dimension, square and seed. The
second pair reversed the order. The last column gives target completions
when the 30% trigger fired. A dash means it never fired. Positive percentages
mean that immediate reclamation saved time.

| Dimension | Tile | Chunks | 30% trigger, s | Immediate, s | Time saved | Triggered after |
|---|---:|---:|---:|---:|---:|---:|
| Overworld | 11 | 30,976 | 92.612 / 90.993 | 102.853 / 100.633 | -11.06% / -10.59% | — / — |
| Overworld | 12 | 36,864 | 131.009 / 132.351 | 117.520 / 118.739 | +10.30% / +10.28% | 33,792 / 33,728 |
| Overworld | 13 | 43,264 | 147.670 / 148.269 | 133.869 / 140.448 | +9.35% / +5.27% | 34,624 / 34,688 |
| Nether | 12 | 36,864 | 95.509 / 95.501 | 98.811 / 97.042 | -3.46% / -1.61% | — / — |
| Nether | 14 | 50,176 | 124.099 / 123.855 | 128.022 / 126.490 | -3.16% / -2.13% | — / — |
| Nether | 15 | 57,600 | 159.694 / 160.225 | 146.555 / 144.040 | +8.23% / +10.10% | 51,136 / 51,264 |
| Nether | 16 | 65,536 | 179.976 / 175.244 | 171.955 / 169.687 | +4.46% / +3.17% | 51,584 / 51,584 |
| End | 12 | 36,864 | 32.931 / 32.598 | 38.819 / 34.704 | -17.88% / -6.46% | — / — |
| End | 16 | 65,536 | 62.007 / 62.446 | 65.179 / 65.016 | -5.12% / -4.12% | — / — |
| End | 17 | 73,984 | 70.034 / 71.961 | 72.676 / 74.114 | -3.77% / -2.99% | — / — |
| End | 18 | 82,944 | 98.614 / 98.381 | 82.522 / 81.810 | +16.32% / +16.84% | 82,304 / 82,432 |
| End | 20 | 102,400 | 115.441 / 120.624 | 104.195 / 104.480 | +9.74% / +13.38% | 81,792 / 81,792 |

![Elapsed time saved by starting reclamation immediately and the point when deferred reclamation started, by dimension and chunk count](findings/orion510_threshold.png)

At tile 11 in the Overworld, immediate reclamation wrote 28,864 chunks that
the threshold policy could leave in memory. It cost 10.241 and 9.640 seconds.
At tile 12 the delayed policy did start, but only after more than 33,700
completions. The final drain took 16.289 and 16.843 seconds. Starting
immediately cut it to 0.484 and 0.544 seconds. The net savings were
**13.489 and 13.612 seconds**. The earlier Overworld cutoff survived the
change to compact headers.

The Nether stayed below the threshold through tile 14. At tile 15 it
crossed after about 51,200 completions and spent 8.172 and 9.122 seconds
on the final drain. I followed up in the End at tile 17, just below the
proposed cutoff. The deferred policy kept all 73,984 targets in memory and
finished 2.642 and 2.153 seconds sooner. One tile higher, at tile 18,
the delayed policy started with just **640 and 512 completions left**.
It spent 19.414 and 19.064 seconds draining, versus 0.163 and 0.172
seconds with immediate reclamation. The larger size in each dimension
still benefited, even when more of the work fit inside the generation
window.

This is a scheduling heuristic for the measured heap and collector.
The 30% rule checks old-generation occupancy every 64 completions and
can still start earlier on a smaller heap. The cutoffs do not estimate
the memory needed by an arbitrary world.

### Method

Use #90's setup and the [timing table](findings/orion510_runs.csv). The earlier
`disk` and `boundary` rows use the original submission policy. The following commands
repeat those comparisons with the corrected poller. `flush_ms` is time inside C1GC's
final drain. `disk_flush_ms` is the whole device's accumulated flush time.

```bash
run=findings/run_orion510.py
writes='async=orion5.9 -Dorion.c1gc.pressure=0 -Dworldgen.syncChunkWrites=false;sync=orion5.9 -Dorion.c1gc.pressure=0 -Dworldgen.syncChunkWrites=true'
python3 "$run" --tag disk --tile 5 --device vda --arms "$writes"
python3 "$run" --tag disk --tile 16 --rounds 2 --device vda --arms "$writes"
for n in 10 11 12; do
  python3 "$run" --tag boundary --tile "$n" --rounds 2 --device vda \
    --arms 'defer=orion5.10 -Dorion.c1gc.pressure=0.3;early=orion5.10 -Dorion.c1gc.pressure=0'
done
python3 "$run" --tag safety --mode check --tile 2 --shift 100 \
  --arms 'base=orion5.9;fast=orion5.10;busy=orion5.10 -Dorion.c1gc.ringCapacity=1 -Dorion.c1gc.maxIoWorkers=1 -Dorion.c1gc.maxPendingWrites=1'
python3 "$run" --tag drain --tile 16 --device vda \
  --arms 'busy=orion5.10 -Dorion.c1gc.pressure=0.3 -Dorion.c1gc.maxPendingWrites=8 -Dorion.c1gc.maxIoWorkers=1 -Dorion.c1gc.ringCapacity=32'
```

I repeated the pressure comparison on the candidate with compact object
headers using these dimensions and tiles.

```bash
for dimension in the_end the_nether overworld; do
  tiles="12 14 15 16"
  if [ "$dimension" = the_end ]; then tiles="12 16 17 18 20"; fi
  if [ "$dimension" = overworld ]; then tiles="11 12 13"; fi
  for tile in $tiles; do
    python3 findings/run_orion510.py --mode ab --build confirmation \
      --tag "threshold_$dimension" --tile "$tile" --dimension "$dimension" \
      --rounds 2 --device vda \
      --arms 'defer=orion5.10 -Dorion.c1gc.pressure=0.3;early=orion5.10 -Dorion.c1gc.pressure=0'
  done
done
```

---

## 95. Does the gain survive a final save, another seed or a different dimension?

**With the whole world saved, 5.10 delivered 325.31 and 328.22 chunks/s
on the 65,536-chunk Overworld.** The gains were 39.45% and 38.96% in
two paired tests. Two more seeds gave similar gains in generation alone.
The Nether and End showed smaller, less certain changes. A 6,400-chunk
Nether export took essentially the same time on both versions.

### Export and reload

For each world, the first number in the time columns covers generation
and C1GC drain. The second is the additional time for the final save.
The eMSPC and chunks/s columns use their sum. I changed the order in the
second pair at each setting.

| Dimension | Chunks | Pair | 5.9 s + save | 5.10 s + save | 5.9 eMSPC / CPS | 5.10 eMSPC / CPS | Rate gain |
|---|---:|---:|---:|---:|---:|---:|---:|
| Overworld | 65,536 | 1 | 274.870 + 2.593 | 197.097 + 2.571 | 4.23375 / 236.20 | 3.04669 / 328.22 | +38.96% |
| Overworld | 65,536 | 2 | 278.136 + 2.794 | 198.752 + 2.705 | 4.28665 / 233.28 | 3.07399 / 325.31 | +39.45% |
| Overworld | 6,400 | 1 | 32.260 + 6.426 | 26.762 + 6.201 | 6.04469 / 165.43 | 5.15047 / 194.16 | +17.36% |
| Overworld | 6,400 | 2 | 30.297 + 6.419 | 24.742 + 6.154 | 5.73688 / 174.31 | 4.82750 / 207.15 | +18.84% |
| Nether | 6,400 | 1 | 20.248 + 3.308 | 19.929 + 4.113 | 3.68063 / 271.69 | 3.75656 / 266.20 | -2.02% |
| Nether | 6,400 | 2 | 19.549 + 4.076 | 19.305 + 4.316 | 3.69141 / 270.90 | 3.69078 / 270.95 | +0.02% |
| End | 6,400 | 1 | 7.716 + 2.685 | 6.300 + 2.884 | 1.62516 / 615.33 | 1.43500 / 696.86 | +13.25% |
| End | 6,400 | 2 | 6.308 + 1.857 | 5.814 + 1.877 | 1.27578 / 783.83 | 1.20172 / 832.14 | +6.16% |

On the small Overworld, neither scheduler had started reclamation. The
last save took 6.154–6.426 seconds. At 65,536 chunks, both had already
persisted 62,464 chunks. The last save took 2.571–2.794 seconds. The
larger job therefore had a shorter final save. The time spent writing
earlier chunks is included in generation. The explicit POI synchronization
took 1–13 ms across the 16 exports.

All **338,944 requested chunk records** passed the region-file inspection.
Each of the 16 exported worlds also passed a four-position reload on an
unmodified 26.3 server. Two positions straddle the persistence boundary of
the larger Overworld. These tests cover storage and loading. The separate
position-by-position comparisons in #93 address equality of world contents.

### Change the seed or dimension

These 65,536-chunk jobs use the ordinary parallel schedule with final saving
off. The last two columns give reductions relative to 5.9. CPU uses Linux
thread samples and allocation uses the worker JVM counters. No measured
worker retired.

| Dimension | Seed | Pair | 5.9 s / eMSPC / CPS | 5.10 s / eMSPC / CPS | Rate gain | CPU saved | Worker bytes saved |
|---|---:|---:|---:|---:|---:|---:|---:|
| Nether | 69 | 1 | 188.965 / 2.88338 / 346.82 | 176.808 / 2.69788 / 370.66 | +6.88% | +3.87% | +65.60% |
| Nether | 69 | 2 | 188.202 / 2.87173 / 348.22 | 172.192 / 2.62744 / 380.60 | +9.30% | +6.29% | +67.78% |
| End | 69 | 1 | 68.923 / 1.05168 / 950.86 | 62.742 / 0.95737 / 1,044.53 | +9.85% | +8.18% | +81.11% |
| End | 69 | 2 | 67.198 / 1.02536 / 975.27 | 62.960 / 0.96069 / 1,040.91 | +6.73% | +3.74% | +81.02% |
| Overworld | -654321 | 1 | 277.978 / 4.24161 / 235.76 | 203.430 / 3.10410 / 322.16 | +36.65% | +28.70% | +80.75% |
| Overworld | -654321 | 2 | 274.587 / 4.18987 / 238.67 | 201.481 / 3.07436 / 325.27 | +36.28% | +28.38% | +81.74% |
| Overworld | 123456789123456789 | 1 | 261.093 / 3.98396 / 251.01 | 189.638 / 2.89365 / 345.58 | +37.68% | +29.36% | +81.51% |
| Overworld | 123456789123456789 | 2 | 262.610 / 4.00711 / 249.56 | 189.771 / 2.89568 / 345.34 | +38.38% | +29.95% | +81.63% |

The other Overworld seeds gave 36.28–38.38% higher throughput, 28.38–29.95%
less worker CPU and 80.75–81.74% fewer worker bytes. One seed was faster
for both schedulers. Even on this host, a single absolute rate gives a
poor description of the range across terrain.

In the Nether the original trigger fired after 46,656–46,720 completions.
5.10 streamed from the start. Both versions persisted 62,464 chunks. In
the End neither reached the trigger. The End rates above 1,000 chunks/s
therefore describe an in-memory workload in a different dimension. The
paired improvements of 6.73–9.85% across the Nether and End are close
to the historical noise band, despite the large reduction in allocated
bytes. On the two Nether pairs p99 actually rose from 168.52 to 181.10 ms
and 164.25 to 168.88 ms.

### Cost of ordering features and lighting

I compared ordinary generation with the ordered `region` mode in #93 on
the same square. These are two settings within each engine. Both settings
use the production checks for completion and I/O. The expensive hash
comparisons are off.

| Tile | Pair | Orion | Ordinary → ordered CPS | Rate change | Extra time | Feature waits | Light waits | Boundary lights | Chunks through FEATURES |
|---:|---:|---|---:|---:|---:|---:|---:|---:|---:|
| 5 | 1 | 5.9 | 212.17 → 187.96 | -11.41% | +12.88% | 6153 | 2402 | 324 | 7056 |
| 5 | 1 | 5.10 | 252.58 → 221.56 | -12.28% | +14.00% | 6162 | 2397 | 324 | 7056 |
| 5 | 2 | 5.9 | 212.95 → 179.45 | -15.73% | +18.67% | 6143 | 2394 | 324 | 7056 |
| 5 | 2 | 5.10 | 255.36 → 224.67 | -12.02% | +13.66% | 6165 | 2398 | 324 | 7056 |
| 16 | 1 | 5.9 | 237.79 → 202.37 | -14.90% | +17.51% | 59846 | 22368 | 1028 | 67600 |
| 16 | 1 | 5.10 | 339.16 → 290.98 | -14.21% | +16.56% | 59864 | 22394 | 1028 | 67600 |
| 16 | 2 | 5.9 | 241.24 → 201.67 | -16.40% | +19.62% | 59835 | 22352 | 1028 | 67600 |
| 16 | 2 | 5.10 | 328.56 → 290.23 | -11.67% | +13.21% | 59868 | 22384 | 1028 | 67600 |

In the large square, 5.10 with ordering reached 290.98 and 290.23 chunks/s.
This is 14.21% and 11.67% slower than ordinary 5.10 in the same rounds.
Compared with **ordered 5.9** the same two runs were 43.79% and 43.91%
faster. On the smaller square, ordering cost 5.10 about 12% of throughput
and the gains over ordered 5.9 were 17.88% and 25.20%.

At tile 16, 67,600 chunks completed FEATURES, including the two-chunk
exterior on each side. The extra 1,028 lights cover the ring immediately
outside the requested square. The cost includes extra work and constraints
on which neighbors may proceed. This comparison does not separate the two.
Ordered mode is useful for the controlled comparisons in #93. Ordinary
parallel generation can place features differently across runs.

### Method

Use #90's setup. `--mode export` requests `-Dsaveworld=true` and a save report.
The pressure threshold and admission order are unchanged. The server saves all levels
and waits for POI storage before returning. The runner then opens every requested
chunk with Minecraft's region reader. It checks coordinates, data version, full status
and section data. A separate, unmodified server reloads a copy as described in #93.
Those checks run outside both timers.

```bash
run=findings/run_orion510.py
for tile in 5 16; do
  python3 "$run" --tag export --build release --mode export --tile "$tile" --rounds 2 --device vda --reload
done
for dim in the_nether the_end; do
  python3 "$run" --tag "$dim" --build release --mode ab --tile 16 --rounds 2 --device vda --dimension "$dim"
  python3 "$run" --tag "world_${dim}" --build release --mode export --tile 5 --rounds 2 \
    --dimension "$dim" --device vda --reload
done
for seed in -654321 123456789123456789; do
  python3 "$run" --mode ab --tag "seed_$seed" --build release --tile 16 --rounds 2 --device vda --seed "$seed"
done
```

In the [run table](findings/orion510_runs.csv), filter on `build=release`.
`total_ms` includes fill and C1GC flush. `with_save_ms = total_ms + save_ms` adds the
last full-world save. The `with_save_emspc` and `with_save_cps` columns use this sum.
Both timers exclude JVM startup, server boot, validation and reload. Export mode retains
its worlds, including the copies used for reload. Give each new experiment a fresh tag.

The ordering test uses the same target square as the throughput test. It
turns on both the region schedule and the light-read rule used in the ordered
checks, without the verifier, digests or export. It also records the number of
feature and lighting waits, neighbor requests and feature completions.

```bash
ordered='-Dorion.deterministicFeatures=region -Dorion.patchWorldgenLight=true'
for tile in 5 16; do
  python3 findings/run_orion510.py --mode ab --tag ordered --build release --tile "$tile" --rounds 2 --device vda \
    --arms "plainOld=orion5.9;base=orion5.9 $ordered;candidate=orion5.10 $ordered;plainNew=orion5.10"
done
```

---

## 96. A million chunks on a 16 GiB heap

**5.10 finished 1,048,576 chunks in 50 minutes 51 seconds and 51 minutes
flat.** In two reversed pairs on Minecraft 26.3, 5.9 took 77 minutes
55 seconds and 79 minutes 7 seconds. Both used the same release build.
Each JVM generated an Overworld square 1,024 chunks on a side with seed
69, a pretouched 16 GiB ParallelGC heap, seven configured workers and
32 in flight. Final export was off.

| Pair | 5.9 s | 5.9 eMSPC | 5.9 CPS | 5.10 s | 5.10 eMSPC | 5.10 CPS | Time saved | Rate gain |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 | 4,674.715 | 4.45816 | 224.31 | 3,050.567 | 2.90925 | 343.73 | +34.74% | +53.24% |
| 2 | 4,747.002 | 4.52709 | 220.89 | 3,059.558 | 2.91782 | 342.72 | +35.55% | +55.15% |

The time savings were **1,624.148 and 1,687.444 seconds**. The combined
saving across the two pairs was 55 minutes 12 seconds. This was the
largest rate gain in the ordinary direct comparisons. Two different things
happened as the square got larger. 5.10 sustained rates similar to its
262,144-chunk results. 5.9 slowed down.

### What changed during the hour?

The table uses four consecutive groups of 262,125 completions in each
process. The first group includes warmup. Its terrain is also different
from the last group's. The two repetitions visit the same square.

| Pair | Orion | First quarter CPS | Second | Third | Last | Slowest 10,485 after the first, s |
|---:|---|---:|---:|---:|---:|---:|
| 1 | 5.9 | 251.02 | 236.67 | 213.16 | 202.93 | 56.150 |
| 1 | 5.10 | 357.78 | 340.15 | 348.23 | 330.45 | 34.909 |
| 2 | 5.10 | 353.19 | 340.20 | 348.50 | 330.31 | 34.597 |
| 2 | 5.9 | 250.78 | 233.80 | 209.36 | 197.52 | 57.401 |

![Million-chunk throughput by interval and heap after each full collection](findings/orion510_million.png)

The last quarter was slower on both versions. On 5.10 both repetitions
finished it above 330 chunks/s. Request p50 fell from 129.50 and 131.66 ms
to 80.20 and 80.58 ms across the whole run. Request p99 fell from 325.03
and 331.00 ms to 269.52 and 267.35 ms. The maximum went in opposite
directions, from 3.02 to 3.37 seconds in the first pair and 3.06 to
2.85 seconds in the second.

### Allocation, collections and writes

| Pair | Orion | Worker CPU s | Worker TB | JVM TB | Young / full GC | Total pauses s | Peak after full GC MiB |
|---:|---|---:|---:|---:|---:|---:|---:|
| 1 | 5.9 | 27,859.13 | 18.056 | 21.960 | 4,138 / 45 | 216.834 | 10,392 |
| 1 | 5.10 | 18,272.66 | 2.103 | 5.927 | 1,162 / 28 | 125.843 | 9,921 |
| 2 | 5.10 | 18,395.30 | 2.105 | 5.929 | 1,157 / 27 | 123.630 | 9,859 |
| 2 | 5.9 | 28,145.92 | 17.847 | 21.749 | 4,096 / 45 | 222.212 | 10,368 |

5.10 cut worker CPU by 34.41% and 34.64%, worker allocation by **88.35%
and 88.21%**, and total JVM allocation by 73.01% and 72.74%. Shorter
GC pauses account for at most 91 and 99 seconds of the observed
difference if each millisecond of pause adds one millisecond to elapsed
time. That is under 6% of the time saved in either pair.

5.9 worker allocation rose from 9.60–9.84 MB per target at tile 16 to
17.02–17.22 MB here. On 5.10 it stayed near 2 MB per target. The wider
strip of live chunks gives whole-map copies more entries to copy. This
pattern is consistent with the light counters in #92. We measured those
counters at tile 16. The million-chunk runs have only aggregate worker
bytes, so the fraction attributable to each site at tile 64 is unknown.

Each run persisted **1,036,288 chunks** during generation. That leaves
12 columns of 1,024 chunks at the edge. All four ended with zero failed
targets, watchdog stalls, outstanding writes, I/O queue entries and
unreclaimed eligible chunks. The first 5.10 run reported one pending
server task when sampled. The other three reported zero. This count
covers the server task queue separately from C1GC. We did not retain
the contents of that task.

5.9 armed at 20,736 and 20,544 completions. Its backlog peaked at
7,680 chunks. 5.10 armed immediately and peaked at 1,024. Both reached
the cap of 512 pending writes. With 1,024 chunks in a column even 5.10
had 299,156 and 315,098 submissions wait for a permit. Final drains took
1.023–1.190 seconds across all four runs. Device-wide writes were
14.14–15.36 GiB per run. They may include unrelated writes on the same
device. No million-chunk world was subjected to the export and reload
test from #95.

### How much memory stays in use?

The peak heap after a full collection fell only **4.53% and 4.91%**.
All four processes still reached about 10 GiB after GC. From the first to
last full GC for allocation failure the observed growth was 7.15 and
7.17 KiB per additional target on 5.9 and 6.99 and 6.97 KiB on 5.10.
The rates are close to the estimates from #92 over a much longer
interval. Completing one million chunks on this host does not establish
that larger squares will fit in the same heap.

### Look at the objects after a controlled full collection

A full GC during generation can land in a different part of the square
on each run. I therefore repeated the **5.10 release** jobs in separate
JVMs with a class histogram immediately after the drain. The server was
still reachable. The histogram itself triggered a full collection after
the timer stopped. I stepped up in size and then back down. The last
column excludes HotSpot filler objects (#99). Object counts exclude
filler as well.

| Targets | Round | Eligible chunks persisted | Million objects | All MiB | Filler MiB | Other live MiB |
|---:|---:|---:|---:|---:|---:|---:|
| 65,536 | 1 | 62,464 | 26.384 | 1,859.60 | 546.06 | 1,313.54 |
| 262,144 | 1 | 256,000 | 58.776 | 3,508.73 | 546.14 | 2,962.58 |
| 1,048,576 | 1 | 1,036,288 | 183.191 | 9,825.80 | 545.83 | 9,279.97 |
| 262,144 | 2 | 256,000 | 58.772 | 3,498.81 | 546.13 | 2,952.68 |
| 65,536 | 2 | 62,464 | 26.384 | 1,845.82 | 545.76 | 1,300.06 |

The largest three classes by live bytes in the million-chunk census were
`long[]` (2,421.41 MiB), `byte[]` (1,567.80 MiB) and `Object[]` (798.69 MiB).
They accounted for **51.59%** of non-filler bytes. The histogram cannot
tell which structures own those arrays. Adding estimates for the arrays
inside each chunk would risk counting the same bytes twice.

The [class table](findings/orion510_heap.csv) also shows 9,181,584
`ThreadingDetector` objects. Combined with `Semaphore`, `ReentrantLock`
and their `NonfairSync` implementations those five classes occupied
980.71 MiB. `ScheduledTick` and `SavedTick` objects occupied another
526.91 MiB. All these are shallow sizes across the JVM. They exclude
objects reached by following references.

| Targets | Round | ChunkHolder | LevelChunk | ProtoChunk | LevelChunkSection | PalettedContainer |
|---:|---:|---:|---:|---:|---:|---:|
| 65,536 | 1 | 15,420 | 11,547 | 3,873 | 647,208 | 1,294,416 |
| 262,144 | 1 | 34,474 | 27,947 | 6,527 | 1,498,104 | 2,996,208 |
| 1,048,576 | 1 | 101,765 | 89,518 | 12,247 | 4,590,792 | 9,181,584 |
| 262,144 | 2 | 34,477 | 27,950 | 6,527 | 1,498,248 | 2,996,496 |
| 65,536 | 2 | 15,420 | 11,547 | 3,873 | 647,208 | 1,294,416 |

The class table keeps the 150 largest entries by live bytes. Counts for
smaller classes come from the matching `live.txt` files in the evidence
archive. At one million targets the number of live `LevelChunk` objects
was 89,518, while the last 12 columns account for only 12,288 target
positions. A successful write and a reachable object can coexist. The
counts alone do not say which positions are loaded.

### Which positions did Minecraft still hold?

I added a read-only diagnostic to a separate 5.10 build (`tickets`).
Immediately after the histogram it recorded the Overworld's loading
tickets, chunk holders, the queue for unload work and the entries awaiting
unload. A loading ticket is a request to keep a chunk and some neighboring
chunks available. The lower the ticket level, the larger the area it
can keep loaded.

In these two snapshots the entire ticket set consisted of
`TicketType.UNKNOWN` at levels **33** and **36**. Every target in the
last 12 columns had one level-33 ticket. Some other requests had left
level-36 tickets, including requests in the interior where C1GC had
already completed its writes.

| Targets | Level 33 | Level 36, interior / strip / outside | Holders explained by strip | Additional holders | Updating map | Visible map | Pending unloads |
|---:|---:|---:|---:|---:|---:|---:|---:|
| 65,536 | 3,072 | 26 / 3 / 2 | 9,452 | 5,882 | 15,334 | 15,422 | 0 |
| 262,144 | 6,144 | 86 / 1 / 1 | 18,156 | 16,232 | 34,388 | 34,474 | 0 |

The [position test](findings/check_orion510_holders.py) assigns each
position the minimum of `level + max(abs(dx), abs(dz))` over loading
tickets. For this 26.3 build the maximum loaded level was 44, so the
level-33 strip extends 11 chunks on each side and a single level-36
ticket covers a 17 × 17 square. The calculation takes a union, counting
overlaps once. I used the actual tickets as input and compared the
prediction with Minecraft's `updatingChunkMap` by coordinate and level.

**Every position and every level matched.** The extra tickets account
for 5,882 and 16,232 holders beyond the footprint of the strip alone.
There were no missing positions on either side. The visible map also
contained 88 and 86 entries at level 45. Minecraft publishes a copy of
the updating map, and that copy can still contain recently dropped
positions. In both cases the visible count matched the full-JVM count
of `ChunkHolder` objects. Both `toDrop` and `unloadQueue` were empty.

![Footprint of the remaining strip and the additional 17 by 17 ticket squares](findings/orion510_tickets.png)

The [ticket positions](findings/orion510_ticket_positions.csv) and
[map counts](findings/orion510_tickets.csv) above are observations at
65,536 and 262,144 targets. The million-chunk histogram includes 12,709
ticket objects across the JVM. It does not identify the level, dimension
or coordinates of each one. I did not assume all 421 objects beyond
the final 12 columns belonged to the same mechanism.

### What requested structure references?

The second diagnostic build (`origin`) recorded calls for level 36 during
generation. Each position had a request for `minecraft:structure_references`.
The first `getChunk` stack at each of those positions showed a surprising
source. **Minecraft was choosing a cat variant while placing a structure.**

```
StructureTemplate.placeEntities
  Cat.finalizeSpawn
    VariantUtils.selectVariantToSpawn
      StructureCheck.test
        StructureManager.getStructureWithPieceAt
          StructureManager.startsForStructure
            LevelReader.getChunk
              Level.getChunk
                ServerChunkCache.getChunk
```

This is the abbreviated template-placement stack. The probe counted every matching method
entry and kept the first stack for each key. It cannot identify the
caller of every subsequent request. A worker call can enter `getChunk`
again on the server thread, and a cache hit can return early. For example,
at 65,536 targets I counted 98 entries to `getChunk`, 34 calls to
`getChunkFutureMainThread` and 31 distinct positions. A method count
is a poor estimate of how many tickets are left.

On Minecraft 26.3, `ServerChunkCache.getChunkFutureMainThread` adds an
`UNKNOWN` ticket for the requested status before checking whether a
suitable holder is already available. Repeated requests at the same
position can share a ticket. A normal `ServerChunkCache.tick` calls
`purgeStaleTickets`. The headless job services chunk work without
running that tick. C1GC's `quarantineOne` removes the level-33 ticket
for `FULL`. A ticket at level 36 is a different entry.

### What happens if those tickets go away?

After generation and the write drain, I measured live heap in three
steps with the same server still reachable. First I took a histogram
and recorded the holder maps. Then I ran pending distance, unload and
server chunk work to quiescence and measured again. Finally I removed
only the remaining level-36 `UNKNOWN` tickets through
`TicketStorage.removeTicket`, repeated the same settling procedure and
measured a third time. The controls leave the level-33 strip in place.

Each row below is one disposable JVM. All heap readings are MiB after
full GC excluding filler. The change is relative to the settled state,
so it excludes the effect of giving outstanding tasks more time.

| Targets | Level 36 | First stacks with cat lookup | Updating holders before → after | Drain | Settled | Released | Reduction |
|---:|---:|---:|---:|---:|---:|---:|---:|
| 65,536 | 31 | 31 | 15,334 → 9,452 | 1,302.16 | 1,297.81 | 888.54 | 409.27 (31.54%) |
| 262,144 | 88 | 88 | 34,388 → 18,156 | 2,965.53 | 2,962.49 | 2,027.74 | 934.76 (31.55%) |
| 1,048,576 | 414 | 414 | 101,679 → 35,571 | 9,272.62 | 9,269.13 | 5,465.51 | 3,803.61 (41.04%) |

For the two smaller sizes, every level-36 position in the traced JVM
matched the corresponding position in the independent read-only run.
At 262,144 targets, the trace counted 284 entries to `getChunk` and
103 calls to `getChunkFutureMainThread`. At both sizes, the set of
positions entering each method was exactly the set holding level-36
tickets.

Processing pending work alone freed 4.35 and 3.03 MiB in those two
JVMs. It left the updating maps unchanged. Removing the tickets freed
**409.27 and 934.76 MiB** after the same settling procedure. The
remaining maps matched the level-33 strip and its dependencies at every
coordinate and level. Byte differences use the original counts before
rounding the MiB columns.

The million-chunk trace resolved the remaining 421 tickets. There
were **414 level-36 tickets and seven at level 44** in addition to the
12,288 at level 33. All 414 positions appeared in both sets of method
calls (1,178 entries to `getChunk` and 455 to `getChunkFutureMainThread`).
Of the first stacks, 407 reached `Cat.finalizeSpawn` through
`StructureTemplate` and seven through `SwampHutPiece`. The latter
seven positions also held the seven level-44 tickets. The hook traced
only level 36, so the origin of the level-44 requests is unconfirmed.

A level-44 ticket covers just its own position. All seven were initially
inside the level-36 footprint. Once the probe removed level 36, the
server held the expected 35,564 positions around the strip plus those
seven. That explains the difference between the 66,115 additional holders
on the map and the 66,108 that actually disappeared. The predicted
coordinates and levels matched all three snapshots.

![Map of structure lookups and live heap before and after ticket removal at three sizes](findings/orion510_retention.png)

**The settled heap fell by 3.71 GiB (41.04%)** in the largest test.
Live `LevelChunk` objects fell from 89,443 to 23,559. The three array
classes listed above accounted for 1,757.42 MiB of the reduction, the
five detector and lock classes for 676.73 MiB, and the two tick classes
for 341.85 MiB. These are differences in shallow bytes for the whole JVM
between the two histograms.

This measurement identifies memory that the server could release after
finishing the job. It cannot show the peak heap that a different policy
would reach during generation. The heap difference includes everything
the JVM could collect after releasing the tickets. A ticket itself is
small. Its effect comes from the chunk graph it keeps reachable.

**5.10 leaves these lookups alone.** I did not remove tickets while a
worker could still be waiting for a chunk. Safe early expiry would need
a way to establish that a lookup and all its consumers have finished,
then tests for reloads, corner cases in structure placement, save
contents and throughput. The diagnostic timings are excluded from the
5.9 versus 5.10 comparison.

### Method

I used the `distance` stage of the suite in #92. It requires completed
tile-32 runs with 256,000 persisted chunks each. With the device counters
enabled it compares free space with four times the largest observed byte
count from those runs. Each trial gets a fresh world. The runner removes
the world after generation and drain. These runs test sustained generation
and writing, with the final export disabled as in #92.

For each of the four quarter rates I used the elapsed time for 25
successive intervals of 10,485 completions. The last 76 completions and
the C1GC drain contribute to the full-run rate. Peak heap after a full
collection is the largest after-value in the [timed GC records](findings/orion510_gc.csv).
To estimate the change between collections I placed each event at the
first [progress marker](findings/orion510_progress.csv) at or after its
end. This rounds progress up by as much as one interval. MiB and GiB use
powers of two. GB and TB for allocation use powers of ten.

These are the equivalent standalone commands. As in #99, `resident`
asks for a live class histogram once generation finishes and keeps the
server reachable until the histogram is complete. I ran those diagnostics
separately after all timed comparisons.

```bash
run=findings/run_orion510.py
python3 "$run" --build release --mode ab --tag distance --finding '#96' \
  --tile 64 --rounds 2 --device vda --timeout 450
for leg in 16:1 32:1 64:1 32:2 16:2; do
  python3 "$run" --build release --mode resident --tag held --finding '#96' \
    --tile "${leg%:*}" --first-round "${leg#*:}" --device vda --timeout 450 \
    --arms 'candidate=orion5.10'
done
```

For the two holder diagnostics use a **fresh copy** of the release for
each patch, with the same server bundles and launch setup as #92.
Use the [observation patch](findings/orion510_probes/tickets.patch)
for `tickets` and the [request trace and removal patch](findings/orion510_probes/origin.patch)
for `origin`. The evidence archive also contains these builds under
`variants/`. Both start from 5.10. Applying one on top of the other
would instrument the same classes twice.

Use disposable worlds only. The second probe changes the running
server after generation, requires `saveworld=false` and exits without
exporting a world. Here `out` is the same absolute directory across
both copies. For example, set it once with the first command below.

```bash
out=$(mktemp -d)

# First copy
git apply findings/orion510_probes/tickets.patch
./gradlew test agentJar
for tile in 16 32; do
  python3 findings/run_orion510.py --output "$out" --tag ticketCensus \
    --build tickets --mode resident --tile "$tile" --finding '#96' \
    --device vda --timeout 450 --arms 'candidate=orion5.10'
done

# Second copy
git apply findings/orion510_probes/origin.patch
./gradlew test agentJar
for tile in 16 32 64; do
  ORION_POST_RUN_CENSUS=1 python3 findings/run_orion510.py --output "$out" \
    --tag ticketRelease --build origin --mode resident --tile "$tile" \
    --finding '#96' --device vda --timeout 450 --arms 'candidate=orion5.10'
done

python3 findings/check_orion510_holders.py "$out"/ticket{Census,Release}_t*/ \
  --output "$out/tickets.csv" --positions "$out/ticket_positions.csv"
```

The trace hook runs at entry to `ServerChunkCache.getChunk`,
`getChunkFuture` and `getChunkFutureMainThread` when the caller
requests loading and the status maps to level 36. The first stack per
method, coordinate and status appears in `requests.tsv`. The two
settling passes call `runDistanceManagerUpdates`, `processUnloads`
and `pollTask` until ten quiet polls 20 ms apart with no pending
unloads, with a 300-pass limit. Neither pass advances the game tick.
The files `live.txt`, `settled.txt` and `released.txt` give JVM class
histograms for the three stages. The matching holder maps are
`holders.csv`, `settled.csv` and `released.csv`.

The last diagnostic JVM wrote its completion marker, all three maps
and histograms, the request trace and the generation result. Its parent
runner stopped before recording the final summary. I reconstructed
`ticketRelease_t64_r1_candidate` from those files, the command and
the VM flags. Its start time is estimated from the result file timestamp
and elapsed milliseconds. The Linux sampling window, device deltas and
launch fingerprint are unavailable for that row. I verified the preserved
diagnostic source separately. No throughput comparison uses this row.

---

## 97. How many requests should 5.10 keep in flight?

**Keep 32 as the general default.** For shorter waits, 24 gave up 4.94%
of throughput for a 14.04% reduction in p99 request latency. With a limit
of 16, p99 fell 33.33% at a 7.68% throughput cost. At 48 the median
throughput gain over 32 was 1.70%, while p99 increased 31.64%.

These are medians of paired changes across four rounds. Each row is one
fresh JVM generating 65,536 Overworld chunks on Minecraft 26.3. The
`orion.maxinflight` limit controls how many targets Orion can submit
without waiting for another completion. The worker parallelism stayed
at seven. C1GC began immediately, with 62,464 eligible chunks written
and all writes drained in every run.

![Throughput, median latency and p99 latency as the in-flight limit changes](findings/orion510_admission.png)

| Round | In flight | Seconds | eMSPC | CPS | Rate vs 32 | p50 ms | p99 ms | Max ms | Worker CPU s |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 | 16 | 218.464 | 3.33350 | 299.99 | -5.18% | 44.94 | 161.97 | 1179.84 | 1,233.77 |
| 1 | 24 | 212.168 | 3.23743 | 308.89 | -2.36% | 67.17 | 205.04 | 2009.58 | 1,239.30 |
| 1 | 48 | 204.295 | 3.11729 | 320.79 | +1.40% | 135.08 | 331.00 | 3034.46 | 1,229.97 |
| 1 | 32 | 207.156 | 3.16095 | 316.36 | reference | 89.15 | 249.00 | 2063.34 | 1,231.62 |
| 2 | 24 | 212.466 | 3.24197 | 308.45 | -4.24% | 66.78 | 206.50 | 3007.63 | 1,249.40 |
| 2 | 32 | 203.448 | 3.10437 | 322.13 | reference | 86.42 | 250.65 | 3795.25 | 1,214.61 |
| 2 | 16 | 219.440 | 3.34839 | 298.65 | -7.29% | 45.13 | 160.38 | 1652.21 | 1,243.36 |
| 2 | 48 | 196.799 | 3.00291 | 333.01 | +3.38% | 128.89 | 324.08 | 3584.23 | 1,194.85 |
| 3 | 32 | 200.402 | 3.05789 | 327.02 | reference | 86.31 | 236.21 | 2696.93 | 1,196.49 |
| 3 | 48 | 198.908 | 3.03510 | 329.48 | +0.75% | 129.61 | 322.84 | 3364.84 | 1,203.05 |
| 3 | 24 | 213.824 | 3.26270 | 306.50 | -6.28% | 67.99 | 211.51 | 1890.40 | 1,248.89 |
| 3 | 16 | 218.941 | 3.34077 | 299.33 | -8.47% | 44.90 | 161.33 | 1390.90 | 1,248.71 |
| 4 | 48 | 195.853 | 2.98848 | 334.62 | +1.99% | 128.85 | 302.40 | 2914.86 | 1,185.53 |
| 4 | 16 | 217.277 | 3.31538 | 301.62 | -8.07% | 44.72 | 164.38 | 1164.28 | 1,238.21 |
| 4 | 32 | 199.752 | 3.04797 | 328.09 | reference | 85.51 | 232.01 | 3281.43 | 1,199.89 |
| 4 | 24 | 211.666 | 3.22977 | 309.62 | -5.63% | 66.78 | 208.23 | 1713.41 | 1,237.04 |

Each limit raised throughput and lengthened typical waits compared with
the next smaller limit in the same round. With 16 in flight p50 was
44.72–45.13 ms. With 48 it was 128.85–135.08 ms. Throughput moved much
less because requests overlap. The median changes in worker allocation
relative to 32 were all within 0.25% of zero. This is consistent with the
same amount of generation work being spread across more active requests.

The small throughput gains at 48 fall inside the historical noise band.
All four rounds favored 48 for throughput and 32 for latency in this
comparison. For the single longest request, 16 was the only setting to
stay below two seconds in every round. A higher admission limit does not
guarantee a longer maximum in each run. The largest single observation
was 3.795 seconds at 32 in round 2.

### Method

The four orders were 16/24/48/32, 24/32/16/48, 32/48/24/16 and
48/16/32/24. Each limit occurs once in each position and follows every
other limit once within a round. I compared each run with the 32 run in
its round. The [run table](findings/orion510_runs.csv) labels these
`admission_`. I used #92's settings and changed only the in-flight limit.

```bash
python3 findings/run_orion510_suite.py --stages admission --output build/series --device vda
```

For a single generation job, set `-Dorion.maxinflight=24` with
`run_direct.py`, or add `--jvm-arg=-Dorion.maxinflight=24` to the
`orion510-65k` preset. The ordinary 5.10 default stays at 32.

---

## 98. Does 5.10 help on the older Minecraft server?

**The throughput change was +0.53% on 26.1.1 and +39.50% on 26.3.**
These are median paired changes with compact headers enabled on both
schedulers. On the older server the four changes ranged from −1.86% to
+3.24%, well inside the noise observed here. On 26.3 the smallest
improvement was 38.03%.

This comparison holds the JVM layout fixed. On 26.1.1, 5.10 reported
`terrainPatch not_applicable`, retained the older density and surface
paths, and used the same C1GC threshold as 5.9. On 26.3 the 5.10 worker
installed the volume and material transformations and started reclamation
immediately. In each case both versions persisted 62,464 chunks and
drained every write.

![Server version control for throughput and worker bytes across four rounds](findings/orion510_versions.png)

### Change the engine within one server version

Each row compares two 65,536-chunk Overworld runs. Rate gain and savings
refer to the move from 5.9 to 5.10. The last column gives the completion
count when C1GC armed.

| Round | Server | 5.9 s / eMSPC / CPS | 5.10 s / eMSPC / CPS | Rate gain | Worker CPU saved | Worker bytes saved | Trigger 5.9 / 5.10 |
|---:|---|---:|---:|---:|---:|---:|---:|
| 1 | 26.1.1 | 314.080 / 4.79248 / 208.66 | 320.035 / 4.88335 / 204.78 | -1.86% | -2.31% | -0.58% | 17088 / 16896 |
| 1 | 26.3 | 282.141 / 4.30513 / 232.28 | 199.945 / 3.05092 / 327.77 | +41.11% | +31.54% | +80.36% | 30656 / 0 |
| 2 | 26.3 | 282.462 / 4.31003 / 232.02 | 201.116 / 3.06879 / 325.86 | +40.45% | +31.50% | +78.98% | 30656 / 0 |
| 2 | 26.1.1 | 315.842 / 4.81937 / 207.50 | 315.683 / 4.81694 / 207.60 | +0.05% | +0.31% | +0.49% | 16832 / 16896 |
| 3 | 26.3 | 284.246 / 4.33725 / 230.56 | 205.158 / 3.13046 / 319.44 | +38.55% | +30.76% | +80.36% | 30656 / 0 |
| 3 | 26.1.1 | 318.702 / 4.86301 / 205.63 | 315.505 / 4.81422 / 207.72 | +1.01% | +0.92% | -0.10% | 16960 / 16896 |
| 4 | 26.1.1 | 322.422 / 4.91977 / 203.26 | 312.306 / 4.76541 / 209.85 | +3.24% | +3.18% | -0.45% | 16960 / 16896 |
| 4 | 26.3 | 285.271 / 4.35289 / 229.73 | 206.680 / 3.15369 / 317.09 | +38.03% | +30.33% | +80.65% | 30720 / 0 |

Worker CPU fell by a median 31.13% and worker bytes by 80.36% on 26.3.
On 26.1.1 the same changes were 0.61% less CPU and 0.27% more worker
allocation. This is consistent with the new compute paths doing most
of the work on the newer server. In #92, the improvement persisted even
when the pressure threshold was held fixed within 26.3.

### Change the server within one engine

I also paired the two server versions in the same round while holding the
scheduler fixed. These are medians across four within-round comparisons.

| Orion | Rate gain on 26.3 | Time saved | Worker CPU saved | Worker bytes saved | JVM bytes saved |
|---|---:|---:|---:|---:|---:|
| 5.9 | 11.97% | 10.69% | 11.77% | 23.12% | 19.97% |
| 5.10 | 55.38% | 35.63% | 38.86% | 84.91% | 75.95% |

The 5.9 result is close to the 10.7% saving in elapsed time reported
in #88. The 5.10 result includes the changes to Minecraft itself, the
new Orion implementation and its pressure policy. A fixed seed and
square do not guarantee identical work or terrain across game versions.
The same-server comparisons above are the way to estimate the effect
of choosing 5.10 on a particular server.

### Method

I used the `versions` stage in #92 with both official bundles, JDK 25,
16 GiB pretouched ParallelGC, seed 69, seven configured workers, 32 in
flight and no final save. All 16 JVMs reported compact headers enabled.
In rounds 1 and 4, 26.1.1 ran first. In rounds 2 and 3, 26.3 ran first.
Within each server version 5.9 ran first on odd rounds and second on
even rounds. This uses all four combinations of server and engine order.
See `controlServer` and `volumeServer` in the [run data](findings/orion510_runs.csv).

```bash
python3 findings/run_orion510_suite.py --stages versions --output build/series --device vda
```

---

## 99. Compact object headers cut 5.10 allocation with little change in speed

**On the 5.10 release, compact headers reduced JVM allocation by 5.24%
and 5.18% at 65,536 chunks.** Throughput changed by −0.20% and −0.31%.
Earlier live-heap measurements found 63.27 MiB less memory in use with
the server still reachable. The direct runner, Rust harness and wrapper enable the flag on 5.10
with ParallelGC for the reduction in allocation. The other collectors and
earlier schedulers retain their launch settings. An explicit
`-XX:-UseCompactObjectHeaders` disables it.

### Change the object layout, hold the engine fixed

The `headers` snapshot used the revised volume loop and first-draw shortcut
from #91. For each engine I passed `-XX:-UseCompactObjectHeaders` and
`-XX:+UseCompactObjectHeaders` explicitly. OpenJDK 25.0.5.1 reported the
option off by default. I read back the flags from each worker JVM.
All used compressed references, compressed class pointers, eight-byte object
alignment, a 16 GiB heap and ParallelGC. Each row reads off → on. Round 2
ran in reverse order.

| Orion | Chunks | Round | Chunks/s | Rate gain | Worker GB | JVM GB | Timed young GCs |
|---|---:|---:|---:|---:|---:|---:|---:|
| 5.10 | 6,400 | 1 | 264.22 → 268.39 | +1.58% | 12.34 → 11.71 | 14.29 → 13.63 | 3 → 3 |
| 5.10 | 6,400 | 2 | 263.26 → 270.40 | +2.71% | 12.49 → 11.68 | 14.45 → 13.61 | 3 → 3 |
| 5.9 | 6,400 | 1 | 211.16 → 217.82 | +3.15% | 31.42 → 29.93 | 33.38 → 31.85 | 8 → 8 |
| 5.9 | 6,400 | 2 | 217.69 → 221.91 | +1.94% | 31.44 → 29.78 | 33.45 → 31.70 | 8 → 8 |
| 5.10 | 65,536 | 1 | 341.71 → 337.42 | −1.25% | 152.23 → 135.20 | 266.90 → 245.52 | 55 → 51 |
| 5.10 | 65,536 | 2 | 340.77 → 340.55 | −0.06% | 146.48 → 136.23 | 261.15 → 246.51 | 54 → 51 |
| 5.9 | 65,536 | 1 | 246.12 → 244.01 | −0.86% | 635.12 → 634.95 | 783.90 → 778.63 | 152 → 152 |
| 5.9 | 65,536 | 2 | 246.76 → 244.46 | −0.94% | 634.57 → 634.27 | 782.60 → 777.90 | 152 → 151 |

On the large 5.10 job, worker allocation fell **11.19% and 7.00%**, JVM
allocation fell **8.01% and 5.61%**, and timed pauses fell by 215 and 175 ms.
Saving a few tenths of a second of pauses on a roughly 192-second job leaves
plenty of room for other effects to determine the final time. Both runs
started C1GC immediately. On 5.9 it waited for the old-generation threshold.
With compact headers that point moved from 29,184 to 30,656 completions
and from 29,120 to 30,720. That changes how long the larger light maps
are being copied. The 5.9 totals cannot isolate object size by themselves.

![Allocation, live heap and speed in the initial compact header trials](findings/orion510_headers.png)

### Which memory measurement?

The counters above measure bytes allocated, including memory that became
available again after a collection. Linux measured peak process residency
of roughly 16.5 GiB with either layout on 5.10 at tile 16. Pretouch faults
in all 16 GiB of heap regardless of how many objects the server later uses.
Both compact runs ended with zero process swap.

The `headHeap` diagnostics requested a live class histogram just after the
generation method returned. By then many of the world's objects had already
become unreachable. At tile 16 on 5.10 the histogram total fell from
667.34 to 656.02 MiB. It included 545.86 and 545.78 MiB of
`jdk.internal.vm.FillerElement` arrays. Subtracting those entries left
**121.48 and 110.24 MiB** in the other objects, a 9.26% difference.
For example, both histograms counted 149,335 `java.util.HashMap$Node`
instances. Each occupied 32 bytes with the original layout and 24 with
compact headers. The 35,723 `BlockState` instances still occupied 104 bytes
each. Object counts, field layout and padding all matter.

### Keep the world reachable while measuring it

The first histogram captured the JVM after it had released much of the
world. To answer how much heap the server still held, I moved the request
into the worker process immediately after timing. The code calls
`GC.class_histogram` through the diagnostic MBean and executes
`Reference.reachabilityFence(server)` after that call. This keeps the
server reachable through the diagnostic full collection. Objects already
reclaimed by C1GC stay reclaimed.

Each arrow goes from ordinary to compact headers. The object counts and live
bytes exclude the VM's filler objects. The last column is peak resident process
memory through timing. These measurements answer different questions.

| Orion | Chunks | Round | Million objects | Live MiB | MiB saved | Live reduction | Peak process GiB |
|---|---:|---:|---:|---:|---:|---:|---:|
| 5.10 | 6,400 | 1 | 17.637 → 17.632 | 854.93 → 814.85 | 40.09 | 4.69% | 16.502 → 16.447 |
| 5.10 | 6,400 | 2 | 17.653 → 17.666 | 856.09 → 816.55 | 39.53 | 4.62% | 16.441 → 16.462 |
| 5.10 | 65,536 | 1 | 26.402 → 26.397 | 1,368.38 → 1,305.11 | 63.27 | 4.62% | 16.481 → 16.488 |
| 5.9 | 6,400 | 1 | 17.598 → 17.610 | 840.88 → 799.77 | 41.12 | 4.89% | 16.417 → 16.482 |
| 5.9 | 6,400 | 2 | 17.627 → 17.630 | 841.85 → 798.61 | 43.25 | 5.14% | 16.447 → 16.450 |
| 5.9 | 65,536 | 1 | 26.366 → 26.384 | 1,370.04 → 1,298.45 | 71.59 | 5.23% | 16.473 → 16.511 |

On 5.10 the larger square held about 26.4 million objects and used **63.27
MiB less live heap** with compact headers. Both smaller pairs showed similar
relative savings. On the first small pair, exactly 806,931 lock synchronizers
and 806,594 semaphore synchronizers survived in both runs. Each went from 32
bytes to 24. Those two classes alone saved 12.31 MiB. The roughly 1.4 million
`SavedTick` objects also went from 32 to 24 bytes each.

The peak process measurements move in both directions. With equal 16 GiB
initial and maximum heaps and pretouch enabled, the JVM already touches those
pages at startup. Reducing the space occupied by Java objects leaves more room
for other objects inside that heap. Allocation totals count every object over
time and can be many times the heap size. None of these tests measures the
smallest heap that would finish the job.

### Retest on the packaged engine

The earlier experiments used a build just before the sky column change in
#91. On the release I reran the 65,536-chunk layout comparison without the
diagnostics. I reversed the order for round 2. The table shows ordinary
headers → compact headers. All eight JVMs completed and drained 62,464
writes. Each had one timed full GC.

| Orion | Pair | Chunks/s | Rate gain | Worker GB | JVM GB | Timed young GCs |
|---|---:|---:|---:|---:|---:|---:|
| 5.10 | 1 | 327.33 → 326.67 | −0.20% | 136.11 → 126.70 | 250.72 → 237.58 | 52 → 50 |
| 5.10 | 2 | 329.02 → 327.99 | −0.31% | 135.35 → 126.70 | 249.96 → 237.01 | 52 → 50 |
| 5.9 | 1 | 240.64 → 238.93 | −0.71% | 633.61 → 639.58 | 781.57 → 783.82 | 152 → 152 |
| 5.9 | 2 | 241.97 → 235.28 | −2.76% | 638.81 → 646.81 | 786.82 → 790.93 | 153 → 154 |

On 5.10 each run saved about **13 GB of JVM allocation** and two young
collections. Worker allocation fell 6.91% and 6.39%. Timed GC pauses
fell 106 and 60 ms. Elapsed times increased by 404 and 625 ms in roughly
200 seconds. The two extra instrumented pairs in #92 also showed reduced
JVM allocation, by 6.15% and 5.07%, with the light copy counters on.

5.9 shows why allocation depends on the engine as well as object size.
The first reclamation moved from 29,248 to 30,592 completions in round
1 and 29,440 to 30,656 in round 2. In the separate instrumented runs,
compact headers pushed total light-copy allocation up by 17.19 and
16.45 GB while the rest of the worker allocation went down. The earlier
trigger on 5.10 removes this feedback at that size.

Keep compact headers on 5.10 with ParallelGC for the measured savings in
live memory and allocated bytes. These results do not support a throughput
claim for the flag. In particular the large gains in #92 were still present
when both versions used compact headers. The JDK version, collector and
object alignment were fixed throughout this comparison.

### Method

The [pair table](findings/orion510_headers.csv) matches two explicit header
settings on the same engine, source fingerprint, pressure, heap, alignment
and reference compression settings. The [class table](findings/orion510_heap.csv)
shows the 150 largest classes by live bytes in each JVM. The run table records whole
histogram totals, filler, and the difference. Linux `VmHWM` gives the peak
resident set through the end of timing. The collector takes its timed pause
counts from the GC log and stops at the end of generation, before either
diagnostic requests a full collection.

```bash
run=findings/run_orion510.py
off=-XX:-UseCompactObjectHeaders
on=-XX:+UseCompactObjectHeaders
arms="v510off=orion5.10 $off;v510on=orion5.10 $on;v59on=orion5.9 $on;v59off=orion5.9 $off"
for tile in 5 16; do
  python3 "$run" --mode ab --tag headers --tile "$tile" --rounds 2 --device vda --arms "$arms"
  python3 "$run" --mode histogram --tag headHeap --tile "$tile" --device vda --arms "$arms"
  python3 "$run" --mode resident --tag living --tile "$tile" --device vda --arms "$arms"
done
python3 "$run" --mode resident --tag living --tile 5 --first-round 2 --device vda --arms "$arms"
python3 "$run" --mode ab --tag finalHeaders --tile 16 --rounds 2 --device vda \
  --arms "v59off=orion5.9 $off;v59on=orion5.9 $on;v510on=orion5.10 $on;v510off=orion5.10 $off"
```

These commands run the protocols on the current checkout. `headers` and
`resident` in the published data precede the sky column change in #91.
`finalHeaders` and `finalAllocation` use the release code. Reversing the
order helps reveal drift. Two pairs per case cannot resolve a small speed
difference.

---

## Open questions / where you pick this up

The list from [`scientific-findings-41-80.md`](scientific-findings-41-80.md#open-questions--where-you-pick-this-up) still applies. New since #81:

- **#81 shows run time is worker CPU divided by about 7.** Re-test the surface/biome shortcuts
  (#75) on top of v5.7 with 20-30 interleaved pairs and worker CPU recorded. #81 predicts about
  -3.5%.
- **The structures lock keeps about 0.6 workers parked.** (Tested on v5.9 in #85: null.) Worth testing whether a finer-grained
  lock (per structure, or per region) gives that time back, given that #75's lane version found
  no other ready work.
- **Hardware counters.** The 26.3 guest denied the retired-instruction
  measurement even for user-space code (#90). A host that permits the
  counter could separate changes in executed work from CPU frequency.
- **Memory after reclamation.** #82 fixed a queue that retained completed
  chunks. Both current schedulers finished 1,048,576 targets twice (#96).
  After full collections the whole heap still grew by roughly 7 KiB per
  additional target. In #96, requests for structure references kept
  chunks loaded even after Orion had written them. Can the server
  retire those tickets during generation without racing a lookup,
  changing placement or forcing another load? The largest tested
  square gives a measured operating point on this VM.
- **Admission and stalls.** The headless run now handles the queue stall
  in #94. The effect of the shared `queueLevel` race from #83 on a ticking
  server remains open. For 5.10 the four rounds in #97 support 32 for
  bulk jobs and 16 or 24 for shorter individual waits.
- **Server versions.** The matched version controls in #98 repeat #88's
  5.9 result. The extra gain from 5.10 appeared on 26.3. The larger tests
  and alternate seeds in #92, #95 and #96 address the original Overworld
  questions. Nether and End speed changes are small enough to need more
  pairs. The terrain and lighting experiments, including rejected variants,
  are in #91.
- **Storage.** #94 measures the disk and flush cost in #89. The POI save
  barrier now has independent record checks (#93). The 16 ordinary exports
  in #95 passed the region reader and unmodified-server reloads. These
  tests do not establish the state of worlds saved by older releases, or
  the behavior of asynchronous writes during a power failure.
- **World contents.** Extending the light boundary fixed the reproducible
  sky-light mismatch. Ordinary parallel feature placement can still vary.
  The next question is whether a cheaper scheduling rule can preserve
  ordered results across adjacent squares without widening the set of
  feature writers (#93 and #95).
- **Portability.** The large jobs used a 16 GiB pretouched ParallelGC heap.
  #99 measures the live memory effect of compact headers. The smallest
  heap for a given square, performance on other CPUs and the crossover
  for a different collector or storage device are still open.
