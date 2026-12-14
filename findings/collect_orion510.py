#!/usr/bin/env python3
"""Summarize the isolated run directories written by run_orion510.py.

python3 findings/collect_orion510.py --output build/summary build/orion510
Use --register on the published CSVs to update the shared tables idempotently.
"""
import argparse
from collections import Counter, defaultdict
import csv
from datetime import datetime
import json
from pathlib import Path
import re
from statistics import median
import subprocess

from collect_orion59 import append_missing
from run_mc263_profile import GC_LINE
from run_orion510 import HEADER_FLAGS, live_heap

HERE = Path(__file__).resolve().parent
QUANTILES = ('min', 'p1', 'p25', 'p50', 'p75', 'p99', 'max')
WORKLOAD = ('build', 'mode', 'version', 'dimension', 'seed', 'tile', 'chunks', 'heap', 'workers', 'window')


def read(path):
    with path.open(newline='') as source:
        yield from csv.DictReader(source)


def write(path, rows):
    if not rows:
        return
    fields = dict.fromkeys(key for row in rows for key in row)
    with path.open('w', newline='') as sink:
        writer = csv.DictWriter(sink, fieldnames=list(fields), lineterminator='\n')
        writer.writeheader()
        writer.writerows(rows)


def stages(folder):
    # Same decomposition as critpath_analysis.py, streaming even for long traces.
    stats = defaultdict(Counter)
    for row in read(folder / 'trace.steps.csv'):
        times = {key[:-3]: int(value) for key, value in row.items() if value and key.endswith('_us')}
        if 'end' not in times:
            raise ValueError(f'Incomplete trace in {folder}')
        submitted = times['submit']
        ready = times.get('ready', submitted)
        start = times.get('start', ready)
        locked = times.get('locked', start)
        body_end = times['body_end']
        stats[row['status']].update(count=1, area=ready - submitted, queue=start - ready, lock=locked - start,
                                    body=body_end - locked, tail=times['end'] - body_end)
    for name, counts in sorted(stats.items()):
        yield dict(label=folder.name, status=name, count=counts['count'],
                   **{k + '_s': v / 1e6 for k, v in counts.items() if k != 'count'})


def intervals(folder):
    previous = 0
    for line in (folder / 'progress.log').read_text().splitlines():
        m = re.search(r'completed=(\d+) total=\d+ elapsedMs=(\d+)', line)
        if m:
            elapsed = int(m[2])
            yield dict(label=folder.name, completed=m[1], elapsed_ms=elapsed, interval_ms=elapsed - previous)
            previous = elapsed


def gc_events(folder):
    """Select pauses by completion timestamp, using the same timed window as JFR."""
    start, end = map(int, (folder / 'window.txt').read_text().split())
    for line in (folder / 'gc.log').read_text().splitlines():
        match = GC_LINE.search(line)
        if not match:
            continue
        when = datetime.fromisoformat(line[1:line.index(']')])
        stamp = round(when.timestamp() * 1000)
        if start <= stamp <= end:
            yield dict(label=folder.name, elapsed_ms=stamp - start, kind=match[2], cause=match[3],
                       before_mib=int(match[4]), after_mib=int(match[5]), pause_ms=float(match[6]))


def timed_gc(row, folder):
    events = list(gc_events(folder))
    full = [e for e in events if e['kind'] == 'Full']
    row.update(timed_young=len(events) - len(full), timed_full=len(full),
               timed_pause_ms=round(sum(e['pause_ms'] for e in events), 3),
               peak_after_full_mib=max((e['after_mib'] for e in full), default=''))
    return events


def light_clones(row, counters):
    """Report direct measurements separately from JFR's weighted allocation samples."""
    result = {key: row[key] for key in ('label', 'build', 'scheduler', 'pressure', 'chunks')}
    total = 0
    sites = {'sky': 'sky', 'block': 'block', 'top': 'top', 'page': 'page'}
    if 'topPageCopies' in counters:
        sites['top_page'] = 'topPage'
    for site, key in sites.items():
        copies, size = (int(counters[key + k]) for k in ('Copies', 'Bytes'))
        if copies < 0 or size < 0 or bool(copies) != bool(size):
            raise ValueError(f'Inconsistent {site} clone counts in {row["label"]}')
        result[site + '_copies'] = copies
        result[site + '_bytes'] = size
        result[site + '_bytes_per_copy'] = round(size / copies, 1) if copies else ''
        total += size
    if (result['sky_copies'] != result['top_copies'] or
            any(int(row[key]) != value for key, value in result.items()
                if key.endswith(('_copies', '_bytes'))) or total != int(row['map_clone_bytes'])):
        raise ValueError(f'Clone counts disagree with logs in {row["label"]}')
    result['map_clone_bytes'] = total
    workers = int(row['jvm_worker_bytes'])
    if not int(row['retired_workers']):
        if total > workers:
            raise ValueError(f'Clones exceed worker allocation in {row["label"]}')
        result.update(worker_bytes=workers, other_worker_bytes=workers - total,
                      clone_pct=round(100 * total / workers, 3))
    return result


def audit_result(row, folder):
    """Keep the completion evidence beside each timing, including older recordings."""
    lines = (folder / 'orion_result.txt').read_text().splitlines()

    def fields(prefix):
        record, = (line for line in lines if line.startswith(prefix))
        return dict(re.findall(r'(\w+)=([-\w.]+)', record))

    main = fields('scheduler=')
    drain = fields('c1gc ')
    pending = int(fields('serverTasks ')['pending'])
    stalls = int(fields('stalls ')['count'])
    if (main['scheduler'] != row['scheduler'] or int(main['ok']) != int(row['chunks'])
            or int(main['totalMs']) != int(row['total_ms']) or int(main['failed']) or stalls or pending > 1):
        raise ValueError(f'Incomplete or inconsistent result in {folder}')
    side = 16 * int(row['tile'])
    armed = drain['armed'] == 'true'
    expected = (side - 12) * side if armed else 0
    if (any(int(drain[k]) != expected for k in ('quarantined', 'collectible', 'detached', 'persisted'))
            or int(drain.get('PERSISTED', 0)) != expected or int(row['persisted']) != expected
            or int(drain['inFlightWrites']) or int(drain['ioQueueOccupancy'])
            or (armed and int(drain['unreclaimed']))):
        raise ValueError(f'Incomplete or inconsistent write drain in {folder}')
    row.update(failed_chunks=int(main['failed']), stalls=stalls, pending_server_tasks=pending,
               armed=armed, detached=int(drain['detached']), in_flight_writes=int(drain['inFlightWrites']),
               ring_capacity=drain.get('ringCapacity', ''), io_workers_max=drain.get('maxIoWorkers', ''),
               write_limit=drain['maxPendingWrites'])
    # The older sampler stopped at arming. Its initial zero on a pressure-0 run is unmeasured.
    if 'peakBacklog' not in drain:
        row['old_gen_sampling'] = 'until armed'
        if int(drain['armedAtCompletion']) == 0:
            row['peak_old_mb'] = ''
    else:
        row['old_gen_sampling'] = 'through fill'
    if row['mode'] == 'check':
        for line in lines:
            if line.startswith('terrainPatch '):
                row.update(re.findall(r'(\w+Verified|surfaceWrites|vectorWidth)=(\d+)', line))
    if row['mode'] == 'light':
        return light_clones(row, fields('lightAllocation '))


def pairs(rows):
    """Pair the default base and candidate arms within a round, preserving both run labels."""
    by_name = {r['label']: r for r in rows if r['mode'] in ('ab', 'export')}
    for label, left in by_name.items():
        if not label.endswith('_base') or left['scheduler'] != 'orion5.9':
            continue
        right = by_name.get(label.removesuffix('base') + 'candidate')
        if not right or right['scheduler'] != 'orion5.10':
            continue
        if any(str(left[k]) != str(right[k]) for k in WORKLOAD):
            raise ValueError(f'The arms have different workloads: {label} and {right["label"]}')
        a, b = int(left['total_ms']), int(right['total_ms'])
        first = ''
        if left.get('started_utc') and right.get('started_utc'):
            first = min((left, right), key=lambda r: r['started_utc'])['scheduler']
        tag = label.rsplit(f'_t{left["tile"]}_r', 1)[0]
        result = dict(base=label, candidate=right['label'], first=first, tag=tag,
                      base_flags=left.get('flags', ''), candidate_flags=right.get('flags', ''),
                      base_compact_headers=left.get('compact_headers', ''),
                      candidate_compact_headers=right.get('compact_headers', ''),
                      base_source=left.get('source_sha256', ''), candidate_source=right.get('source_sha256', ''),
                      **{k: left[k] for k in WORKLOAD},
                      base_ms=a, candidate_ms=b, time_saved_pct=round(100 * (a - b) / a, 3),
                      rate_gain_pct=round(100 * (a - b) / b, 3))
        if left['mode'] == 'export':
            x, y = int(left['with_save_ms']), int(right['with_save_ms'])
            if x != a + int(left['save_ms']) or y != b + int(right['save_ms']):
                raise ValueError(f'Total time including save disagrees with timers: {label}')
            result.update(base_with_save_ms=x, candidate_with_save_ms=y,
                          with_save_time_saved_pct=round(100 * (x - y) / x, 3),
                          with_save_rate_gain_pct=round(100 * (x - y) / y, 3))
        for field, name in [('worker_cpu_s', 'worker_cpu_saved_pct'),
                            ('jvm_worker_bytes', 'worker_bytes_saved_pct'),
                            ('jvm_total_bytes', 'jvm_bytes_saved_pct')]:
            if not left.get(field) or not right.get(field):
                continue
            if field == 'jvm_worker_bytes' and any(int(r['retired_workers']) for r in (left, right)):
                continue
            result[name] = round(100 * (1 - float(right[field]) / float(left[field])), 3)
        yield result


def effects(comparisons):
    """Summarize paired relative changes, keeping configurations and run order distinct."""
    fields = ('tag', *WORKLOAD, 'base_flags', 'candidate_flags', 'base_source', 'candidate_source',
              'base_compact_headers', 'candidate_compact_headers')
    groups = defaultdict(list)
    for pair in comparisons:
        groups[tuple(str(pair[k]) for k in fields)].append(pair)
    for key, group in sorted(groups.items()):
        row = dict(zip(fields, key), pairs=len(group),
                   faster=sum(p['candidate_ms'] < p['base_ms'] for p in group))
        for name in ('time_saved_pct', 'rate_gain_pct', 'worker_cpu_saved_pct', 'worker_bytes_saved_pct',
                     'jvm_bytes_saved_pct',
                     'with_save_time_saved_pct', 'with_save_rate_gain_pct'):
            values = [p[name] for p in group if name in p]
            if values:
                row['n_' + name] = len(values)
                row['min_' + name] = min(values)
                row['median_' + name] = round(median(values), 3)
                row['max_' + name] = max(values)
        for version, arm in [('orion5.9', 'base'), ('orion5.10', 'candidate')]:
            values = [p['rate_gain_pct'] for p in group if p['first'] == version]
            row[arm + '_first_n'] = len(values)
            if values:
                row[arm + '_first_median_rate_gain_pct'] = round(median(values), 3)
        yield row


def header_pairs(rows):
    """Keep the scheduler fixed while toggling the header layout in a fresh JVM."""
    groups = defaultdict(dict)
    for row in rows:
        flags = row['flags'].split()
        selected = [HEADER_FLAGS[f] for f in flags if f in HEADER_FLAGS]
        if row['mode'] not in ('ab', 'histogram', 'resident', 'light') or not selected:
            continue
        if selected != [row['compact_headers']]:
            raise ValueError(f'Wrong effective object header mode in {row["label"]}')
        key = (row['label'].rsplit('_', 1)[0], row['scheduler'], tuple(f for f in flags if f not in HEADER_FLAGS))
        if selected[0] in groups[key]:
            raise ValueError(f'Duplicate object header control in {key}')
        groups[key][selected[0]] = row
    for (prefix, scheduler, flags), arms in sorted(groups.items()):
        if len(arms) != 2:
            continue
        a, b = arms['false'], arms['true']
        settings = (*WORKLOAD, 'pressure', 'sync', 'source_sha256', 'max_heap_bytes',
                    'compressed_oops', 'compressed_classes', 'object_alignment')
        if any(str(a[k]) != str(b[k]) for k in settings):
            raise ValueError(f'Incompatible object header controls in {prefix}')
        t0, t1 = int(a['total_ms']), int(b['total_ms'])
        pair = dict(group=prefix, scheduler=scheduler, flags=' '.join(flags),
                    off=a['label'], on=b['label'], first='off' if a['started_utc'] < b['started_utc'] else 'on',
                    **{k: a[k] for k in settings}, off_ms=t0, on_ms=t1,
                    time_saved_pct=round(100 * (1 - t1 / t0), 3), rate_gain_pct=round(100 * (t0 / t1 - 1), 3))
        for field in ('jvm_worker_bytes', 'jvm_total_bytes', 'jvm_worker_ns', 'live_bytes', 'live_objects',
                      'filler_bytes', 'non_filler_bytes', 'non_filler_objects',
                      'timed_pause_ms', 'timed_young', 'timed_full', 'peak_after_full_mib', 'peak_old_mb',
                      'armed_at', 'persisted', 'flush_ms', 'process_peak_rss_kib', 'end_rss_kib', 'end_swap_kib'):
            if field.startswith('jvm_worker_') and any(int(r['retired_workers']) for r in (a, b)):
                continue
            for arm, r in [('off', a), ('on', b)]:
                pair[arm + '_' + field] = r.get(field, '')
            if (field in ('jvm_worker_bytes', 'jvm_total_bytes', 'jvm_worker_ns', 'live_bytes', 'non_filler_bytes',
                          'timed_pause_ms')
                    and a.get(field) and float(a[field]) and b.get(field) not in ('', None)):
                pair[field + '_saved_pct'] = round(100 * (1 - float(b[field]) / float(a[field])), 3)
        yield pair


def heap_classes(row, folder):
    path = folder / 'live.txt'
    totals = live_heap(path)
    if any(int(row[key]) != value for key, value in totals.items() if key in row):
        raise ValueError(f'Live heap totals do not match in {folder}')
    row.update(totals)
    for line in path.read_text().splitlines():
        match = re.match(r'^\s*(\d+):\s+(\d+)\s+(\d+)\s+(\S+)', line)
        if not match:
            continue
        rank, instances, size = map(int, match.groups()[:3])
        if rank > 150:
            break
        yield dict(label=row['label'], scheduler=row['scheduler'], chunks=row['chunks'],
                   compact_headers=row['compact_headers'], rank=rank, class_name=match[4],
                   instances=instances, live_bytes=size, bytes_per_instance=round(size / instances, 3))


def interactions(rows):
    """Compare observed time with independent, multiplicative time ratios in a 2x2 run."""
    cells = {'base': ('orion5.9', .3), 'early': ('orion5.9', 0),
             'late': ('orion5.10', .3), 'candidate': ('orion5.10', 0)}
    rounds = defaultdict(dict)
    for row in rows:
        prefix, _, arm = row['label'].rpartition('_')
        if row['mode'] == 'ab' and arm in cells:
            rounds[prefix][arm] = row
    for prefix, arms in sorted(rounds.items()):
        if arms.keys() != cells.keys():
            continue
        base = arms['base']
        for arm, r in arms.items():
            if (any(str(base[k]) != str(r[k]) for k in WORKLOAD + ('sync',))
                    or (r['scheduler'], float(r['pressure'])) != cells[arm]
                    or base.get('compact_headers') != r.get('compact_headers')
                    or any(flag not in HEADER_FLAGS and not flag.startswith('-Dorion.c1gc.pressure=')
                           for flag in r['flags'].split())):
                raise ValueError(f'Incompatible arms for interaction analysis in {prefix}')
        a, b, c, d = (int(arms[k]['total_ms']) for k in cells)
        expected = b * c / a
        yield dict(group=prefix, **{k: base[k] for k in WORKLOAD}, compact_headers=base.get('compact_headers', ''),
                   base_ms=a, early_ms=b, late_ms=c, candidate_ms=d,
                   pressure_saved_59_pct=round(100 * (1 - b / a), 3),
                   pressure_saved_510_pct=round(100 * (1 - d / c), 3),
                   engine_saved_late_pct=round(100 * (1 - c / a), 3),
                   engine_saved_early_pct=round(100 * (1 - d / b), 3),
                   combined_saved_pct=round(100 * (1 - d / a), 3),
                   predicted_ms=round(expected, 2), observed_minus_predicted_pct=round(100 * (d / expected - 1), 3))


def collect(roots, output):
    tables = defaultdict(list)
    flights = []
    seen = set()
    for root in roots:
        for meta in sorted(root.glob('*/row.json')):
            folder = meta.parent
            row = json.loads(meta.read_text())
            if row['label'] != folder.name or row['label'] in seen:
                raise ValueError(f'Run labels must be unique and match their folders: {meta}')
            seen.add(row['label'])
            row.setdefault('build', 'local')
            row.setdefault('finding', '#93' if row['mode'] == 'check' else '#92')
            clones = audit_result(row, folder)
            if clones is not None:
                tables['light'].append(clones)
            if row['mode'] == 'check':
                tables['checks'].append(row)
                continue
            if (folder / 'window.txt').is_file():
                events = timed_gc(row, folder)
                if row['build'] == 'release':
                    tables['gc'].extend(events)
            elif row['build'] == 'release':
                raise ValueError(f'Missing measurement window in {folder}')
            tables['runs'].append(row)
            if row['mode'] == 'jfr':
                flights.append(folder)
            if row['mode'] == 'trace':
                tables['trace'].extend(stages(folder))
            if row['mode'] in ('histogram', 'resident'):
                tables['heap'].extend(heap_classes(row, folder))
            if row['mode'] == 'jfr' or int(row['tile']) >= 16:
                tables['progress'].extend(intervals(folder))
    tables['pairs'].extend(pairs(tables['runs']))
    tables['effects'].extend(effects(tables['pairs']))
    tables['interactions'].extend(interactions(tables['runs']))
    tables['headers'].extend(header_pairs(tables['runs']))
    if not seen:
        raise ValueError('No completed runs found')
    output.mkdir(parents=True, exist_ok=True)
    if flights:
        with (output / 'orion510_profile.csv').open('w') as summary:
            subprocess.run(['java', '-Xmx768m', HERE / 'Orion510Profile.java', *flights],
                           stdout=summary, check=True)
        for folder in flights:
            tables['seconds'].extend(dict(label=folder.name, **r) for r in read(folder / 'seconds.csv'))
    for name, rows in tables.items():
        write(output / f'orion510_{name}.csv', rows)
    print(f'{len(seen)} executions, {len(flights)} recordings')


def register():
    results, board = [], []
    for table in ('runs', 'checks'):
        for r in read(HERE / f'orion510_{table}.csv'):
            stock = (r['build'] == 'release' and r['mode'] == 'ab' and r['scheduler'] in ('orion5.9', 'orion5.10')
                     and not r['flags'] and r['dimension'] == 'overworld' and r['version'] == '26.3'
                     and r['heap'] == '16g' and r['workers'] == '7' and r['window'] == '32' and r['seed'] == '69')
            scheduler = r['scheduler'].replace('orion', 'v')
            engine = f'Orion {scheduler}' if stock else 'Experiment'
            label = (f"{r['version']} {scheduler} {r['dimension']} {r['mode']} {r['label']}, "
                     f"{r['workers']} workers, window {r['window']}, {r['heap']} heap, seed {r['seed']} ({r['finding']})")
            results.append(dict(config='o510_' + r['label'], label=label, scheduler=r['scheduler'],
                                mosaic_tile=r['tile'], chunks=r['chunks'], max_bg_threads_flag=r['workers'],
                                total_ms=r['total_ms'], **{'mspc_' + q: r['mspc_' + q] for q in QUANTILES}))
            board.append(dict(engine=engine, run_label=label, total_ms=r['total_ms'],
                              chunks=r['chunks'], finding=r['finding']))
    append_missing(HERE / 'orion_results.csv', 'config', results)
    append_missing(HERE / 'leaderboard_entries.csv', 'run_label', board)
    print(f'{len(results)} runs checked against both shared tables')


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('roots', type=Path, nargs='*')
    p.add_argument('--output', type=Path)
    p.add_argument('--register', action='store_true')
    args = p.parse_args()
    if args.register:
        register()
    elif args.output and args.roots:
        collect(args.roots, args.output)
    else:
        p.error('Supply one or more run roots and --output, or use --register')


if __name__ == '__main__':
    main()
