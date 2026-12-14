#!/usr/bin/env python3
"""Compare a saved square with the same positions inside a larger one (#93).

For the optional sky light reading install nbtlib and lz4 in a virtual environment.
The probe reads only local Overworld saves from run_orion510.py.
"""
import argparse
import csv
import gzip
import io
import json
from pathlib import Path
import struct
import sys
import zlib

from run_orion510 import require

FIELDS = ('decoded_blocks', 'decoded_biomes', 'states', 'biomes', 'heightmaps',
          'light', 'poi', 'starts', 'references', 'structure_layout')


def lz4_stream(payload):
    import lz4.block
    source = io.BytesIO(payload)
    result = bytearray()
    while True:
        magic, token, length, size, _ = struct.unpack('<8sBIII', source.read(21))
        require(magic == b'LZ4Block' and size <= 1 << (10 + (token & 15)), 'Bad LZ4 block header')
        if not size:
            require(not length, 'Invalid end marker')
            return result
        part = source.read(length)
        require(len(part) == length and token >> 4 in (1, 2), 'Bad LZ4 block')
        decoded = part if token >> 4 == 1 else lz4.block.decompress(part, uncompressed_size=size)
        require(len(decoded) == size, 'Unexpected LZ4 block size')
        result.extend(decoded)


def nibble(values, x, y, z):
    require(len(values) == 2048, 'Invalid sky light array')
    index = (y % 16) * 256 + (z % 16) * 16 + x % 16
    return (int(values[index // 2]) >> (4 * (index % 2))) & 15


def light(work, x, y, z):
    import nbtlib
    home = work / 'servers/.run/headless/dimensions/minecraft/overworld/region'
    path = home / f'r.{x // 512}.{z // 512}.mca'
    if not path.exists():
        return None
    with path.open('rb') as stream:
        stream.seek(4 * ((x // 16) % 32 + 32 * ((z // 16) % 32)))
        offset = int.from_bytes(stream.read(3), 'big')
        if not offset:
            return None
        stream.seek(4096 * offset)
        size, tag = struct.unpack('>IB', stream.read(5))
        require(1 <= size <= 255 * 4096 and tag in (1, 2, 3, 4), f'Unsupported chunk in {path}')
        raw = stream.read(size - 1)
    data = {1: gzip.decompress, 2: zlib.decompress, 3: bytes, 4: lz4_stream}[tag](raw)
    chunk = nbtlib.File.parse(io.BytesIO(data))
    require((int(chunk['xPos']), int(chunk['zPos'])) == (x // 16, z // 16), 'Unexpected chunk')
    for section in chunk['sections']:
        if int(section['Y']) == y // 16 and 'SkyLight' in section:
            return nibble(section['SkyLight'], x, y, z)
    return None


def chunks(work):
    meta = json.loads((work / 'row.json').read_text())
    require(meta['dimension'] == 'overworld', 'Expected an Overworld check')
    with (work / 'saved.csv').open() as stream:
        rows = list(csv.DictReader(stream))
    by_pos = {(int(r['x']), int(r['z'])): r for r in rows}
    require(len(by_pos) == len(rows) == int(meta['chunks']), 'Duplicate or missing positions')
    return meta, by_pos


def compare(reference, inputs, block=None, positions=None):
    control, larger = chunks(reference)
    for folder in inputs:
        row, smaller = chunks(folder)
        require(smaller.keys() <= larger.keys(), f'Coordinates outside reference in {folder}')
        require(all(row[k] == control[k] for k in ('seed', 'version', 'dimension')), 'Mismatched controls')
        result = dict(label=folder.name, reference=reference.name, order=row['feature_order'], chunks=len(smaller))
        if block is not None:
            x, y, z = block
            require((x // 16, z // 16) in smaller, 'Probe outside target')
            result.update(x=x, y=y, z=z, skylight=light(folder, x, y, z),
                          east_skylight=light(folder, x + 1, y, z))
        for name in FIELDS:
            result[f'{name}_diffs'] = sum(r[name] != larger[p][name] for p, r in smaller.items())
        if positions is not None:
            for (x, z), chunk in smaller.items():
                positions.append(dict(label=folder.name, x=x, z=z,
                                      light_diff=int(chunk['light'] != larger[x, z]['light'])))
        yield result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('reference', type=Path)
    parser.add_argument('targets', nargs='+', type=Path)
    parser.add_argument('--block', type=int, nargs=3, metavar=('X', 'Y', 'Z'))
    parser.add_argument('--positions', type=Path, help='Write light differences by chunk coordinate')
    args = parser.parse_args()
    positions = [] if args.positions else None
    rows = list(compare(args.reference, args.targets, args.block, positions))
    if positions:
        with args.positions.open('w', newline='') as stream:
            writer = csv.DictWriter(stream, fieldnames=positions[0], lineterminator='\n')
            writer.writeheader()
            writer.writerows(positions)
    writer = csv.DictWriter(sys.stdout, fieldnames=rows[0], lineterminator='\n')
    writer.writeheader()
    writer.writerows(rows)
