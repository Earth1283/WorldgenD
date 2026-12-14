#!/usr/bin/env python3
"""Compare four Nether structure starts across a generation boundary (finding #93).

Supply a 32x32 saved Nether square centred on chunk (200, 200) and a 48x48
reference from run_orion510.py. The extra worlds are disposable copies.
"""
import argparse
import csv
import json
from pathlib import Path

from probe_headless_compat import reload_world
from run_mc263_profile import MOJANG_DIR
from run_orion510 import inspect_region, require, runtime_classpath, saved_digests


TARGETS = ((177, 184), (180, 209), (192, 181), (192, 217))
FIELDS = ('starts', 'structure_layout', 'structure_pieces', 'fortress_pieces',
          'starts_without_fortress_flags', 'spawners_placed', 'chests_pending')


def allocated(world, x, z):
    region = world / 'dimensions/minecraft/the_nether/region' / f'r.{x // 32}.{z // 32}.mca'
    if not region.exists():
        return False
    with region.open('rb') as stream:
        stream.seek(4 * (x % 32 + 32 * (z % 32)))
        return bool(int.from_bytes(stream.read(4), 'big') >> 8)


def inputs(work, tile):
    row = json.loads((work / 'row.json').read_text())
    expected = dict(mode='check', dimension='the_nether', version='26.3', seed=69, tile=tile, shift=200)
    require(all(str(row[k]) == str(v) for k, v in expected.items()), f'Wrong comparison world in {work}')
    axis = range(200 - 8 * tile, 200 + 8 * tile)
    return saved_digests(work, {(x, z) for x in axis for z in axis})


def inspect(cp, servers, world, target, work, args):
    x, z = target
    folder = work / f'probe-{x}-{z}'
    folder.mkdir()
    inspect_region(cp, servers, world, folder, args, x, z, 1)
    return saved_digests(folder, {target})[target]


def compare(name, records, reference, existed):
    for target in TARGETS:
        row = records[target]
        original = reference[target]
        yield dict(source=name, x=target[0], z=target[1], present_in_small=existed[target],
                   **{field: row[field] for field in FIELDS},
                   same_layout=row['structure_layout'] == original['structure_layout'],
                   same_except_placement=(row['starts_without_fortress_flags'] ==
                                          original['starts_without_fortress_flags']),
                   same_start=row['starts'] == original['starts'])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('small', type=Path)
    parser.add_argument('large', type=Path)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--workers', type=int, default=7)
    parser.add_argument('--heap', default='16g')
    parser.add_argument('--timeout', type=int, default=180)
    parser.set_defaults(seed=69, dimension='the_nether', version='26.3')
    args = parser.parse_args()
    small, large, output = (p.resolve() for p in (args.small, args.large, args.output))
    original = inputs(small, 2)
    reference = inputs(large, 3)
    require(all(p not in original and p in reference for p in TARGETS), 'Targets must straddle the two squares')
    output.mkdir(parents=True)
    jar = MOJANG_DIR / 'mojang-26-3-server.jar'
    cp = runtime_classpath()
    servers = small / 'servers'
    world = servers / '.run/headless'
    present = {p: allocated(world, *p) for p in TARGETS}
    rows = list(compare('orion_large', reference, reference, present))
    for source, initial in [('vanilla_fresh', None), ('vanilla_from_small', world)]:
        work = output / source
        reload_world(jar, initial, work, args, targets=TARGETS)
        records = {p: inspect(cp, servers, work / 'headless', p, work, args) for p in TARGETS}
        rows.extend(compare(source, records, reference, present))
    report = output / 'orion510_frontier.csv'
    with report.open('w', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]), lineterminator='\n')
        writer.writeheader()
        writer.writerows(rows)
    require(all(int(r['fortress_pieces']) and r['same_layout'] for r in rows), f'Layout differences in {report}')
    require(all(r['same_except_placement'] for r in rows), f'Other structure changes in {report}')
    print(f'{len(TARGETS)} layouts checked per world, {sum(r["same_start"] for r in rows)} of '
          f'{len(rows)} complete start records match the large square')


if __name__ == '__main__':
    main()
