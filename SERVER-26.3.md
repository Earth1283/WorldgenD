# Minecraft 26.3 compatibility and Orion 5.10

The headless bootstrap, `orion5.9` and `orion5.10` support Minecraft 26.3 (`dataVersion=5023`)
while preserving 26.1.1 (`dataVersion=4788`) compatibility from the same build. The default server
symlink (`mojang-26-1-1-server.jar`) and scheduler defaults are unchanged.

## Reproduce

Keep the official jars outside the source tree at `../mojang/mojang-26-3-server.jar`
and `../mojang/mojang-26-1-1-server.jar`. Use Java 25 and a new output directory per run:

```bash
python3 findings/probe_headless_compat.py --scheduler orion5.9 \
  --output findings/compat263_spike/v59 --reload

python3 findings/probe_headless_compat.py --scheduler mosaic \
  --output findings/compat263_spike/mosaic --reload

python3 findings/probe_headless_compat.py --version 26.1.1 --scheduler orion5.9 \
  --output findings/compat263_spike/legacy59 --reload
```

These are correctness diagnostics, not performance comparisons. Defaults are seed 69,
`-Xms1g -Xmx4g -XX:+UseParallelGC`, two background workers, tile 1 (256 target chunks),
and eight chunks in flight for Orion. No pretouch is requested. Orion targets are shifted
100 chunks in both axes to avoid chunks generated during spawn setup, before deterministic
feature ordering is enabled. The probe enables deterministic FEATURES, fixed worldgen-light
reads, overlap/order verification, server-task draining, and poll-thread recognition.

Each probe uses its own server directory and a symlink to the supplied jar. It checks:

- all target chunks complete with zero failures;
- Orion reports zero overlap/order violations, failed feature kicks, stuck gates, and stalls;
- positional block and biome digests cover every Orion target coordinate;
- a completion marker is written after the blocking save returns;
- a separate JVM reads every saved target through that version's `RegionFileStorage`, checking
  coordinates, exact data version, `minecraft:full`, and block/biome section presence;
- with `--reload`, a copy of the world boots in the official server and exits cleanly after
  `stop`, without world-metadata fallback or load errors. That temporary server binds to
  loopback on an ephemeral port.

The headless JVM has non-daemon threads after `main` returns. The probe terminates it only
after the completion marker, rather than treating the generation result as proof the save
finished. `-Dworldgen.completionfile=<path>` is optional for other launchers too.

`results.csv` contains correctness outcomes and jar hashes. Raw generation timings remain
in the local result files; they are not added to the performance leaderboard.

## Results (2026-11-15 spike & 2026-11-25 v5.9 port)

| Jar / scheduler | Generated | Saved chunks checked | Official-server reload |
|---|---:|---:|---|
| 26.3 / mosaic | 256 / 256 | 256 / 256 | Passed |
| 26.3 / core orion5, tracing on | 256 / 256 | 256 / 256 | Passed |
| 26.3 / core orion5, repeat | 256 / 256 | 256 / 256 | Not repeated |
| 26.3 / ported orion5.9 | 256 / 256 | 256 / 256 | Passed |
| 26.1.1 / orion5.9 regression | 256 / 256 | 256 / 256 | Passed |

Both 26.3 Orion runs and the ported `orion5.9` run reported zero overlaps, ordering violations,
failed kicks, stuck gates, and stalls (`stagePatch failed=[]`). Their positional block and biome
digests match on all 256 targets (`0/256` diffs between 26.3 `orion5.9` and 26.3 core `orion5`).
The traced run contains 400 `terrain` step records. Saved data versions are 5023 (26.3)
and 4788 (26.1.1). The saved-world inspector also rejected an empty target region with
`Missing saved chunk`, and the existing Gradle suite passed all eight tests.

Rows and digest comparison counts are in `findings/headless_compat_263.csv` and
`findings/headless_compat_263_digests.csv`. Raw artifacts remain local under
`findings/compat263_spike/` (gitignored). These runs used the system OpenJDK 25.0.5.0.3.

## API map

| Area | 26.3 change | 26.3 handling |
|---|---|---|
| Authentication | `YggdrasilAuthenticationService` is gone; `Services.create` takes `MinecraftServicesDiscoveryService` | `ServerBootstrap` selects the service factory from the actual signature |
| Server construction | `DedicatedServer` adds `ManagementServer` and `NotificationManager` constructor arguments | Supply no management listener, construct the notification manager, and call `setServer`, as vanilla does |
| Generation stages | `TERRAIN` replaces the separate `NOISE`, `SURFACE`, and `CARVERS` statuses | Core `ChunkMap.applyStep` interception still works; trace status names now include `terrain` |
| Density evaluation | The old root-package `DensityFunction`/`DensityFunctions`, `NoiseInterpolator`, and `FlatCache` are absent | `OrionPatchAgent` and `HeadlessWorldgen` gate `DensityCellPatch`, `DensitySimdPatch`, and `StagePatch.biomeFlat` on legacy class presence |
| Density replacement | `densityfunction.DensityFunctionCompiler`, `DensitySampler`, `DensityVolume`, `DensityBufferPool`, and `SLICE_UNIFORM_AXES` | Superseded legacy density/cell/climate-flat patches; thread safety audited via decompilation (`compileLock`, `ConcurrentHashMap`, `ReentrantLock`-guarded buffer pools) |
| Noise kernel | `synth.ImprovedNoise` is absent; replaced by volume-batched float `synth.PerlinNoise.addToVolume` | `ImprovedNoisePatch` gated on class presence; superseded by 26.3's native kernel |
| Surface rules | `SurfaceSystem`, `SurfaceRules$Context`, and `SurfaceRules$SequenceRule` are absent; replaced by `material.MaterialSystem`, `MaterialRuleContext`, and `material.rule.SequenceRule` | `StagePatch` `surfaceColumn`/`surfaceSet` ported to `MaterialSystem`/`MaterialSystem$1` (with `markPosForPostProcessing` and `minY`/`maxY` check); underground Y-range shortcut omitted because 26.3 `overworld.json` runs ore veins and sulfur caves underground |
| Biomes & fluids | `BiomeManager` splits `getBiome(BlockPos)` into `getBiome(int, int, int)`; `FluidState.isEmpty` unchanged | `StagePatch` `biomeUniform` hooks the 3-int overload on 26.3; `fluidEmpty` unchanged |
| Aquifer allocations | `Aquifer$NoiseBasedAquifer.computeSubstance` still allocates `new MutableDouble(NaN)` | `AllocationPatch` scopes `requireInstalled` to present targets (`Aquifer$NoiseBasedAquifer` active on 26.3) |
| Region persistence & scan | `RegionFileStorage.getRegionFile(ChunkPos, boolean)` adds `create` flag; `C1GC` + LZ4 (`id=4`) compatible | `OldChunkScan` passes `create=false` and treats `null` as empty; C1GC armed (`pressure=0` and `0.3` at tile 16) validated with `SavedWorldProbe` and official 26.3 reload |

Class presence alone is not method compatibility. The inventory is in
`findings/server_263_class_presence.csv`; it records both supplied jar versions.

## Port validation & throughput (2026-11-25, #87)

- **Correctness**: 26.3 `orion5.9` matches 26.3 core `orion5` on **256/256** block and biome digests (0 mismatches), passes `SavedWorldProbe` (`256/256` at tile 1 and `1,024/1,024` with C1GC armed at `pressure=0`), reloads cleanly in the official 26.3 server, and preserves 26.1.1 `orion5.9` (`256/256` + reload).
- **Throughput** (Corretto 25.0.4.1, `-Xms16g -Xmx16g -XX:+AlwaysPreTouch -XX:+UseParallelGC`, 7 workers, seed 69):
  - Tile 5 (6,400 chunks, 3 interleaved rounds): `orion5.9` **31.12 s** mean (`4.862 eMSPC`, **205.7 CPS**, p50 `123 ms`) vs 26.3 core `orion5` **34.60 s** (`5.407 eMSPC`, **185.0 CPS**, p50 `269 ms`) — **-10.1% wall time (+11.2% CPS)**.
  - Tile 16 (65,536 chunks, n=1): `orion5.9` **276.74 s** (`4.223 eMSPC`, **236.81 CPS**, p50 `120.47 ms`, p99 `291.36 ms`, C1GC armed at chunk `29,184`, `62,464/62,464` persisted, 5 full GCs totaling `1.77 s`).

## Orion 5.10 and the 26.3 terrain pipeline

Finding #88 compares the two server versions on 5.9. Findings #92 and #96 compare
the two schedulers on **the same 26.3 server**. Finding #98 changes the server
version with object headers held fixed. The 26.1.1 fallback retains its older
compute path and pressure threshold.

The eight 65,536-chunk direct comparisons in #92 delivered **311.44–320.82
chunks/s** (3.117–3.211 eMSPC) on 5.10 and **231.00–239.70 chunks/s**
(4.172–4.329 eMSPC) on 5.9. Median paired throughput rose 36.09%.
At 6,400 chunks it rose 21.98%. The timer includes C1GC's final drain.

The two 262,144-chunk 5.10 runs reached 339.51 and 340.42 chunks/s. At
1,048,576 chunks they reached 343.73 and 342.72 chunks/s. Each large run
persisted 1,036,288 chunks during generation. Live heap continued to grow
on both schedulers (#96). For a kept world, the 65,536-chunk exports in #95
delivered 328.22 and 325.31 chunks/s including the final save. The saved
world checks and server reloads run outside both timing windows.

The release checks on 26.3 included 38,912 target observations in 28 ordered
saves with reloads. Live and saved blocks and biomes matched, as did the
recorded fields between schedulers with the same ordering. Ordered generation
and unmodified Minecraft can differ in feature placement (#93). Use
`--order closure` when comparing the same region inside different target
squares. The bounded `region` order now requests the exterior LIGHT ring,
which can also change feature placement at the edge compared with older tests.

From the repository directory, put the bundles at the paths above and run on JDK 25.

```bash
python3 findings/run_orion510.py --tag direct --tile 16 --rounds 2
python3 findings/run_orion510.py --tag recording --tile 16 --mode jfr
python3 findings/run_orion510.py --tag maps --tile 16 --mode light --rounds 2
python3 findings/run_orion510.py --tag export --tile 5 --mode export --reload
python3 findings/run_orion510.py --tag saved --mode check --tile 2 --reload \
  --arms 'base=orion5.9;fast=orion5.10;verify=orion5.10 -Dorion.terrain.verify=true'
python3 findings/run_orion510.py --tag legacy --mode check --tile 1 --version 26.1.1 --reload
python3 findings/collect_orion510.py --output build/summary build/orion510
```

The runner isolates each world and fails on a missing transformation, a stalled target,
a failed chunk, an incomplete write drain or a digest difference. Recordings use the
fill and flush interval. The raw comparisons are in [timings](findings/orion510_runs.csv),
[checks](findings/orion510_checks.csv) and [profiles](findings/orion510_profile.csv).

The 26.3 block palette accepts a compact block ID as well as a state with properties.
`SavedWorldProbe` uses the selected server's `BlockState.CODEC` for both. It compares
the decoded positions with the live snapshot and the serialized fields with the other
arm. Matching palettes alone would miss a permutation of block positions.

`--mode export` leaves the normal parallel feature ordering in place, times the final
save separately and inspects the status, coordinates, data version and section contents
of each target. `--reload` boots a disposable copy on loopback and requests four chunks
in the selected dimension, including the two sides of C1GC's retention boundary.
The server must report the original seed while all four are loaded and shut down cleanly.

For a separate check against new worlds generated by the unmodified server, use
two ordered saves from the same seed, shift and dimension. The following command
uses the `saved` runs above. Give each comparison an unused output directory.

```bash
python3 findings/check_orion510_vanilla.py --positions \
  build/orion510/saved_t2_r1_base build/orion510/saved_t2_r1_fast \
  --output build/comparison
```

This compares the central 16 × 16 chunks with two freshly generated vanilla worlds
and compares those worlds with each other. `orion510_vanilla.csv` counts chunks with
differences. With `--positions` it also records how many block positions changed
and writes the state pairs to `orion510_block_changes.csv` when there are differences.
Feature order can affect blocks even across two vanilla runs. The ordered comparison
between Orion versions tests repeatability under a fixed order.
