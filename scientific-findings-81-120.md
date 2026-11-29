# WorldgenD: Findings #81-120

**Continuation from [`scientific-findings-41-80.md`](scientific-findings-41-80.md).** Same methodology. Seed `69`, hardcoded, every run.

From here on, each entry leads with the plain answer and keeps exact flags and file paths in a **Method** block at the end.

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

## Open questions / where you pick this up

The list from [`scientific-findings-41-80.md`](scientific-findings-41-80.md#open-questions--where-you-pick-this-up) still applies. New since #81:

- **#81 shows run time is worker CPU divided by about 7.** Re-test the surface/biome shortcuts
  (#75) on top of v5.7 with 20-30 interleaved pairs and worker CPU recorded. #81 predicts about
  -3.5%.
- **The structures lock keeps about 0.6 workers parked.** (Tested on v5.9 in #85: null.) Worth testing whether a finer-grained
  lock (per structure, or per region) gives that time back, given that #75's lane version found
  no other ready work.
- **Retired-instruction counts would be a steadier yardstick than wall time.** The CPU's
  hardware counters are exposed, but `perf` is not installed.
- **#82's v5.8 removes the per-chunk memory leak, and long runs are 13-14% faster (n=2 pairs).**
  Still open: a run well past 65,536 chunks to confirm memory stays bounded; whether C1GC's 30%
  threshold should move now that the heap can shrink; whether saved worlds from earlier versions
  lack point-of-interest data; and the remaining ~5 KB per chunk of slow growth.
- **#83's v5.9 answers two of the above.** The surface/biome shortcuts pay (8.9% at 65,536 chunks)
  once the greedy area lock is in, and a 262,144-chunk v5.8 run stayed bounded (11 full GCs, same
  as v5.9). Still open: whether the shared `queueLevel` race (#83) shows up on a ticking server
  under load and is worth reporting upstream; whether a window between 16 and 32 keeps most of
  the speed at lower latency (24 gave 314 s in one run); and whether 32 should stay the
  harness default for v5.9 if latency matters more than throughput.
- **#81's 16 GiB note is resolved:** the host had its full 32 GB on 2026-11-10 and #82 ran at the
  champion heap.
- **#87's 26.3 v5.9 port ships without legacy density/noise patches and runs ~9% faster than 26.1.1
  v5.9 (10.1% faster than 26.3 core `orion5` at tile 5).**
- **#88 confirms and explains the 26.3 speedup in same-session interleaved runs (-10.4% wall / -10.7% worker CPU at 6,400 chunks; -10.7% wall / -11.5% worker CPU at 65,536 chunks):**
  Mojang's `DensityFunctionCompiler`, volume-batched `float` `PerlinNoise.addToVolume`, volume-batched `MultiNoiseBiomeSource`, pure-bitmask `WorldCarver`, and fused `TERRAIN` status explain the ~11% worker CPU drop (`-222 s` at Tile 16). Still open: prototyping 26.3-specific optimizations (`GradientNoise.permute`, `MaterialSystem`/`OreVeinRule` buffer pooling + Y-range dispatch, non-reflective `MutableDoubleScratch`, hoisted `doFill` section lookup, `CarvingMask` raw `long[]`) and multi-seed / multi-dimension / 262,144-chunk validation.
- **#89 isolates why 65,536-chunk runs could spend ~5 minutes in `c1gc.flush()`:** vanilla's default `sync-chunk-writes=true` (`DSYNC`) plus unbounded `IOWorker` queuing (and corrects #71's no-fsync conclusion). `HeadlessWorldgen.kt` now defaults `sync-chunk-writes=false`, removes the hardcoded flush timeouts, splits `fillMs`/`flushMs` in `orion_result.txt`, and gates in-flight writes via `PendingWriteGate`. Still open: measuring the `flushMs` and `/proc/diskstats` delta in an A/B run and checking whether `PoiManager` needs an explicit `synchronize(true)` under `-Dsaveworld=true`.
