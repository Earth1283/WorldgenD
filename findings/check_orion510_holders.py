"""Reconstruct Minecraft 26.3 holder levels from the ticket probes in finding 96."""
import argparse
from collections import Counter
import csv
from functools import lru_cache
import json
from pathlib import Path
import re

from run_orion510 import live_heap

ARRAYS = ('[J', '[B', '[Ljava.lang.Object;')
LOCKS = ('net.minecraft.util.ThreadingDetector', 'java.util.concurrent.Semaphore',
         'java.util.concurrent.Semaphore$NonfairSync', 'java.util.concurrent.locks.ReentrantLock',
         'java.util.concurrent.locks.ReentrantLock$NonfairSync')
TICKS = ('net.minecraft.world.ticks.ScheduledTick', 'net.minecraft.world.ticks.SavedTick')


@lru_cache(maxsize=None)
def offsets(radius):
    return [(dx, dz, max(abs(dx), abs(dz))) for dx in range(-radius, radius + 1)
            for dz in range(-radius, radius + 1)]


def project(tickets, limit):
    result = {}
    for (x, z), level in tickets:
        for dx, dz, distance in offsets(limit - level):
            pos = (x + dx, z + dz)
            if level + distance < result.get(pos, limit + 1):
                result[pos] = level + distance
    return result


def zone(pos, half):
    x, z = pos
    if not -half <= x < half or not -half <= z < half:
        return 'outside'
    return 'strip' if x >= half - 12 else 'interior'


def requests(path, tickets):
    counts = Counter()
    lookups, main, cats = set(), set(), set()
    with path.open(newline='') as f:
        for row in csv.DictReader(f, delimiter='\t'):
            pos = int(row['x']), int(row['z'])
            method = row['method']
            count = int(row['calls'])
            if count <= 0 or row['status'] != 'minecraft:structure_references':
                raise ValueError(f'Unexpected level-36 request in {path} at {pos}')
            counts[method] += count
            if method == 'getChunk':
                lookups.add(pos)
                if 'net.minecraft.world.entity.animal.feline.Cat.finalizeSpawn' in row['first_stack'].split(' > '):
                    cats.add(pos)
            elif method == 'getChunkFutureMainThread':
                main.add(pos)
    return dict(get_chunk_calls=counts['getChunk'], main_future_calls=counts['getChunkFutureMainThread'],
                other_calls=sum(counts.values()) - counts['getChunk'] - counts['getChunkFutureMainThread'],
                get_chunk_positions=len(lookups), main_positions=len(main), cat_first_stacks=len(cats),
                untraced_tickets=len(tickets - (lookups & main)), unretained_positions=len((lookups | main) - tickets))


def level36(path):
    with path.open(newline='') as f:
        return {(int(r['x']), int(r['z'])) for r in csv.DictReader(f)
                if r['source'] == 'ticket' and r['level'] == '36'}


def snapshot(path, half):
    limits, backlog, tickets = {}, {}, []
    maps = {k: {} for k in ('updatingChunkMap', 'visibleChunkMap', 'pendingUnloads')}
    with path.open(newline='') as f:
        for row in csv.DictReader(f):
            source, level, kind = row['source'], int(row['level']), row['kind']
            if source == 'limit':
                limits[kind] = level
                continue
            if source == 'backlog':
                backlog[kind] = level
                continue
            pos = int(row['x']), int(row['z'])
            if source == 'ticket':
                if row['loads'] != 'true' or kind != 'UNKNOWN' or level not in (33, 36, 44):
                    raise ValueError(f'Unexpected ticket in {path} at {pos}')
                tickets.append((pos, level))
                continue
            if pos in maps[source]:
                raise ValueError(f'Duplicate {source} position {pos} in {path}')
            maps[source][pos] = (kind, level)
    if limits != {'MAX_LEVEL': 44, 'FULL_CHUNK_LEVEL': 33}:
        raise ValueError(f'Unexpected chunk level limits in {path}')
    strip = [(pos, level) for pos, level in tickets if level == 33]
    if (len(set(strip)) != len(strip) or len(strip) != 24 * half or
            any(zone(pos, half) != 'strip' for pos, _ in strip)):
        raise ValueError(f'Expected one level-33 ticket per retained target in {path}')
    other = [(pos, level) for pos, level in tickets if level == 36]
    where = Counter(zone(pos, half) for pos, _ in other)
    estimate = project(strip, limits['MAX_LEVEL'])
    strip_count = len(estimate)
    for pos, value in project(other, limits['MAX_LEVEL']).items():
        estimate[pos] = min(value, estimate.get(pos, value))
    projected = len(estimate)
    outer = [pos for pos, level in tickets if level == 44]
    for pos in outer:
        estimate.setdefault(pos, 44)
    current = maps['updatingChunkMap']
    visible = maps['visibleChunkMap']
    kinds = Counter(k for k, _ in current.values())
    return dict(level33=len(strip), level36=len(other), interior36=where['interior'], strip36=where['strip'],
                outside36=where['outside'], level44=len(outer), additional44=len(estimate) - projected,
                strip_projection=strip_count, extra_projection=projected - strip_count,
                updating=len(current), visible=len(visible), visible_only=len(visible.keys() - current.keys()),
                current_level_chunks=kinds['LevelChunk'], current_proto_chunks=kinds['ProtoChunk'],
                pending_unloads=len(maps['pendingUnloads']), to_drop=backlog['toDrop'], queue=backlog['unloadQueue'],
                absent=len(estimate.keys() - current.keys()), uncovered=len(current.keys() - estimate.keys()),
                wrong_level=sum(estimate[p] != current[p][1] for p in estimate.keys() & current.keys()))


def census(folder):
    row = json.loads((folder / 'row.json').read_text())
    half = 8 * int(row['tile'])
    if (row['version'] != '26.3' or row['dimension'] != 'overworld' or int(row.get('shift') or 0)
            or int(row['chunks']) != (2 * half) ** 2 or int(row['persisted']) != (2 * half - 12) * 2 * half):
        raise ValueError('Expected a centered 26.3 Overworld run with C1GC active')
    stages = [('drain', 'holders', 'live')]
    release = folder / 'released-count.txt'
    if release.exists():
        stages += [('settled', 'settled', 'settled'), ('released', 'released', 'released')]
        before = level36(folder / 'holders.csv')
        if (before != level36(folder / 'settled.csv') or len(before) != int(release.read_text())
                or level36(folder / 'released.csv')):
            raise ValueError(f'Inconsistent ticket removal in {folder}')
        trace = requests(folder / 'requests.tsv', before)
    elif row['build'] == 'origin':
        raise ValueError(f'Missing ticket removal count in {folder}')
    else:
        trace = {}
    for stage, name, hist in stages:
        metrics = snapshot(folder / (name + '.csv'), half)
        file = folder / (hist + '.txt')
        counts, sizes = Counter(), Counter()
        for n, size, key in re.findall(r'^\s*\d+:\s+(\d+)\s+(\d+)\s+(\S+)', file.read_text(), re.M):
            counts[key] += int(n)
            sizes[key] += int(size)
        heap = live_heap(file)
        if stage == 'drain' and int(row['non_filler_bytes']) != heap['non_filler_bytes']:
            raise ValueError(f'Different initial heap totals in {folder}')
        yield dict(label=row['label'], stage=stage, chunks=row['chunks'], **metrics,
                   live_holders=counts['net.minecraft.server.level.ChunkHolder'],
                   live_level_chunks=counts['net.minecraft.world.level.chunk.LevelChunk'],
                   live_sections=counts['net.minecraft.world.level.chunk.LevelChunkSection'],
                   live_palettes=counts['net.minecraft.world.level.chunk.PalettedContainer'],
                   long_byte_object_array_bytes=sum(sizes[k] for k in ARRAYS),
                   detector_and_lock_bytes=sum(sizes[k] for k in LOCKS),
                   tick_bytes=sum(sizes[k] for k in TICKS),
                   non_filler_bytes=heap['non_filler_bytes'], **(trace if stage == 'drain' else {}))


def positions(folder):
    row = json.loads((folder / 'row.json').read_text())
    with (folder / 'holders.csv').open(newline='') as f:
        for r in csv.DictReader(f):
            if r['source'] == 'ticket' and r['level'] == '36':
                yield dict(label=row['label'], build=row['build'], tile=row['tile'], x=r['x'], z=r['z'],
                           level=r['level'], zone=zone((int(r['x']), int(r['z'])), int(row['tile']) * 8))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('folders', type=Path, nargs='+')
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--positions', type=Path, help='Coordinates of level-36 tickets before removal')
    args = parser.parse_args()
    folders = sorted(args.folders, key=lambda folder: folder.name)
    for path, collect in [(args.output, census), (args.positions, positions)]:
        if path is not None:
            rows = [r for folder in folders for r in collect(folder)]
            if not rows:
                parser.error(f'No rows for {path}')
            with path.open('w', newline='') as f:
                fields = dict.fromkeys(key for row in rows for key in row)
                writer = csv.DictWriter(f, fieldnames=fields, lineterminator='\n')
                writer.writeheader()
                writer.writerows(rows)


if __name__ == '__main__':
    main()
