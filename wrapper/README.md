# worldgend-wrap

Flag and stdin/stdout front end for worldgend, shipped as one jar. Needs only Java 25+.
The JAR bundles the engine, interactive launcher, and `Wrap` front end. It re-launches itself
as the engine child and loads its agent through `Launcher-Agent-Class`.

```
java -jar worldgend-wrap.jar --size 64 --seed 123      # one-shot run
printf 'size=64\n' | java -jar worldgend-wrap.jar      # piped stdin: line protocol, implicit run at EOF
java -jar worldgend-wrap.jar --session                  # line protocol
java -jar worldgend-wrap.jar                            # no args on a terminal: the interactive launcher
java -jar worldgend-wrap.jar run size=64                # the quick-launch commands still work
```

Build: `./build.sh` (JDK 25; compiles and packages the current engine and launcher sources).

After rebuilding, generate 65,536 chunks on Minecraft 26.3 with Orion 5.10.

```bash
java -jar worldgend-wrap.jar --mc-version 26.3 --scheduler orion5.10 --size 256 --seed 69 --save
```

`--size` sets the number of chunks per side. Use `--size 16` for a 256-chunk smoke run or
`--no-save` to benchmark generation without exporting a world. The launcher downloads Mojang's
server JAR for the selected version on first use and saves exported worlds under `worldgend-data/worlds/`.
The interactive equivalent is `run version=26.3 scheduler=orion5.10 size=256 seed=69`.

## Orion benchmark presets

Use `orion59-65k` and `orion510-65k` to compare the two engines on Minecraft 26.3.
Both use 65,536 chunks (tile 16), seed 69, seven workers, 32 chunks in flight,
a pretouched 16 GiB heap, ParallelGC and no final world save. The bundled agent enables
the three Orion patches. The worker writes `gc.log` and the launcher reports both eMSPC
and chunks per second.

To reduce request latency, add `--jvm-arg=-Dorion.maxinflight=24` or
`--jvm-arg=-Dorion.maxinflight=16` to the preset. In the 5.10 direct
comparisons, 24 reduced p99 latency by 14% for about 5% less throughput.
16 reduced p99 by a third for about 8% less throughput (finding #97).

With ParallelGC, Orion 5.10 uses `-XX:+UseCompactObjectHeaders` in the worker JVM.
This reduced the number of bytes allocated during generation in finding #99. The
pretouched heap still requires 16 GiB plus room for the rest of the process.
Use `--jvm-arg=-XX:-UseCompactObjectHeaders` to turn it off or
`--jvm-arg=-XX:+UseCompactObjectHeaders` to test the same layout on 5.9.

With JDK 25 and enough free memory, run one at a time.

```bash
java -jar worldgend-wrap.jar --preset orion59-65k --format text
java -jar worldgend-wrap.jar --preset orion510-65k --format text
```

At the `worldgend>` prompt or in a session, enter `run preset=orion510-65k`.
Explicit settings on the same command override the preset. Use `--preset orion510-65k
--dump-config` to export the expanded settings as TOML. For fresh directories and
alternating trials, use [the study runner](../findings/run_orion510.py).

## Settings

| flag | toml key | default |
| --- | --- | --- |
| `--seed N\|random` | `seed` | 69 |
| `--size N` (multiple of 16) | `size` | 96 |
| `--scheduler NAME` (see `--help` for the harness scheduler list) | `scheduler` | orion5.7 |
| `--heap auto\|N[g]` | `heap` | auto |
| `--gc parallel\|g1\|zgc` | `gc` | parallel |
| `--pretouch` / `--no-pretouch` | `pretouch` | false |
| `--workers auto\|N` | `workers` | auto |
| `--save` / `--no-save` | `save` | true |
| `--verbose` / `--no-verbose` | `verbose` | false |
| `--mc-version X` | `mc_version` | 26.1.1 |
| `--home DIR` (env `WORLDGEND_HOME`) | `home` | ./worldgend-data |

Other flags: `--config PATH`, `--format text|json` (text when interactive), `--no-progress`, `--run`, `--session`, `--dump-config`.

Repeat `--jvm-arg=ARG` to pass options directly to the generation JVM. Each occurrence preserves
one argument, in order, after the wrapper's default JVM flags. In `--session` mode these startup
options apply to every run. Use `jvm_args = ["-Dorion.maxinflight=16"]` in TOML or
`{"cmd":"set","jvm_args":["-Dorion.maxinflight=16"]}` in the stdin protocol to supply a list
of overrides. Startup `--jvm-arg` options are appended after that list. For an older Orion
control with the bundled agent disabled, pass `--jvm-arg=-Dworldgend.worker.agent=false`.

`--pretouch` sets the initial heap to the same size as the maximum heap and pre-touches it.
Here is a custom 65,536-chunk job with 11 workers, a pre-touched 12 GiB heap, and a saved world:

```bash
java -jar worldgend-wrap.jar --preset orion59-65k --workers 11 --heap 12g --save --format text
```

Precedence, later wins: defaults, `worldgend.toml`, env, flags, then stdin `set` commands.
`./worldgend.toml` loads automatically; an explicit `--config` that is missing is an error.
The toml is flat and strict (unknown keys are errors). Save one with
`./worldgend-wrap --size 64 --dump-config > worldgend.toml`.

## Modes

- Any setting flag, or `--run`: one run from flags, stdin ignored. Summary on stdout, engine output on stderr.
- `--session`, or no arguments with piped stdin: line protocol below. With `--session`, flags set the initial config.
- If stdin ends with no `run` and no commands other than `set`/`key=value`, one run happens automatically.

## Line protocol

One command per line; blank lines and `#` comments are ignored. Every reply is one JSON line.
A line starting with `{` is JSON: `{"cmd":"set","size":64}`, `{"cmd":"set","key":"size","value":64}`, `{"cmd":"get","key":"size"}`, `{"cmd":"load","path":"x.toml"}`.

| command | effect |
| --- | --- |
| `set <key> <value>`, `set k=v ...`, or bare `k=v ...` | change config |
| `get <key>`, `show` | read config |
| `load [path]` | apply a toml file (default `./worldgend.toml`) |
| `dump` | `{"toml":"..."}` of the effective config |
| `run [k=v ...]` | generate, blocking; config persists afterward |
| `fetch` | download Mojang's server jar for the configured `mc_version` |
| `ping`, `quit` | |

Replies are `{"ok":true,"cmd":...}` or `{"ok":false,"error":"...","code":N}`; a bad command never ends the session.
During `run`, about once per second: `{"event":"progress","completed","total","elapsed_ms","percent","chunks_per_s"}`
(off with `--no-progress`), then `{"ok":true,"event":"result","cmd":"run","chunks","failed","total_ms","chunks_per_s","ms_per_chunk","mspc":[...],"elapsed_s","log","config"}`.

## Exit codes

| code | meaning |
| --- | --- |
| 0 | ok |
| 2 | bad config, flag, or toml |
| 3 | Java 25+ is missing |
| 4 | generation finished with failed chunks, or no result |
| other | the engine's own exit code |

A session exits with the code of its last run (0 if none ran).

## Test

`./build.sh && python3 -m unittest test_wrapper`. Python is only for the tests; they swap the engine child for a fake via `WORLDGEND_ENGINE_CMD`, so no chunks are generated.
