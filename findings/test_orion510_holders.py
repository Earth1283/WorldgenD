import csv
from pathlib import Path
import tempfile
import unittest

from check_orion510_holders import project, requests, snapshot, zone


class HolderTest(unittest.TestCase):
    def test_square_includes_diagonal_and_takes_lowest_level(self):
        tickets = [((4, -3), 36), ((8, -2), 33)]
        self.assertEqual(len(project(tickets[:1], 44)), 17 ** 2)
        levels = project(tickets, 44)
        self.assertEqual(levels[(12, -11)], 42)
        self.assertEqual(levels[(4, -3)], 36)
        self.assertEqual(levels[(7, -1)], 34)
        self.assertNotIn((20, -2), levels)
        self.assertEqual(levels, project(reversed(tickets), 44))

    def test_last_twelve_columns(self):
        self.assertEqual(zone((115, -128), 128), 'interior')
        self.assertEqual(zone((116, -128), 128), 'strip')
        self.assertEqual(zone((127, 127), 128), 'strip')
        self.assertEqual(zone((127, 128), 128), 'outside')
        self.assertEqual(zone((-129, 0), 128), 'outside')

    def test_request_counts_are_distinct_from_call_sites_and_ticket_positions(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'requests.tsv'
            with path.open('w', newline='') as out:
                w = csv.writer(out, delimiter='\t')
                w.writerow(('method', 'x', 'z', 'status', 'calls', 'first_stack'))
                status = 'minecraft:structure_references'
                cat = 'lookup > net.minecraft.world.entity.animal.feline.Cat.finalizeSpawn > place'
                w.writerow(('getChunk', 2, 0, status, 4, cat))
                w.writerow(('getChunkFutureMainThread', 2, 0, status, 2, 'server'))
                w.writerow(('getChunk', -1, 1, status, 2, 'other'))
                w.writerow(('getChunkFutureMainThread', 1, 1, status, 1, 'server'))
            row = requests(path, {(2, 0), (-1, 1)})
            self.assertEqual(row['get_chunk_calls'], 6)
            self.assertEqual(row['main_future_calls'], 3)
            self.assertEqual(row['cat_first_stacks'], 1)
            self.assertEqual(row['untraced_tickets'], 1)
            self.assertEqual(row['unretained_positions'], 1)
            self.assertEqual(row['other_calls'], 0)
            with path.open('a') as out:
                out.write('getChunk\t2\t0\tminecraft:full\t1\tunexpected\n')
            with self.assertRaisesRegex(ValueError, 'Unexpected level-36 request'):
                requests(path, {(2, 0)})

    def test_projection_detects_missing_uncovered_and_wrong_level(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'holders.csv'
            with path.open('w', newline='') as out:
                w = csv.writer(out)
                w.writerow(('source', 'x', 'z', 'kind', 'level', 'loads'))
                for name, level in [('MAX_LEVEL', 44), ('FULL_CHUNK_LEVEL', 33)]:
                    w.writerow(('limit', '', '', name, level, ''))
                for name in ('toDrop', 'unloadQueue'):
                    w.writerow(('backlog', '', '', name, 0, ''))
                for x in range(-4, 8):
                    for z in range(-8, 8):
                        w.writerow(('ticket', x, z, 'UNKNOWN', 33, 'true'))
                w.writerow(('ticket', 0, 0, 'UNKNOWN', 36, 'true'))
                for x, z, level in [(0, 0, 33), (0, 1, 36), (999, 999, 45)]:
                    w.writerow(('updatingChunkMap', x, z, 'LevelChunk', level, ''))
            row = snapshot(path, 8)
            self.assertEqual(row['strip_projection'], 34 * 38)
            self.assertEqual(row['extra_projection'], 0)
            self.assertEqual(row['absent'], 34 * 38 - 2)
            self.assertEqual(row['uncovered'], 1)
            self.assertEqual(row['wrong_level'], 1)
            with path.open('a') as f:
                f.write('updatingChunkMap,0,0,LevelChunk,33,\n')
            with self.assertRaisesRegex(ValueError, 'Duplicate'):
                snapshot(path, 8)


if __name__ == '__main__':
    unittest.main()
