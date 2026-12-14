#!/usr/bin/env python3
"""Run isolated, alternating Orion comparisons. Linux, JDK 25, official server bundle.

  python3 findings/run_orion510.py --tag pairs --tile 16 --rounds 4
  python3 findings/run_orion510.py --tag flight --mode jfr --tile 16
  python3 findings/run_orion510.py --tag maps --mode light --tile 16 --rounds 2
  python3 findings/run_orion510.py --tag parity --mode check --tile 2 --reload
  python3 findings/run_orion510.py --tag saved --mode export --tile 5 --reload

Each arm is name=scheduler [extra system properties]. A fresh directory and JVM
are required per execution. Every completed run is checked before filing.
Digest differences fail the comparison unless --allow-drift is requested.
"""
import argparse
from collections import Counter
from datetime import datetime, timezone
import csv
import hashlib
import json
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys
import time
from zipfile import ZipFile

from probe_headless_compat import reload_world, stop, wait_for_file
from run_mc263_profile import ROOT, MOJANG_DIR, sample_threads, group_of, gc_stats, append_csv

DEFAULT_ARMS = 'base=orion5.9;candidate=orion5.10'
HEADER_FLAGS = {'-XX:+UseCompactObjectHeaders': 'true', '-XX:-UseCompactObjectHeaders': 'false'}
QUANTILES = ('min', 'p1', 'p25', 'p50', 'p75', 'p99', 'max')
VERIFY_FIELDS = ('volumeVerified', 'materialVerified', 'climateVerified', 'gridVerified', 'layersVerified',
                 'vectorWidth', 'vectorVerified', 'structureVerified', 'cellVerified', 'skyVerified', 'rockVerified', 'surfaceWrites', 'gradientVerified')


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def source_digest(root):
    """Identify the engine and launcher independently of the output path and build label."""
    code = root / 'src/main'
    files = [root / 'build.gradle.kts', root / 'run_direct.py']
    for extension in ('*.kt', '*.java'):
        files.extend(sorted(code.rglob(extension)))
    require(len(files) > 2, f'No WorldgenD sources in {root}')
    digest = hashlib.sha256()
    for path in files:
        digest.update(path.relative_to(root).as_posix().encode() + b'\0')
        digest.update(hashlib.sha256(path.read_bytes()).digest())
    return digest.hexdigest()


def vm_layout(log, command):
    values = dict(re.findall(r'^\s*(?:bool|intx?|size_t)\s+(\w+)\s+:?=\s+(\S+)', log, re.MULTILINE))
    requested = [HEADER_FLAGS[item] for item in command if item in HEADER_FLAGS]
    active = values.get('UseCompactObjectHeaders')
    require(active in ('true', 'false'), 'JVM did not report UseCompactObjectHeaders')
    require(not requested or requested == [active], 'Object header mode differs from the requested mode')
    return dict(compact_headers=active, compressed_oops=values['UseCompressedOops'],
                compressed_classes=values['UseCompressedClassPointers'],
                object_alignment=int(values['ObjectAlignmentInBytes']), max_heap_bytes=int(values['MaxHeapSize']))


def live_heap(file):
    text = file.read_text()
    total = re.findall(r'^Total\s+(\d+)\s+(\d+)\s*$', text, re.MULTILINE)
    require(len(total) == 1, 'Missing live heap histogram total')
    instances, size = map(int, total[0])
    entries = re.findall(r'^\s*\d+:\s+(\d+)\s+(\d+)\s+(\S+)', text, re.MULTILINE)
    require(sum(int(n) for n, _, _ in entries) == instances and sum(int(b) for _, b, _ in entries) == size,
            'Class rows disagree with the live heap total')
    fillers = [(int(n), int(b)) for n, b, name in entries if 'jdk.internal.vm.Filler' in name]
    objects, filler = sum(n for n, _ in fillers), sum(b for _, b in fillers)
    return dict(live_objects=instances, live_bytes=size, filler_objects=objects, filler_bytes=filler,
                non_filler_objects=instances - objects, non_filler_bytes=size - filler)


def diskstats(device):
    if not device:
        return {}
    for line in Path('/proc/diskstats').read_text().splitlines():
        values = line.split()
        if values[2] == device:
            return {k: int(values[i]) for k, i in (
                ('writes', 7), ('sectors', 9), ('write_ms', 10), ('flushes', 18), ('flush_ms', 19))}
    raise ValueError(f'Device absent from /proc/diskstats: {device}')


def cpu_delta(before, after):
    times = Counter()
    for tid, (name, seconds) in after.items():
        times[group_of(name)] += seconds - before.get(tid, ('', 0))[1]
    return {k + '_cpu_s': round(times[k], 2) for k in ('worker', 'poll', 'gc', 'io', 'jit', 'other')}


def process_memory(pid):
    """Linux counts resident pages separately from heap occupancy and allocation traffic."""
    status = Path(f'/proc/{pid}/status').read_text()
    return {key: int(n) for key, n in re.findall(r'^(VmRSS|VmHWM|VmSwap):\s+(\d+) kB', status, re.MULTILINE)}


def execute(work, command, args):
    result = work / 'orion_result.txt'
    progress = work / 'progress.log'
    crash = work / 'main_crash.txt'
    seen, before, after = {}, {}, {}
    start_ns = end_ns = last_sample = prev_size = 0
    changed = time.monotonic()
    (work / 'command.json').write_text(json.dumps(command, indent=2))
    with (work / 'stdout.log').open('w') as log:
        process = subprocess.Popen(command, cwd=work, stdout=log, stderr=subprocess.STDOUT,
                                   start_new_session=True)
        try:
            while True:
                now = time.monotonic()
                if crash.exists():
                    raise RuntimeError(crash.read_text())
                text = result.read_text() if result.exists() else ''
                require('THREW:' not in text, text)
                if 'fill() starting' in text and not start_ns:
                    require(f'fill() starting, target={(16 * args.tile)**2}\n' in text, text)
                    start_ns = result.stat().st_mtime_ns
                    initial = process_memory(process.pid)
                    sample_threads(process.pid, before)
                    disk = diskstats(args.device)
                    changed = now
                if start_ns and not end_ns and now - last_sample > 1:
                    sample_threads(process.pid, seen)
                    last_sample = now
                if not end_ns and 'regionFileVersion ' in text:
                    end_ns = result.stat().st_mtime_ns
                    final = process_memory(process.pid)
                    sample_threads(process.pid, seen)
                    after = {k: v - disk[k] for k, v in diskstats(args.device).items()}
                    if args.mode == 'jfr':
                        subprocess.run(['jcmd', str(process.pid), 'JFR.dump', 'name=flight',
                                        f'filename={work / "profile.jfr"}'], check=True, stdout=log)
                        require((work / 'profile.jfr').stat().st_size > 0, 'Empty JFR')
                if end_ns and (work / 'completed').exists():
                    if args.mode == 'histogram':
                        # jcmd requests a full collection. The timed interval and worker readings are closed.
                        with (work / 'live.txt').open('w') as output:
                            subprocess.run(['jcmd', str(process.pid), 'GC.class_histogram'], check=True,
                                           stdout=output, stderr=log, timeout=args.timeout)
                    break
                require(process.poll() is None, f'JVM exited {process.returncode}, see {work}')
                size = progress.stat().st_size if progress.exists() else 0
                if size != prev_size:
                    changed, prev_size = now, size
                require(now - changed < args.timeout, f'No progress for {args.timeout}s in {work}')
                time.sleep(0.08)
        finally:
            stop(process)
    (work / 'window.txt').write_text(f'{start_ns // 1000000} {end_ns // 1000000}\n')
    start = datetime.fromtimestamp(start_ns / 1e9, timezone.utc).isoformat(timespec="milliseconds")
    stats = cpu_delta(before, seen)
    stats.update(start_rss_kib=initial.get('VmRSS', ''), end_rss_kib=final.get('VmRSS', ''),
                 process_peak_rss_kib=final.get('VmHWM', ''), end_swap_kib=final.get('VmSwap', ''))
    return text, stats, after, start


def verify_light_counts(fields, dimension):
    sky = int(fields['skyCopies'])
    require(int(fields['blockCopies']) > 0 and sky == int(fields['topCopies']), 'Invalid light map counts')
    if dimension == 'overworld':
        require(sky > 0, 'No sky light maps counted in the Overworld')
    elif dimension == 'the_nether':
        require(sky == 0, 'Unexpected sky light maps in the Nether')


def verify(work, text, scheduler, args, *, legacy=False):
    log = (work / 'stdout.log').read_text()
    require('Active GC(s): PS MarkSweep, PS Scavenge' in log, 'Unexpected GC')
    require(f'mojang-{args.version.replace(".", "-")}-server/server.jar' in log, 'Unexpected jar')
    properties = (work / 'servers/.run/server.properties').read_text().splitlines()
    require(f'level-seed={args.seed}' in properties, 'World seed mismatch')
    chunks = (16 * args.tile) ** 2
    require(text.startswith(f'scheduler={scheduler} ok={chunks} failed=0 totalMs='), text)
    settings = {flag.split('=', 1)[0]: flag.split('=', 1)[1] for flag in json.loads(
        (work / 'command.json').read_text()) if flag.startswith('-D') and '=' in flag}
    starts = settings.get('-Dorion.structureStarts', 'parallel')
    expected = [f'backgroundPool parallelism={args.workers} ', 'stalls count=0\n', 'leakedCells=0 ',
                'areaLock=greedy', f'structureStarts={starts}', 'serverTasks mode=drain',
                'stagePatch transformed=', 'dispatcherResort allLevels patched=true',
                'regionFileVersion id=4', 'inFlightWrites=0 ']
    if legacy:
        require(scheduler == 'orion5.9' and 'workerStats ' not in text, 'Expected the original 5.9 checkout')
    else:
        expected.append(f'worldgen dimension=minecraft:{args.dimension} seed={args.seed} maxInFlight={args.window}')
    if args.version == '26.3':
        expected.append('noiseCell not_applicable')
        if settings.get('-Dorion.stage.surfaceColumn', 'true') == 'true':
            expected.append('surfaceColumn:MaterialSystem')
    if scheduler == 'orion5.10':
        expected.append('terrainPatch aquifer=' if args.version == '26.3' else 'terrainPatch not_applicable')
    if '-Dorion.deterministicFeatures' in settings:
        expected.extend(['featuresDone=', 'kickFailures=0', 'stuckGates=0'])
    else:
        require('featuresDone=' not in text, 'Unexpected feature gates')
    if args.mode == 'check':
        expected.append('overlapViolations=0')
        if args.order != 'natural':
            expected.append('orderViolations=0')
    for term in expected:
        require(term in text, f'Missing {term} in {text}')
    require(not re.search(r'failed=\[[^\]]|(?:Mismatches|Violations)=[1-9]', text), text)
    fields = dict(re.findall(r'(\w+)=([-\w.]+)', text))
    require(int(fields['pending']) <= 1, text)
    if (scheduler == 'orion5.10' and args.version == '26.3'
            and settings.get('-Dorion.terrain.verify') == 'true'
            and settings.get('-Dorion.terrain.volume', 'true') == 'true'):
        require(int(fields['volumeVerified']) > 0, 'No noise values checked')
    if not legacy:
        require(int(fields['workerCpuNs']) > 0 and int(fields['workerBytes']) > 0, 'No worker readings')
    if settings.get('-Dorion.lightAllocation') == 'true':
        verify_light_counts(fields, args.dimension)
        if args.version == '26.3' and args.dimension == 'overworld':
            pages = (scheduler == 'orion5.10' and settings.get('-Dorion.terrain.layers', 'true') == 'true'
                     and settings.get('-Dorion.lightSwap', 'off') == 'off')
            tops = pages and settings.get('-Dorion.terrain.tops', 'true') == 'true'
            require((int(fields['pageCopies']) > 0) == pages, text)
            require((int(fields['topPageCopies']) > 0) == tops, text)
    for field in ('pressure', 'maxPendingWrites', 'ringCapacity', 'maxIoWorkers'):
        key = f'-Dorion.c1gc.{field}'
        if key in settings:
            require(float(fields[field]) == float(settings[key]), f'{key} was not applied')
    if '-Dworldgen.syncChunkWrites' in settings:
        require(fields['syncChunkWrites'] == settings['-Dworldgen.syncChunkWrites'], 'Unexpected write mode')
    require(f"sync-chunk-writes={fields['syncChunkWrites']}" in properties, text)
    if args.tile >= 16 and args.version == '26.3' and args.dimension == 'overworld':
        require(fields['armed'] == 'true', 'C1GC did not arm')

    if fields['armed'] == 'true':
        side = 16 * args.tile
        require(int(fields['persisted']) == (side - 12) * side, text)
        require(fields['persisted'] == fields['detached'] == fields['quarantined']
                and int(fields['unreclaimed']) == 0, text)
    require(int(fields['peakPendingWrites']) <= int(fields['maxPendingWrites']), text)
    if not legacy:
        require(int(fields['peakDeferredSnapshots']) <= 64, text)
    require(int(fields['ioQueueOccupancy']) == 0, text)
    return fields


def digests(work, kind, args):
    lines = (work / f'{kind}.hist').read_text().splitlines()
    result = {}
    for line in lines:
        x, z, digest, *_ = line.split()
        require(re.fullmatch('[0-9a-f]{64}', digest), f'Bad digest in {line}')
        result[int(x), int(z)] = digest
    side = 16 * args.tile
    lo = args.shift - side // 2
    need = {(x, z) for x in range(lo, lo + side) for z in range(lo, lo + side)}
    require(result.keys() == need and len(lines) == len(need), f'Wrong {kind} coordinates')
    return result


def reload_targets(args):
    # Exercise the last normally evicted column, the first retained column,
    # and two more inside the generated square. The retention radius is 12.
    end = args.shift + 8 * args.tile
    start = args.shift - 8 * args.tile
    return [(x, args.shift) for x in (start + 2, end - 13, end - 12, end - 3)]


def runtime_classpath():
    return subprocess.check_output(['./gradlew', '-q', '--console=plain', 'printRuntimeClasspath'],
                                   cwd=ROOT, text=True, stderr=subprocess.DEVNULL).splitlines()[-1]


def inspect_region(cp, servers, world, work, args, x, z, side, *, digest=True, sample=False):
    inspection = work / 'inspection'
    inspection.mkdir()
    report = inspection / 'saved_chunks.txt'
    version = {'26.3': 5023, '26.1.1': 4788}[args.version]
    digests = [f'-Dworldgen.savedDigests={work / "saved.csv"}'] if digest else []
    if sample:
        require(digest, 'Block samples require the saved digest reader')
        digests.append(f'-Dworldgen.sampleBlocks={work / "positions.gz"}')
    wait_for_file(['java', '-Xmx1g', f'-Dworldgen.dimension={args.dimension}',
                   *digests, '-cp', cp, 'io.github.eath1283.worldgend.SavedWorldProbe',
                   str(servers), str(world), str(x), str(z), str(side), str(version),
                   str(report)], inspection, report, args.timeout)
    require(report.read_text().strip() == f'ok={side ** 2} failed=0 dataVersion={version}',
            report.read_text())


def inspect_save(work, jar, args):
    world = work / 'servers/.run/headless'
    lo = args.shift - 8 * args.tile
    inspect_region(runtime_classpath(), work / 'servers', world, work, args, lo, lo, 16 * args.tile,
                   digest=args.mode == 'check')
    if args.reload:
        targets = reload_targets(args)
        reload_world(jar, world, work / 'reload', args, targets=targets)
        return len(targets)
    return 0


def saved_digests(folder, positions):
    with (folder / 'saved.csv').open() as stream:
        rows = list(csv.DictReader(stream))
    result = {(int(s['x']), int(s['z'])): s for s in rows}
    require(len(result) == len(rows) and result.keys() == positions, 'Saved coordinates differ from generation')
    return result


def compare_chunks(row, work, reference, args):
    actual = None
    for kind in ('blocks', 'biomes'):
        data = digests(work, kind, args)
        if actual is None:
            actual = saved_digests(work, data.keys())
        changed = [p for p in data if data[p] != actual[p]['decoded_' + kind]]
        row['roundtrip_' + kind + '_diffs'] = len(changed)
        if changed:
            print(f'{kind} changed on disk in {len(changed)} chunks including {changed[:4]}', flush=True)
        ref = data if work == reference else digests(reference, kind, args)
        bad = [p for p in data if ref[p] != data[p]]
        row['live_' + kind + '_diffs'] = len(bad)
        if bad:
            print(f'{kind} differs live at {len(bad)} chunks including {bad[:4]}', flush=True)
        row[kind + '_sha256'] = hashlib.sha256(''.join(data[k] for k in sorted(data)).encode()).hexdigest()
    ref = actual if work == reference else saved_digests(reference, actual.keys())
    row['poi_chunks'] = sum(bool(v['poi']) for v in actual.values())
    for name in ('poi_expected', 'poi_records', 'poi_mismatches', 'start_records', 'reference_records',
                 'structure_pieces', 'fortress_pieces'):
        row[name] = sum(int(v[name]) for v in actual.values())
    row['poi_index_diffs'] = sum(int(v['poi_mismatches']) > 0 for v in actual.values())
    if row['poi_index_diffs']:
        print(f"POI records disagree with blocks in {row['poi_index_diffs']} chunks", flush=True)
    for kind in ('states', 'biomes', 'heightmaps', 'light', 'poi', 'starts', 'references', 'structure_layout'):
        different = [p for p in actual if actual[p][kind] != ref[p][kind]]
        row['saved_' + kind + '_diffs'] = len(different)
        if different:
            print(f'{kind} differs on disk at {len(different)} chunks including {different[:4]}', flush=True)


def run_one(args, label, arm, scheduler, extra, reference):
    work = args.output / label
    work.mkdir()
    (work / 'servers').mkdir()
    jar = MOJANG_DIR / f'mojang-{args.version.replace(".", "-")}-server.jar'
    with ZipFile(jar) as bundle:
        require(bundle.read('META-INF/versions.list').decode().split('\t')[1] == args.version,
                'Bundle version mismatch')
    (work / 'servers' / jar.name).symlink_to(jar)
    legacy = args.baseline_root is not None and scheduler == 'orion5.9'
    root = args.baseline_root if legacy else ROOT
    source = source_digest(root)
    (work / 'build').symlink_to(root / 'build', target_is_directory=True)
    check = args.mode == 'check'
    save = args.mode in ('check', 'export')
    command = [
        sys.executable, str(root / 'run_direct.py'), f'-Xms{args.heap}', f'-Xmx{args.heap}',
        '-XX:+AlwaysPreTouch', '-XX:+UseParallelGC', '-XX:+PrintFlagsFinal', f'-Dmax.bg.threads={args.workers}',
        '-javaagent:build/libs/orion-agent.jar', '-Dorion.patchReentrancy=true',
        '-Dorion.patchStructureGenState=true', '-Dorion.patchParallelSteps=true', '-Dorion.workerStats=true',
        f'-Dworldgen.dimension={args.dimension}', f'-Dscheduler={scheduler}', f'-Dorion.maxinflight={args.window}', f'-Dmosaic.tile={args.tile}',
        f'-Dsaveworld={str(save).lower()}', f'-Duser.dir={work}',
        f'-Dworldgen.progressfile={work / "progress.log"}', f'-Dworldgen.completionfile={work / "completed"}',
        f'-Xlog:gc:file={work / "gc.log"}:time,uptime,level,tags', *extra,
    ]
    if save:
        command.append(f'-Dworldgen.savereport={work / "save.txt"}')
    if args.seed != 69:
        command.append(f'-Dworldgen.seed={args.seed}')
    if check:
        if args.order != 'natural':
            command.append(f'-Dorion.deterministicFeatures={args.order}')
            if not any(flag.startswith('-Dorion.patchWorldgenLight=') for flag in extra):
                command.append('-Dorion.patchWorldgenLight=true')
        command.extend(['-Dworldgen.verifyPoiWrites=true',
                        '-Dorion.parallelSteps.verify=true', f'-Dorion.targetShift={args.shift}',
                        f'-Ddescribe.histogramfile={work / "blocks.hist"}',
                        f'-Ddescribe.biomefile={work / "biomes.hist"}'])
        if not any(flag.startswith('-Dorion.c1gc.pressure=') for flag in extra):
            command.append('-Dorion.c1gc.pressure=0')
    elif args.mode == 'trace':
        command.append(f'-Dorion.trace={work / "trace"}')
    elif args.mode == 'jfr':
        command.append('-XX:StartFlightRecording=name=flight,settings=profile')
    elif args.mode == 'light':
        command.append('-Dorion.lightAllocation=true')
    elif args.mode == 'resident':
        command.append(f'-Dorion.liveHistogram={work / "live.txt"}')
    print(time.strftime('%FT%T'), label, flush=True)
    text, cpu, disk, start = execute(work, command, args)
    f = verify(work, text, scheduler, args, legacy=legacy)
    require(source == source_digest(root), f'Sources changed during {label}')
    if legacy:
        for name in ('workerCpuNs', 'workerBytes', 'totalBytes', 'workerThreads', 'retiredWorkers',
                     'deferredSnapshots', 'peakDeferredSnapshots'):
            f[name] = ''
    young, full, live = gc_stats(work / 'gc.log')
    progress = [tuple(map(int, line)) for line in re.findall(r'completed=(\d+) total=\d+ elapsedMs=(\d+)',
                                                            (work / 'progress.log').read_text())]
    require(progress and progress[-1][0] == int(f['ok']), 'Missing final progress')
    intervals = [(b[1] - a[1], a[0], b[0]) for a, b in zip(progress, progress[1:])]
    slow_ms, slow_from, slow_to = max(intervals)
    row = dict(label=label, finding=args.finding or ('#93' if check else '#92'), build=args.build,
               started_utc=start, source_sha256=source, mode=args.mode, version=args.version, scheduler=scheduler,
               arm=arm, flags=' '.join(extra), heap=args.heap, workers=args.workers, window=args.window,
               dimension=args.dimension, seed=args.seed, tile=args.tile, chunks=int(f['ok']), total_ms=int(f['totalMs']),
               fill_ms=int(f['fillMs']), flush_ms=int(f['flushMs']),
               emspc=round(int(f['totalMs']) / int(f['ok']), 5), cps=round(1000 * int(f['ok']) / int(f['totalMs']), 2),
               **{'mspc_' + name: f[name] for name in QUANTILES}, **cpu,
               young=len(young), full=len(full), pause_ms=round(sum(young) + sum(full), 1),
               peak_live_mb=live, peak_old_mb=f['peakOldGenUsedMb'], armed_at=f['armedAtCompletion'],
               peak_backlog=f.get('peakBacklog', ''), jvm_worker_ns=f['workerCpuNs'], jvm_worker_bytes=f['workerBytes'],
               deferred_snapshots=f['deferredSnapshots'], peak_deferred=f['peakDeferredSnapshots'],
               jvm_total_bytes=f['totalBytes'], final_workers=f['workerThreads'], retired_workers=f['retiredWorkers'],
               persisted=f['persisted'], pending_peak=f['peakPendingWrites'], throttled=f['writeThrottled'],
               slow_ms=slow_ms, slow_from=slow_from, slow_to=slow_to,
               pressure=f['pressure'], sync=f['syncChunkWrites'], stale=f['staleSubmits'], device=args.device or '',
               **{'disk_' + k: disk.get(k, '') for k in ('writes', 'sectors', 'write_ms', 'flushes', 'flush_ms')})
    row.update(vm_layout((work / 'stdout.log').read_text(), command))
    order = next((s.split('=', 1)[1] for s in command if s.startswith('-Dorion.deterministicFeatures=')),
                 'natural')
    row.update(feature_order=order, **{k: f.get(k, '') for k in ('gated', 'lightGated', 'boundaryLights', 'kicks', 'featuresDone')})
    if scheduler == 'orion5.10' and HEADER_FLAGS.keys().isdisjoint(command):
        require(row['compact_headers'] == 'true', 'The 5.10 ParallelGC launch did not enable compact headers')
    if args.mode in ('histogram', 'resident'):
        row.update(live_heap(work / 'live.txt'))
    if save:
        report = dict(re.findall(r'(\w+)=(\d+)', (work / 'save.txt').read_text()))
        require(int(report['poiLevels']) == 3, report)
        row.update(shift=args.shift, reloaded=args.reload, save_ms=int(report['saveMs']),
                   poi_sync_ms=report['poiSyncMs'])
        row['reload_chunks'] = inspect_save(work, jar, args)
        row['validated_chunks'] = row['chunks']
    if check:
        require(report['poiPendingAfter'] == '0', report)
        row.update(reference=reference.name, **{k: f.get(k, '') for k in VERIFY_FIELDS},
                   poi_writes=report['poiWrites'], poi_pending_before=report['poiPendingBefore'],
                   poi_pending_after=report['poiPendingAfter'])
        compare_chunks(row, work, reference, args)
    elif save:
        elapsed = row['total_ms'] + row['save_ms']
        row.update(with_save_ms=elapsed, with_save_emspc=round(elapsed / row['chunks'], 5),
                   with_save_cps=round(1000 * row['chunks'] / elapsed, 2))
    if args.mode == 'light':
        for key in ('sky', 'block', 'top', 'page'):
            row[key + '_copies'] = int(f[key + 'Copies'])
            row[key + '_bytes'] = int(f[key + 'Bytes'])
        row['top_page_copies'] = int(f['topPageCopies'])
        row['top_page_bytes'] = int(f['topPageBytes'])
        sites = ('sky', 'block', 'top', 'page', 'top_page')
        row['map_clone_bytes'] = sum(row[key + '_bytes'] for key in sites)
        if not int(row['retired_workers']):
            require(row['map_clone_bytes'] <= int(row['jvm_worker_bytes']), 'Map bytes exceed worker total')
    (work / 'row.json').write_text(json.dumps(row, indent=2))
    table = {'check': 'checks.csv', 'export': 'exports.csv', 'light': 'light.csv',
             'histogram': 'histogram.csv', 'resident': 'resident.csv'}.get(args.mode, 'runs.csv')
    append_csv(args.output / table, [row])
    print(f"{label}: {row['total_ms']}ms, {row['cps']} CPS, worker {row['worker_cpu_s']}s, "
          f"flush {row['flush_ms']}ms, {row['persisted']} persisted", flush=True)
    if check:
        differences = {k: v for k, v in row.items() if k.endswith('_diffs') and v and
                       (not args.allow_drift or k.startswith(('roundtrip_', 'poi_index_')))}
        require(not differences, f'Parity check failed in {label}: {differences}')
    if not args.keep and not save:
        shutil.rmtree(work / 'servers')


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--tag', required=True)
    p.add_argument('--output', type=Path, default=ROOT / 'build/orion510')
    p.add_argument('--build', default='local', help='Build label for the published table')
    p.add_argument('--baseline-root', type=Path,
                   help='Run the 5.9 arm with the original WorldgenD checkout (82e95fa) in this directory')
    p.add_argument('--finding', help='Finding number including #, e.g. "#92"')
    p.add_argument('--arms', default=DEFAULT_ARMS)
    p.add_argument('--mode', choices=['ab', 'trace', 'jfr', 'light', 'check', 'export', 'histogram', 'resident'],
                   default='ab', help='export times the final save, check compares worlds. After timing, resident '
                   'counts live objects with the server held, histogram after handing the server back.')
    p.add_argument('--tile', type=int, default=5)
    p.add_argument('--rounds', type=int, default=1)
    p.add_argument('--first-round', type=int, default=1,
                   help='Start at this round number, preserving the reversal on even timing rounds')
    p.add_argument('--workers', type=int, default=7)
    p.add_argument('--heap', default='16g')
    p.add_argument('--window', type=int, default=32)
    p.add_argument('--seed', type=int, default=69)
    p.add_argument('--dimension', choices=['overworld', 'the_nether', 'the_end'], default='overworld')
    p.add_argument('--shift', type=int, help='Shift both coordinates in check mode (default 100 chunks)')
    p.add_argument('--order', choices=['region', 'closure', 'natural'],
                   help='Check mode feature order. Natural uses the ordinary parallel path. Default region.')
    p.add_argument('--version', choices=['26.3', '26.1.1'], default='26.3')
    p.add_argument('--device', help='Whole disk for /proc/diskstats, e.g. vda')
    p.add_argument('--reload', action='store_true')
    p.add_argument('--allow-drift', action='store_true',
                   help='Allow differences between worlds, still enforce round trips and POI consistency')
    p.add_argument('--timeout', type=int, default=600, help='Seconds without progress')
    p.add_argument('--keep', action='store_true', help='Keep generated worlds for timing runs')
    args = p.parse_args()
    if args.baseline_root:
        args.baseline_root = args.baseline_root.resolve()
        if (args.mode != 'ab' or args.version != '26.3' or args.dimension != 'overworld'
                or args.arms != DEFAULT_ARMS or args.baseline_root == ROOT):
            p.error('The original 5.9 comparison requires a separate checkout, default arms and 26.3 Overworld AB')
    if args.finding and not re.fullmatch(r'#[1-9][0-9]*', args.finding):
        p.error('Use a finding number such as "#92"')
    if not -(1 << 63) <= args.seed < (1 << 63):
        p.error('The server needs a signed 64-bit seed')
    if args.mode != 'check' and (args.shift is not None or args.allow_drift or args.order):
        p.error('Shifts, feature ordering and drift controls require --mode check')
    if args.order is None:
        args.order = 'region'
    if args.shift is None:
        args.shift = 100 if args.mode == 'check' else 0
    if args.reload and args.mode not in ('check', 'export'):
        p.error('Reload requires --mode check or --mode export')
    if min(args.tile, args.first_round, args.rounds, args.workers, args.window, args.timeout) <= 0:
        p.error('Expected positive counts')
    args.output = args.output.resolve()
    args.output.mkdir(exist_ok=True, parents=True)
    arms = []
    for spec in args.arms.split(';'):
        name, _, flags = spec.partition('=')
        if not flags.strip() or any(name == existing[0] for existing in arms):
            p.error('Give each arm a unique name and a scheduler')
        scheduler, *extra = shlex.split(flags)
        if scheduler not in ('orion5.9', 'orion5.10') or any(
                flag not in HEADER_FLAGS and not flag.startswith(('-Dorion.', '-Dworldgen.syncChunkWrites='))
                for flag in extra):
            p.error('Expected a v5.9 or v5.10 arm with Orion, sync-write or compact header flags')
        if sum(flag in HEADER_FLAGS for flag in extra) > 1:
            p.error('Specify one object header mode per arm')
        if any(flag.startswith('-Dorion.maxinflight=') for flag in extra):
            p.error('Pass --window for the common admission window')
        if any(flag.startswith('-Dorion.targetShift=') for flag in extra):
            p.error('Pass --shift for the common check coordinates')
        orders = [f.split('=', 1)[1] for f in extra if f.startswith('-Dorion.deterministicFeatures=')]
        if orders and (args.mode != 'ab' or orders not in (['region'], ['closure'])):
            p.error('Specify region or closure once per AB arm, or use --order for common check ordering')
        if not all(re.fullmatch(r'[a-zA-Z0-9_.-]+', s) for s in (name, args.tag)):
            p.error('Use simple tags and arm names')
        arms.append((name, scheduler, extra))
    for n in range(args.first_round, args.first_round + args.rounds):
        for arm, scheduler, extra in (arms if n % 2 or args.mode == 'check' else reversed(arms)):
            prefix = f'{args.tag}_t{args.tile}_r{n}_'
            run_one(args, prefix + arm, arm, scheduler, extra, args.output / (prefix + arms[0][0]))


if __name__ == '__main__':
    main()
