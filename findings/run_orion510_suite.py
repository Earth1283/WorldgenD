#!/usr/bin/env python3
"""Run the Orion 5.10 timing series serially in the foreground on Linux.

Example after building classes and agentJar on JDK 25:
    python3 findings/run_orion510_suite.py --stages core product --output build/series --dry-run

Repeat a command to resume it. Unfinished directories are preserved for investigation.
Analysis and plotting are separate from the run queue.
"""
import argparse
from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timezone
import fcntl
import json
from pathlib import Path
import shlex
import shutil
from types import SimpleNamespace

from collect_orion510 import audit_result
from run_orion510 import DEFAULT_ARMS, ROOT, require, run_one, source_digest

ON = '-XX:+UseCompactObjectHeaders'
OFF = '-XX:-UseCompactObjectHeaders'
ORDERED = '-Dorion.deterministicFeatures=region -Dorion.patchWorldgenLight=true'
STAGES = ('core', 'repeat', 'revision', 'product', 'distance', 'admission', 'versions')


@dataclass(frozen=True)
class Block:
    stage: str
    tag: str
    tile: int
    rounds: int = 2
    arms: str = DEFAULT_ARMS
    mode: str = 'ab'
    finding: int = 92
    first: int = 1
    dimension: str = 'overworld'
    seed: int = 69
    window: int = 32
    version: str = '26.3'

    @property
    def folder(self):
        return {'revision': 'revision', 'product': 'durability'}.get(self.stage, 'release')

    def trials(self):
        choices = self.arms.split(';')
        for n in range(self.first, self.first + self.rounds):
            for spec in choices if n % 2 else reversed(choices):
                name, flags = spec.split('=', 1)
                scheduler, *extra = shlex.split(flags)
                yield f'{self.tag}_t{self.tile}_r{n}_{name}', name, scheduler, extra


def plan():
    yield Block('core', 'final', 5, 8)
    yield Block('core', 'final', 16, 8)
    yield Block('core', 'final', 32)
    yield Block('core', 'finalFlight', 16, mode='jfr')
    yield Block('core', 'finalTrace', 5, mode='trace')
    yield Block('core', 'isolatePressure', 16,
                arms=f'base=orion5.9 {ON};early=orion5.9 -Dorion.c1gc.pressure=0 {ON};'
                     f'late=orion5.10 -Dorion.c1gc.pressure=0.3 {ON};candidate=orion5.10 {ON}')
    yield Block('core', 'finalAllocation', 16, mode='light',
                arms=f'base=orion5.9 {OFF};smallOld=orion5.9 {ON};largeNew=orion5.10 {OFF};candidate=orion5.10 {ON}')
    yield Block('core', 'finalHeaders', 16, finding=99,
                arms=f'v59off=orion5.9 {OFF};v59on=orion5.9 {ON};v510on=orion5.10 {ON};v510off=orion5.10 {OFF}')
    yield Block('repeat', 'repeatSmall', 5)
    for tile in (5, 16):
        yield Block('revision', 'revision', tile, 4)
    for tile in (5, 16):
        yield Block('product', 'export', tile, mode='export', finding=95)
    for dimension in ('the_nether', 'the_end'):
        yield Block('product', dimension, 16, finding=95, dimension=dimension)
        yield Block('product', 'world_' + dimension, 5, mode='export', finding=95, dimension=dimension)
    for seed in (-654321, 123456789123456789):
        yield Block('product', f'seed_{seed}', 16, finding=95, seed=seed)
    for tile in (5, 16):
        yield Block('product', 'ordered', tile, finding=95,
                    arms=f'plainOld=orion5.9;base=orion5.9 {ORDERED};candidate=orion5.10 {ORDERED};plainNew=orion5.10')
    yield Block('distance', 'distance', 64, finding=96)
    orders = ((16, 24, 48, 32), (24, 32, 16, 48), (32, 48, 24, 16), (48, 16, 32, 24))
    for n, order in enumerate(orders, 1):
        for window in order:
            yield Block('admission', f'admission_{n}_w{window}', 16, 1, 'candidate=orion5.10',
                        finding=97, first=n, window=window)
    for n in range(1, 5):
        for version in (('26.1.1', '26.3') if n in (1, 4) else ('26.3', '26.1.1')):
            tag = 'volumeServer' if version == '26.3' else 'controlServer'
            yield Block('versions', tag, 16, 1, f'base=orion5.9 {ON};candidate=orion5.10 {ON}',
                        finding=98, first=n, version=version)


def settings(options, block):
    baseline = options.baseline_root if block.stage == 'revision' else None
    return SimpleNamespace(output=options.output / block.folder / 'raw', build='revision' if baseline else 'release',
                           finding=f'#{block.finding}', tile=block.tile, mode=block.mode, seed=block.seed,
                           version=block.version, dimension=block.dimension, baseline_root=baseline,
                           heap='16g', workers=7, window=block.window, shift=0, order='region',
                           reload=block.mode == 'export', keep=False, allow_drift=False,
                           timeout=options.timeout, device=options.device)


def validate(work, trial, args, digest):
    label, arm, scheduler, extra = trial
    row = json.loads((work / 'row.json').read_text())
    expected = {key: getattr(args, key) for key in ('build', 'finding', 'tile', 'mode', 'seed', 'dimension',
                                                   'version', 'heap', 'workers', 'window')}
    expected.update(label=label, arm=arm, scheduler=scheduler, flags=' '.join(extra),
                    chunks=(16 * args.tile)**2, source_sha256=digest)
    if args.device:
        expected['device'] = args.device
    if args.reload:
        expected.update(validated_chunks=expected['chunks'], reloaded=True, reload_chunks=4)
    mismatches = [key for key, value in expected.items() if row.get(key) != value]
    require(not mismatches, f'{label} has incompatible evidence for {mismatches}')
    audit_result(row, work)
    for name in {'trace': ['trace.steps.csv'], 'jfr': ['profile.jfr']}.get(args.mode, []):
        require((work / name).stat().st_size > 0, f'{label} has an empty {name}')
    return row


def distance_check(options, digest):
    # Scale the measured device writes with chunk count. Worlds are removed after each trial.
    prior = next(b for b in plan() if b.tag == 'final' and b.tile == 32)
    args = settings(options, prior)
    sectors = []
    for trial in prior.trials():
        row = validate(args.output / trial[0], trial, args, digest)
        require(int(row['persisted']) == 256000, 'The 262,144-chunk drain did not finish')
        if row.get('disk_sectors'):
            sectors.append(int(row['disk_sectors']))
    if sectors:
        projected = max(sectors) * 512 * 4
        require(shutil.disk_usage(options.output).free > projected, f'Need room for about {projected:,} bytes')


def run_trial(options, block, trial, digests):
    args = settings(options, block)
    label, arm, scheduler, extra = trial
    root = args.baseline_root if block.stage == 'revision' and scheduler == 'orion5.9' else ROOT
    if block.stage == 'revision':
        require(args.baseline_root not in (None, ROOT), 'The revision series needs a separate --baseline-root')
    if root not in digests:
        digests[root] = source_digest(root)
    work = args.output / label
    if work.exists():
        require((work / 'row.json').is_file(), f'Incomplete run in {work}, preserving its files')
        validate(work, trial, args, digests[root])
        return 'reused'
    require(not options.verify_only, f'Missing run {label}')
    require(source_digest(root) == digests[root], f'Engine changed in {root}')
    if block.stage == 'distance':
        distance_check(options, digests[root])
    args.output.mkdir(exist_ok=True, parents=True)
    run_one(args, label, arm, scheduler, extra, None)
    validate(work, trial, args, digests[root])
    return 'completed'


def record(journal, label, status, detail=''):
    stamp = datetime.now(timezone.utc).isoformat(timespec='seconds')
    journal.write(json.dumps(dict(utc=stamp, label=label, status=status, detail=detail)) + '\n')
    journal.flush()
    print(stamp, label, status, detail, flush=True)


def execute(options, jobs, journal):
    counts, digests = Counter(), {}
    for block, trial in jobs:
        label = trial[0]
        record(journal, label, 'checking' if (settings(options, block).output / label).exists() else 'pending')
        try:
            status = run_trial(options, block, trial, digests)
        except Exception as exc:
            counts['failed'] += 1
            record(journal, label, 'failed', f'{type(exc).__name__} {exc}')
        else:
            counts[status] += 1
            record(journal, label, status)
    print(dict(counts), flush=True)
    return int(bool(counts['failed']))


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--output', type=Path, default=ROOT / 'build/series')
    p.add_argument('--stages', nargs='+', required=True, choices=STAGES,
                   help='Select groups. Distance uses the successful core tile-32 trials in this output.')
    p.add_argument('--baseline-root', type=Path, help='Built checkout of 82e95fa for the revision stage')
    p.add_argument('--device', help='Linux block device for /proc/diskstats')
    p.add_argument('--timeout', type=int, default=450, help='Seconds without progress')
    action = p.add_mutually_exclusive_group()
    action.add_argument('--dry-run', action='store_true', help='List labels and flags without writing or running')
    action.add_argument('--verify-only', action='store_true', help='Check previously completed trials without launching')
    args = p.parse_args()
    if args.timeout <= 0:
        p.error('The timeout must be positive')
    args.output = args.output.resolve()
    if args.baseline_root is not None:
        args.baseline_root = args.baseline_root.resolve()
    jobs = [(b, t) for b in plan() if b.stage in args.stages for t in b.trials()]
    if args.dry_run:
        for b, trial in jobs:
            print(b.stage, trial[0], b.version, b.dimension, b.seed, b.mode, b.window, trial[2], *trial[3])
        return 0
    args.output.mkdir(exist_ok=True, parents=True)
    with (args.output / 'suite.jsonl').open('a') as journal:
        fcntl.flock(journal, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return execute(args, jobs, journal)


if __name__ == '__main__':
    raise SystemExit(main())
