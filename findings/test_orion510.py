from contextlib import redirect_stdout
import csv
import gzip
from io import StringIO
import hashlib
import runpy
import struct
import time
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from check_orion510_boundary import FIELDS as BOUNDARY_FIELDS, compare as compare_boundary, nibble
from check_orion510_frontier import allocated
from check_orion510_vanilla import block_changes
from collect_orion510 import audit_result, effects, header_pairs, heap_classes, interactions, light_clones, pairs, timed_gc
from probe_headless_compat import load_targets
from run_orion510 import (compare_chunks, digests, live_heap, main as run_study, reload_targets,
                          source_digest, verify_light_counts, vm_layout)


class PairTest(unittest.TestCase):
    def setUp(self):
        self.left = dict(mode='ab', build='release', version='26.3', dimension='overworld', seed=69,
                         tile=16, chunks=65536, heap='16g', workers=7, window=32, scheduler='orion5.9',
                         label='pairs_t16_r2_base', started_utc='2026-12-12T01:00:00Z',
                         total_ms=250000, worker_cpu_s=1500, jvm_worker_bytes=100, jvm_total_bytes=200,
                         retired_workers=0)
        self.right = dict(self.left, label='pairs_t16_r2_candidate', scheduler='orion5.10',
                          started_utc='2026-12-12T00:00:00Z', total_ms=200000, worker_cpu_s=1050,
                          jvm_worker_bytes=40, jvm_total_bytes=120)

    def test_reverse_order_and_different_denominators(self):
        result, = pairs([self.right, self.left])
        self.assertEqual(result['first'], 'orion5.10')
        self.assertEqual(result['time_saved_pct'], 20)
        self.assertEqual(result['rate_gain_pct'], 25)
        self.assertEqual(result['worker_cpu_saved_pct'], 30)
        self.assertEqual(result['worker_bytes_saved_pct'], 60)
        self.assertEqual(result['jvm_bytes_saved_pct'], 40)

    def test_continuation_preserves_timing_order_and_check_reference(self):
        with TemporaryDirectory() as tmp:
            args = ['run', '--tag', 'resume', '--tile', '2', '--first-round', '2', '--output', tmp]
            with patch('sys.argv', [*args, '--rounds', '2']), patch('run_orion510.run_one') as run:
                run_study()
                self.assertEqual([call.args[1] for call in run.call_args_list], [
                    'resume_t2_r2_candidate', 'resume_t2_r2_base', 'resume_t2_r3_base', 'resume_t2_r3_candidate'])
            with patch('sys.argv', [*args, '--mode', 'check']), patch('run_orion510.run_one') as run:
                run_study()
                self.assertEqual([call.args[2] for call in run.call_args_list], ['base', 'candidate'])
                self.assertTrue(all(call.args[-1].name == 'resume_t2_r2_base' for call in run.call_args_list))

    def test_order_is_an_ab_axis_but_must_be_shared_in_world_checks(self):
        with TemporaryDirectory() as tmp:
            flags = '-Dorion.deterministicFeatures=region -Dorion.patchWorldgenLight=true'
            args = ['run', '--tag', 'order', '--output', tmp,
                    '--arms', f'plain=orion5.10;ordered=orion5.10 {flags}']
            with patch('sys.argv', args), patch('run_orion510.run_one') as run:
                run_study()
                self.assertEqual([call.args[4] for call in run.call_args_list], [[], flags.split()])
            with patch('sys.argv', [*args, '--mode', 'check']), patch('sys.stderr'):
                with self.assertRaises(SystemExit):
                    run_study()

    def test_header_pairs_keep_the_engine_and_compression_settings_fixed(self):
        off = dict(self.left, compact_headers='false', flags='-XX:-UseCompactObjectHeaders',
                   sync='false', pressure=.3, compressed_oops='true', compressed_classes='true',
                   object_alignment=8, max_heap_bytes=2**34, source_sha256='sample')
        on = dict(off, compact_headers='true', flags='-XX:+UseCompactObjectHeaders',
                  label=self.right['label'], total_ms=200000, jvm_worker_bytes=93)
        row, = header_pairs([on, off])
        self.assertEqual(row['rate_gain_pct'], 25)
        self.assertEqual(row['jvm_worker_bytes_saved_pct'], 7)
        self.assertFalse(list(header_pairs([off, dict(on, scheduler='orion5.10')])))
        for changes in [dict(pressure=0), dict(compressed_oops='false'), dict(compact_headers='false'),
                        dict(source_sha256='changed')]:
            with self.assertRaises(ValueError):
                list(header_pairs([off, dict(on, **changes)]))

    def test_save_is_a_separate_interval(self):
        base = dict(self.left, mode='export', save_ms=20000, with_save_ms=270000)
        fast = dict(self.right, mode='export', save_ms=25000, with_save_ms=225000)
        pair, = pairs([base, fast])
        self.assertEqual(pair['rate_gain_pct'], 25)
        self.assertEqual(pair['with_save_rate_gain_pct'], 20)
        self.assertEqual(pair['with_save_time_saved_pct'], 16.667)
        with self.assertRaisesRegex(ValueError, 'timers'):
            list(pairs([base, dict(fast, save_ms=0)]))
        with self.assertRaisesRegex(ValueError, 'different workloads'):
            list(pairs([base, self.right]))

    def test_source_digests_ignore_build_location_and_separate_changed_runs(self):
        def create(folder, engine):
            (folder / 'src/main').mkdir(parents=True)
            (folder / 'src/main/Orion.kt').write_text(engine)
            (folder / 'build.gradle.kts').write_text('build')
            (folder / 'run_direct.py').write_text('launch')
            return source_digest(folder)

        with TemporaryDirectory() as tmp:
            a = create(Path(tmp) / 'a', 'first')
            b = create(Path(tmp) / 'b', 'second')
            self.assertEqual(a, create(Path(tmp) / 'c', 'first'))
            self.assertNotEqual(a, b)
            normal, = pairs([dict(self.left, source_sha256=b), dict(self.right, source_sha256=b)])
            previous, = pairs([dict(self.left, source_sha256=a), dict(self.right, source_sha256=b)])
            self.assertEqual(len(list(effects([normal, previous]))), 2)

    def test_reject_mixed_and_incomplete_comparisons(self):
        self.assertEqual(list(pairs([self.left, dict(self.right, mode='jfr')])), [])
        with self.assertRaises(ValueError):
            list(pairs([self.left, dict(self.right, seed=70)]))
        result, = pairs([self.left, dict(self.right, retired_workers='1')])
        self.assertNotIn('worker_bytes_saved_pct', result)
        self.assertEqual(result['jvm_bytes_saved_pct'], 40)

    def test_effects_keep_controls_separate_and_count_each_order(self):
        second, = pairs([self.left, self.right])
        first, = pairs([
            dict(self.left, label='pairs_t16_r1_base'),
            dict(self.right, label='pairs_t16_r1_candidate', started_utc='2026-12-12T02:00:00Z',
                 retired_workers='1', total_ms=225000),
        ])
        control = dict(first, base_flags='-Dorion.c1gc.pressure=0')
        normal, changed = effects([second, control, first])
        self.assertEqual(normal['tag'], 'pairs')
        self.assertEqual(normal['pairs'], 2)
        self.assertEqual(normal['faster'], 2)
        self.assertEqual(normal['median_time_saved_pct'], 15)
        self.assertEqual(normal['n_worker_bytes_saved_pct'], 1)
        self.assertEqual(normal['n_jvm_bytes_saved_pct'], 2)
        self.assertEqual(normal['base_first_median_rate_gain_pct'], 11.111)
        self.assertEqual(normal['candidate_first_median_rate_gain_pct'], 25)
        self.assertEqual(changed['pairs'], 1)
        self.assertEqual(changed['candidate_first_n'], 0)

    def test_multiplicative_prediction_and_overlapping_effects(self):
        base = dict(self.left, pressure=.3, sync='false', flags='')
        early = dict(base, label='pairs_t16_r2_early', total_ms=225000, pressure=0,
                     flags='-Dorion.c1gc.pressure=0')
        late = dict(self.right, label='pairs_t16_r2_late', pressure=.3, sync='false',
                    flags='-Dorion.c1gc.pressure=0.3')
        candidate = dict(self.right, total_ms=180000, pressure=0, sync='false', flags='')
        group = [early, late, base]
        self.assertEqual(list(interactions(group)), [])
        independent, = interactions([candidate, *group])
        self.assertEqual(independent['predicted_ms'], 180000)
        self.assertEqual(independent['combined_saved_pct'], 28)
        self.assertEqual(independent['observed_minus_predicted_pct'], 0)
        overlap, = interactions([*group, dict(candidate, total_ms=189000)])
        self.assertEqual(overlap['observed_minus_predicted_pct'], 5)
        for wrong in [dict(seed=1), dict(sync='true'), dict(pressure=.3), dict(flags='-Dorion.terrain.pool=false')]:
            with self.assertRaises(ValueError):
                list(interactions([*group, dict(candidate, **wrong)]))


class RecordingTest(unittest.TestCase):
    def test_direct_launcher_respects_header_overrides_and_other_collectors(self):
        script = Path(__file__).resolve().parents[1] / 'run_direct.py'
        on, off = '-XX:+UseCompactObjectHeaders', '-XX:-UseCompactObjectHeaders'

        def switches(scheduler, gc, *overrides):
            argv = [str(script), '-Dscheduler=' + scheduler, '-XX:+Use' + gc, *overrides]
            with patch('sys.argv', argv), patch('os.execvp') as launch, \
                    patch('subprocess.run', return_value=SimpleNamespace(stdout='test-classpath')):
                runpy.run_path(str(script))
                return [a for a in launch.call_args.args[1] if a in (on, off)]

        self.assertEqual(switches('orion5.10', 'ParallelGC'), [on])
        self.assertEqual(switches('orion5.10', 'ParallelGC', on), [on])
        self.assertEqual(switches('orion5.10', 'ParallelGC', off), [off])
        self.assertEqual(switches('orion5.9', 'ParallelGC'), [])
        self.assertEqual(switches('orion5.9', 'ParallelGC', on), [on])
        self.assertEqual(switches('orion5.10', 'G1GC'), [])
        self.assertEqual(switches('orion5.10', 'ZGC'), [])

    def test_nether_has_block_light_without_sky_maps(self):
        counts = dict(blockCopies=409, skyCopies=0, topCopies=0)
        verify_light_counts(counts, 'the_nether')
        with self.assertRaisesRegex(RuntimeError, 'Overworld'):
            verify_light_counts(counts, 'overworld')
        with self.assertRaisesRegex(RuntimeError, 'Invalid'):
            verify_light_counts(dict(counts, topCopies=1), 'the_nether')
        with self.assertRaisesRegex(RuntimeError, 'Invalid'):
            verify_light_counts(dict(counts, blockCopies=0), 'the_nether')

    def test_effective_header_flags_and_alignment(self):
        log = """     bool UseCompactObjectHeaders = true {product lp64_product} {command line}
     bool UseCompressedClassPointers = true {product} {default}
     bool UseCompressedOops = true {product lp64_product} {ergonomic}
      int ObjectAlignmentInBytes = 8 {product lp64_product} {default}
   size_t MaxHeapSize = 17179869184 {product} {command line}"""
        config = vm_layout(log, ['-XX:+UseCompactObjectHeaders'])
        self.assertEqual(config['compact_headers'], 'true')
        self.assertEqual(config['object_alignment'], 8)
        self.assertEqual(config['max_heap_bytes'], 16 * (1 << 30))
        with self.assertRaisesRegex(RuntimeError, 'requested mode'):
            vm_layout(log, ['-XX:-UseCompactObjectHeaders'])
        with self.assertRaisesRegex(RuntimeError, 'did not report'):
            vm_layout('', [])

    def test_live_heap_matches_every_class_histogram_entry(self):
        with TemporaryDirectory() as tmp:
            file = Path(tmp) / 'live.txt'
            samples = '  1:    5     120  net.minecraft.Foo\n     2:    3     48  [B (java.base@25)\n'
            file.write_text(samples + 'Total     8     168\n')
            self.assertEqual(live_heap(file)['non_filler_bytes'], 168)
            meta = dict(label='small', chunks=256, scheduler='orion5.9', compact_headers='false',
                        live_objects=8, live_bytes=168)
            rows = list(heap_classes(meta, file.parent))
            self.assertEqual([r['bytes_per_instance'] for r in rows], [24, 16])
            file.write_text(samples + ' 3:  3  320 [Ljdk.internal.vm.FillerElement; (java.base@25)\nTotal 11 488\n')
            self.assertEqual(live_heap(file), dict(live_objects=11, live_bytes=488, filler_objects=3,
                                                   filler_bytes=320, non_filler_objects=8, non_filler_bytes=168))
            file.write_text(samples + 'Total     8     150\n')
            with self.assertRaisesRegex(RuntimeError, 'disagree'):
                live_heap(file)

    def test_light_clones_match_log_and_exclude_incomplete_worker_denominators(self):
        row = dict(label='maps', build='meter', scheduler='orion5.9', pressure=.3, chunks=65536,
                   retired_workers=0, jvm_worker_bytes=1000, map_clone_bytes=700)
        counters = {}
        for key, copies, size in [('sky', 2, 400), ('block', 3, 240), ('top', 2, 60), ('page', 0, 0)]:
            counters[key + 'Copies'] = row[key + '_copies'] = copies
            counters[key + 'Bytes'] = row[key + '_bytes'] = size
        result = light_clones(row, counters)
        self.assertEqual(result['sky_bytes_per_copy'], 200)
        self.assertEqual(result['page_bytes_per_copy'], '')
        self.assertEqual(result['other_worker_bytes'], 300)
        self.assertEqual(result['clone_pct'], 70)
        extra = light_clones(dict(row, top_page_bytes=50, top_page_copies=2, map_clone_bytes=750),
                             dict(counters, topPageBytes=50, topPageCopies=2))
        self.assertEqual(extra['top_page_bytes_per_copy'], 25)
        self.assertEqual(extra['other_worker_bytes'], 250)
        partial = light_clones(dict(row, retired_workers='1'), counters)
        self.assertNotIn('clone_pct', partial)
        for bad in [dict(pageCopies=1), dict(topCopies=1), dict(blockBytes=0), dict(skyBytes=399)]:
            with self.assertRaises(ValueError):
                light_clones(row, dict(counters, **bad))
        with self.assertRaises(ValueError):
            light_clones(dict(row, jvm_worker_bytes=300), counters)

    def test_audit_rejects_missing_callback_and_distinguishes_an_unsampled_peak(self):
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            log = folder / 'orion_result.txt'
            text = ('scheduler=orion5.10 ok=256 failed=0 totalMs=9000\n'
                    'c1gc armed=true armedAtCompletion=0 quarantined=64 collectible=64 detached=64 persisted=64 '
                    'inFlightWrites=0 ioQueueOccupancy=0 unreclaimed=0 maxPendingWrites=512 lifecycleCounts={PERSISTED=64}\n'
                    'stalls count=0\nserverTasks mode=drain pending=1\n')
            log.write_text(text)
            row = dict(scheduler='orion5.10', mode='ab', tile=1, chunks=256, total_ms=9000, persisted=64,
                       peak_old_mb='0')
            audit_result(row, folder)
            self.assertEqual(row['peak_old_mb'], '')
            self.assertEqual(row['detached'], 64)
            for key in ('PERSISTED=64', 'inFlightWrites=0', 'pending=1', 'count=0', 'totalMs=9000'):
                log.write_text(text.replace(key, key.split('=')[0] + '=9'))
                with self.assertRaises(ValueError):
                    audit_result(row, folder)

    def test_pause_window_excludes_startup_and_shutdown(self):
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            log = ''.join(f'[2026-01-01T00:00:0{i}.000+0000][{i}.000s][info][gc] GC({i}) '
                          f'Pause {kind} (Test) 512M->{i}M(1024M) 2.250ms\n'
                          for i, kind in enumerate(['Full', 'Young', 'Full', 'Young', 'Full']))
            (folder / 'gc.log').write_text(log)
            (folder / 'window.txt').write_text('1767225601000 1767225603000')
            row = {}
            self.assertEqual([e['elapsed_ms'] for e in timed_gc(row, folder)], [0, 1000, 2000])
            self.assertEqual(row, dict(timed_young=2, timed_full=1, timed_pause_ms=6.75, peak_after_full_mib=2))
            (folder / 'window.txt').write_text('1767225601100 1767225601900')
            self.assertEqual(timed_gc(row, folder), [])
            self.assertEqual(row['peak_after_full_mib'], '')


class CheckTest(unittest.TestCase):
    def test_light_probe_reads_signed_bytes_in_section_order(self):
        values = [0] * 2048
        values[3279 // 2] = -61
        self.assertEqual(nibble(values, -4641, 60, -4852), 12)
        self.assertEqual(nibble(values, -4642, 60, -4852), 3)
        with self.assertRaises(RuntimeError):
            nibble(values[:-1], -4641, 60, -4852)

    def test_light_probe_compares_shared_coordinates(self):
        ref, trial = Path('reference'), Path('test')
        info = dict(seed=69, version='26.3', dimension='overworld', feature_order='closure')
        row = dict.fromkeys(BOUNDARY_FIELDS, 'same')
        bigger = {(-1, 1): row, (1, -1): row}
        smaller = {(1, -1): dict(row, light='different')}
        positions = []
        with patch('check_orion510_boundary.chunks', side_effect=[(info, bigger), (info, smaller)]):
            result, = compare_boundary(ref, [trial], positions=positions)
        self.assertEqual(positions, [dict(label='test', x=1, z=-1, light_diff=1)])
        self.assertEqual(result['chunks'], 1)
        self.assertEqual(result['light_diffs'], 1)
        self.assertEqual(result['decoded_blocks_diffs'], 0)
        with patch('check_orion510_boundary.chunks', side_effect=[(info, smaller), (info, bigger)]):
            with self.assertRaisesRegex(RuntimeError, 'outside reference'):
                list(compare_boundary(trial, [ref]))

    args = SimpleNamespace(shift=-4, tile=1)
    positions = [(x, z) for x in range(-12, 4) for z in range(-12, 4)]

    def test_position_counts_resolve_palette_order_and_agree_with_digests(self):
        def sample(path, palette, slots=()):
            with gzip.open(path, 'wb') as stream:
                stream.write(struct.pack('>iibH', -6, 5, -4, len(palette)))
                for state in palette:
                    stream.write(struct.pack('>I', len(state)) + state)
                if slots:
                    stream.write(struct.pack('>4096H', *slots))

        with TemporaryDirectory() as tmp:
            a, b = Path(tmp) / 'a.gz', Path(tmp) / 'b.gz'
            coords = {(-6, 5)}
            sample(a, [b'air', b'stone'], [0] * 4088 + [1] * 8)
            sample(b, [b'stone', b'air'], [1] * 4088 + [0] * 8)
            self.assertEqual(block_changes(a, b, coords, []), (4096, {}))
            sample(b, [b'air'])
            self.assertEqual(block_changes(a, b, coords, coords), (4096, {('stone', 'air'): 8}))
            with self.assertRaisesRegex(RuntimeError, 'Y sections'):
                block_changes(a, b, coords, coords, range(-4, 20))
            with self.assertRaisesRegex(RuntimeError, 'disagree'):
                block_changes(a, b, coords, [])

    def test_reload_spans_the_last_detached_and_first_retained_columns(self):
        targets = reload_targets(self.args)
        self.assertEqual(len(set(targets)), 4)
        self.assertTrue(set(targets).issubset(self.positions))
        self.assertIn((-9, -4), targets)
        self.assertIn((-8, -4), targets)
        far = SimpleNamespace(tile=2, shift=1_600_000)
        self.assertEqual(reload_targets(far)[1:3], [(1_600_003, far.shift), (1_600_004, far.shift)])

    def test_region_allocation_uses_sector_offset_and_coordinates(self):
        with TemporaryDirectory() as tmp:
            world = Path(tmp)
            region = world / 'dimensions/minecraft/the_nether/region/r.-2.1.mca'
            self.assertFalse(allocated(world, -33, 35))
            region.parent.mkdir(parents=True)
            slot = 4 * (31 + 3 * 32)
            header = bytearray(4096)
            header[slot:slot + 4] = bytes([0, 0, 2, 1])
            header[slot + 7] = 1
            region.write_bytes(header)
            self.assertTrue(allocated(world, -33, 35))
            self.assertFalse(allocated(world, -64, 36))
            self.assertFalse(allocated(world, -34, 35))

    def test_reload_requires_a_fresh_seed_response_in_the_requested_dimension(self):
        args = SimpleNamespace(dimension='the_nether', seed=-654321)
        with TemporaryDirectory() as tmp:
            work = Path(tmp)
            log = work / 'stdout.log'
            log.write_text('Seed: [69]\n')
            process = SimpleNamespace(stdin=StringIO(), poll=lambda: None)

            def reply(_):
                with log.open('a') as stream:
                    stream.write('System chat: Seed: [-654321]\n')

            with patch('probe_headless_compat.time.sleep', reply):
                load_targets(process, work, args, [(-2, 3), (4, -1)], time.monotonic() + 2)
                args.seed = 69
                with self.assertRaisesRegex(RuntimeError, 'Unexpected seed'):
                    load_targets(process, work, args, [(-2, 3)], time.monotonic() + 2)
            lines = process.stdin.getvalue().splitlines()
            self.assertEqual(lines[0], 'execute in minecraft:the_nether run forceload add -24 56')
            self.assertEqual(lines[2], 'execute in minecraft:the_nether if loaded -24 64 56 if loaded 72 64 -8 run seed')
            self.assertTrue(lines[3].endswith('run forceload remove all'))

    def test_frozen_square_uses_inclusive_block_bounds_and_checks_every_chunk(self):
        with TemporaryDirectory() as tmp:
            work = Path(tmp)
            log = work / 'stdout.log'
            log.touch()
            args = SimpleNamespace(dimension='overworld', seed=69)
            process = SimpleNamespace(stdin=StringIO(), poll=lambda: None)
            targets = [(x, z) for x in (-1, 0) for z in (-2, -1)]

            def load(positions):
                load_targets(process, work, args, positions, time.monotonic() + 2, frozen_square=True)

            with self.assertRaises(ValueError):
                load(targets[:-1])

            def reply(_):
                with log.open('a') as stream:
                    stream.write('The game is now frozen\nSeed: [69]\n')

            with patch('probe_headless_compat.time.sleep', reply):
                load(targets)
            lines = process.stdin.getvalue().splitlines()
            self.assertEqual(lines[0], 'tick freeze')
            self.assertEqual(lines[1], 'execute in minecraft:overworld run forceload add -16 -32 15 -1')
            self.assertEqual(lines[2].count(' if loaded '), 4)

    def make_world(self, work, corrupt):
        work.mkdir()
        fingerprints = {p: hashlib.sha256(str(p).encode()).hexdigest() for p in self.positions}
        for kind in ('blocks', 'biomes'):
            lines = [f'{x} {z} {fingerprints[x,z]}\n' for x, z in reversed(self.positions)]
            (work / f'{kind}.hist').write_text(''.join(lines))
        with (work / 'saved.csv').open('w', newline='') as stream:
            writer = csv.writer(stream)
            writer.writerow(('x z states biomes heightmaps light decoded_blocks decoded_biomes poi '
                             'poi_expected poi_records poi_mismatches starts references start_records reference_records '
                             'structure_pieces structure_layout fortress_pieces').split())
            for p, h in fingerprints.items():
                other = '0' * 64 if corrupt and p == (-1, 0) else h
                writer.writerow([*p, h, h, h, other, other, h, '', 1, int(other == h), int(other != h),
                                 other, h, 1, 2, 3, h, 0])

    def test_roundtrip_and_cross_run_mismatches_are_separate(self):
        with TemporaryDirectory() as tmp:
            base, candidate = Path(tmp) / 'base', Path(tmp) / 'candidate'
            self.make_world(base, False)
            self.make_world(candidate, True)
            row = {}
            with redirect_stdout(StringIO()):
                compare_chunks(row, candidate, base, self.args)
            self.assertEqual(row['roundtrip_blocks_diffs'], 1)
            self.assertEqual(row['saved_light_diffs'], 1)
            self.assertEqual(row['saved_starts_diffs'], 1)
            self.assertEqual(row['saved_structure_layout_diffs'], 0)
            self.assertEqual(row['saved_references_diffs'], 0)
            self.assertEqual(row['reference_records'], 512)
            self.assertEqual(row['poi_index_diffs'], 1)
            self.assertEqual(row['poi_records'], 255)
            self.assertEqual(row['live_blocks_diffs'], 0)
            self.assertEqual(row['roundtrip_biomes_diffs'], 0)
            with (candidate / 'blocks.hist').open('a') as f:
                f.write(f"-1 0 {'a' * 64}\n")
            with self.assertRaises(RuntimeError):
                digests(candidate, 'blocks', self.args)


if __name__ == '__main__':
    unittest.main()
